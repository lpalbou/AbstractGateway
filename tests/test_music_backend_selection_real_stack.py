"""Music through the Gateway on the REAL stack: AbstractRuntime -> AbstractCore -> AbstractMusic.

The same contract as `test_music_backend_selection.py`, with nothing stubbed
between the Gateway's routes and AbstractMusic's backends except, at the very
bottom:

- every AbstractMusic backend's `generate_audio` is a recorder (no weights, no
  GPU): it records which backend ran, on which model, with which request;
- the Hugging Face cache is reported as holding the MiniMax-Music3 8-bit
  package only (the test HOME is empty), and the remote providers' health
  probes answer nothing (no network).

No list of backends lives in this file either: the registered music backends
are read from AbstractCore's registry and compared with what the Gateway lists.
Skipped when AbstractMusic is not importable.
"""

from __future__ import annotations

import importlib
import json
import pkgutil
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

plugin = pytest.importorskip("abstractmusic.integrations.abstractcore_plugin")

from fastapi.testclient import TestClient  # noqa: E402

from test_generated_media_gateway_contract import _WAV_BYTES, _wait_until  # noqa: E402

pytestmark = pytest.mark.integration

MM_BACKEND = "abstractmusic:minimax-music3"
MM_8BIT = "AbstractFramework/minimax-music3-8bit"
MM_4BIT = "AbstractFramework/minimax-music3-4bit"
MM_FULL = "MiniMaxAI/MiniMax-Music3"


# A flow as AbstractFlow saves it: start -> generate_music (backend, model, lyrics,
# duration and seed pinned on the node) -> end. A bundle whose only model use is a
# media node must still get a runtime that serves LLM_CALL (media nodes compile to it).
SONG_NODE = {
    "prompt": "a calm song",
    "lyrics": "[verse]\nflow la la",
    "duration_s": 10,
    "seed": 11,
    "music_provider": MM_BACKEND,
    "music_model": MM_8BIT,
}


def _write_music_bundle(bundles_dir: Path) -> None:
    def flow(flow_id: str, middle: List[Dict[str, Any]]) -> Dict[str, Any]:
        nodes = [{"id": "start", "type": "on_flow_start", "position": {"x": 0, "y": 0},
                  "data": {"nodeType": "on_flow_start", "outputs": [{"id": "exec-out", "type": "execution"}]}}]
        nodes += middle
        nodes.append({"id": "end", "type": "on_flow_end", "position": {"x": 400, "y": 0},
                      "data": {"nodeType": "on_flow_end", "inputs": [{"id": "exec-in", "type": "execution"}]}})
        chain = [n["id"] for n in nodes]
        edges = [
            {"id": f"e{i}", "source": a, "sourceHandle": "exec-out", "target": b, "targetHandle": "exec-in"}
            for i, (a, b) in enumerate(zip(chain, chain[1:]))
        ]
        return {"id": flow_id, "name": flow_id, "nodes": nodes, "edges": edges, "entryNode": "start"}

    song = {
        "id": "song",
        "type": "generate_music",
        "position": {"x": 200, "y": 0},
        "data": {
            "nodeType": "generate_music",
            "inputs": [{"id": "exec-in", "type": "execution"}],
            "outputs": [{"id": "exec-out", "type": "execution"}],
            "effectConfig": dict(SONG_NODE),
        },
    }
    flows = {"root": flow("root", []), "song": flow("song", [song])}
    manifest = {
        "bundle_format_version": "1",
        "bundle_id": "music-real",
        "bundle_version": "0.0.0",
        "created_at": "2026-12-02T00:00:00+00:00",
        "entrypoints": [{"flow_id": fid, "name": fid, "description": "", "interfaces": []} for fid in flows],
        "flows": {fid: f"flows/{fid}.json" for fid in flows},
        "artifacts": {},
        "assets": {},
        "metadata": {},
    }
    bundles_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bundles_dir / "music-real.flow", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        for fid, raw in flows.items():
            zf.writestr(f"flows/{fid}.json", json.dumps(raw))


def _backend_classes() -> List[type]:
    import abstractmusic.backends as backends

    out: List[type] = []
    for info in pkgutil.iter_modules(backends.__path__):
        if info.name.startswith("_") or info.name == "base_backend":
            continue
        module = importlib.import_module(f"abstractmusic.backends.{info.name}")
        for obj in vars(module).values():
            if isinstance(obj, type) and obj.__module__ == module.__name__ and "generate_audio" in vars(obj):
                out.append(obj)
    return out


def _model_of(backend: Any) -> Any:
    config = getattr(backend, "_config", None) or getattr(backend, "config", None)
    for owner in (config, backend):
        for name in ("model_id", "model"):
            value = getattr(owner, name, None) if owner is not None else None
            if isinstance(value, str) and value.strip():
                return value
    return None


# AbstractMusic's backends refuse a request field they do not read (`backends/_request_checks.py`:
# `refuse_unknown_extra`); a bare recorder accepts anything, so a field a layer above adds by mistake
# would pass these tests and fail every real generation. MiniMax-Music3 therefore runs its REAL
# `generate_audio` up to the first step that touches the weights (`_check_runtime_installed`), and
# only then does the recorder answer.


class _ReachedTheWeights(Exception):
    pass


def _real_minimax_generate_audio() -> Any:
    """MiniMax-Music3's own `generate_audio`, read at import, before any fixture replaces it."""
    import abstractmusic.backends.minimax_music3 as mm3

    return vars(mm3.MiniMaxMusic3Backend)["generate_audio"]


_MINIMAX_GENERATE_AUDIO = _real_minimax_generate_audio()


def check_minimax_requests(monkeypatch: pytest.MonkeyPatch, recorder: Any) -> None:
    """MiniMax-Music3: its own request checks, then `recorder` (no weights touched)."""
    import abstractmusic.backends.minimax_music3 as mm3

    def stop_before_weights(self):
        raise _ReachedTheWeights()

    def checked(self, request):
        try:
            _MINIMAX_GENERATE_AUDIO(self, request)
        except _ReachedTheWeights:
            return recorder(self, request)
        raise AssertionError("MiniMax-Music3 generated without reaching its weights step")

    monkeypatch.setattr(mm3.MiniMaxMusic3Backend, "_check_runtime_installed", stop_before_weights)
    monkeypatch.setattr(mm3.MiniMaxMusic3Backend, "generate_audio", checked)


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from abstractmusic.types import GeneratedAsset

    tmp = tmp_path
    calls: List[Dict[str, Any]] = []

    def recorder(self, request):
        model = _model_of(self)
        calls.append({"backend": type(self).__name__, "model": model, "request": request})
        return GeneratedAsset(
            media_type="audio",
            data=_WAV_BYTES,
            mime_type="audio/wav",
            metadata={"model_id": model, "duration_s": request.duration_s, "seed": request.seed, "format": "wav"},
        )

    mp = monkeypatch
    for cls in _backend_classes():
        mp.setattr(cls, "generate_audio", recorder)
    check_minimax_requests(mp, recorder)
    mp.setattr(plugin, "probe_endpoints", lambda endpoints: {})
    mp.setattr(plugin, "cached_model_ids", lambda ids, **kw: frozenset(i for i in ids if i == MM_8BIT))
    mp.setattr(plugin, "_runtime_installed", lambda extra: True)

    from abstractgateway import workflow_folder

    bundles_dir = tmp / "bundles"
    _write_music_bundle(bundles_dir)
    mp.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp / "runtime"))
    mp.setattr(workflow_folder, "chosen", Path(bundles_dir).resolve())
    mp.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    mp.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", "t")
    mp.setenv("ABSTRACTGATEWAY_ALLOWED_ORIGINS", "*")
    from abstractgateway.app import app

    headers = {"Authorization": "Bearer t"}
    with TestClient(app) as client:
        start = client.post(
            "/api/gateway/runs/start",
            json={"bundle_id": "music-real", "bundle_version": "0.0.0", "flow_id": "root", "input_data": {}},
            headers=headers,
        )
        assert start.status_code == 200, start.text
        run_id = start.json()["run_id"]
        _wait_until(lambda: client.get(f"/api/gateway/runs/{run_id}", headers=headers).json().get("status") == "completed")
        yield SimpleNamespace(client=client, headers=headers, run_id=run_id, calls=calls)


def _generate(stack, **body: Any):
    stack.calls.clear()
    return stack.client.post(
        f"/api/gateway/runs/{stack.run_id}/music/generate",
        json={"prompt": "a calm song", **body},
        headers=stack.headers,
    )


def _registered_music_backends() -> set:
    from abstractcore.capabilities.registry import CapabilityRegistry

    owner = type("Owner", (), {"config": {}})()
    return {info.backend_id for info in CapabilityRegistry(owner).list_backend_infos("music")}


# (a) ------------------------------------------------------------------------


def test_providers_list_every_registered_backend_and_minimax_runs_here(stack) -> None:
    resp = stack.client.get("/api/gateway/audio/music/providers", headers=stack.headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    registered = _registered_music_backends()
    assert MM_BACKEND in registered
    assert {item.get("backend_id") for item in items if item.get("registered")} == registered
    mm = next(item for item in items if item.get("backend_id") == MM_BACKEND)
    assert mm["usable"] is True
    assert MM_8BIT in mm["models"]


def test_providers_list_all_three_minimax_models_with_the_downloaded_one(stack) -> None:
    resp = stack.client.get("/api/gateway/audio/music/providers", headers=stack.headers)
    mm = next(item for item in resp.json()["items"] if item.get("backend_id") == MM_BACKEND)
    assert set(mm["models"]) == {MM_8BIT, MM_4BIT, MM_FULL}
    assert mm["downloaded_models"] == [MM_8BIT]


@pytest.mark.parametrize("selector", [MM_BACKEND, "minimax-music3", "MiniMax_Music3"])
def test_models_of_minimax_by_full_id_or_short_name(stack, selector: str) -> None:
    resp = stack.client.get("/api/gateway/audio/music/models", params={"provider": selector}, headers=stack.headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    # Every model it declares, with whether it is on this machine (the test cache holds the 8-bit only).
    assert sorted((item["id"], item["downloaded"]) for item in items) == sorted(
        [(MM_4BIT, False), (MM_8BIT, True), (MM_FULL, False)]
    )
    assert {item["backend_id"] for item in items} == {MM_BACKEND}
    # The size of the explicit download each declares (AbstractMusic's plan through AbstractCore).
    assert all(isinstance(item["download_size_bytes"], int) and item["download_size_bytes"] > 0 for item in items), items


def test_models_filter_naming_no_registered_backend_is_a_400(stack) -> None:
    resp = stack.client.get("/api/gateway/audio/music/models", params={"provider": "minimax-music4"}, headers=stack.headers)
    assert resp.status_code == 400, resp.text
    assert "'minimax-music4' is not a registered music backend" in resp.json()["detail"]
    assert MM_BACKEND in resp.json()["detail"]


# (b) ------------------------------------------------------------------------


@pytest.mark.parametrize("selector", [MM_BACKEND, "minimax-music3"])
def test_a_song_with_lyrics_on_the_named_backend_reaches_minimax(stack, selector: str) -> None:
    resp = _generate(stack, music_provider=selector, lyrics="[verse]\nla la la", seconds=10, seed=7)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True and body["music_artifact"]["content_type"] == "audio/wav"
    assert body["backend_id"] == MM_BACKEND
    assert [call["backend"] for call in stack.calls] == ["MiniMaxMusic3Backend"]
    request = stack.calls[0]["request"]
    assert request.duration_s == 10.0
    assert request.seed == 7
    assert request.lyrics == "[verse]\nla la la"
    assert stack.calls[0]["model"] in {MM_8BIT, MM_4BIT, MM_FULL}


def test_a_named_model_is_the_model_that_runs(stack) -> None:
    resp = _generate(stack, music_provider="minimax-music3", music_model=MM_8BIT, lyrics="la", seconds=10)
    assert resp.status_code == 200, resp.text
    assert resp.json()["model"] == MM_8BIT
    assert [(call["backend"], call["model"]) for call in stack.calls] == [("MiniMaxMusic3Backend", MM_8BIT)]


def test_the_model_that_ran_is_reported_when_none_was_named(stack) -> None:
    resp = _generate(stack, music_provider=MM_BACKEND, lyrics="la", seconds=10)
    assert resp.status_code == 200, resp.text
    assert resp.json()["model"] == stack.calls[0]["model"]


def test_a_model_named_alone_runs_on_the_backend_that_declares_it(stack) -> None:
    resp = _generate(stack, music_model=MM_8BIT, lyrics="la", seconds=10)
    assert resp.status_code == 200, resp.text
    assert [(call["backend"], call["model"]) for call in stack.calls] == [("MiniMaxMusic3Backend", MM_8BIT)]


def test_a_model_named_alone_reports_the_backend_that_ran(stack) -> None:
    resp = _generate(stack, music_model=MM_8BIT, lyrics="la", seconds=10)
    assert resp.status_code == 200, resp.text
    assert (resp.json()["backend_id"], resp.json()["model"]) == (MM_BACKEND, MM_8BIT)


def test_a_flow_with_a_generate_music_node_runs_on_the_pinned_backend_and_model(stack) -> None:
    start = stack.client.post(
        "/api/gateway/runs/start",
        json={"bundle_id": "music-real", "bundle_version": "0.0.0", "flow_id": "song", "input_data": {}},
        headers=stack.headers,
    )
    assert start.status_code == 200, start.text
    run_id = start.json()["run_id"]
    _wait_until(
        lambda: stack.client.get(f"/api/gateway/runs/{run_id}", headers=stack.headers).json().get("status")
        in {"completed", "failed"},
        timeout_s=30.0,
    )
    run = stack.client.get(f"/api/gateway/runs/{run_id}", headers=stack.headers).json()
    assert run["status"] == "completed", run.get("error")
    assert [(call["backend"], call["model"]) for call in stack.calls] == [("MiniMaxMusic3Backend", MM_8BIT)]
    request = stack.calls[0]["request"]
    assert (request.duration_s, request.seed, request.lyrics) == (10.0, 11, SONG_NODE["lyrics"])


# (c) ------------------------------------------------------------------------


def test_a_backend_no_plugin_registers_is_a_400_and_nothing_runs(stack) -> None:
    resp = _generate(stack, music_provider="minimax-music4", lyrics="la", seconds=10)
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "'minimax-music4' is not a registered music backend" in detail
    for backend_id in _registered_music_backends():
        assert backend_id in detail
    assert stack.calls == []


def test_a_named_backend_with_a_model_another_backend_runs_is_a_400_tried_once(stack) -> None:
    """The refusal comes from AbstractCore's selection inside the run (not from the gateway's own
    catalog check): it must come back typed, as a 400 with the sentence from below, after one attempt."""
    resp = _generate(stack, music_provider="acestep", music_model=MM_8BIT, lyrics="la", seconds=10)
    assert resp.status_code == 400, resp.text
    assert "does not run model" in resp.text and "attempts" not in resp.text, resp.text


def test_stored_defaults_take_a_registered_backend_and_refuse_a_stale_one_at_use(stack) -> None:
    route = "/api/gateway/config/capability-defaults/output/music"
    try:
        put = stack.client.put(route, json={"provider": MM_BACKEND, "model": MM_8BIT}, headers=stack.headers)
        assert put.status_code == 200, put.text
        assert not [w for w in put.json().get("warnings") or [] if "output.music" in w]
        resp = _generate(stack, lyrics="la", seconds=10)
        assert resp.status_code == 200, resp.text
        assert [(call["backend"], call["model"]) for call in stack.calls] == [("MiniMaxMusic3Backend", MM_8BIT)]

        # Saved (the backend may be installed later), and the save says it resolves to nothing now.
        put = stack.client.put(route, json={"provider": "uninstalled-music", "model": ""}, headers=stack.headers)
        assert put.status_code == 200, put.text
        warnings = [w for w in put.json().get("warnings") or [] if "output.music" in w]
        assert len(warnings) == 1 and "'uninstalled-music' is not a registered music backend" in warnings[0], warnings
        # Used: refused by name, the stored route named it -> 409, the sentence unchanged.
        resp = _generate(stack, lyrics="la", seconds=10)
        assert resp.status_code == 409, resp.text
        assert "'uninstalled-music' is not a registered music backend" in resp.json()["detail"]
        assert stack.calls == []

        # What the request names wins over the stored route: a model named alone runs on its backend.
        put = stack.client.put(route, json={"provider": "abstractmusic:acestep", "model": ""}, headers=stack.headers)
        assert put.status_code == 200, put.text
        resp = _generate(stack, music_model=MM_8BIT, lyrics="la", seconds=10)
        assert resp.status_code == 200, resp.text
        assert [(call["backend"], call["model"]) for call in stack.calls] == [("MiniMaxMusic3Backend", MM_8BIT)]
    finally:
        stack.client.delete(route, headers=stack.headers)


# (d) ------------------------------------------------------------------------


@pytest.mark.parametrize("provider", ["minimax-music3", MM_BACKEND])
def test_the_download_route_fetches_what_the_music_plugin_declares(stack, provider: str) -> None:
    """The Gateway's download route is AbstractCore's materializer, passed through. A music model is
    fetched as its plugin declares it (`declare_downloads`: repository, files, revision, size), on an
    explicit request only; the job reports that plan and, while it runs, progress as for any model.
    Dry runs here: nothing is fetched."""
    url = "/api/gateway/models/download"
    resp = stack.client.post(url, json={"provider": provider, "artifact": MM_4BIT, "dry_run": True}, headers=stack.headers)
    assert resp.status_code == 200, resp.text
    job = resp.json()["job"]
    assert (job["status"], job["result"]["status"]) == ("completed", "planned"), job
    plan = job["result"]["download_plan"]
    assert plan["repo_id"] == MM_4BIT and isinstance(plan["size_bytes"], int) and plan["size_bytes"] > 0, plan
    assert job["message"].startswith(f"would download {MM_4BIT} for {provider}"), job["message"]

    # The downloaded one is not fetched again.
    resp = stack.client.post(url, json={"provider": provider, "artifact": MM_8BIT, "dry_run": True}, headers=stack.headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["job"]["result"]["status"] == "already_installed", resp.json()["job"]


@pytest.mark.parametrize(
    "body, field",
    [
        ({"provider": "minimax-music3"}, "music_provider"),
        ({"model": MM_8BIT}, "music_model"),
        ({"music_provider": MM_BACKEND, "extra": {"provider": "elevenlabs-music"}}, "music_provider"),
        ({"music_provider": MM_BACKEND, "extra": {"backend": "minimax-music3"}}, "music_provider"),
    ],
)
def test_no_second_door_to_a_backend(stack, body, field) -> None:
    """The text fields and `extra` never select a music backend: a 400 naming the music field, nothing runs."""
    resp = _generate(stack, lyrics="la", seconds=10, **body)
    assert resp.status_code == 400, resp.text
    assert f"`{field}`" in resp.json()["detail"]
    assert stack.calls == []
