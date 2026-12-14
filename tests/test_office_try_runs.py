"""A person's try of a room's result: `RequestPlane.try_folder`, `start_try_run`, `end_try_folder`.

Contract: abstractoffice `untracked/contracts/product-preview.md` section 6b. One command the person types is one run
of the person's own account, through `POST /runs/start` itself, of one of the office's own bundles, in the session's
gateway-owned folder holding a fresh copy of the result, with `execute_command` as its only tool. Pinned with the stub
adapter and its `try` flow (the start's `tool_calls` into one tool_calls node).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import pytest

pytestmark = pytest.mark.basic

pytest.importorskip("abstractmemory")


@pytest.fixture()
def office(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env, write_echo_bundle
    from office_seam_stub import forget_stub_modules, write_office_bundle, write_stub

    from abstractgateway import abstractoffice_seam as seam

    forget_stub_modules()
    monkeypatch.syspath_prepend(str(write_stub(tmp_path)))
    seam._reset_for_tests()
    import abstractoffice.gateway as stub

    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    other_ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app) as c:
        yield c, other_ref
    seam._reset_for_tests()
    forget_stub_modules()


def _person() -> Any:
    from starlette.requests import Request

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    principal = local_admin_principal()
    request = Request({"type": "http", "method": "POST", "path": "/api/gateway/office/probe", "headers": [],
                       "query_string": b"", "state": {"gateway_principal": principal}})
    return seam_api.RequestPlane(get_gateway_service(), principal, request=request)


def _in_worker(fn):
    """Run `fn` where a sync route runs: a worker thread of an event loop (anyio)."""
    import anyio
    import anyio.from_thread

    with anyio.from_thread.start_blocking_portal() as portal:
        return portal.call(anyio.to_thread.run_sync, fn)


def _command(person: Any, session: str, command: str, **extra: Any) -> Dict[str, Any]:
    calls = [{"name": "execute_command", "arguments": {"command": command, "timeout": 60}}]
    return _in_worker(lambda: person.start_try_run(bundle_ref="office-stub@1.0.0", flow_id="try", session_id=session,
                                                  input_data={"tool_calls": calls, **extra}))


def _finished(run_id: str) -> Any:
    from automations_fixtures import wait_until

    from abstractgateway.service import get_gateway_service

    store = get_gateway_service().host.run_store
    return wait_until(lambda: (lambda r: r if r is not None and r.status.value in ("completed", "failed", "waiting") else None)(store.load(run_id)), timeout_s=30)


def _result(run: Any) -> Dict[str, Any]:
    out = run.output or {}
    results = out["results"] if "results" in out else out["result"]["results"]
    assert len(results) == 1, results
    return results[0]


def test_one_command_is_one_run_of_the_person_in_the_session_s_fresh_copy(office) -> None:
    person = _person()
    folder = person.try_folder("try-1")
    assert folder.is_dir() and not folder.is_symlink() and not any(folder.iterdir())
    assert folder.parent == person.data_dir / "workspaces" and folder.name.startswith("session-")
    # the package's fixed code lays the copy into the real, empty folder
    (folder / "sum_numbers.py").write_text("import sys\nprint(sum(int(a) for a in sys.argv[1:]))\n")

    run = _finished(_command(person, "try-1", "python3 sum_numbers.py 1 2 3; echo note > made.txt; echo err >&2; exit 3")["run_id"])
    assert run.status.value == "completed", (run.status, run.error, run.output, run.waiting)
    r = _result(run)
    # the exact shape the room package and the app read (contract 6b): the command tool's own result
    assert r["name"] == "execute_command" and r["success"] is False
    out = r["output"]
    # in the record: previews of stdout and stderr (with *_truncated), the whole of each as an artifact of the run
    assert out["return_code"] == 3 and out["stdout_preview"] == "6\n" and out["stderr_preview"] == "err\n", out
    assert out["stdout_truncated"] is False and out["stderr_truncated"] is False and out["error"] == "Command failed (exit code 3)"
    assert out["stdout_artifact"]["$artifact"] and out["stderr_artifact"]["$artifact"]
    assert out["sandbox"]["posture"] == "allowed_only" and out["sandbox"]["allowed"] == [], out["sandbox"]
    assert run.session_id == "try-1" and (run.vars.get("_runtime") or {}).get("allowed_tools") == ["execute_command"]
    assert os.path.realpath(run.vars["workspace_root"]) == os.path.realpath(folder)
    assert run.vars.get("workspace_access_mode") == "workspace_or_allowed" and not [
        p for p in (run.vars.get("workspace_allowed_paths") or []) if os.path.realpath(p) != os.path.realpath(folder)]
    # the copy keeps its files between the commands of one session
    second = _result(_finished(_command(person, "try-1", "cat made.txt; pwd -P")["run_id"]))
    assert second["success"] is True and second["output"]["stdout_preview"] == f"note\n{os.path.realpath(folder)}\n", second
    # the session is a process, not one of the person's conversations
    from abstractgateway.service import get_gateway_service
    from abstractgateway.session_kinds import kind_of, session_kinds

    assert kind_of(session_kinds(get_gateway_service().config.data_dir), "try-1") == "process"


def test_its_only_tool_is_the_command_tool_and_it_reaches_nothing_outside_the_copy(office, tmp_path: Path) -> None:
    person = _person()
    folder = person.try_folder("try-2")
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("the host's file")
    calls = [{"name": "read_file", "arguments": {"file_path": str(outside)}}]
    run = _finished(_in_worker(lambda: person.start_try_run(bundle_ref="office-stub@1.0.0", flow_id="try", session_id="try-2",
                                                            input_data={"tool_calls": calls}))["run_id"])
    r = _result(run)
    assert r["success"] is False and "the host's file" not in str(r), r
    assert r["error"] == "Tool 'read_file' is not allowed for this node or run", r
    r = _result(_finished(_command(person, "try-2", f"cat '{outside}'")["run_id"]))
    assert r["success"] is False and "the host's file" not in str(r["output"].get("stdout_preview")), r


def test_refusals(office) -> None:
    from abstractgateway.seam_api import SeamError

    c, other_ref = office
    person = _person()

    def refused(fn):
        with pytest.raises(SeamError) as e:
            _in_worker(fn)
        return e.value.status, e.value.reason_code

    assert refused(lambda: person.try_folder("../x")) == (400, "invalid_session_id")
    assert refused(lambda: person.try_folder("")) == (400, "invalid_session_id")
    person.try_folder("try-3")
    assert refused(lambda: person.try_folder("try-3")) == (409, "try_folder_exists")
    assert refused(lambda: person.start_try_run(bundle_ref=other_ref, flow_id="pwd", session_id="try-3", input_data={})) == (404, "bundle_not_found")
    assert refused(lambda: person.start_try_run(bundle_ref="office-stub", flow_id="try", session_id="try-3", input_data={})) == (404, "bundle_not_found")
    assert refused(lambda: person.start_try_run(bundle_ref="office-stub@1.0.0", flow_id="try", session_id="try-none", input_data={})) == (409, "try_folder_missing")
    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    bare = seam_api.RequestPlane(get_gateway_service(), local_admin_principal())
    assert refused(lambda: bare.start_try_run(bundle_ref="office-stub@1.0.0", flow_id="try", session_id="try-3", input_data={})) == (500, "no_request")
    assert not hasattr(seam_api.GatewayPlane, "start_try_run") and not hasattr(seam_api.GatewayPlane, "try_folder")


def test_the_folder_is_thrown_away_when_the_session_ends_and_a_link_is_never_followed(office, tmp_path: Path) -> None:
    from abstractgateway.seam_api import SeamError

    person = _person()
    folder = person.try_folder("try-4")
    (folder / "a.txt").write_text("x")
    assert person.end_try_folder("try-4") == {"ended": True} and not folder.exists()
    assert person.end_try_folder("try-4") == {"ended": False}
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "precious.txt").write_text("keep")
    linked = person.try_folder("try-5")
    linked.rmdir()
    linked.symlink_to(kept, target_is_directory=True)  # swapped for a link after it was made
    with pytest.raises(SeamError) as e:
        person.end_try_folder("try-5")
    assert e.value.reason_code == "try_folder_is_a_link" and (kept / "precious.txt").exists()
    with pytest.raises(SeamError) as e:
        _in_worker(lambda: person.start_try_run(bundle_ref="office-stub@1.0.0", flow_id="try", session_id="try-5", input_data={}))
    assert e.value.reason_code == "try_folder_missing"
