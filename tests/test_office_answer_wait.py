"""`RequestPlane.answer_wait` (contract abstractoffice `untracked/contracts/approve-one-tool-call.md`): the caller answers
one open wait of a run of one of the office's automations, through the command store with `POST /commands`' own checks;
any other run is 404; a wait that is not open, not a person's, or an answer that does not fit is refused."""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    return seam_api.RequestPlane(get_gateway_service(), local_admin_principal())


def _asking_automation(c, monkeypatch, ref: str, request_id: str, flow: str = "pwd") -> str:
    """An automation whose occurrence runs `pwd -P` through execute_command and asks first. An office automation's
    occurrence needs a seat from the room package's resolver, which the stub does not give; so the gateway's test of
    "is this run the office's" is answered yes for this one (the refusal for any other run is the last test)."""
    from automations_fixtures import HEADERS

    from abstractgateway import seam_api

    r = c.post("/api/gateway/automations", headers=HEADERS, json={
        "request_id": request_id, "title": "a seat that asks", "target": {"bundle_ref": ref, "flow_id": flow, "input_data": {}},
        "trigger": {"source_id": "manual", "source_version": 1, "config": {}}, "policy": {"tool_approval": "ask"}})
    assert r.status_code == 200, r.text
    aid = r.json()["automation_id"]
    real = seam_api.GatewayPlane._require_office_run

    def as_office(self, rid):
        store = self._service.host.run_store
        run = store.load(rid)
        while run is not None and run.parent_run_id:
            run = store.load(run.parent_run_id)
        if run is None or run.run_id != aid:
            return real(self, rid)

    monkeypatch.setattr(seam_api.GatewayPlane, "_require_office_run", as_office)
    monkeypatch.setattr(seam_api.GatewayPlane, "get_automation", lambda self, a: c.get(f"/api/gateway/automations/{a}", headers=HEADERS).json())
    monkeypatch.setattr(seam_api.GatewayPlane, "list_occurrences", lambda self, a, **kw: c.get(f"/api/gateway/automations/{a}/occurrences", headers=HEADERS).json())
    r = c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS, json={"command_id": f"go-{aid}", "type": "automation.run_now"})
    assert r.status_code == 200, r.text
    return aid


def _waiting(person, aid: str) -> dict:
    from automations_fixtures import wait_until

    def one():
        waits = person.get_automation(aid)["summary"]["attention"]["waits"]
        return waits[0] if waits else None

    return wait_until(one, timeout_s=30)


def test_the_person_approves_one_waiting_tool_batch_of_an_office_run(office, monkeypatch) -> None:
    from automations_fixtures import wait_until

    from abstractgateway.seam_api import SeamError

    c, other_ref = office
    person = _person()
    aid = _asking_automation(c, monkeypatch, other_ref, "seat-ask")
    wait = _waiting(person, aid)
    assert wait["kind"] == "tool_approval" and [d["name"] for d in wait["details"]] == ["execute_command"]

    def refused(**kw):
        with pytest.raises(SeamError) as e:
            person.answer_wait(**kw)
        return e.value.status, e.value.reason_code

    base = {"run_id": wait["run_id"], "wait_key": wait["wait_key"], "command_id": "a1"}
    assert refused(**base) == (422, "invalid_request"), "neither approved nor response"
    assert refused(**base, approved=True, response="yes") == (422, "invalid_request")
    assert refused(**base, approved="yes") == (422, "invalid_request")
    assert refused(**{**base, "command_id": ""}, approved=True) == (422, "invalid_request")
    assert refused(**base, response="go ahead") == (422, "invalid_request"), "a tool approval takes approved, not a response"
    assert refused(**{**base, "wait_key": "tool_approval:other"}, approved=True) == (409, "wait_not_open")
    assert refused(**{**base, "run_id": "not-a-run"}, approved=True) == (404, "run_not_found")

    out = person.answer_wait(**base, approved=True)
    assert out["accepted"] is True and out["duplicate"] is False
    again = person.answer_wait(**base, approved=True)
    assert again["duplicate"] is True, "the same command id answers once"

    def finished():
        rows = person.list_occurrences(aid)["items"]
        return rows[0] if rows and rows[0]["status"] in ("completed", "failed") else None

    row = wait_until(finished, timeout_s=30)
    assert row["status"] == "completed", row
    view = person.run_view(row["run_id"])
    assert "pwd -P" in str(view) and "workspaces" in str(view), "the approved command ran"


def test_a_refusal_answers_the_batch_and_nothing_runs(office, monkeypatch) -> None:
    from automations_fixtures import wait_until

    c, other_ref = office
    person = _person()
    aid = _asking_automation(c, monkeypatch, other_ref, "seat-refuse")
    wait = _waiting(person, aid)
    person.answer_wait(wait["run_id"], wait["wait_key"], command_id="r1", approved=False)

    def done():
        rows = person.list_occurrences(aid)["items"]
        return rows[0] if rows and rows[0]["status"] in ("completed", "failed") and not rows[0].get("waits") else None

    row = wait_until(done, timeout_s=30)
    from automations_fixtures import HEADERS

    ledger = c.get(f"/api/gateway/runs/{row['run_id']}/ledger?after=0&limit=500", headers=HEADERS).json()["items"]
    tools = [i for i in ledger if (i.get("effect") or {}).get("type") == "tool_calls" and i.get("status") == "completed"]
    assert tools, ledger
    results = [r for i in tools for r in ((i.get("result") or {}).get("results") or [])]
    # refused: the call never ran (no output), recorded as denied by the person
    assert results and all(r["success"] is False and r["output"] is None and r["error"] == "Denied by user" for r in results), results


def test_a_run_that_is_not_the_offices_is_not_found(office) -> None:
    from automations_fixtures import HEADERS, wait_until

    from abstractgateway.seam_api import SeamError

    c, other_ref = office
    person = _person()
    # The same kind of wait on an automation of another bundle: the office cannot answer it.
    r = c.post("/api/gateway/automations", headers=HEADERS, json={
        "request_id": "not-office", "title": "x", "target": {"bundle_ref": other_ref, "flow_id": "pwd", "input_data": {}},
        "trigger": {"source_id": "manual", "source_version": 1, "config": {}}, "policy": {"tool_approval": "ask"}})
    aid = r.json()["automation_id"]
    c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS, json={"command_id": f"go-{aid}", "type": "automation.run_now"})

    def waiting():
        waits = c.get(f"/api/gateway/automations/{aid}", headers=HEADERS).json()["summary"]["attention"]["waits"]
        return waits[0] if waits else None

    wait = wait_until(waiting, timeout_s=30)
    with pytest.raises(SeamError) as e:
        person.answer_wait(wait["run_id"], wait["wait_key"], command_id="x1", approved=True)
    assert e.value.status == 404 and e.value.reason_code == "run_not_found"


# --- approving some calls of a waiting batch (approve-one-call-of-a-batch.md) -----------------------------------------


def _two_calls_bundle(root: Path) -> str:
    import json
    import zipfile

    x_in, x_out = {"id": "exec-in", "label": "", "type": "execution"}, {"id": "exec-out", "label": "", "type": "execution"}
    flow = {"id": "two", "name": "two", "entryNode": "start", "nodes": [
        {"id": "start", "type": "on_flow_start", "data": {"nodeType": "on_flow_start", "outputs": [x_out]}},
        {"id": "tools", "type": "tool_calls", "data": {"nodeType": "tool_calls", "inputs": [x_in, {"id": "tool_calls", "label": "tool_calls", "type": "array"}],
                                                       "outputs": [x_out, {"id": "results", "label": "results", "type": "array"}],
                                                       "pinDefaults": {"tool_calls": [
                                                           {"name": "execute_command", "arguments": {"command": "echo FIRST-RAN"}, "call_id": "a"},
                                                           {"name": "execute_command", "arguments": {"command": "echo SECOND-RAN"}, "call_id": "b"}]}}},
        {"id": "end", "type": "on_flow_end", "data": {"nodeType": "on_flow_end", "inputs": [x_in, {"id": "results", "label": "results", "type": "array"}]}},
    ], "edges": [
        {"source": "start", "sourceHandle": "exec-out", "target": "tools", "targetHandle": "exec-in"},
        {"source": "tools", "sourceHandle": "exec-out", "target": "end", "targetHandle": "exec-in"},
        {"source": "tools", "sourceHandle": "results", "target": "end", "targetHandle": "results"},
    ]}
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(root / "two-calls.flow", "w") as zf:
        zf.writestr("manifest.json", json.dumps({
            "bundle_format_version": "1", "bundle_id": "two-calls", "bundle_version": "1.0.0", "created_at": "2026-12-14T00:00:00+00:00",
            "entrypoints": [{"flow_id": "two", "name": "two", "description": "", "interfaces": []}],
            "flows": {"two": "flows/two.json"}, "artifacts": {}, "assets": {}, "metadata": {}}))
        zf.writestr("flows/two.json", json.dumps(flow))
    return "two-calls@1.0.0"


def test_approving_one_call_of_a_batch_runs_it_and_refuses_the_other_with_the_reason(office, monkeypatch, tmp_path) -> None:
    from automations_fixtures import HEADERS, wait_until

    from abstractgateway.seam_api import SeamError

    c, _ = office
    ref = _two_calls_bundle(tmp_path / "bundles")
    r = c.post("/api/gateway/bundles/reload", headers=HEADERS)
    assert r.status_code == 200, r.text
    aid = _asking_automation(c, monkeypatch, ref, "seat-batch", flow="two")
    person = _person()

    def batch_wait():
        waits = person.get_automation(aid)["summary"]["attention"]["waits"]
        return waits[0] if waits else None

    wait = wait_until(batch_wait, timeout_s=30)
    calls = wait["details"]
    assert [c2["asks"] for c2 in calls] == [True, True] and all(c2["id"] for c2 in calls), calls
    first, second = calls[0]["id"], calls[1]["id"]

    def refused(**kw):
        with pytest.raises(SeamError) as e:
            person.answer_wait(wait["run_id"], wait["wait_key"], **kw)
        return e.value.status, e.value.reason_code, e.value.message

    status, code, msg = refused(command_id="x", approved=True, tool_ids=["not-a-call"])
    assert (status, code) == (422, "invalid_request") and "not in this waiting batch" in msg
    assert refused(command_id="x", approved=False, tool_ids=[first])[:2] == (422, "invalid_request")
    assert refused(command_id="x", response="ok", tool_ids=[first])[:2] == (422, "invalid_request")
    out = person.answer_wait(wait["run_id"], wait["wait_key"], command_id="one", approved=True, tool_ids=[first], reason="only the first")
    assert out["accepted"] is True

    def finished():
        rows = person.list_occurrences(aid)["items"]
        return rows[0] if rows and rows[0]["status"] in ("completed", "failed") else None

    row = wait_until(finished, timeout_s=30)
    ledger = c.get(f"/api/gateway/runs/{row['run_id']}/ledger?after=0&limit=500", headers=HEADERS).json()["items"]
    results = [x for i in ledger if (i.get("effect") or {}).get("type") == "tool_calls" and i.get("status") == "completed"
               for x in ((i.get("result") or {}).get("results") or [])]
    assert len(results) == 2, results
    assert results[0]["success"] is True and "FIRST-RAN" in str(results[0]["output"]), results[0]
    assert results[1] == {**results[1], "success": False, "output": None, "error": "only the first"}, results[1]


def test_another_accounts_plane_cannot_answer_this_accounts_wait(office, monkeypatch) -> None:
    """A signed-in person's request plane is built on THEIR account's service (`request_plane` ->
    `get_gateway_service_for_principal`; with user accounts on, one service and one set of stores per account), so a
    run of another account is not a run of their office: 404, and nothing is appended to the owner's command store."""
    from abstractgateway import seam_api
    from abstractgateway.seam_api import SeamError
    from abstractgateway.security.principal import GatewayPrincipal
    from abstractgateway.service import get_gateway_service, get_gateway_service_for_principal

    c, ref = office
    owner = _person()
    aid = _asking_automation(c, monkeypatch, ref, "owned-by-admin")
    wait = _waiting(owner, aid)
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    bob = GatewayPrincipal(user_id="bob", tenant_id="default", roles=("user",), runtime_id="bob")
    bob_service = get_gateway_service_for_principal(bob)
    assert bob_service is not get_gateway_service(), "with user accounts on, each account has its own service"
    other = seam_api.RequestPlane(bob_service, bob)
    store = get_gateway_service().runner.command_store
    before = store.get_last_seq()
    with pytest.raises(SeamError) as e:
        other.answer_wait(wait["run_id"], wait["wait_key"], command_id="bob-1", approved=True)
    assert (e.value.status, e.value.reason_code) == (404, "run_not_found")
    assert store.get_last_seq() == before, "nothing reached the owner's command store"
    # The owner's own plane answers the same wait.
    assert owner.answer_wait(wait["run_id"], wait["wait_key"], command_id="owner-1", approved=True)["accepted"] is True
