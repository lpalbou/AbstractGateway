"""`command_path_extra`: folders an administrator appends to every run's command PATH after the rebuild that drops
the folders a confined command cannot read (`command_sandbox.run_command_environment`). A toolchain installed under
a home folder (`node` through nvm) was not found by a room's command even on a gateway whose posture lets its
commands read there (docs/security.md, "Commands")."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.basic


@pytest.fixture()
def host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from abstractgateway import command_sandbox

    data = tmp_path / "runtime"
    data.mkdir()
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(data))
    monkeypatch.setenv("PATH", os.pathsep.join(["/usr/bin", "/bin"]))  # no node anywhere on it
    command_sandbox._reset_for_tests()
    yield data
    command_sandbox._reset_for_tests()


def _stand_in_node(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    node = folder / "node"
    node.write_text("#!/bin/sh\necho v0.0.0-stand-in\n", encoding="utf-8")
    node.chmod(0o755)
    return node


def _run(command: str, workspace: Path) -> dict:
    """A real command through the runtime's stamp and AbstractCore's command tool, confined to `workspace`."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope, sandbox_stamp
    from abstractcore.tools.common_tools import execute_command

    workspace.mkdir(parents=True, exist_ok=True)
    stamp = sandbox_stamp(WorkspaceScope.from_input_data({
        "workspace_root": str(workspace), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": []}))
    out = execute_command(command=command, working_directory=str(workspace), _sandbox=stamp)
    if not out.get("success") and "sandbox" in str(out.get("error", "")).lower() and "node" not in str(out.get("error", "")):
        pytest.skip(f"no command sandbox on this host: {out.get('error')}")
    return out


# --------------------------------------------------------------------------------- the command finds the toolchain


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell stand-in")
def test_a_command_finds_node_through_an_appended_folder(host: Path, tmp_path: Path) -> None:
    """The folder lies under the workspace (readable to the confined command) AND under a root the rebuild drops
    (the temporary folder): without the append, `node` is not found."""
    from abstractgateway import command_sandbox
    from abstractgateway.runtime_config import write_runtime_config

    ws = tmp_path / "ws"
    tools = ws / "toolchain" / "bin"
    _stand_in_node(tools)
    assert command_sandbox.confined_unreadable(str(tools), home=os.environ.get("HOME")), "the rebuild drops this folder"
    write_runtime_config(host, {"command_path_extra": [str(tools)]}, actor="admin")
    command_sandbox.configure_at_boot()
    out = _run("node --version", ws)
    assert out.get("success"), out
    assert "v0.0.0-stand-in" in str(out.get("stdout")), out


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell stand-in")
def test_without_the_setting_the_same_node_is_not_found(host: Path, tmp_path: Path) -> None:
    from abstractgateway import command_sandbox

    ws = tmp_path / "ws"
    _stand_in_node(ws / "toolchain" / "bin")
    command_sandbox.configure_at_boot()
    out = _run("node --version", ws)
    assert not out.get("success") or "v0.0.0-stand-in" not in str(out.get("stdout")), out


# ------------------------------------------------------------------------------------ the environment, as a value


def test_the_folders_are_appended_after_the_rebuild_in_order_once(tmp_path: Path) -> None:
    from abstractgateway.command_sandbox import run_command_environment

    home = os.path.realpath(os.path.expanduser("~"))
    nvm = os.path.join(home, ".nvm", "versions", "node", "v22.0.0", "bin")
    other = str(tmp_path / "other-tools")
    path = os.pathsep.join([nvm, "/usr/local/bin", "/usr/bin", "/bin"])
    env = run_command_environment({"PATH": path, "HOME": home}, path_extra=[nvm, other, "/usr/bin", nvm])
    # dropped by the rebuild (under HOME), appended back at the END by the administrator; /usr/bin not repeated
    assert env["PATH"] == os.pathsep.join(["/usr/local/bin", "/usr/bin", "/bin", nvm, other])
    # the administrator kept PATH whole (listed it): the folders not already on it are still appended once
    kept = run_command_environment({"PATH": path, "HOME": home}, extra=["PATH"], path_extra=[nvm, other])
    assert kept["PATH"] == os.pathsep.join([nvm, "/usr/local/bin", "/usr/bin", "/bin", other])
    # nothing appended: the PATH of before
    assert run_command_environment({"PATH": path, "HOME": home})["PATH"] == os.pathsep.join(["/usr/local/bin", "/usr/bin", "/bin"])


def test_the_state_the_line_and_the_audit_record_name_the_folders(host: Path, tmp_path: Path) -> None:
    import json

    from abstractgateway import command_sandbox
    from abstractgateway.runtime_config import write_runtime_config

    tools = tmp_path / "tools" / "bin"
    tools.mkdir(parents=True)
    real = os.path.realpath(str(tools))
    assert command_sandbox.state()["path_extra"] == [], "nothing before the boot"
    write_runtime_config(host, {"command_path_extra": [str(tools)]}, actor="admin")
    rec = command_sandbox.configure_at_boot()
    assert rec["first"] is True and rec["path_extra"] == [real]
    st = command_sandbox.state()
    assert st["path_extra"] == [real] and st["line"].endswith(f" · tools: {real}") and st["line"] == rec["line"]
    lines = [json.loads(ln) for ln in (host / "audit_log.jsonl").read_text().splitlines() if ln.strip()]
    booted = [e for e in lines if e.get("event") == "command_sandbox_configured"]
    assert len(booted) == 1 and booted[0]["path_extra"] == [real] and booted[0]["line"] == st["line"]


def test_the_setting_is_listed_and_null_clears_it(host: Path, tmp_path: Path) -> None:
    from abstractgateway.runtime_config import read_runtime_config, resolve_command_path_extra, write_runtime_config

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    out = write_runtime_config(host, {"command_path_extra": os.pathsep.join([str(a), str(b), str(a)])}, actor="admin")
    reals = [os.path.realpath(str(a)), os.path.realpath(str(b))]
    assert out["applied"]["command_path_extra"] == reals if "applied" in out else True
    row = read_runtime_config(host)["command_path"]
    assert row["value"] == reals and row["max"] == 32 and "restart" in row["applies"] and "null clears" in row["meaning"]
    assert resolve_command_path_extra(host) == reals
    b.rmdir()  # a folder removed since the write is left out at the next start
    assert resolve_command_path_extra(host) == reals[:1]
    write_runtime_config(host, {"command_path_extra": None}, actor="admin")
    assert read_runtime_config(host)["command_path"]["value"] == [] and resolve_command_path_extra(host) == []


def test_the_line_says_what_the_deny_everything_posture_cannot_reach_until_a_folder_is_appended(host: Path, tmp_path: Path) -> None:
    """A gateway whose own posture is "Deny everything, allow listed workspaces" with nothing appended: its line says
    what a run can do about a toolchain under /Users; with a folder appended, the folders instead; under the other
    posture, neither. The note itself is on the state always (a seam package whose runs carry that posture shows it)."""
    from abstractgateway import command_sandbox
    from abstractgateway.runtime_config import write_runtime_config
    from abstractgateway.workspace_policy import write_gateway_policy

    note = command_sandbox.ALLOWED_ONLY_TOOLCHAIN_NOTE
    assert "/Users" in note and "workspace folder" in note and "/opt/homebrew" in note
    assert command_sandbox.state()["allowed_only_note"] == note and note not in command_sandbox.state()["line"]
    write_gateway_policy(host, {"posture": "allowed_only"}, actor="person:admin")
    st = command_sandbox.state()
    assert st["line"].endswith(" · " + note) and st["allowed_only_note"] == note
    system = "/usr/bin" if os.path.isdir("/usr/bin") else "/bin"
    write_runtime_config(host, {"command_path_extra": [system]}, actor="admin")
    command_sandbox.configure_at_boot()
    st = command_sandbox.state()
    assert st["line"].endswith(f" · tools: {os.path.realpath(system)}") and note not in st["line"]
    assert st["allowed_only_note"] == note


def test_the_plane_reads_the_sandbox_state(host: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env

    from abstractgateway import command_sandbox, seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    gateway_env(monkeypatch, tmp_path)
    from abstractgateway.app import app

    with TestClient(app):
        plane = seam_api.plane_for_service(get_gateway_service(), local_admin_principal())
        st = plane.command_sandbox()
        assert st == command_sandbox.state()
        assert st["allowed_only_note"] == command_sandbox.ALLOWED_ONLY_TOOLCHAIN_NOTE and isinstance(st["path_extra"], list)


# ------------------------------------------------------------------------------------------------------ refusals


def test_a_relative_a_missing_a_data_folder_and_too_many_are_refused(host: Path, tmp_path: Path) -> None:
    from abstractgateway.runtime_config import RuntimeConfigError, write_runtime_config

    ok = tmp_path / "ok"
    ok.mkdir()
    for bad, why in (
        ("tools/bin", "absolute"),
        (str(tmp_path / "missing"), "existing folder"),
        (str(host), "data folder"),
        (str(host / "config"), "data folder"),
        ("", "absolute folder path"),
    ):
        with pytest.raises(RuntimeConfigError) as exc:
            write_runtime_config(host, {"command_path_extra": [str(ok), bad]}, actor="admin")
        assert why in str(exc.value) and "nothing was saved" in str(exc.value), (bad, str(exc.value))
    many = []
    for i in range(33):
        d = tmp_path / f"d{i}"
        d.mkdir()
        many.append(str(d))
    with pytest.raises(RuntimeConfigError, match="at most 32"):
        write_runtime_config(host, {"command_path_extra": many}, actor="admin")
    with pytest.raises(RuntimeConfigError):
        write_runtime_config(host, {"command_path_extra": {"folder": str(ok)}}, actor="admin")


def test_the_deny_everything_posture_refuses_a_folder_its_commands_cannot_read(host: Path) -> None:
    """Under "Deny everything, allow listed workspaces" a confined command reads nothing under /Users or the home
    folder: a toolchain there can never start, so the write is refused with the way out; a system folder is accepted;
    under the other posture the same home folder is accepted."""
    from abstractgateway.runtime_config import COMMAND_PATH_POSTURE_REFUSAL, RuntimeConfigError, read_runtime_config, write_runtime_config
    from abstractgateway.workspace_policy import write_gateway_policy

    home = os.path.realpath(os.path.expanduser("~"))
    system = "/usr/bin" if os.path.isdir("/usr/bin") else "/bin"
    write_gateway_policy(host, {"posture": "allowed_only"}, actor="person:admin")
    with pytest.raises(RuntimeConfigError) as exc:
        write_runtime_config(host, {"command_path_extra": [system, home]}, actor="admin")
    assert COMMAND_PATH_POSTURE_REFUSAL in str(exc.value) and home in str(exc.value)
    assert read_runtime_config(host)["command_path"]["value"] == [], "nothing was saved"
    write_runtime_config(host, {"command_path_extra": [system]}, actor="admin")
    assert read_runtime_config(host)["command_path"]["value"] == [os.path.realpath(system)]
    write_gateway_policy(host, {"posture": "any_except_denied"}, actor="person:admin")
    write_runtime_config(host, {"command_path_extra": [home]}, actor="admin")
    assert read_runtime_config(host)["command_path"]["value"] == [home]


# ------------------------------------------------------------ an office occurrence mounts the folders read-only


def test_an_office_occurrence_may_mount_a_path_extra_folder_read_only_and_a_confined_command_reads_it(host: Path, tmp_path: Path) -> None:
    """The gateway refuses every office occurrence whose scope has a read-only mount or an allowed folder outside its
    root (gateway-seam.md 4b), so a seat could never be given a toolchain folder to read. Admitted now: a folder that
    is, by real path, one of the administrator's `command_path_extra` folders as read at the boot, listed in BOTH
    `workspace_allowed_paths` and `workspace_read_only_paths` (the runtime's stamp gives an outside folder a row only
    as an allowed path, `ro` when it is also a read-only root: a bare read-only mount outside the root reaches
    nothing); another folder, or a mix, stays refused with the hint; the same folder allowed without the read-only
    root, or mounted read & write, is refused as before; the admitted mounts are audited. Red with the admission
    removed."""
    import json

    from abstractgateway import command_sandbox, seam_api
    from abstractgateway.runtime_config import write_runtime_config

    tools = tmp_path / "tools" / "bin"
    tools.mkdir(parents=True)
    (tools / "marker.txt").write_text("from the toolchain\n", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    definition = {"workspace_root": str(ws)}
    base = {"workspace_root": str(ws), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": [],
            "_runtime": {"allowed_tools": ["read_file"]}}
    hint = "only the administrator's command_path_extra folders may be mounted read-only"
    # before the boot (no folder read yet): every read-only mount refused, as before, with the hint
    def mounted(*folders: Path) -> dict:
        return {**base, "workspace_allowed_paths": [str(f) for f in folders], "workspace_read_only_paths": [str(f) for f in folders]}

    before = seam_api.workspace_outside_assigned_root(definition, mounted(tools))
    assert before and hint in before, before
    write_runtime_config(host, {"command_path_extra": [str(tools)]}, actor="admin")
    command_sandbox.configure_at_boot()
    assert seam_api.workspace_outside_assigned_root(definition, mounted(tools)) is None
    for folders in ((other,), (tools, other)):
        problem = seam_api.workspace_outside_assigned_root(definition, mounted(*folders))
        assert problem and hint in problem and str(other) in problem, (folders, problem)
    bare = seam_api.workspace_outside_assigned_root(definition, {**base, "workspace_read_only_paths": [str(other)]})
    assert bare and "read-only mounts" in bare and hint in bare, bare
    allowed_rw = seam_api.workspace_outside_assigned_root(definition, {**base, "workspace_allowed_paths": [str(tools)]})
    assert allowed_rw and "may also reach" in allowed_rw and hint in allowed_rw, allowed_rw
    rw = seam_api.workspace_outside_assigned_root(definition, {**mounted(tools), "workspace_writable_paths": [str(tools)]})
    assert rw and "writable folders outside its root" in rw, rw
    admitted = [json.loads(ln) for ln in (host / "audit_log.jsonl").read_text().splitlines() if ln.strip()]
    admitted = [e for e in admitted if e.get("event") == "office_occurrence_mounts_admitted"]
    assert len(admitted) == 1 and admitted[0]["mounts"] == [os.path.realpath(str(tools))], admitted
    assert os.path.realpath(admitted[0]["workspace_root"]) == os.path.realpath(str(ws))
    # the confined command reads a file in the mount (the folder lies under the temporary root, unreadable under this
    # posture without the mount) and cannot write there
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope, sandbox_stamp
    from abstractcore.tools.common_tools import execute_command

    stamp = sandbox_stamp(WorkspaceScope.from_input_data({k: v for k, v in mounted(tools).items() if k != "_runtime"}))
    out = execute_command(command=f"cat {tools}/marker.txt", working_directory=str(ws), _sandbox=stamp)
    if not out.get("success") and "sandbox" in str(out.get("error", "")).lower():
        pytest.skip(f"no command sandbox on this host: {out.get('error')}")
    assert out.get("success") and "from the toolchain" in str(out.get("stdout")), out
    denied = execute_command(command=f"touch {tools}/written", working_directory=str(ws), _sandbox=stamp)
    assert not denied.get("success") and not (tools / "written").exists(), denied
    without = sandbox_stamp(WorkspaceScope.from_input_data({k: v for k, v in base.items() if k != "_runtime"}))
    unread = execute_command(command=f"cat {tools}/marker.txt", working_directory=str(ws), _sandbox=without)
    assert not unread.get("success") or "from the toolchain" not in str(unread.get("stdout")), unread
