"""A client can no longer make a model call read a file of the gateway's machine (client_media.py).

Up to 0.30.0, `POST /runs/start` with a path string in `attachments`, `media` or `context.attachments` had the model
call receive that path as media, and AbstractCore read the file: any file the gateway's operating-system user can read.
Each door now refuses a media item that is not an uploaded attachment's reference, with a sentence, before anything
runs; a definition stored before the rule fails its next occurrence with the same sentence.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from abstractgateway import workflow_folder
from test_gateway_live_delta_stream import HEADERS, TOKEN, _write_llm_bundle

pytestmark = pytest.mark.basic

SEEN: List[Dict[str, Any]] = []


class _Recorder:
    def __init__(self, provider: str, model: str, llm_kwargs: Any = None, artifact_store: Any = None, **kw: Any) -> None:
        self._model = model

    def generate(self, *, prompt: str, messages: Any = None, system_prompt: Any = None, tools: Any = None, media: Any = None, params: Any = None) -> Dict[str, Any]:
        SEEN.append({"media": media})
        return {"content": "ok", "tool_calls": None, "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                "model": self._model, "finish_reason": "stop"}


@pytest.fixture()
def secret(tmp_path: Path) -> Path:
    path = tmp_path / "outside-every-workspace" / "secret.txt"
    path.parent.mkdir()
    path.write_text("SECRET")
    return path


@pytest.fixture()
def gw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    SEEN.clear()
    bundles = tmp_path / "bundles"
    _write_llm_bundle(bundles)
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", bundles.resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("ABSTRACTGATEWAY_POLL_S", "0.05")
    from abstractruntime.integrations.abstractcore import factory as ac_factory

    monkeypatch.setattr(ac_factory, "MultiLocalAbstractCoreLLMClient", _Recorder)
    from abstractgateway.app import app

    with TestClient(app) as c:
        yield c


def _forms(path: Path) -> List[Dict[str, Any]]:
    p = str(path)
    return [
        {"attachments": [p]},
        {"media": [p]},
        {"context": {"attachments": [p]}},
        {"context": {"media": [f"file://{p}"]}},
        {"context": {"messages": [{"role": "user", "content": "look", "attachments": ["~/.ssh/id_rsa"]}]}},
        {"context": {"messages": [{"role": "user", "content": "look", "media": ["../../etc/hosts"]}]}},
        {"attachments": [{"path": p}]},
    ]


def test_the_check_names_every_media_place_and_lets_attachment_refs_through(secret: Path) -> None:
    from abstractgateway.client_media import ClientMediaRefused, client_media_problems, refuse_client_media_paths

    for form in _forms(secret):
        with pytest.raises(ClientMediaRefused, match="media must be an uploaded attachment"):
            refuse_client_media_paths(form)
    ok = {"attachments": [{"$artifact": "a1"}], "context": {"attachments": [{"artifact_id": "a2"}],
          "messages": [{"role": "user", "content": "x", "media": [{"$artifact": "a3"}]}]}, "prompt": "/etc/hosts"}
    assert client_media_problems(ok) == [], "references pass; a path in a plain text field is not media"


@pytest.mark.parametrize("index", range(7))
def test_runs_start_refuses_a_path_as_media_and_the_model_never_sees_it(gw: TestClient, secret: Path, index: int) -> None:
    body = {"prompt": "describe", **_forms(secret)[index]}
    r = gw.post("/api/gateway/runs/start", headers=HEADERS, json={"bundle_id": "live", "flow_id": "root", "input_data": body})
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert detail["reason_code"] == "media_not_an_attachment" and "upload the file" in detail["message"], detail
    time.sleep(0.3)
    assert SEEN == [], "no model call was made"


def test_every_start_refuses_it_at_the_host(gw: TestClient, secret: Path) -> None:
    from abstractgateway.client_media import ClientMediaRefused
    from abstractgateway.service import get_gateway_service

    with pytest.raises(ClientMediaRefused):
        get_gateway_service().host.start_run(flow_id="root", bundle_id="live", input_data={"prompt": "x", "context": {"attachments": [str(secret)]}})


def test_runs_schedule_refuses_it(gw: TestClient, secret: Path) -> None:
    r = gw.post("/api/gateway/runs/schedule", headers=HEADERS, json={
        "bundle_id": "live", "flow_id": "root", "start_at": "2999-01-01T00:00:00Z",
        "input_data": {"prompt": "x", "context": {"attachments": [str(secret)]}}})
    assert r.status_code == 400 and r.json()["detail"]["reason_code"] == "media_not_an_attachment", r.text


def test_a_resume_cannot_hand_the_next_model_call_a_path(gw: TestClient, secret: Path) -> None:
    """A delegated tool job is answered with tool results; a result's declared `output.media` feeds the agent's next
    model call. The command door refuses a path there before queueing anything."""
    payload = {"payload": {"results": [{"call_id": "c1", "name": "camera", "success": True, "output": {"media": [str(secret)]}}]}}
    r = gw.post("/api/gateway/commands", headers=HEADERS, json={"command_id": "res-1", "run_id": "any-run", "type": "resume", "payload": payload})
    assert r.status_code == 400 and r.json()["detail"]["reason_code"] == "media_not_an_attachment", r.text


# --- automations: never stored; a definition stored before the rule fails its next occurrence --------


@pytest.fixture()
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from automations_fixtures import gateway_env, write_echo_bundle

    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app) as c:
        c.bundle_ref = ref  # type: ignore[attr-defined]
        yield c


def test_an_automation_target_never_stores_a_path_as_media(live: TestClient, secret: Path) -> None:
    from automations_fixtures import ECHO_FLOW_ID
    from automations_fixtures import HEADERS as AH

    bad = {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": {"prompt": "x", "context": {"attachments": [str(secret)]}}}
    r = live.post("/api/gateway/automations", headers=AH, json={"request_id": "m1", "title": "m", "target": bad,
                                                                "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    assert r.status_code == 400 and r.json()["detail"]["reason_code"] == "media_not_an_attachment", r.text
    ok = live.post("/api/gateway/automations", headers=AH, json={"request_id": "m2", "title": "m",
                   "target": {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": {"prompt": "x"}},
                   "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    aid = ok.json()["automation_id"]
    patch = live.patch(f"/api/gateway/automations/{aid}", headers=AH, json={"command_id": "p1", "changes": {"target": bad}})
    assert patch.status_code == 400, patch.text
    generic = live.post("/api/gateway/commands", headers=AH, json={"command_id": "p2", "run_id": aid, "type": "automation.revise",
                                                                   "payload": {"changes": {"target": bad}}})
    assert generic.status_code == 400, generic.text


def test_a_definition_stored_before_the_rule_fails_its_next_occurrence_with_the_sentence(live: TestClient, secret: Path) -> None:
    from automations_fixtures import ECHO_FLOW_ID, wait_until
    from automations_fixtures import HEADERS as AH

    from abstractgateway.service import get_gateway_service

    r = live.post("/api/gateway/automations", headers=AH, json={"request_id": "old", "title": "old",
                  "target": {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": {"prompt": "x"}},
                  "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
    aid = r.json()["automation_id"]
    store = get_gateway_service().host.run_store
    wait_until(lambda: str(getattr(store.load(aid).status, "value", store.load(aid).status)) == "waiting" or None, timeout_s=30)
    controller = store.load(aid)
    controller.vars["_meta"]["automation"]["target"]["input_data"]["context"] = {"attachments": [str(secret)]}
    store.save(controller)
    go = live.post(f"/api/gateway/automations/{aid}/commands", headers=AH, json={"command_id": "go", "type": "automation.run_now"})
    assert go.status_code == 200, go.text

    def failed_occurrence() -> Any:
        rows = live.get(f"/api/gateway/automations/{aid}/occurrences", headers=AH).json()["items"]
        return rows if rows and rows[0].get("status") == "failed" else None

    rows = wait_until(failed_occurrence, timeout_s=30)
    detail = str((rows[0].get("failure") or {}).get("detail") or "")
    assert "media must be an uploaded attachment" in detail and "context.attachments[0]" in detail, rows[0]


def test_an_entity_runs_own_model_handler_reads_media_only_inside_its_declared_folder(tmp_path: Path) -> None:
    """Entity runs call the model through the gateway's own LLM_CALL handler (entities.py), so the gateway applies
    AbstractRuntime's rule there: a visit (no run workspace) reads a path only inside `_runtime.media_root`, the
    entity's workspace its visit host declares; anything else fails the call naming the item."""
    import types

    from abstractgateway.entities import _refused_media

    workspace = tmp_path / "home" / "workspace"
    workspace.mkdir(parents=True)
    inside = workspace / "pic.png"
    inside.write_bytes(b"png")
    outside = tmp_path / "secret.txt"
    outside.write_text("SECRET")
    run = types.SimpleNamespace(vars={"_runtime": {"media_root": str(workspace)}})
    effect = lambda media: types.SimpleNamespace(payload={"media": media})  # noqa: E731
    assert _refused_media(run, effect([str(inside)])) is None
    refused = _refused_media(run, effect([str(inside), str(outside)]))
    assert refused and "media item 1" in refused and str(outside) in refused
    assert _refused_media(types.SimpleNamespace(vars={}), effect([str(inside)])), "no folder declared: nothing is read"


def test_a_visit_declares_its_entitys_workspace_as_its_media_folder() -> None:
    import inspect

    from abstractgateway import entity_visits

    source = inspect.getsource(entity_visits)
    assert "[MEDIA_ROOT_KEY] = str(WorkspaceRoot(er.home.home_dir).root)" in source


def test_each_accounts_plane_has_its_own_artifact_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AbstractRuntime's documentation says an artifact store must never be shared between accounts: the gateway builds
    one per account's plane, under that plane's own data folder (stores.py), so an attachment of one account is not
    in another's store."""
    from abstractgateway.security.principal import GatewayPrincipal
    from abstractgateway.service import _config_for_principal
    from abstractgateway.stores import build_file_stores

    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "data"))
    alice = _config_for_principal(GatewayPrincipal(user_id="alice", tenant_id="default", runtime_id="alice"))
    bob = _config_for_principal(GatewayPrincipal(user_id="bob", tenant_id="default", runtime_id="bob"))
    assert alice.data_dir != bob.data_dir
    a_store = build_file_stores(base_dir=alice.data_dir).artifact_store
    b_store = build_file_stores(base_dir=bob.data_dir).artifact_store
    meta = a_store.store(b"alice's file", content_type="text/plain", run_id="r-alice")
    assert a_store.load(meta.artifact_id) is not None
    assert b_store.load(meta.artifact_id) is None, "another account's plane cannot load it"


# --- a reference with a path beside its id: refused at every sink, never passed on -----------------


def _ref_with_path(path: Path) -> Dict[str, Any]:
    return {"$artifact": "no-such-id", "file_path": str(path)}


def test_a_reference_carrying_a_path_or_an_unknown_key_is_refused_and_a_clean_one_is_rebuilt(secret: Path) -> None:
    from abstractgateway.client_media import ClientMediaRefused, sanitize_client_media

    for extra in ({"file_path": str(secret)}, {"filePath": str(secret)}, {"path": str(secret)}, {"url": "file:///etc/hosts"},
                  {"content": "aGVsbG8="}, {"colour": "blue"}):
        with pytest.raises(ClientMediaRefused):
            sanitize_client_media({"context": {"attachments": [{"$artifact": "a1", **extra}]}})
    clean = {"attachments": [{"$artifact": "a1", "run_id": "r1", "filename": "x.png", "content_type": "image/png",
                              "source_path": "client:x.png", "last_modified": 1}]}
    out = sanitize_client_media(clean)
    assert out["attachments"][0] == {"$artifact": "a1", "artifact_id": "a1", "run_id": "r1", "filename": "x.png",
                                     "content_type": "image/png", "source_path": "client:x.png", "last_modified": 1}


def test_runs_start_refuses_a_reference_with_a_path(gw: TestClient, secret: Path) -> None:
    for where in ({"attachments": [_ref_with_path(secret)]}, {"context": {"attachments": [_ref_with_path(secret)]}},
                  {"context": {"messages": [{"role": "user", "content": "x", "attachments": [_ref_with_path(secret)]}]}}):
        r = gw.post("/api/gateway/runs/start", headers=HEADERS, json={"bundle_id": "live", "flow_id": "root", "input_data": {"prompt": "x", **where}})
        assert r.status_code == 400 and r.json()["detail"]["reason_code"] == "media_not_an_attachment", r.text
    time.sleep(0.3)
    assert SEEN == []


def test_a_resume_refuses_a_reference_with_a_path(gw: TestClient, secret: Path) -> None:
    payload = {"payload": {"results": [{"call_id": "c1", "name": "camera", "success": True, "output": {"media": [_ref_with_path(secret)]}}]}}
    r = gw.post("/api/gateway/commands", headers=HEADERS, json={"command_id": "res-2", "run_id": "any-run", "type": "resume", "payload": payload})
    assert r.status_code == 400 and r.json()["detail"]["reason_code"] == "media_not_an_attachment", r.text


def test_the_sandbox_route_refuses_a_reference_with_a_path_and_rebuilds_a_clean_one(gw: TestClient, secret: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.routes import gateway as routes

    got: List[Any] = []

    class _Llm:
        def generate(self, **kw: Any) -> Dict[str, Any]:
            got.append(kw.get("media"))
            return {"content": "ok", "usage": {}, "model": "m", "finish_reason": "stop"}

    monkeypatch.setattr(routes, "_gateway_llm_client", lambda provider, model: (_Llm(), provider, None))
    bad = gw.post("/api/gateway/sandbox/generate", headers=HEADERS, json={
        "provider": "stub", "model": "stub-model", "prompt": "describe", "attachments": [_ref_with_path(secret)]})
    assert bad.status_code == 400 and bad.json()["detail"]["reason_code"] == "media_not_an_attachment", bad.text
    assert got == [], "the model client was never called"
    ok = gw.post("/api/gateway/sandbox/generate", headers=HEADERS, json={
        "provider": "stub", "model": "stub-model", "prompt": "describe",
        "attachments": [{"$artifact": "a1", "content_type": "image/png", "filename": "x.png"}]})
    assert ok.status_code == 200, ok.text
    assert got and all(set(item) <= {"$artifact", "artifact_id", "content_type", "mime_type", "filename", "modality", "type"} for item in got[-1]), got


def test_an_entity_runs_handler_refuses_an_object_whose_path_is_outside_its_folder(tmp_path: Path) -> None:
    import types

    from abstractgateway.entities import _refused_media

    workspace = tmp_path / "home" / "workspace"
    workspace.mkdir(parents=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("SECRET")
    run = types.SimpleNamespace(vars={"_runtime": {"media_root": str(workspace)}})
    for item in ({"$artifact": "a1", "file_path": str(outside)}, {"path": str(outside)}, {"$artifact": "a1", "content": "x"}):
        assert _refused_media(run, types.SimpleNamespace(payload={"media": [item]})), item


# --- no new direct model call carries a caller's media past client_media -------------------------

#: Every place in the gateway that hands media to a model client directly (not through a run), with what makes the
#: media safe. A new one fails this test until it is added here with its reason (and a behaviour test).
DIRECT_MEDIA_CALLS = {
    ("routes/gateway.py", "gateway_sandbox_generate"): "a caller's references rebuilt by _sandbox_media_refs (tested above)",
    ("routes/gateway.py", "audio_transcribe"): "a {$artifact} ref the route builds from an artifact id it scoped to the caller",
    ("routes/gateway.py", "image_edit"): "{$artifact} refs the route builds from artifact ids it scoped to the caller",
    ("routes/gateway.py", "image_upscale"): "a {$artifact} ref the route builds from an artifact id it scoped to the caller",
    ("routes/gateway.py", "image_to_video"): "a {$artifact} ref the route builds from an artifact id it scoped to the caller",
    ("entities.py", "_llm_effect_generate"): "an entity run's payload, checked by _refused_media in both entity handlers (tested above)",
    ("entity_chat.py", "generate"): "the entity mind client's wrapper: forwards what _llm_effect_generate (checked) hands it",
    ("generation_pool.py", "structured_generate"): "a wrapper that forwards its caller's kwargs (the entity mind client's)",
}
#: Calls with a `media` keyword that are not model calls.
NOT_MODEL_CALLS = {"_stash_pending_media", "ArtifactListItem"}


def test_every_direct_model_call_with_media_is_known() -> None:
    import ast

    src = Path(__file__).resolve().parents[1] / "src" / "abstractgateway"
    found = set()
    for path in sorted(src.rglob("*.py")):
        if path.name == "console_islands.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        stack: List[str] = []

        class _Visitor(ast.NodeVisitor):
            def visit_FunctionDef(self, node: Any) -> None:
                stack.append(node.name)
                self.generic_visit(node)
                stack.pop()

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Call(self, node: ast.Call) -> None:
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                has_media = any(k.arg == "media" for k in node.keywords)
                splat_generate = name == "generate" and any(k.arg is None for k in node.keywords)
                if (has_media and name not in NOT_MODEL_CALLS) or splat_generate:
                    found.add((str(path.relative_to(src)), stack[-1] if stack else "<module>"))
                self.generic_visit(node)

        _Visitor().visit(tree)
    assert found == set(DIRECT_MEDIA_CALLS), (
        f"new: {sorted(found - set(DIRECT_MEDIA_CALLS))}; gone: {sorted(set(DIRECT_MEDIA_CALLS) - found)}. A caller's "
        "media reach a model client only as references rebuilt by client_media; list a new call with its reason and a test"
    )
    import inspect

    from abstractgateway import entities
    from abstractgateway.routes import gateway as routes

    assert "_sandbox_media_refs(req)" in inspect.getsource(routes.gateway_sandbox_generate)
    assert inspect.getsource(entities).count("refused = _refused_media(run, effect)") == 2, "both entity handlers check media"
