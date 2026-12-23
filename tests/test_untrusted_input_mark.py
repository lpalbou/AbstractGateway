"""The untrusted-input mark on an automation's target, at the client doors (abstractoffice web-reading.md section 4,
ask 1: the mark the office writes per occurrence must also survive the automation's doors: 'a revision keeps it').

`_runtime.untrusted_input: true` says the run reads text written by other people; the runtime then builds that run's
untrusted tool policy (AbstractRuntime automations/controller.py). It only narrows, so a client may set it on a
target (`automation_defaults.CLIENT_RUNTIME_KEYS`), at creation and at a revision, through the routes and the plane
facade; the runtime's own rule holds at the door: `true` only, so a stored value can never read as a cleared mark
(any other value is dropped as a server-owned value, and a workflow's defaults are refused with the field).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from automations_fixtures import ECHO_FLOW_ID, HEADERS, echo_flow, gateway_env, wait_until, write_echo_bundle

pytestmark = pytest.mark.basic


@pytest.fixture()
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app) as c:
        c.bundle_ref = ref  # type: ignore[attr-defined]
        yield c


def _definition(c: TestClient, aid: str) -> dict:
    return c.get(f"/api/gateway/automations/{aid}", headers=HEADERS).json()["definition"]


def _create(c: TestClient, rid: str, runtime_ns: dict) -> str:
    r = c.post("/api/gateway/automations", headers=HEADERS, json={
        "request_id": rid, "title": rid,
        "target": {"bundle_ref": c.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": {"prompt": "p", "_runtime": runtime_ns}},
        "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    assert r.status_code == 200, r.text
    return r.json()["automation_id"]


def test_a_creation_and_a_revision_keep_the_mark_set_to_true(live: TestClient) -> None:
    aid = _create(live, "marked", {"untrusted_input": True, "model": "m"})
    assert _definition(live, aid)["target"]["input_data"]["_runtime"] == {"untrusted_input": True, "model": "m"}
    r = live.patch(f"/api/gateway/automations/{aid}", headers=HEADERS, json={"command_id": "rev", "changes": {"target": {
        "bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID,
        "input_data": {"prompt": "q", "_runtime": {"untrusted_input": True, "model": "m2"}}}}})
    assert r.status_code == 200, r.text
    wait_until(lambda: _definition(live, aid)["revision"] == 2 or None, timeout_s=30)
    runtime_ns = _definition(live, aid)["target"]["input_data"]["_runtime"]
    assert runtime_ns == {"untrusted_input": True, "model": "m2"}
    assert runtime_ns["untrusted_input"] is True


@pytest.mark.parametrize("value", [False, "true", 1, None], ids=["false", "a string", "the integer 1", "null"])
def test_any_value_but_true_is_dropped_at_the_door(live: TestClient, value) -> None:
    from abstractgateway.automation_defaults import strip_server_owned_input

    data = {"_runtime": {"untrusted_input": value, "model": "m"}}
    assert strip_server_owned_input(data) == ["_runtime.untrusted_input"]
    assert data == {"_runtime": {"model": "m"}}
    aid = _create(live, f"v-{str(value).lower()}", {"untrusted_input": value, "model": "m"})
    assert _definition(live, aid)["target"]["input_data"]["_runtime"] == {"model": "m"}


def test_a_workflows_defaults_may_set_the_mark_true_and_nothing_else(live: TestClient) -> None:
    flow = {**echo_flow(), "automation_defaults": {"schema_version": 1, "trigger": {"source_id": "manual", "source_version": 1, "config": {}},
                                                   "input_data": {"prompt": "p", "_runtime": {"untrusted_input": True}}}}
    flow.pop("id")
    assert live.post("/api/gateway/visualflows", headers=HEADERS, json=flow).status_code == 200
    off = {**flow, "automation_defaults": {**flow["automation_defaults"], "input_data": {"prompt": "p", "_runtime": {"untrusted_input": False}}}}
    r = live.post("/api/gateway/visualflows", headers=HEADERS, json=off)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["field"] == "automation_defaults.input_data._runtime.untrusted_input"
