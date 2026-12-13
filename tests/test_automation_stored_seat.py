"""No stored automation definition carries a seat (backlog 1411, with AbstractRuntime 0.27.0).

The runtime treats an automation's STORED `_runtime.agora_agent` as a seat the host put there: it reaches every
occurrence. So every way the gateway writes a definition keeps the key out (the client `_runtime` allow-list,
`automation_defaults.CLIENT_RUNTIME_KEYS`), and only the seam's per-occurrence resolver may stamp a seat:

- `POST /automations` and `PATCH /automations/{id}`: tests/test_automations_review52.py;
- a workflow's published `automation_defaults`: refused at publish, same file;
- `POST /automations/{id}/commands` and the generic `POST /commands` with `automation.revise` (the generic door
  used to queue a revise without the door checks);
- the plane facade a seam package uses (`seam_api.GatewayPlane.create_automation` / `revise_automation`);
- a wake a run schedules (`wakes_host`), even when the caller's run has a seat.

There is no import or restore of automation definitions in the gateway.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from automations_fixtures import ECHO_FLOW_ID, HEADERS, gateway_env, wait_until, write_echo_bundle

pytestmark = pytest.mark.basic

SEAT = {"prompt": "q", "_runtime": {"agora_agent": "someone-else", "model": "m"}}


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


def _create(c: TestClient, rid: str) -> str:
    r = c.post("/api/gateway/automations", headers=HEADERS, json={
        "request_id": rid, "title": rid, "target": {"bundle_ref": c.bundle_ref, "flow_id": ECHO_FLOW_ID},
        "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    assert r.status_code == 200, r.text
    return r.json()["automation_id"]


def _revised_runtime(c: TestClient, aid: str) -> dict:
    wait_until(lambda: _definition(c, aid)["revision"] == 2 or None, timeout_s=30)
    return _definition(c, aid)["target"]["input_data"].get("_runtime") or {}


@pytest.mark.parametrize("door", ["/api/gateway/commands", "/api/gateway/automations/{aid}/commands"])
def test_a_revise_through_either_command_door_never_stores_a_seat(live: TestClient, door: str) -> None:
    aid = _create(live, "rev-" + str(abs(hash(door)) % 1000))
    body = {"command_id": "rev-1", "type": "automation.revise",
            "payload": {"changes": {"target": {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": dict(SEAT)}}}}
    if door == "/api/gateway/commands":
        body["run_id"] = aid
    r = live.post(door.format(aid=aid), headers=HEADERS, json=body)
    assert r.status_code == 200, r.text
    assert _revised_runtime(live, aid) == {"model": "m"}


def test_the_generic_door_answers_the_automation_doors_refusals(live: TestClient) -> None:
    aid = _create(live, "rev-stale")
    r = live.post("/api/gateway/commands", headers=HEADERS, json={
        "command_id": "stale", "run_id": aid, "type": "automation.revise",
        "payload": {"expected_revision": 7, "changes": {"title": "x"}}})
    assert r.status_code == 409, r.text


def test_the_plane_facade_never_stores_a_seat(live: TestClient) -> None:
    from abstractgateway.seam_api import plane_for_service
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    plane = plane_for_service(get_gateway_service(), local_admin_principal())
    created = plane.create_automation({
        "request_id": "facade-seat", "title": "f", "target": {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": dict(SEAT)},
        "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    aid = created["automation_id"]
    assert _definition(live, aid)["target"]["input_data"]["_runtime"] == {"model": "m"}
    plane.revise_automation(aid, command_id="f-rev", changes={"target": {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": dict(SEAT)}})
    assert _revised_runtime(live, aid) == {"model": "m"}


def test_a_wake_scheduled_by_a_seat_run_does_not_store_the_seat(live: TestClient, tmp_path: Path) -> None:
    import datetime

    from abstractruntime.automations.wakes import plan_schedule_run

    from abstractgateway.service import get_gateway_service
    from abstractgateway.wakes_host import GatewayScheduleRun

    svc = get_gateway_service()
    run_id = svc.host.start_run(flow_id=ECHO_FLOW_ID, bundle_id=live.bundle_ref.split("@")[0], session_id="sess-wake", input_data={"prompt": "hi"})
    run = svc.host.run_store.load(run_id)
    run.vars.setdefault("_runtime", {})["agora_agent"] = "seat-x"  # the host put it there (a seat's run)
    svc.host.run_store.save(run)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    plan = plan_schedule_run(run, {"after_s": 3600, "note": "check the plan"}, now=now, run_store=svc.host.run_store)
    plan["input_data"].setdefault("_runtime", {})["agora_agent"] = "seat-x"  # as if a runtime carried it
    handler = GatewayScheduleRun(svc.host.runtime, data_dir=Path(svc.config.data_dir),
                                 root_data_dir=Path(svc.config.root_data_dir or svc.config.data_dir), tenant="default", user="admin")
    aid = handler(run, plan)["automation_id"]
    stored = _definition(live, aid)["target"]["input_data"]
    assert "agora_agent" not in (stored.get("_runtime") or {}), stored
