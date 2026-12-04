"""Music through the Gateway with any registered backend and model (layers below stubbed).

The Gateway keeps no list of music backends or models: what it lists, filters,
sends and refuses comes from AbstractRuntime's discovery and run facades. These
tests use a backend no Gateway code names (`acme:tune-forge`) next to
AbstractMusic's MiniMax-Music3, so a fixed list anywhere on these paths fails
them. The same paths with the real AbstractRuntime / AbstractCore /
AbstractMusic are in `test_music_backend_selection_real_stack.py`.

(a) discovery lists what the runtime reports, with what is downloaded;
(b) a generation request reaches exactly the backend / model it names, with
    lyrics, duration and seed, and answers what ran;
(c) a stored default takes any backend; a backend or model refused below is a
    4xx carrying the sentence from below, never another backend;
(d) weights are fetched only by an explicit download request.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from test_generated_media_gateway_contract import _WAV_BYTES, _wait_until, _write_image_bundle
from abstractgateway import workflow_folder

pytestmark = pytest.mark.basic

MM_BACKEND = "abstractmusic:minimax-music3"
MM_8BIT = "AbstractFramework/minimax-music3-8bit"
MM_4BIT = "AbstractFramework/minimax-music3-4bit"
MM_FULL = "MiniMaxAI/MiniMax-Music3"
# A backend a future plugin might register: no Gateway code names it.
NEW_BACKEND = "acme:tune-forge"
NEW_MODEL = "acme/tune-forge-1"

# What AbstractRuntime's discovery answers: every provider record
# (`provider_details`), every model each registered backend declares
# (`declared_models`, with `downloaded`), every registered backend.
PROVIDER_DETAILS = [
    {
        "provider_id": "minimax-music3",
        "backend_id": MM_BACKEND,
        "usable": True,
        "status": "available",
        "tasks": ["text_to_music"],
        "metadata": {"models": [MM_4BIT, MM_8BIT, MM_FULL], "cached_models": [MM_8BIT]},
    },
    {
        "provider_id": "tune-forge",
        "backend_id": NEW_BACKEND,
        "usable": False,
        "status": "no-local-weights",
        "tasks": ["text_to_music"],
        "metadata": {"models": [NEW_MODEL], "cached_models": []},
    },
]
DECLARED = [
    {"backend_id": MM_BACKEND, "provider_id": "minimax-music3", "model_id": MM_4BIT, "remote": False, "downloaded": False},
    {"backend_id": MM_BACKEND, "provider_id": "minimax-music3", "model_id": MM_8BIT, "remote": False, "downloaded": True},
    {"backend_id": MM_BACKEND, "provider_id": "minimax-music3", "model_id": MM_FULL, "remote": False, "downloaded": False},
    {"backend_id": NEW_BACKEND, "provider_id": "tune-forge", "model_id": NEW_MODEL, "remote": False, "downloaded": False},
]
REGISTERED = [
    {"backend_id": MM_BACKEND, "name": "minimax-music3", "priority": 10},
    {"backend_id": NEW_BACKEND, "name": "tune-forge", "priority": 5},
    {"backend_id": "abstractmusic:acestep", "name": "acestep", "priority": 20},
    {"backend_id": "acme:ollama", "name": "ollama", "priority": 1},
]
# The text providers AbstractCore's registry names: `ollama` is also the short name of a
# music backend registered below, as another plugin could register one.
TEXT_PROVIDERS = ["lmstudio", "mlx", "ollama", "openai"]
UNKNOWN_SELECTOR = (
    "music: Unknown music backend selector: '{name}'. '{name}' is not a registered music backend. "
    f"Registered music backends: abstractmusic:acestep, {NEW_BACKEND}, {MM_BACKEND}."
)
MODEL_RECORDS = [
    {"model_id": MM_8BIT, "provider_id": "minimax-music3", "backend_id": MM_BACKEND, "tasks": ["text_to_music"], "raw_metadata": {"cached": True}},
    {"model_id": NEW_MODEL, "provider_id": "tune-forge", "backend_id": NEW_BACKEND, "tasks": ["text_to_music"], "raw_metadata": {"cached": False}},
]


class StubDiscovery:
    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []

    def list_music_providers(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append({"providers": dict(kwargs)})
        return {
            "available": True,
            "task": "text_to_music",
            "providers": ["minimax-music3"],
            "available_providers": ["minimax-music3"],
            "provider_details": [dict(item, metadata=dict(item["metadata"])) for item in PROVIDER_DETAILS],
            "declared_models": [dict(row) for row in DECLARED],
            "registered_backends": [dict(row) for row in REGISTERED],
        }

    def list_music_models(self, **kwargs: Any) -> Dict[str, Any]:
        self.calls.append({"models": dict(kwargs)})
        provider = str(kwargs.get("provider") or "")
        # The runtime resolves `provider` against AbstractCore's registry (this stub: by full
        # id or short name) and answers the backend it resolved to, or the registry's error.
        backend_id = None
        if provider:
            key = provider.strip().lower().replace("_", "-")
            backend_id = next((row["backend_id"] for row in REGISTERED if key in {row["backend_id"], row["name"]}), None)
            if backend_id is None:
                return {
                    "available": False,
                    "task": "text_to_music",
                    "provider": provider,
                    "backend_id": None,
                    "models": [],
                    "error": UNKNOWN_SELECTOR.format(name=provider),
                    "error_details": {
                        "failure_kind": "request_refused",
                        "message": UNKNOWN_SELECTOR.format(name=provider),
                        "named_by": "request",
                        "named_by_source": "provider",
                        "capability": "music",
                    },
                }
        records = [dict(item) for item in MODEL_RECORDS if backend_id in (None, item["backend_id"])]
        by_provider: Dict[str, List[str]] = {}
        for item in records:
            by_provider.setdefault(item["provider_id"], []).append(item["model_id"])
        return {
            "available": bool(records),
            "task": "text_to_music",
            "provider": provider or None,
            "backend_id": backend_id,
            "models": records,
            "providers": list(by_provider),
            "models_by_provider": by_provider,
            # Every model the backend(s) declare, downloaded or not, and whether it can run now.
            "declared_models": [
                dict(row, declared=True, usable=any(r["model_id"] == row["model_id"] for r in records),
                     download={"repo_id": row["model_id"], "allow_patterns": None, "revision": None, "size_bytes": 9_600_000_000})
                for row in DECLARED
                if backend_id in (None, row["backend_id"])
            ],
            "error_details": None,
        }

    def resolve_capability_selection(
        self, capability: str, *, provider: Any = None, model: Any = None, route_backend: Any = None, route_model: Any = None
    ) -> Dict[str, Any]:
        """What AbstractCore's registry selects for a request's names, or a stored route's (`route_backend` /
        `route_model`: a refusal is `named_by: "stored_route"`), the runtime's facade stubbed on this file's
        registered backends and declarations."""
        self.calls.append({"select": {"capability": capability, "provider": provider, "model": model,
                                      "route_backend": route_backend, "route_model": route_model}})
        assert capability == "music"
        named_by = "stored_route" if (route_backend or route_model) else "request"
        provider = provider or route_backend
        model = model or route_model
        key = str(provider or "").strip().lower().replace("_", "-")
        backend_id = next((row["backend_id"] for row in REGISTERED if key in {row["backend_id"], row["name"]}), None) if provider else None
        declaring = sorted({row["backend_id"] for row in DECLARED if str(model or "").lower() == row["model_id"].lower()})
        out = {"capability": "music", "provider": provider, "model": model, "backend_id": backend_id,
               "selected_model": model, "declaring_backends": declaring, "registered_backends": REGISTERED,
               "available": True, "error": None, "error_details": None}
        refusal = None
        if provider and backend_id is None:
            refusal = (UNKNOWN_SELECTOR.format(name=provider), "provider")
        elif model and not declaring:
            refusal = (f"music: no registered music backend declares model {model!r}.", "model")
        elif provider and model and backend_id not in declaring:
            refusal = (f"music: the music backend {backend_id!r} does not run model {model!r}.", "model")
        elif model and not provider:
            out["backend_id"] = declaring[0]
        if refusal:
            out.update(available=False, backend_id=None, error=refusal[0], error_details={
                "failure_kind": "request_refused", "message": refusal[0], "named_by": named_by,
                "named_by_source": refusal[1], "capability": "music"})
        return out


class StubRunFacade:
    """Records the output spec; answers like the runtime (completed with an item, or failed)."""

    def __init__(self) -> None:
        self.outputs: List[Dict[str, Any]] = []
        # The runtime's typed failure of the child run (`RunState.error_details`), or None.
        self.fail_with: Dict[str, Any] = {}
        # An exception raised before any child run starts (what the run facade itself refuses), or None.
        self.raise_now: Any = None
        self.child_vars: List[Any] = []

    def generate_music(self, parent_run_id, *, prompt, output, params, child_vars=None):
        import abstractgateway.routes.gateway as gateway_routes
        from abstractruntime.core.models import RunStatus

        self.outputs.append({"prompt": prompt, **dict(output)})
        self.child_vars.append(child_vars)
        if self.raise_now is not None:
            raise self.raise_now
        if self.fail_with:
            return SimpleNamespace(
                run_id="child-music",
                status=RunStatus.FAILED,
                error=self.fail_with["message"],
                error_details=dict(self.fail_with),
                output=None,
            )
        store = gateway_routes.get_gateway_service().stores.artifact_store
        meta = store.store(_WAV_BYTES, content_type="audio/wav", run_id="child-music", tags=output.get("tags") or {})
        backend = str(output.get("provider") or MM_BACKEND)
        item = {
            "modality": "music",
            "task": "music_generation",
            "content_type": "audio/wav",
            "format": "wav",
            "artifact_ref": {"$artifact": meta.artifact_id, "artifact_id": meta.artifact_id, "content_type": "audio/wav"},
            "backend_id": backend,
            "provider": backend,
            "model": output.get("model") or MM_8BIT,
            "metadata": {"model_id": output.get("model") or MM_8BIT, "duration_s": output.get("duration_s"), "seed": output.get("seed")},
        }
        return SimpleNamespace(
            run_id="child-music",
            status=RunStatus.COMPLETED,
            error=None,
            output={"result": {"outputs": {"music": [item]}}},
        )


@pytest.fixture
def gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bundles_dir = tmp_path / "bundles"
    _write_image_bundle(bundles_dir=bundles_dir, bundle_id="music-select", flow_id="root")
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", Path(bundles_dir).resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", "t")
    monkeypatch.setenv("ABSTRACTGATEWAY_ALLOWED_ORIGINS", "*")

    import abstractgateway.routes.gateway as gateway_routes

    discovery = StubDiscovery()
    run_facade = StubRunFacade()
    monkeypatch.setattr(gateway_routes, "_gateway_abstractcore_discovery_facade", lambda: (discovery, None))
    monkeypatch.setattr(gateway_routes, "_gateway_abstractcore_run_facade", lambda: (run_facade, None))
    # The TEXT providers AbstractCore's registry names (names only, nothing probed).
    from abstractruntime.integrations.abstractcore import config_facade

    monkeypatch.setattr(config_facade, "list_llm_provider_names", lambda: list(TEXT_PROVIDERS))
    from abstractgateway.app import app

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, headers={"Authorization": "Bearer t"}, discovery=discovery, run=run_facade)


def _run_id(gw) -> str:
    start = gw.client.post(
        "/api/gateway/runs/start",
        json={"bundle_id": "music-select", "bundle_version": "0.0.0", "flow_id": "root", "input_data": {}},
        headers=gw.headers,
    )
    assert start.status_code == 200, start.text
    run_id = start.json()["run_id"]
    _wait_until(lambda: gw.client.get(f"/api/gateway/runs/{run_id}", headers=gw.headers).json().get("status") == "completed")
    return run_id


# (a) ------------------------------------------------------------------------


def test_providers_list_every_reported_backend_with_its_models_and_downloads(gateway) -> None:
    resp = gateway.client.get("/api/gateway/audio/music/providers", headers=gateway.headers)
    assert resp.status_code == 200, resp.text
    items = {item["id"]: item for item in resp.json()["items"]}

    mm = items["minimax-music3"]
    assert mm["backend_id"] == MM_BACKEND
    assert mm["models"] == [MM_4BIT, MM_8BIT, MM_FULL]
    assert mm["downloaded_models"] == [MM_8BIT]
    assert mm["usable"] is True and mm["registered"] is True

    new = items["tune-forge"]
    assert new["backend_id"] == NEW_BACKEND
    assert new["models"] == [NEW_MODEL] and new["downloaded_models"] == []
    assert new["usable"] is False

    # Registered, no provider record: still listed (and selectable by name), not usable.
    assert items["acestep"] == {
        "id": "acestep", "label": "acestep", "provider": "acestep", "name": "acestep",
        "usable": False, "backend_id": "abstractmusic:acestep", "registered": True,
    }
    assert set(items) == {"minimax-music3", "tune-forge", "acestep", "ollama"}


_MM_ALL = [MM_4BIT, MM_8BIT, MM_FULL]


@pytest.mark.parametrize(
    "selector, expected",
    [
        (MM_BACKEND, _MM_ALL),
        ("minimax-music3", _MM_ALL),
        ("MiniMax_Music3", _MM_ALL),
        (NEW_BACKEND, [NEW_MODEL]),
        ("tune-forge", [NEW_MODEL]),
    ],
)
def test_models_filter_takes_a_full_backend_id_or_a_short_name(gateway, selector: str, expected: List[str]) -> None:
    resp = gateway.client.get("/api/gateway/audio/music/models", params={"provider": selector}, headers=gateway.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [item["id"] for item in body["items"]] == expected
    # The runtime is asked with the caller's selector: it resolves it against the registry.
    assert gateway.discovery.calls[-1]["models"]["provider"] == selector


def test_model_items_name_their_backend(gateway) -> None:
    resp = gateway.client.get("/api/gateway/audio/music/models", headers=gateway.headers)
    assert resp.status_code == 200, resp.text
    rows = {(item["provider"], item["id"]): item for item in resp.json()["items"]}
    assert rows[("minimax-music3", MM_8BIT)]["backend_id"] == MM_BACKEND
    assert rows[("tune-forge", NEW_MODEL)]["backend_id"] == NEW_BACKEND


def test_models_filter_naming_no_registered_backend_is_a_400_with_the_registered_list(gateway) -> None:
    resp = gateway.client.get("/api/gateway/audio/music/models", params={"provider": "minimax-music4"}, headers=gateway.headers)
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "'minimax-music4' is not a registered music backend" in detail
    assert MM_BACKEND in detail and NEW_BACKEND in detail


# (b) ------------------------------------------------------------------------


@pytest.mark.parametrize("selector", [MM_BACKEND, "minimax-music3", NEW_BACKEND])
def test_generation_reaches_exactly_the_named_backend_and_model(gateway, selector: str) -> None:
    run_id = _run_id(gateway)
    model = NEW_MODEL if selector == NEW_BACKEND else MM_8BIT
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={
            "prompt": "a slow ballad",
            "music_provider": selector,
            "music_model": model,
            "lyrics": "[verse]\nhello",
            "seconds": 10,
            "seed": 42,
        },
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    spec = gateway.run.outputs[-1]
    # The selector travels as written: AbstractCore resolves it against the registered backends.
    assert spec["provider"] == selector
    assert spec["model"] == model
    assert spec["lyrics"] == "[verse]\nhello"
    assert spec["duration_s"] == 10.0
    assert spec["seed"] == 42
    assert spec["modality"] == "music" and spec["task"] == "text_to_music"
    # No format named: none is sent, the model writes its own (MiniMax-Music3: WAV only).
    assert "format" not in spec

    body = resp.json()
    assert body["ok"] is True
    assert body["music_artifact"]["content_type"] == "audio/wav"
    # What ran, as the layers below report it.
    assert body["backend_id"] == selector
    assert body["model"] == model
    assert body["metadata"]["model_id"] == model
    assert body["metadata"]["seed"] == 42


def test_a_named_format_is_sent_as_named(gateway) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": NEW_BACKEND, "format": "mp3"},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    assert gateway.run.outputs[-1]["format"] == "mp3"


def test_generation_with_a_model_alone_names_no_backend(gateway) -> None:
    """The backend that declares the model is AbstractCore's choice: the Gateway invents no provider."""
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_model": MM_8BIT},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    spec = gateway.run.outputs[-1]
    assert spec["model"] == MM_8BIT
    assert "provider" not in spec


# (c) ------------------------------------------------------------------------
# The runtime types a failed child run (`RunState.error_details`); the Gateway maps
# `failure_kind` / `named_by` to a status and sends the message out unchanged.

_UNKNOWN = UNKNOWN_SELECTOR.format(name="minimax-music4")
_ELSEWHERE = (
    f"This request names model '{MM_8BIT}', which abstractmusic:acestep does not run "
    f"(it runs ACE-Step/acestep-v15-xl-turbo-diffusers). {MM_8BIT} runs on {MM_BACKEND} (provider 'minimax-music3')."
)


def _refused(message: str, **named: str) -> Dict[str, Any]:
    return {"failure_kind": "request_refused", "message": message, "exception": "x.Refused", "capability": "music", **named}


@pytest.mark.parametrize(
    "details, body, status",
    [
        (_refused(_UNKNOWN, named_by="request", named_by_source="provider"), {"music_provider": "minimax-music4"}, 400),
        (_refused(_ELSEWHERE, named_by="request"), {"music_provider": "acestep", "music_model": MM_8BIT}, 400),
        (_refused(_UNKNOWN), {"music_provider": "minimax-music4"}, 400),
        (_refused(_UNKNOWN, named_by="stored_route", named_by_source="output.music"), {}, 409),
        (_refused(_UNKNOWN, named_by="host", named_by_source="music_backend"), {}, 409),
    ],
)
def test_a_refused_request_is_a_4xx_with_the_sentence_from_below(gateway, details, body, status) -> None:
    run_id = _run_id(gateway)
    gateway.run.fail_with = details
    resp = gateway.client.post(f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p", **body}, headers=gateway.headers)
    assert resp.status_code == status, resp.text
    assert resp.json()["detail"] == details["message"]
    assert len(gateway.run.outputs) == 1  # one call, no second backend tried


def test_a_generation_failure_is_not_turned_into_a_request_error(gateway) -> None:
    run_id = _run_id(gateway)
    gateway.run.fail_with = {"failure_kind": "generation_failed", "message": "CUDA out of memory"}
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": MM_BACKEND},
        headers=gateway.headers,
    )
    assert resp.status_code == 500, resp.text
    assert "CUDA out of memory" in resp.json()["detail"]


def test_a_stored_default_naming_no_registered_backend_is_saved_with_a_warning(gateway) -> None:
    put = gateway.client.put(
        "/api/gateway/config/capability-defaults/output/music",
        json={"provider": "minimax-music4", "model": ""},
        headers=gateway.headers,
    )
    assert put.status_code == 200, put.text
    body = put.json()
    assert {row["key"]: row for row in body["routes"]}["output.music"]["provider"] == "minimax-music4"
    warnings = [w for w in body.get("warnings") or [] if "output.music" in w]
    assert len(warnings) == 1 and _UNKNOWN in warnings[0], body.get("warnings")


def test_a_stored_default_takes_any_backend_and_model(gateway) -> None:
    for provider, model in ((NEW_BACKEND, NEW_MODEL), (MM_BACKEND, MM_8BIT)):
        put = gateway.client.put(
            "/api/gateway/config/capability-defaults/output/music",
            json={"provider": provider, "model": model},
            headers=gateway.headers,
        )
        assert put.status_code == 200, put.text
        rows = {row["key"]: row for row in put.json()["routes"]}
        assert rows["output.music"]["provider"] == provider
        assert rows["output.music"]["model"] == model
        assert not [w for w in put.json().get("warnings") or [] if "output.music" in w]


# (d) ------------------------------------------------------------------------


def test_a_music_model_is_downloaded_only_on_an_explicit_request(gateway, monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.model_downloads as model_downloads

    started: List[Dict[str, Any]] = []

    def fake_start(provider, artifact, *, dry_run=False, expected_bytes=None):
        started.append({"provider": provider, "artifact": artifact, "dry_run": dry_run})
        return {"job_id": "job-1", "status": "queued", "provider": provider, "artifact": artifact}

    monkeypatch.setattr(model_downloads, "core_start_model_download", fake_start)

    # Listing and generating fetch nothing.
    run_id = _run_id(gateway)
    gateway.client.get("/api/gateway/audio/music/providers", headers=gateway.headers)
    gateway.client.get("/api/gateway/audio/music/models", headers=gateway.headers)
    gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": MM_BACKEND, "music_model": MM_4BIT},
        headers=gateway.headers,
    )
    assert started == []

    resp = gateway.client.post(
        "/api/gateway/models/download",
        json={"provider": "minimax-music3", "artifact": MM_8BIT},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["job"]["status"] == "running"
    assert started == [{"provider": "minimax-music3", "artifact": MM_8BIT, "dry_run": False}]


# Review round: no second door to a backend ---------------------------------------------------------------


@pytest.mark.parametrize(
    "body, field",
    [
        ({"provider": "minimax-music3"}, "music_provider"),
        ({"provider": MM_BACKEND}, "music_provider"),
        ({"model": MM_8BIT}, "music_model"),
    ],
)
def test_a_music_backend_or_model_in_the_text_fields_is_refused(gateway, body, field) -> None:
    """`provider` / `model` select the run's TEXT model (the planner's): a music name there is a 400 naming the
    music field, never a run on the default backend."""
    run_id = _run_id(gateway)
    resp = gateway.client.post(f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p", **body}, headers=gateway.headers)
    assert resp.status_code == 400, resp.text
    assert f"`{field}`" in resp.json()["detail"]
    assert gateway.run.outputs == []


def test_a_text_model_in_the_text_fields_still_selects_the_planner(gateway) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "provider": "lmstudio", "model": "qwen/qwen3-8b", "music_provider": MM_BACKEND},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    assert gateway.run.child_vars[-1] == {"_runtime": {"provider": "lmstudio", "model": "qwen/qwen3-8b"}}
    assert gateway.run.outputs[-1]["provider"] == MM_BACKEND

    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "provider": "lmstudio", "model": "qwen/qwen3-8b"},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    assert "provider" not in gateway.run.outputs[-1]


@pytest.mark.parametrize(
    "extra, field",
    [
        ({"backend": "minimax-music3"}, "music_provider"),
        ({"provider": "elevenlabs-music"}, "music_provider"),
        ({"musicBackend": "acestep"}, "music_provider"),
        ({"model": MM_8BIT}, "music_model"),
        ({"Music-Model-Id": MM_8BIT}, "music_model"),
    ],
)
def test_extra_cannot_select_a_backend_or_model(gateway, extra, field) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": MM_BACKEND, "extra": extra},
        headers=gateway.headers,
    )
    assert resp.status_code == 400, resp.text
    assert f"`{field}`" in resp.json()["detail"]
    assert gateway.run.outputs == []


def test_extra_still_carries_backend_options(gateway) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": MM_BACKEND, "extra": {"ar_temperature": 0.9}},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    assert gateway.run.outputs[-1]["ar_temperature"] == 0.9


def test_a_refusal_raised_before_the_child_run_is_never_a_200(gateway) -> None:
    class Refused(ValueError):
        request_refused = True
        named_by = "request"
        named_by_source = "provider"

    run_id = _run_id(gateway)
    gateway.run.raise_now = Refused("'x' is not a registered music backend.")
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p", "music_provider": "x"}, headers=gateway.headers
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"] == "'x' is not a registered music backend."


def test_a_stored_default_with_a_model_no_backend_declares_is_saved_with_a_warning(gateway) -> None:
    route = "/api/gateway/config/capability-defaults/output/music"
    put = gateway.client.put(route, json={"provider": "", "model": "nobody/declares-this"}, headers=gateway.headers)
    assert put.status_code == 200, put.text
    warnings = [w for w in put.json().get("warnings") or [] if "output.music" in w]
    assert len(warnings) == 1 and "'nobody/declares-this'" in warnings[0], warnings

    put = gateway.client.put(route, json={"provider": "", "model": MM_4BIT.lower()}, headers=gateway.headers)
    assert put.status_code == 200, put.text
    assert not [w for w in put.json().get("warnings") or [] if "output.music" in w]
