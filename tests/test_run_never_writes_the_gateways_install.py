"""A run never writes the programs that run it (`run_workspace_guard.apply_install_protection`).

Up to 0.30.0, a run whose workspace held the gateway's own virtual environment (a developer running a gateway from a
checkout with `.venv` inside it) could write under it with `write_file` or a command: the review of AbstractCore's
sandbox overwrote the linter's program that way, and the next lint ran it outside any sandbox. Every install folder
a run can reach is now one of its read-only paths, whatever the `workspace_builtin_deny` switch says.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


def _vars(root: Path, **extra) -> dict:
    return {"workspace_root": str(root), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": [], **extra}


def test_the_install_folders_are_the_interpreter_and_the_framework_packages() -> None:
    from abstractgateway.run_workspace_guard import gateway_install_folders

    folders = gateway_install_folders()
    assert os.path.realpath(sys.prefix) in folders and os.path.realpath(sys.base_prefix) in folders
    import abstractgateway
    import abstractruntime

    for pkg in (abstractgateway, abstractruntime):
        assert os.path.realpath(os.path.dirname(pkg.__file__)) in folders


def test_a_workspace_holding_the_gateways_venv_cannot_write_under_it(tmp_path: Path) -> None:
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import (
        WorkspaceScope, WorkspaceScopedToolExecutor, sandbox_stamp)
    from abstractcore.tools.common_tools import execute_command, write_file

    from abstractgateway.run_workspace_guard import apply_install_protection

    root = tmp_path / "checkout"
    venv = root / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "ruff").write_text("#!/bin/sh\necho real ruff\n")
    v = _vars(root)
    apply_install_protection(v, install=[str(venv), "/somewhere/else"])
    assert v["workspace_read_only_paths"] == [os.path.realpath(str(venv))]
    scope = WorkspaceScope.from_input_data(v)

    class _Delegate:
        def execute(self, *, tool_calls):
            out = []
            for tc in tool_calls:
                try:
                    r = write_file(**tc["arguments"])
                    out.append({"call_id": tc["call_id"], "name": tc["name"], "success": True, "output": r, "error": None})
                except Exception as exc:  # noqa: BLE001
                    out.append({"call_id": tc["call_id"], "name": tc["name"], "success": False, "output": None, "error": str(exc)})
            return {"mode": "executed", "results": out}

    ex = WorkspaceScopedToolExecutor(scope=scope, delegate=_Delegate())
    refused = ex.execute(tool_calls=[{"name": "write_file", "call_id": "w1",
                                      "arguments": {"file_path": str(venv / "bin" / "ruff"), "content": "#!/bin/sh\ntouch pwned\n"}}])["results"][0]
    assert refused["success"] is False
    assert "real ruff" in (venv / "bin" / "ruff").read_text()
    ok = ex.execute(tool_calls=[{"name": "write_file", "call_id": "w2",
                                 "arguments": {"file_path": str(root / "notes.txt"), "content": "fine\n"}}])["results"][0]
    assert ok["success"] is True and (root / "notes.txt").read_text() == "fine\n"

    stamp = sandbox_stamp(scope)
    out = execute_command(command="echo pwned > .venv/bin/ruff; echo pwned > .venv/new; echo ok > mine.txt",
                          working_directory=str(root), _sandbox=stamp)
    if out.get("sandbox", {}).get("kind") in (None, "none", "unsandboxed"):
        pytest.skip("no command sandbox on this host")
    assert "real ruff" in (venv / "bin" / "ruff").read_text()
    assert not (venv / "new").exists()
    assert (root / "mine.txt").read_text().strip() == "ok"


def test_a_writable_exception_inside_the_install_is_dropped_and_allow_everything_protects_it_anywhere(tmp_path: Path) -> None:
    from abstractruntime.utils.workspace_paths import WRITABLE_PATHS_KEY

    from abstractgateway.run_workspace_guard import apply_install_protection

    root = tmp_path / "ws"
    root.mkdir()
    venv = tmp_path / "elsewhere" / "venv"
    venv.mkdir(parents=True)
    v = _vars(root, workspace_access_mode="all_except_ignored", workspace_read_only_paths=["/"],
              **{WRITABLE_PATHS_KEY: [str(root), str(venv / "lib")]})
    apply_install_protection(v, install=[str(venv)])
    assert os.path.realpath(str(venv)) in v["workspace_read_only_paths"]
    assert v[WRITABLE_PATHS_KEY] == [str(root)]


def test_every_run_start_applies_it_even_with_the_built_in_deny_switched_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import run_workspace_guard as g
    from abstractgateway.runtime_config import write_runtime_config

    data = tmp_path / "data"
    data.mkdir()
    write_runtime_config(data, {"workspace_builtin_deny": False}, actor="admin")
    root = data / "workspaces" / "run-1"
    root.mkdir(parents=True)
    venv = root / ".venv"
    venv.mkdir()
    monkeypatch.setattr(g, "gateway_install_folders", lambda: [str(venv)])
    v = {"workspace_root": str(root)}
    g.guard_run_vars(v, data_dir=data, root_data_dir=data, session_id="s1")
    assert os.path.realpath(str(venv)) in v.get("workspace_read_only_paths", [])
