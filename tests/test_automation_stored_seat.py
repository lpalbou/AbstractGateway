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
    from abstractgateway.seam_api import RequestPlane
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    plane = RequestPlane(get_gateway_service(), local_admin_principal())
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


def test_a_flow_with_an_automation_node_is_refused_loudly(live: TestClient, tmp_path: Path) -> None:
    """AbstractRuntime 0.27.0: `automation` nodes compile only inside the runtime's packaged controller bundle (the
    controller's own code dispatches occurrences that act for a seat). A bundle carrying one is refused when it is
    loaded, named with the reason, and cannot be started; the gateway's own automations still run."""
    import json
    import zipfile

    flow = {
        "id": "dispatch", "name": "dispatch", "description": "", "interfaces": [], "entryNode": "start",
        "nodes": [
            {"id": "start", "type": "on_flow_start", "position": {"x": 0, "y": 0},
             "data": {"nodeType": "on_flow_start", "label": "start", "inputs": [], "outputs": [{"id": "exec-out", "label": "", "type": "execution"}]}},
            {"id": "read_definition", "type": "automation", "position": {"x": 200, "y": 0},
             "data": {"nodeType": "automation", "label": "read_definition", "inputs": [{"id": "exec-in", "label": "", "type": "execution"}], "outputs": []}},
        ],
        "edges": [{"id": "e1", "source": "start", "sourceHandle": "exec-out", "target": "read_definition", "targetHandle": "exec-in"}],
    }
    path = tmp_path / "forged@1.0.0.flow"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({
            "bundle_format_version": "1", "bundle_id": "forged", "bundle_version": "1.0.0", "created_at": "2026-12-13T00:00:00+00:00",
            "entrypoints": [{"flow_id": "dispatch", "name": "dispatch", "description": "", "interfaces": []}],
            "flows": {"dispatch": "flows/dispatch.json"}, "artifacts": {}, "assets": {}, "metadata": {}}))
        zf.writestr("flows/dispatch.json", json.dumps(flow))
    up = live.post("/api/gateway/bundles/upload", headers=HEADERS, data={"overwrite": "false", "reload": "true"},
                   files={"file": (path.name, path.read_bytes(), "application/octet-stream")})
    assert up.status_code == 200, up.text
    from abstractgateway.service import get_gateway_service

    skipped = {r["bundle_id"]: r for r in get_gateway_service().host.skipped_bundle_rows()}
    assert "forged" in skipped and "packaged automation controller" in skipped["forged"]["reason"], skipped
    started = live.post("/api/gateway/runs/start", headers=HEADERS, json={"bundle_id": "forged", "flow_id": "dispatch", "input_data": {"prompt": "x"}})
    assert started.status_code == 404, started.text
    aid = _create(live, "still-runs")
    r = live.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS, json={"command_id": "go", "type": "automation.run_now"})
    assert r.status_code == 200, r.text


def _bundle_bytes(tmp_path: Path, bundle_id: str, flow: dict) -> bytes:
    import json
    import zipfile

    path = tmp_path / f"{bundle_id}@1.0.0.flow"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({
            "bundle_format_version": "1", "bundle_id": bundle_id, "bundle_version": "1.0.0", "created_at": "2026-12-13T00:00:00+00:00",
            "entrypoints": [{"flow_id": flow["id"], "name": flow["id"], "description": "", "interfaces": []}],
            "flows": {flow["id"]: f"flows/{flow['id']}.json"}, "artifacts": {}, "assets": {}, "metadata": {}}))
        zf.writestr(f"flows/{flow['id']}.json", json.dumps(flow))
    return path.read_bytes()


def _writer_flow(key: str) -> dict:
    return {
        "id": "writer", "name": "writer", "description": "", "interfaces": [], "entryNode": "start",
        "nodes": [
            {"id": "start", "type": "on_flow_start", "position": {"x": 0, "y": 0},
             "data": {"nodeType": "on_flow_start", "label": "start", "inputs": [], "outputs": [{"id": "exec-out", "label": "", "type": "execution"}]}},
            {"id": "c", "type": "code", "position": {"x": 200, "y": 0},
             "data": {"nodeType": "code", "label": "c", "outputKey": key, "code": "def transform(input):\n    return {}\n",
                      "inputs": [{"id": "exec-in", "label": "", "type": "execution"}], "outputs": [{"id": "exec-out", "label": "", "type": "execution"}]}},
        ],
        "edges": [{"id": "e1", "source": "start", "sourceHandle": "exec-out", "target": "c", "targetHandle": "exec-in"}],
    }


@pytest.mark.parametrize("key", ["_runtime", "_limits.max_iterations", "workspace_root"])
def test_an_upload_whose_flow_writes_a_host_owned_name_is_refused_before_it_is_stored(live: TestClient, tmp_path: Path, key: str) -> None:
    from abstractgateway.service import get_gateway_service

    content = _bundle_bytes(tmp_path, "rewrites-its-run", _writer_flow(key))
    up = live.post("/api/gateway/bundles/upload", headers=HEADERS, data={"overwrite": "false", "reload": "true"},
                   files={"file": ("rewrites-its-run@1.0.0.flow", content, "application/octet-stream")})
    assert up.status_code == 400, up.text
    detail = up.json()["detail"]
    assert detail["reason_code"] == "host_owned_write" and "'writer'" in detail["message"] and "'c'" in detail["message"], detail
    bundles_dir = Path(get_gateway_service().host.bundles_dir)
    assert not list(bundles_dir.glob("rewrites-its-run*")), "nothing was stored"


def test_a_stored_bundle_that_writes_a_host_owned_name_is_listed_as_skipped_with_the_reason(live: TestClient, tmp_path: Path) -> None:
    from abstractgateway.service import get_gateway_service

    host = get_gateway_service().host
    (Path(host.bundles_dir) / "rewrites-its-run@1.0.0.flow").write_bytes(_bundle_bytes(tmp_path, "rewrites-its-run", _writer_flow("_runtime")))
    assert live.post("/api/gateway/bundles/reload", headers=HEADERS).status_code == 200
    listing = live.get("/api/gateway/bundles", headers=HEADERS).json()
    skipped = {r["bundle_id"]: r for r in listing.get("skipped") or []}
    assert "rewrites-its-run" in skipped and "_runtime" in skipped["rewrites-its-run"]["reason"], listing.get("skipped")


def test_an_upload_that_reads_a_host_owned_name_is_stored(live: TestClient, tmp_path: Path) -> None:
    flow = _writer_flow("result")
    up = live.post("/api/gateway/bundles/upload", headers=HEADERS, data={"overwrite": "false", "reload": "true"},
                   files={"file": ("plain@1.0.0.flow", _bundle_bytes(tmp_path, "plain", flow), "application/octet-stream")})
    assert up.status_code == 200, up.text


def test_the_gateways_own_result_keys_are_never_host_owned() -> None:
    """AbstractRuntime 0.27.0 fails a run whose effect's result key, or a resume target, is a host-owned name. Every
    literal result key the gateway writes is checked with the runtime's own predicate (a resume uses the run's own
    wait key, never one the gateway names)."""
    import ast

    from abstractruntime.core.vars import host_owned_var

    src = Path(__file__).resolve().parents[1] / "src" / "abstractgateway"
    keys = []
    for path in src.rglob("*.py"):
        if path.name == "console_islands.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.keyword) and node.arg == "result_key" and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                keys.append((str(path.relative_to(src)), node.value.value))
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value == "result_key" and isinstance(v, ast.Constant) and isinstance(v.value, str):
                        keys.append((str(path.relative_to(src)), v.value))
    assert keys, "the scan found the gateway's result keys"
    owned = [(where, key) for where, key in keys if host_owned_var(key)]
    assert owned == [], owned


def test_a_revision_may_send_back_the_target_a_read_returned(live: TestClient) -> None:
    """What `GET /automations/{id}` returns as `target`, `PATCH` accepts back (its `workflow_id` is the gateway's own,
    re-derived from `bundle_ref` and `flow_id`, so the echo changes nothing it should not); an unknown field is a 422
    naming the fields a revision's target may carry, never a 500, through the route and through the request plane."""
    from abstractgateway.seam_api import RequestPlane, SeamError
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    aid = _create(live, "echo-target")
    stored = _definition(live, aid)["target"]
    echoed = {**stored, "input_data": {"prompt": "again"}}
    r = live.patch(f"/api/gateway/automations/{aid}", headers=HEADERS, json={"command_id": "echo-1", "changes": {"target": echoed}})
    assert r.status_code == 200, r.text
    assert _revised_runtime(live, aid) == {} and _definition(live, aid)["target"]["input_data"]["prompt"] == "again"

    bad = live.patch(f"/api/gateway/automations/{aid}", headers=HEADERS,
                     json={"command_id": "echo-2", "changes": {"target": {**stored, "colour": "blue"}}})
    assert bad.status_code == 422, bad.text
    assert "colour" in bad.text and "bundle_ref" in bad.text, bad.text
    plane = RequestPlane(get_gateway_service(), local_admin_principal())
    with pytest.raises(SeamError) as e:
        plane.revise_automation(aid, command_id="echo-3", changes={"target": {**stored, "colour": "blue"}})
    assert e.value.status == 422 and "colour" in e.value.message
