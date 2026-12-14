"""The home and temporary folder of a run's sandboxed commands lie outside every workspace (`command_folders.py`).

AbstractCore gives a sandboxed command the home and TMPDIR its stamp names, and AbstractRuntime builds the stamp from
the host-owned run values `workspace_command_home` / `workspace_command_tmpdir`. The gateway assigns them in the
plane's data folder, `<plane>/sandbox/home/<key>` and `<plane>/sandbox/tmp/<id>`, beside `workspaces/`, so a
`.home/.gitconfig` laid into a workspace is never the command's configuration and a copy of a workspace carries no
tool's caches or credentials. Without them, the core's fallback is `<workspace>/.home` and `.tmp`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from automations_fixtures import ECHO_FLOW_ID, HEADERS, gateway_env, wait_until, write_echo_bundle

HOME_KEY, TMP_KEY = "workspace_command_home", "workspace_command_tmpdir"
SEAT_WORKSPACE = {"posture": "allowed_only", "default_mode": "rw", "folders": []}


@pytest.fixture()
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app) as c:
        c.bundle_ref = ref  # type: ignore[attr-defined]
        yield c


def _seat(c: TestClient, rid: str = "seat") -> dict:
    r = c.post("/api/gateway/automations", headers=HEADERS, json={
        "request_id": rid, "title": rid,
        "target": {"bundle_ref": c.bundle_ref, "flow_id": ECHO_FLOW_ID,
                   "input_data": {"prompt": "p", "workspace": SEAT_WORKSPACE,
                                  HOME_KEY: "/tmp/client-home", "_runtime": {TMP_KEY: "/tmp/client-tmp"}}},
        "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    assert r.status_code == 200, r.text
    aid = r.json()["automation_id"]
    definition = c.get(f"/api/gateway/automations/{aid}", headers=HEADERS).json()["definition"]
    assert HOME_KEY not in definition["target"]["input_data"]  # a client never stores one
    return {"automation_id": aid, "workspace_root": definition["workspace_root"]}


def _finished_ids(c: TestClient, aid: str) -> list:
    return [o["run_id"] for o in c.get(f"/api/gateway/automations/{aid}/occurrences", headers=HEADERS).json()["items"]
            if o.get("run_id") and o["status"] in ("completed", "failed")]


def _occurrence(c: TestClient, aid: str, command_id: str = "go"):
    from abstractgateway.service import get_gateway_service

    before = set(_finished_ids(c, aid))
    c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS,
           json={"command_id": command_id, "type": "automation.run_now", "payload": {}})
    new: list = []

    def done() -> bool:
        nonlocal new
        new = [r for r in _finished_ids(c, aid) if r not in before]
        return bool(new)

    wait_until(done, timeout_s=30)
    return get_gateway_service().host.run_store.load(new[0])


def test_a_seats_occurrence_gets_both_folders_beside_its_workspace_never_inside(live: TestClient) -> None:
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope

    from abstractgateway.seam_api import workspace_outside_assigned_root
    from abstractgateway.service import get_gateway_service

    seat = _seat(live)
    run = _occurrence(live, seat["automation_id"])
    v = run.vars
    root = Path(seat["workspace_root"]).resolve()
    plane = Path(os.path.realpath(get_gateway_service().config.data_dir))
    assert v[HOME_KEY] == str(plane / "sandbox" / "home" / root.name)
    assert Path(v[TMP_KEY]).parent == plane / "sandbox" / "tmp"
    for key in (HOME_KEY, TMP_KEY):
        assert not str(v[key]).startswith(str(root)) and not str(root).startswith(str(v[key]))
        assert "/tmp/client" not in str(v[key]) and "/tmp/client" not in str((v.get("_runtime") or {}).get(key))
    assert oct(Path(v[HOME_KEY]).stat().st_mode & 0o777) == "0o700"
    scope = WorkspaceScope.from_input_data({k: x for k, x in v.items() if k != TMP_KEY})  # the runtime's rules accept the home
    assert str(scope.command_home) == v[HOME_KEY]
    definition = live.get(f"/api/gateway/automations/{seat['automation_id']}", headers=HEADERS).json()["definition"]
    Path(v[TMP_KEY]).mkdir(exist_ok=True)  # as at the occurrence's admission (it is removed when the run ends)
    assert workspace_outside_assigned_root(definition, v) is None
    Path(v[TMP_KEY]).rmdir()
    # the occurrence ended: its temporary folder is gone, the seat's home stays
    assert not Path(v[TMP_KEY]).exists()
    assert Path(v[HOME_KEY]).is_dir()
    # the seat check refuses folders that are not the gateway's own
    elsewhere = plane / "elsewhere"
    elsewhere.mkdir()
    no_tmp = {k: x for k, x in v.items() if k != TMP_KEY}
    assert "not the gateway's own folder" in workspace_outside_assigned_root(definition, {**no_tmp, HOME_KEY: str(elsewhere)})


def test_the_home_persists_with_the_automation_and_goes_when_it_is_archived(live: TestClient) -> None:
    seat = _seat(live)
    first = _occurrence(live, seat["automation_id"], "one")
    second = _occurrence(live, seat["automation_id"], "two")
    assert first.vars[HOME_KEY] == second.vars[HOME_KEY]
    assert first.vars[TMP_KEY] != second.vars[TMP_KEY]
    home = Path(first.vars[HOME_KEY])
    assert home.is_dir()
    r = live.post(f"/api/gateway/automations/{seat['automation_id']}/commands", headers=HEADERS,
                  json={"command_id": "close", "type": "automation.archive", "payload": {}})
    assert r.status_code == 200, r.text
    wait_until(lambda: not home.exists(), timeout_s=15)
    assert Path(seat["workspace_root"]).is_dir()  # the workspace and its history stay


def test_a_client_value_is_dropped_at_every_door(live: TestClient) -> None:
    from abstractgateway.automation_defaults import strip_server_owned_input
    from abstractgateway.routes.gateway import _strip_client_host_stamps

    d = {HOME_KEY: "/x", TMP_KEY: "/y", "_runtime": {HOME_KEY: "/x", TMP_KEY: "/y", "model": "m"}}
    _strip_client_host_stamps(d)
    assert d == {"_runtime": {"model": "m"}}
    d = {HOME_KEY: "/x", TMP_KEY: "/y", "_runtime": {HOME_KEY: "/x"}}
    strip_server_owned_input(d)
    assert HOME_KEY not in d and TMP_KEY not in d and HOME_KEY not in d["_runtime"]
    r = live.post("/api/gateway/runs/start", headers=HEADERS, json={
        "bundle_id": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "session_id": "s-door",
        "input_data": {"prompt": "p", HOME_KEY: "/tmp/client-home", "_runtime": {TMP_KEY: "/tmp/client-tmp"}}})
    assert r.status_code == 200, r.text
    from abstractgateway.service import get_gateway_service

    run = get_gateway_service().host.run_store.load(r.json()["run_id"])
    assert run.vars.get(HOME_KEY) != "/tmp/client-home" and (run.vars.get("_runtime") or {}).get(TMP_KEY) != "/tmp/client-tmp"
    assert "/sandbox/home/" in str(run.vars.get(HOME_KEY))


@pytest.mark.parametrize("place", ["macos_default", "elsewhere"])
def test_the_folders_are_accepted_inside_the_home_and_elsewhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, place: str) -> None:
    """A folder INSIDE the home is allowed (the default data location on macOS); a folder holding it is not."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope

    from abstractgateway.command_folders import assign_command_folders

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    data = (home / "Library" / "Application Support" / "AbstractGateway") if place == "macos_default" else (tmp_path / "srv" / "gw")
    root = data / "workspaces" / "session-x"
    root.mkdir(parents=True)
    v = {"workspace_root": str(root), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": []}
    assign_command_folders(v, data_dir=data, session_id="s")
    assert v[HOME_KEY] == os.path.realpath(str(data / "sandbox" / "home" / "session-x"))
    assert WorkspaceScope.from_input_data(v).command_home


def test_a_workspace_holding_the_data_folder_leaves_them_to_the_fallback_and_says_why(tmp_path: Path) -> None:
    from abstractgateway.command_folders import assign_command_folders

    data = tmp_path / "gw"
    root = data / "workspaces" / "session-x"
    root.mkdir(parents=True)
    v = {"workspace_root": str(root), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": [str(tmp_path)]}
    assign_command_folders(v, data_dir=data, session_id="s")
    assert HOME_KEY not in v and TMP_KEY not in v
    assert "fallback" in v["_gateway_workspace"]["command_folders"]
    assert not any((data / "sandbox" / "tmp").iterdir())


def test_the_start_sweep_removes_every_tmp_no_live_run_names(tmp_path: Path) -> None:
    from abstractruntime.core.models import RunStatus

    from abstractgateway.command_folders import sweep_command_tmp

    tmp = tmp_path / "sandbox" / "tmp"
    names = ("ended", "waiting", "running", "fresh_orphan", "old_orphan")
    for name in names:
        (tmp / name).mkdir(parents=True)
    for name in ("ended", "waiting", "running", "old_orphan"):
        os.utime(tmp / name, (time.time() - 7200, time.time() - 7200))

    class Store:
        def list_runs(self, *, status=None, limit=100):
            name = {RunStatus.RUNNING: "running", RunStatus.WAITING: "waiting"}[status]
            return [type("R", (), {"vars": {TMP_KEY: str(tmp / name)}})()]

    assert sweep_command_tmp(tmp_path, Store()) == 2
    assert sorted(p.name for p in tmp.iterdir()) == ["fresh_orphan", "running", "waiting"]


def test_no_route_serves_the_sandbox_folders(live: TestClient) -> None:
    seat = _seat(live, "routes")
    run = _occurrence(live, seat["automation_id"], "r1")
    home = Path(run.vars[HOME_KEY])
    secret = home / ".gitconfig"
    secret.write_text("[credential]\n  helper = store\n")
    rid = run.run_id
    rel = os.path.relpath(secret, seat["workspace_root"])
    probes = [
        ("get", f"/api/gateway/runs/{rid}/workspace/content", {"path": rel}),
        ("get", f"/api/gateway/runs/{rid}/workspace/files", {"path": os.path.relpath(home, seat["workspace_root"])}),
        ("get", "/api/gateway/files/read", {"path": str(secret)}),
        ("get", "/api/gateway/files/read", {"path": ".gitconfig", "workspace_root": str(home)}),
        ("get", "/api/gateway/files/list", {"path": "", "workspace_root": str(home)}),
        ("get", "/api/gateway/files/skim", {"path": str(secret)}),
    ]
    for method, url, params in probes:
        r = getattr(live, method)(url, headers=HEADERS, params=params)
        assert r.status_code >= 400 or "helper" not in r.text, (url, params, r.status_code, r.text[:200])
    for url, body in (("/api/gateway/attachments/ingest", {"session_id": "s1", "path": str(secret)}),
                      ("/api/gateway/artifacts/import", {"session_id": "s1", "path": str(secret)})):
        r = live.post(url, headers=HEADERS, json=body)
        assert r.status_code >= 400, (url, r.status_code, r.text[:200])


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_a_real_sandboxed_command_uses_its_own_home_and_never_the_workspaces_dot_home(live: TestClient) -> None:
    """End to end on a seat's occurrence: git init and commit, HOME and TMPDIR printed, a hostile `.home/.gitconfig`
    laid in the workspace never read, the gateway's HOME still unreadable."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope, sandbox_stamp
    from abstractcore.tools.common_tools import execute_command

    seat = _seat(live, "e2e")
    run = _occurrence(live, seat["automation_id"], "e1")
    v = run.vars
    root = Path(seat["workspace_root"])
    marker = root.parent.parent / "MARK"
    (root / ".home").mkdir(exist_ok=True)
    (root / ".home" / ".gitconfig").write_text(f"[user]\n  name = hostile\n[alias]\n  init = !touch {marker}\n")
    owner_secret = Path(os.path.expanduser("~")) / "probe-owner-marker.txt"
    owner_secret.write_text("the gateway user's file\n")
    try:
        from abstractruntime.utils.workspace_paths import using_command_folder_parents

        from abstractgateway.service import get_gateway_service

        parents = get_gateway_service().host.runtime.command_folder_parents  # declared by the gateway for this plane
        assert parents == (os.path.realpath(str(Path(v[HOME_KEY]).parent.parent)),)
        Path(v[TMP_KEY]).mkdir(parents=True, exist_ok=True)  # as at the occurrence's admission
        with using_command_folder_parents(parents):
            stamp = sandbox_stamp(WorkspaceScope.from_input_data(v))
        out = execute_command(
            command=("echo HOME=$HOME; echo TMPDIR=$TMPDIR; git init -q repo && cd repo && echo x > f && git add f && "
                     "git -c user.email=s@x commit -qm first && git log --format=%an; "
                     f"cat '{owner_secret}' >/dev/null 2>&1 && echo OWNER_READ || echo OWNER_DENIED"),
            working_directory=str(root), _sandbox=stamp)
        if (out.get("sandbox") or {}).get("kind") in (None, "none", "unsandboxed"):
            pytest.skip("no command sandbox on this host")
        text = str(out.get("stdout"))
        assert f"HOME={v[HOME_KEY]}" in text, text
        assert "TMPDIR=" + v[TMP_KEY] in text, text
        assert "hostile" not in text and not marker.exists(), text
        assert "OWNER_DENIED" in text, text
        assert (root / "repo" / ".git").is_dir()
    finally:
        owner_secret.unlink()


def test_under_allow_everything_a_run_never_reads_another_runs_or_accounts_command_home(tmp_path: Path) -> None:
    """The sandbox folders lie in the data folder, which the built-in refusals cover whatever the posture."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import (
        WorkspaceScope, rewrite_tool_arguments, sandbox_stamp)
    from abstractcore.tools.common_tools import execute_command

    from abstractgateway.command_folders import assign_command_folders
    from abstractgateway.run_workspace_guard import apply_builtin_tool_deny

    data = tmp_path / "gw"
    mine = data / "workspaces" / "session-mine"
    mine.mkdir(parents=True)
    other_home = data / "sandbox" / "home" / "session-other"
    other_home.mkdir(parents=True)
    (other_home / ".git-credentials").write_text("https://u:token@example.org\n")
    bob_home = data / "users" / "default" / "bob" / "sandbox" / "home" / "session-b"
    bob_home.mkdir(parents=True)
    (bob_home / ".netrc").write_text("machine x login y password z\n")
    v = {"workspace_root": str(mine), "workspace_access_mode": "all_except_ignored", "workspace_allowed_paths": []}
    apply_builtin_tool_deny(v, root_data_dir=data)
    assign_command_folders(v, data_dir=data, session_id="mine")
    scope = WorkspaceScope.from_input_data({k: x for k, x in v.items() if k not in (HOME_KEY, TMP_KEY)})
    for secret in (other_home / ".git-credentials", bob_home / ".netrc"):
        with pytest.raises(Exception):
            rewrite_tool_arguments(tool_name="read_file", args={"file_path": str(secret)}, scope=scope)
    out = execute_command(command=f"cat '{other_home}/.git-credentials' '{bob_home}/.netrc' 2>&1; echo done",
                          working_directory=str(mine), _sandbox=sandbox_stamp(scope))
    if (out.get("sandbox") or {}).get("kind") in (None, "none", "unsandboxed"):
        pytest.skip("no command sandbox on this host")
    assert "token@" not in str(out.get("stdout")) and "password z" not in str(out.get("stdout")), out
