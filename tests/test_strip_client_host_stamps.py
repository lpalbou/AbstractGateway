"""No client chooses the agora identity a run posts under (backlog 1411).

`_runtime.agora_agent` names the alias whose key (`AGORA_API_KEY__<ALIAS>`) the agora tools
use; AbstractRuntime stamps it on every agora tool call from the run's vars. Only the host
writes it (the agora bridge's residents), so every door that starts a run from a client's
`input_data` drops it through ONE helper, `_strip_client_host_stamps`:

- `POST /runs/start`,
- `POST /runs/schedule` (the captured payload every execution runs with),
- `POST /entities/{name}/summon` (and the queued summon, which re-enters the same core).

The last test lists those doors from the source and fails when a new request model carries
client `input_data`, or a function reading it does not call the helper.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Dict, Set

import pytest

from test_gateway_entities_summon import _gateway_auth, _spark, client  # noqa: F401 - the summon fixture
from test_gateway_live_delta_stream import HEADERS, _Ctl, _run_vars, gw  # noqa: F401 - the hermetic gateway fixture

pytestmark = pytest.mark.basic

FORGED = "someone-else"


def test_strip_drops_a_client_agora_alias_without_touching_the_request() -> None:
    from abstractgateway.routes.gateway import _strip_client_host_stamps

    runtime = {"agora_agent": FORGED, "stream": True}
    data = {"prompt": "hi", "_runtime": runtime}
    _strip_client_host_stamps(data)
    assert data["_runtime"] == {"stream": True}
    assert runtime["agora_agent"] == FORGED, "the request's own object is not mutated"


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


def test_entity_summon_drops_a_client_agora_alias(client) -> None:  # noqa: F811
    from abstractgateway.service import get_gateway_service

    assert client.post("/api/gateway/entities", json={"name": "Castor", "spark": _spark()}).status_code == 201
    assert client.post("/api/gateway/entities/Castor/state", json={"state": "awake"}).status_code == 200
    r = client.post("/api/gateway/entities/Castor/summon", json={
        "prompt": "hello", "bundle_id": "min", "flow_id": "root",
        "input_data": {"provider": "mock", "model": "mock-model",
                       "_runtime": {"agora_agent": FORGED, "skills_block": "forged", "mentions": {"entities": []}}},
    })
    assert r.status_code == 200, r.text
    run = get_gateway_service().host.run_store.load(r.json()["run_id"])
    runtime_ns = run.vars.get("_runtime") or {}
    assert "agora_agent" not in runtime_ns
    assert "skills_block" not in runtime_ns and "mentions" not in runtime_ns
    assert isinstance(runtime_ns.get("entity"), dict), "the door's own stamp is still written"


# --- The door list -------------------------------------------------------------------------------

SRC = Path(__file__).resolve().parents[1] / "src" / "abstractgateway"
HELPER = "_strip_client_host_stamps"
# Request models whose `input_data` a client fills, and the functions that turn it into a run.
DOOR_MODELS = {"StartRunRequest", "ScheduleRunRequest", "SummonEntityRequest"}
DOOR_FUNCTIONS = {"start_run", "start_scheduled_run", "_summon_core"}


def _annotation_name(node: ast.AST | None) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return ""


def _calls(fn: ast.AST, name: str) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if (isinstance(f, ast.Name) and f.id == name) or (isinstance(f, ast.Attribute) and f.attr == name):
                return True
    return False


def scan_doors(src: Path) -> tuple[Set[str], Dict[str, bool]]:
    """(classes declaring an `input_data` field, {function reading a door model's input_data: calls the helper})."""
    models: Set[str] = set()
    readers: Dict[str, bool] = {}
    for path in sorted(src.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for stmt in node.body:
                    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "input_data":
                        models.add(node.name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
                params = {a.arg for a in args if _annotation_name(a.annotation) in DOOR_MODELS}
                reads = any(
                    isinstance(n, ast.Attribute) and n.attr == "input_data"
                    and isinstance(n.value, ast.Name) and n.value.id in params
                    for n in ast.walk(node)
                )
                if params and reads:
                    readers[f"{path.relative_to(src)}:{node.name}"] = _calls(node, HELPER)
    return models, readers


def test_every_door_that_starts_a_run_from_client_input_goes_through_the_helper() -> None:
    models, readers = scan_doors(SRC)
    assert models == DOOR_MODELS, (
        f"request models carrying client input_data changed: {sorted(models ^ DOOR_MODELS)}; "
        f"a new door must strip host stamps with {HELPER} and be listed here"
    )
    assert {k.rsplit(":", 1)[1] for k in readers} == DOOR_FUNCTIONS, sorted(readers)
    missing = sorted(k for k, ok in readers.items() if not ok)
    assert not missing, f"these doors read client input_data without {HELPER}: {missing}"


def test_the_door_scan_goes_red_when_a_door_skips_the_helper(tmp_path: Path) -> None:
    (tmp_path / "doors.py").write_text(
        "class SummonEntityRequest:\n    input_data: dict\n\n"
        "def _summon_core(name, req: 'SummonEntityRequest'):\n    return dict(req.input_data or {})\n",
        encoding="utf-8",
    )
    models, readers = scan_doors(tmp_path)
    assert models == {"SummonEntityRequest"}
    assert readers == {"doors.py:_summon_core": False}
