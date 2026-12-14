"""An entity's tools and commands never write the gateway's own install, where its own-time loop now starts
(AbstractRuntime 5f1ea0cd: the loop starts in its interpreter's folder, with the safe-path setting)."""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("abstractmemory")

_TOKEN = "entity-install-secret"


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", _TOKEN)


def _spark(name: str) -> dict:
    from abstractmemory import DEFAULT_SPARK_TEMPLATE

    spark = copy.deepcopy(dict(DEFAULT_SPARK_TEMPLATE))
    spark["name"] = name
    spark["spark"] = 1
    return spark


def test_the_loops_interpreter_folder_is_among_the_protected_folders() -> None:
    from abstractgateway.run_workspace_guard import run_write_protected_folders

    interp = os.path.realpath(os.path.dirname(sys.executable))
    assert any(interp == p or interp.startswith(p.rstrip(os.sep) + os.sep) for p in run_write_protected_folders())


def test_an_entitys_write_tool_and_command_cannot_write_the_interpreters_folder(tmp_path: Path) -> None:
    from abstractruntime.identity.tools import ToolElection, WorkspaceRoot, _run_execute_command

    home = tmp_path / "entities" / "castor"
    (home / "workspace").mkdir(parents=True)
    ws = WorkspaceRoot(home)
    target = Path(os.path.dirname(sys.executable)) / "planted-by-entity.py"
    with pytest.raises(Exception):
        ws.write_file(str(target), "print('planted')\n")
    assert not target.exists()
    out = _run_execute_command(f"python3 -c \"open('{target}', 'w').write('x')\"", ws,
                               election=ToolElection(name="execute_command", body="", args={}))
    assert not target.exists(), out


def test_a_read_write_mount_holding_the_gateways_install_is_refused_read_only_is_fine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import run_workspace_guard

    checkout = tmp_path / "checkout"
    venv = checkout / ".venv"
    venv.mkdir(parents=True)
    monkeypatch.setattr(run_workspace_guard, "run_write_protected_folders", lambda: [os.path.realpath(str(venv))])
    from abstractgateway.app import app

    with TestClient(app, headers={"Authorization": f"Bearer {_TOKEN}"}) as c:
        assert c.post("/api/gateway/entities", json={"name": "Castor", "spark": _spark("Castor")}).status_code == 201
        rw = c.put("/api/gateway/entities/Castor/workspace/mounts", json={"mounts": [{"name": "code", "path": str(checkout), "mode": "rw"}]})
        assert rw.status_code == 400 and "gateway's own programs" in rw.json()["detail"]
        ro = c.put("/api/gateway/entities/Castor/workspace/mounts", json={"mounts": [{"name": "code", "path": str(checkout), "mode": "ro"}]})
        assert ro.status_code == 200, ro.text
