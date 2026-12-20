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
