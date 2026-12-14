"""No client chooses the agora identity a run posts under (backlog 1411).

`_runtime.agora_agent` names the alias whose key (`AGORA_API_KEY__<ALIAS>`) the agora tools
use; AbstractRuntime stamps it on every agora tool call from the run's vars. Only the host writes
it (the agora bridge's residents, after the start), so:

- `WorkflowBundleGatewayHost.start_run`, the one place every gateway start passes, drops it and
  `_runtime.entity` (the entity doors stamp theirs after the start);
- the three routes that take a client's `input_data` (`/runs/start`, `/runs/schedule` and the
  entity summon, queued or not) drop it before anything else reads the input: a schedule's
  payload rides nested in its wrapper run, where the funnel cannot see it;
- a task left with an entity stores its `workflow.inputs` under the automation allow-list.

Each test reads back what was really stored.
"""

from __future__ import annotations

import time

import pytest

from test_gateway_entities_summon import _gateway_auth, _spark, client  # noqa: F401 - the summon fixture
from test_gateway_live_delta_stream import HEADERS, _Ctl, _run_vars, gw  # noqa: F401 - the hermetic gateway fixture

pytestmark = pytest.mark.basic

FORGED = "someone-else"
FORGED_ENTITY = {"entity_id": "entity:castor", "sig": "f" * 64}


def test_strip_drops_a_client_agora_alias_without_touching_the_request() -> None:
    from abstractgateway.routes.gateway import _strip_client_host_stamps

    runtime = {"agora_agent": FORGED, "automation": {"status": "active"}, "media_root": "/", "stream": True}
    data = {"prompt": "hi", "_runtime": runtime, "_meta": {"automation": {}, "keep": 1}}
    _strip_client_host_stamps(data)
    assert data["_runtime"] == {"stream": True} and data["_meta"] == {"keep": 1}
    assert runtime["agora_agent"] == FORGED, "the request's own object is not mutated"


def test_host_start_run_drops_the_seat_and_the_entity_stamp_for_any_caller(gw) -> None:  # noqa: F811
    """The funnel: a caller that is not one of the three routes (a bridge, a seam package)."""
    from abstractgateway.service import get_gateway_service

    _Ctl.reset(hold=False)
    run_id = get_gateway_service().host.start_run(
        flow_id="root", bundle_id="live", session_id="sess-funnel",
        input_data={"prompt": "hi", "_meta": {"automation": {"title": "forged"}, "keep": 1},
                    "_runtime": {"agora_agent": FORGED, "entity": dict(FORGED_ENTITY), "stream": False, "media_root": "/",
                                 "automation": {"status": "active", "seat": "manager"}}},
    )
    run_vars = _run_vars(run_id)
    runtime_ns = run_vars.get("_runtime") or {}
    for key in ("agora_agent", "entity", "automation", "media_root"):
        assert key not in runtime_ns, key
    assert "automation" not in (run_vars.get("_meta") or {}), "an automation controller's definition is the runtime's"
    assert runtime_ns.get("stream") is False and (run_vars.get("_meta") or {}).get("keep") == 1, "other keys still ride"


def test_runs_start_drops_a_client_agora_alias(gw) -> None:  # noqa: F811
    http, _ = gw
    _Ctl.reset(hold=False)
    r = http.post("/api/gateway/runs/start", headers=HEADERS, json={
        "bundle_id": "live", "flow_id": "root", "session_id": "sess-agora-alias",
        "input_data": {"prompt": "hi", "_runtime": {"agora_agent": FORGED}},
    })
    assert r.status_code == 200, r.text
    assert "agora_agent" not in (_run_vars(r.json()["run_id"]).get("_runtime") or {})


def test_runs_schedule_drops_a_client_agora_alias(gw) -> None:  # noqa: F811
    http, _ = gw
    _Ctl.reset(hold=False)
    r = http.post("/api/gateway/runs/schedule", headers=HEADERS, json={
        "bundle_id": "live", "flow_id": "root", "start_at": "2999-01-01T00:00:00Z",
        "input_data": {"prompt": "hi", "_runtime": {"agora_agent": FORGED}},
    })
    assert r.status_code == 200, r.text
    wrapper_vars = _run_vars(r.json()["run_id"])
    payload = wrapper_vars.get("vars")
    assert isinstance(payload, dict) and payload.get("prompt") == "hi", "the captured payload is where the target's input rides"
    assert "agora_agent" not in (payload.get("_runtime") or {})
    assert "agora_agent" not in (wrapper_vars.get("_runtime") or {})


def _awake_castor(client) -> None:  # noqa: F811
    assert client.post("/api/gateway/entities", json={"name": "Castor", "spark": _spark()}).status_code == 201
    assert client.post("/api/gateway/entities/Castor/state", json={"state": "awake"}).status_code == 200


_FORGED_SUMMON_INPUT = {
    "provider": "mock", "model": "mock-model",
    "_runtime": {"agora_agent": FORGED, "skills_block": "forged", "mentions": {"entities": []},
                 "workflow_policy": {"sig": "forged"}},
}


def _assert_clean_summon_run(run_id: str) -> None:
    from abstractgateway.service import get_gateway_service

    run = get_gateway_service().host.run_store.load(run_id)
    runtime_ns = run.vars.get("_runtime") or {}
    for key in ("agora_agent", "skills_block", "mentions", "workflow_policy"):
        assert key not in runtime_ns, key
    assert isinstance(runtime_ns.get("entity"), dict), "the door's own stamp is still written"


def test_entity_summon_drops_a_client_agora_alias(client) -> None:  # noqa: F811
    _awake_castor(client)
    r = client.post("/api/gateway/entities/Castor/summon", json={
        "prompt": "hello", "bundle_id": "min", "flow_id": "root", "input_data": dict(_FORGED_SUMMON_INPUT),
    })
    assert r.status_code == 200, r.text
    _assert_clean_summon_run(r.json()["run_id"])


def test_a_queued_summon_drops_a_client_agora_alias_at_admission(client) -> None:  # noqa: F811
    from test_gateway_entity_queue import _expire_seat_ttl

    _awake_castor(client)
    held = client.post("/api/gateway/entities/Castor/summon", json={
        "prompt": "first", "bundle_id": "min", "flow_id": "root", "input_data": {"provider": "mock", "model": "mock-model"},
    })
    assert held.status_code == 200, held.text
    queued = client.post("/api/gateway/entities/Castor/summon", json={
        "prompt": "second", "bundle_id": "min", "flow_id": "root", "queue": True, "input_data": dict(_FORGED_SUMMON_INPUT),
    })
    assert queued.status_code == 202, queued.text
    _expire_seat_ttl(client)
    polled = client.get(f"/api/gateway/entities/Castor/queue/{queued.json()['queue_id']}")
    assert polled.status_code == 200 and polled.json()["state"] == "admitted", polled.text
    _assert_clean_summon_run(polled.json()["run_id"])


def test_a_task_stores_its_workflow_inputs_under_the_automation_allow_list(client) -> None:  # noqa: F811
    _awake_castor(client)
    r = client.post("/api/gateway/entities/Castor/tasks", json={
        "title": "check the plan",
        "workflow": {"bundle_id": "min", "flow_id": "root", "inputs": {
            "prompt": "go", "_meta": {"origin": "forged"},
            "_runtime": {"agora_agent": FORGED, "entity": dict(FORGED_ENTITY), "tool_policy": {}, "model": "m"}}},
    })
    assert r.status_code == 200, r.text
    inputs = r.json()["task"]["workflow"]["inputs"]
    assert inputs == {"prompt": "go", "_runtime": {"model": "m"}}

    bad = client.post("/api/gateway/entities/Castor/tasks", json={
        "title": "x", "workflow": {"bundle_id": "min", "flow_id": "root", "inputs": "not an object"}})
    assert bad.status_code == 422, bad.text


def test_a_resident_run_seeded_with_a_seat_after_its_start_keeps_the_route_seeded_at_start(gw) -> None:  # noqa: F811
    """The agora bridge's pattern (start parked, then seed `_runtime.agora_agent`): with AbstractRuntime 0.27.0 a run
    with a seat never takes the process default as its route, so the route must already be in the run's `_runtime`.
    The host seeds the gateway default there at every start (`bundle_host.start_run`), as before."""
    from abstractgateway.service import get_gateway_service

    _Ctl.reset(hold=False)
    host = get_gateway_service().host
    cfg = getattr(host.runtime, "config", None)
    expected_provider = str(getattr(host.runtime, "_gateway_default_provider_override", None) or getattr(cfg, "provider", "") or "").strip().lower()
    expected_model = str(getattr(cfg, "model", "") or "").strip()
    assert expected_provider and expected_model, "the hermetic gateway has a default route"
    run_id = host.start_run(flow_id="root", bundle_id="live", session_id="sess-resident", actor_id="gateway:agora-pending",
                            input_data={"mailbox": "a-inbox"})
    run = host.run_store.load(run_id)
    run.vars["_runtime"]["agora_agent"] = "resident-a"  # what agora_bridge.ensure_resident_runs does next
    host.run_store.save(run)
    runtime_ns = host.run_store.load(run_id).vars["_runtime"]
    assert (runtime_ns.get("provider"), runtime_ns.get("model")) == (expected_provider, expected_model)


def test_a_parked_run_is_never_ticked_until_its_stamp_and_actor_flip_are_saved(gw) -> None:  # noqa: F811
    """The agora bridge (`ensure_resident_runs`) and the entity summon start a run with a PENDING actor
    (`gateway:agora-pending`, `gateway:summon-pending`), then write the stamp and flip the actor to `gateway` in one
    save, the stamp first. The runner ticks only runs whose actor is `gateway` (its scan, its priority and direct
    queues all check it), so no tick is in a step while the stamp is written (AbstractRuntime 0.27.0's seal would fail
    such a run by name). Here: a parked run is not ticked across many runner polls; after the flip it is."""
    from abstractgateway.service import get_gateway_service

    _Ctl.reset(hold=False)
    svc = get_gateway_service()
    host = svc.host
    run_id = host.start_run(flow_id="root", bundle_id="live", session_id="sess-parked", actor_id="gateway:agora-pending",
                            input_data={"prompt": "hi"})
    svc.runner.nudge(run_id)
    time.sleep(1.0)  # twenty runner polls at ABSTRACTGATEWAY_POLL_S=0.05
    parked = host.run_store.load(run_id)
    assert str(getattr(parked.status, "value", parked.status)) == "running", "never ticked to a wait or an end"
    assert list(svc.host.ledger_store.list(run_id)) == [], "no step ran while the actor was pending"
    parked.vars["_runtime"]["agora_agent"] = "resident-a"
    parked.actor_id = "gateway"
    host.run_store.save(parked)
    svc.runner.nudge(run_id)
    deadline = time.time() + 15
    while time.time() < deadline and not list(svc.host.ledger_store.list(run_id)):
        time.sleep(0.05)
    assert list(svc.host.ledger_store.list(run_id)), "the flipped run is ticked"
