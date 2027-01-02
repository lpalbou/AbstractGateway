"""Music journeys through the Gateway on the REAL stack (AbstractRuntime -> AbstractCore ->
AbstractMusic), every backend's `generate_audio` a recorder (no weights, no GPU).

The checks made before a generation call nothing remote (no provider health probe).

A flow with a `generate_music` node:

What the flow editor (AbstractFlow) does and reads:

- the node as the editor saves it: every value in `pinDefaults` (backend, model, lyrics with section
  tags, length, seed, tempo, key, time signature, language, backend options in `extra`);
- the run's result through the run routes the editor reads (`GET /runs/{id}`, the ledger, the
  artifact routes);
- a refusal inside the run: the run is `failed`, with the sentence and the typed `error_details`
  (`failure_kind`, `named_by`) a client can show.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

plugin = pytest.importorskip("abstractmusic.integrations.abstractcore_plugin")

from fastapi.testclient import TestClient  # noqa: E402

from test_generated_media_gateway_contract import _WAV_BYTES, _wait_until  # noqa: E402
from test_music_backend_selection_real_stack import (  # noqa: E402
    _MINIMAX_GENERATE_AUDIO, MM_8BIT, MM_BACKEND, _backend_classes, _model_of, _ReachedTheWeights, check_minimax_requests,
)

pytestmark = pytest.mark.integration

LYRICS = "[intro]\n[verse]\nflow la la\n[chorus]\nsing it back\n[outro]"
# Every value a person sets on the node in the editor (`pinDefaults`).
SONG_PINS: Dict[str, Any] = {
    "prompt": "a calm song",
    "music_provider": MM_BACKEND,
    "music_model": MM_8BIT,
    "lyrics": LYRICS,
    "duration_s": 12,
    "seed": 11,
    "bpm": 92,
    "keyscale": "A minor",
    "timesignature": "4",
    "vocal_language": "en",
    "instrumental": False,
    "allow_early_end": True,
    "fade_out_s": 1.5,
    # A backend's own option, by name.
    "extra": {"ar_temperature": 0.9},
}


def _flow(flow_id: str, pins: Dict[str, Any] | None) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = [
        {"id": "start", "type": "on_flow_start", "position": {"x": 0, "y": 0},
         "data": {"nodeType": "on_flow_start", "outputs": [{"id": "exec-out", "type": "execution"}]}}
    ]
    if pins is not None:
        nodes.append({
            "id": "song",
            "type": "generate_music",
            "position": {"x": 200, "y": 0},
            "data": {
                "nodeType": "generate_music",
                "inputs": [{"id": "exec-in", "type": "execution"}] + [{"id": k, "type": "any"} for k in pins],
                "outputs": [{"id": "exec-out", "type": "execution"}, {"id": "music_artifact", "type": "artifact_audio"}],
                "pinDefaults": dict(pins),
            },
        })
    nodes.append({"id": "end", "type": "on_flow_end", "position": {"x": 400, "y": 0},
                  "data": {"nodeType": "on_flow_end", "inputs": [{"id": "exec-in", "type": "execution"}]}})
    chain = [n["id"] for n in nodes]
    edges = [{"id": f"e{i}", "source": a, "sourceHandle": "exec-out", "target": b, "targetHandle": "exec-in"}
             for i, (a, b) in enumerate(zip(chain, chain[1:]))]
    return {"id": flow_id, "name": flow_id, "nodes": nodes, "edges": edges, "entryNode": "start"}


def _write_bundle(bundles_dir: Path) -> None:
    flows = {
        "root": _flow("root", None),
        "song": _flow("song", SONG_PINS),
        "unknown_backend": _flow("unknown_backend", {"prompt": "p", "music_provider": "minimax-music4", "duration_s": 5}),
        "wrong_model": _flow("wrong_model", {"prompt": "p", "music_provider": "acestep", "music_model": MM_8BIT, "duration_s": 5}),
        # Names no backend or model: the saved default route decides.
        "default_route": _flow("default_route", {"prompt": "p", "lyrics": "[verse]\nla", "duration_s": 12}),
    }
    manifest = {
        "bundle_format_version": "1",
        "bundle_id": "music-flows",
        "bundle_version": "0.0.0",
        "created_at": "2026-12-03T00:00:00+00:00",
        "entrypoints": [{"flow_id": fid, "name": fid, "description": "", "interfaces": []} for fid in flows],
        "flows": {fid: f"flows/{fid}.json" for fid in flows},
        "artifacts": {},
        "assets": {},
        "metadata": {},
    }
    bundles_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bundles_dir / "music-flows.flow", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        for fid, raw in flows.items():
            zf.writestr(f"flows/{fid}.json", json.dumps(raw))


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from abstractmusic.types import GeneratedAsset

    calls: List[Dict[str, Any]] = []

    def recorder(self, request):
        model = _model_of(self)
        calls.append({"backend": type(self).__name__, "model": model, "request": request})
        return GeneratedAsset(
            media_type="audio",
            data=_WAV_BYTES,
            mime_type="audio/wav",
            # What the backend says about the model it ran (`model_id_source`: who chose it).
            metadata={"model_id": model, "model_id_source": "request", "duration_s": request.duration_s, "seed": request.seed, "format": "wav"},
        )

    probes: List[Any] = []

    def probe(endpoints):
        probes.append(endpoints)
        return {}

    for cls in _backend_classes():
        monkeypatch.setattr(cls, "generate_audio", recorder)
    # MiniMax-Music3 runs its own request checks first (the recorder alone accepts any field).
    check_minimax_requests(monkeypatch, recorder)
    monkeypatch.setattr(plugin, "probe_endpoints", probe)
    # A remote music service with a key: its health would be probed by a listing of music providers.
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-test-key-0123456789")
    monkeypatch.setattr(plugin, "cached_model_ids", lambda ids, **kw: frozenset(i for i in ids if i == MM_8BIT))
    monkeypatch.setattr(plugin, "_runtime_installed", lambda extra: True)

    from abstractgateway import workflow_folder

    bundles_dir = tmp_path / "bundles"
    _write_bundle(bundles_dir)
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", Path(bundles_dir).resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", "t")
    monkeypatch.setenv("ABSTRACTGATEWAY_ALLOWED_ORIGINS", "*")
    from abstractgateway.app import app

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, headers={"Authorization": "Bearer t"}, calls=calls, probes=probes)


def _run(stack, flow_id: str) -> Dict[str, Any]:
    start = stack.client.post(
        "/api/gateway/runs/start",
        json={"bundle_id": "music-flows", "bundle_version": "0.0.0", "flow_id": flow_id, "input_data": {}},
        headers=stack.headers,
    )
    assert start.status_code == 200, start.text
    run_id = start.json()["run_id"]
    _wait_until(
        lambda: stack.client.get(f"/api/gateway/runs/{run_id}", headers=stack.headers).json().get("status")
        in {"completed", "failed"},
        timeout_s=30.0,
    )
    return stack.client.get(f"/api/gateway/runs/{run_id}", headers=stack.headers).json()


def test_every_node_field_reaches_the_pinned_backend_and_model(stack) -> None:
    run = _run(stack, "song")
    assert run["status"] == "completed", run.get("error")
    assert run["error_details"] is None
    assert [(call["backend"], call["model"]) for call in stack.calls] == [("MiniMaxMusic3Backend", MM_8BIT)]
    request = stack.calls[0]["request"]
    assert request.prompt == "a calm song"
    assert request.lyrics == LYRICS  # section tags kept as written
    assert (request.duration_s, request.seed, request.vocal_language) == (12.0, 11, "en")
    # Tempo, key and time signature are TYPED request fields — abstractmusic
    # normalizes them out of `extra` since 0.5.0 (d9eebbe); only the
    # backend's own options ride `extra`.
    assert (request.bpm, request.keyscale, request.timesignature) == (92, "A minor", "4")
    extra_keys = ("allow_early_end", "fade_out_s", "ar_temperature")
    assert {k: request.extra.get(k) for k in extra_keys} == {
        "allow_early_end": True, "fade_out_s": 1.5, "ar_temperature": 0.9,
    }


def test_the_song_is_readable_through_the_run_routes_the_editor_reads(stack) -> None:
    run = _run(stack, "song")
    run_id = run["run_id"]
    ledger = stack.client.get(f"/api/gateway/runs/{run_id}/ledger", headers=stack.headers).json()
    done = [r for r in ledger["items"] if r.get("node_id") == "song" and r.get("status") == "completed"]
    assert len(done) == 1, ledger
    item = done[0]["result"]["outputs"]["music"][0]
    # What ran, as the layers below report it.
    assert (item["backend_id"], item["model"]) == (MM_BACKEND, MM_8BIT)
    assert item["metadata"]["model_id_source"] == "request"
    artifact_id = item["artifact_ref"]["artifact_id"]

    listed = stack.client.get(f"/api/gateway/runs/{run_id}/artifacts", headers=stack.headers).json()["items"]
    assert [a["artifact_id"] for a in listed if a.get("semantic_kind") == "music"] == [artifact_id]
    # Each listed song says which backend and model made it (`producer`), as the direct route's answer does.
    song = next(a for a in listed if a.get("semantic_kind") == "music")
    producer = song["producer"]
    # The tags name what ran too (the runtime's text client is `runtime_model`).
    assert (song["tags"]["backend"], song["tags"]["model"]) == (MM_BACKEND, MM_8BIT)
    assert (producer["backend"], producer["model"], producer["model_id_source"]) == (MM_BACKEND, MM_8BIT, "request")
    assert next(a for a in listed if a.get("semantic_kind") == "music")["generation"]["params"]["lyrics"] == LYRICS
    meta = stack.client.get(f"/api/gateway/runs/{run_id}/artifacts/{artifact_id}", headers=stack.headers)
    assert meta.status_code == 200, meta.text
    # The backend's own record of the song (duration, seed, where each setting came from).
    backend_meta = meta.json()["metadata"]["capability_metadata"]
    assert (backend_meta["model_id"], backend_meta["seed"], backend_meta["duration_s"]) == (MM_8BIT, 11, 12.0)
    content = stack.client.get(f"/api/gateway/runs/{run_id}/artifacts/{artifact_id}/content", headers=stack.headers)
    assert content.status_code == 200, content.text
    assert content.content == _WAV_BYTES
    assert content.headers["content-type"].startswith("audio/wav")


@pytest.mark.parametrize(
    "flow_id, named_by_source, words",
    [
        ("unknown_backend", "provider", "'minimax-music4' is not a registered music backend"),
        ("wrong_model", "model", "does not run model 'AbstractFramework/minimax-music3-8bit'"),
    ],
)
def test_a_refusal_inside_a_flow_run_is_typed_on_the_run(stack, flow_id: str, named_by_source: str, words: str) -> None:
    run = _run(stack, flow_id)
    assert run["status"] == "failed"
    assert words in run["error"]
    details = run["error_details"]
    assert details["failure_kind"] == "request_refused"
    assert (details["named_by"], details["named_by_source"]) == ("request", named_by_source)
    assert details["capability"] == "music"
    assert words in details["message"]
    assert stack.calls == []  # refused before any backend ran; no other backend in its place



@pytest.mark.parametrize(
    "body, words",
    [
        ({"provider": "minimax-music3", "model": "qwen3:4b"}, "to choose the music backend, send `music_provider`"),
        ({"provider": "lmstudio", "model": MM_8BIT}, "send it as `music_model`"),
    ],
)
def test_the_checks_before_a_generation_call_nothing_remote(stack, body, words) -> None:
    run = _run(stack, "root")
    stack.probes.clear()
    resp = stack.client.post(f"/api/gateway/runs/{run['run_id']}/music/generate", json={"prompt": "p", **body}, headers=stack.headers)
    assert resp.status_code == 400, resp.text
    assert words in resp.json()["detail"]
    assert stack.probes == [] and stack.calls == []


def test_a_saved_default_is_checked_with_what_a_run_would_select(stack) -> None:
    route = "/api/gateway/config/capability-defaults/output/music"
    put = stack.client.put(route, json={"provider": "minimax-music3", "model": "ACE-Step/Ace-Step1.5"}, headers=stack.headers)
    assert put.status_code == 200, put.text
    warnings = [w for w in put.json().get("warnings") or [] if "output.music" in w]
    assert len(warnings) == 1 and "does not run model 'ACE-Step/Ace-Step1.5'" in warnings[0], warnings
    put = stack.client.put(route, json={"provider": "minimax-music3", "model": MM_8BIT}, headers=stack.headers)
    assert put.status_code == 200, put.text
    assert not [w for w in put.json().get("warnings") or [] if "output.music" in w]


@pytest.mark.parametrize(
    "names",
    [{}, {"music_provider": "minimax-music3"}, {"music_provider": MM_BACKEND, "music_model": MM_8BIT}, "flow"],
)
def test_a_saved_default_adds_nothing_the_backend_refuses(stack, names) -> None:
    """`output.music` saved through the gateway, then a request naming nothing, the provider, the provider
    and model, or a flow naming nothing: MiniMax-Music3's own checks pass, and it gets no field the user did
    not send."""
    s = stack
    put = s.client.put("/api/gateway/config/capability-defaults/output/music",
                       json={"provider": "minimax-music3", "model": MM_8BIT}, headers=s.headers)
    assert put.status_code == 200, put.text
    if names == "flow":
        run = _run(s, "default_route")
        assert run["status"] == "completed", (run.get("error"), run.get("error_details"))
    else:
        root = _run(s, "root")
        resp = s.client.post(f"/api/gateway/runs/{root['run_id']}/music/generate",
                             json={"prompt": "p", "lyrics": "[verse]\nla", "seconds": 12, **names}, headers=s.headers)
        assert resp.status_code == 200, resp.text
    assert [call["backend"] for call in s.calls] == ["MiniMaxMusic3Backend"]
    request = s.calls[0]["request"]
    assert (request.lyrics, request.duration_s) == ("[verse]\nla", 12.0)
    assert {k: v for k, v in (request.extra or {}).items() if v is not None} == {}, request.extra


# A music model the model host keeps loaded is listed, protected and unloadable ---------------------------
# The real chain: the gateway's residency routes -> AbstractRuntime's residency (the capabilities media
# requests run on) -> AbstractCore's music facade -> AbstractMusic's `list_loaded_models` /
# `unload_resident_model` -> MiniMax-Music3's own `loaded_state()` / `unload()`. Only what touches the weights
# is replaced: the snapshot lookup (the 8-bit package stands for present weights, any other model keeps the real
# lookup and its real "weights missing" refusal), the model runtime's dependency check, and the runtime object
# a resident generation leaves behind (`_ResidentRuntime`, the MLX runtime's `is_loaded` / `describe()` /
# `unload()` contract with measured-looking numbers).


class _ResidentRuntime:
    """What MiniMax-Music3's MLX runtime is after a generation in resident memory mode (`describe()` keys of
    `runtimes/minimax_music3/mlx_runtime.py`)."""

    PARAMETER_BYTES = {"language_model": 9_400_000_000, "rvq_depth_decoder": 600_000_000, "condition_encoder": 1_100_000_000,
                       "transformer": 1_200_000_000, "vocoder": 300_000_000}

    def __init__(self) -> None:
        self.loaded = True

    @property
    def is_loaded(self) -> bool:
        return self.loaded

    def describe(self) -> Dict[str, Any]:
        held = list(self.PARAMETER_BYTES) if self.loaded else []
        sizes = dict(self.PARAMETER_BYTES) if self.loaded else {}
        return {"runtime": "mlx", "memory_mode": "resident", "loaded": self.loaded, "resident_components": held,
                "parameter_bytes": sizes, "parameter_gb": {k: v / 1e9 for k, v in sizes.items()}, "active_memory_gb": 12.9}

    def unload(self) -> None:
        self.loaded = False


@pytest.fixture
def resident_minimax(stack, monkeypatch):
    import abstractmusic.backends.minimax_music3 as mm3
    from abstractmusic.types import GeneratedAsset

    real_resolve = vars(mm3.MiniMaxMusic3Backend)["_resolve_snapshot"]

    def resolve_snapshot(self):
        if self._config.model_id == MM_8BIT:
            raise _ReachedTheWeights()  # present: stop before reading them
        return real_resolve(self)  # absent: the real lookup refuses (ModelWeightsMissingError)

    def generate_audio(self, request):
        try:
            _MINIMAX_GENERATE_AUDIO(self, request)
        except _ReachedTheWeights:
            self._runtime = _ResidentRuntime()
            stack.calls.append({"backend": type(self).__name__, "model": self._config.model_id, "request": request})
            return GeneratedAsset(media_type="audio", data=_WAV_BYTES, mime_type="audio/wav",
                                  metadata={"model_id": self._config.model_id, "format": "wav", "memory_mode": "resident"})
        raise AssertionError("MiniMax-Music3 generated without reaching its weights step")

    # The residency listing and the delete checks ask every local engine; none runs here (as in
    # tests/test_model_download_delete.py): no LM Studio CLI, no reachable Ollama or LM Studio server.
    monkeypatch.setenv("ABSTRACTCORE_LMS_CLI", "/nonexistent/lms-not-installed")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("LMSTUDIO_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setattr(mm3.MiniMaxMusic3Backend, "_check_runtime_installed", lambda self: None)
    monkeypatch.setattr(mm3.MiniMaxMusic3Backend, "_resolve_snapshot", resolve_snapshot)
    monkeypatch.setattr(mm3.MiniMaxMusic3Backend, "generate_audio", generate_audio)
    return stack


def _music_rows(s) -> List[Dict[str, Any]]:
    resp = s.client.get("/api/gateway/models/loaded", params={"task": "music_generation"}, headers=s.headers)
    assert resp.status_code == 200, resp.text
    return [row for row in resp.json()["rows"] if row.get("model") == MM_8BIT]


def test_a_music_model_the_host_keeps_loaded_is_listed_protected_and_unloadable(resident_minimax) -> None:
    s = resident_minimax
    root = _run(s, "root")
    gen = s.client.post(f"/api/gateway/runs/{root['run_id']}/music/generate",
                        json={"prompt": "p", "lyrics": "[verse]\nla", "seconds": 12, "music_provider": "minimax-music3",
                              "music_model": MM_8BIT}, headers=s.headers)
    assert gen.status_code == 200, gen.text

    rows = _music_rows(s)
    assert len(rows) == 1, rows
    row = rows[0]
    assert (row["provider"], row["resident"]) == ("minimax-music3", True)
    # The weights the backend reports holding, summed by AbstractMusic (`loaded_state().size_bytes`).
    assert row["size_bytes"] == sum(_ResidentRuntime.PARAMETER_BYTES.values())

    body = {"provider": "minimax-music3", "artifact": MM_8BIT, "dry_run": True}
    for route in ("/api/gateway/models/delete", "/api/gateway/models/delete-download"):
        refused = s.client.post(route, json=body, headers=s.headers)
        assert refused.status_code == 409, (route, refused.text)
        assert refused.json()["reason"] == "resident", refused.text

    # A request for a model whose weights are not here is refused (409) and leaves the resident model in place.
    other = s.client.post(f"/api/gateway/runs/{root['run_id']}/music/generate",
                          json={"prompt": "p", "seconds": 12, "music_provider": "minimax-music3",
                                "music_model": "AbstractFramework/minimax-music3-4bit"}, headers=s.headers)
    assert other.status_code == 409, other.text
    assert other.json()["named_by"] == "host"
    assert len(_music_rows(s)) == 1

    unload = s.client.post("/api/gateway/models/unload",
                           json={"provider": "minimax-music3", "model": MM_8BIT, "task": "music_generation"}, headers=s.headers)
    assert unload.status_code == 200, unload.text
    assert (unload.json()["ok"], unload.json()["unloaded"]) == (True, True), unload.json()
    assert _music_rows(s) == []

    # Nothing protects the files any more: a dry run answers what the delete would do (here, nothing on disk).
    after = s.client.post("/api/gateway/models/delete-download", json=body, headers=s.headers)
    assert after.json().get("reason") != "resident", after.text


def test_a_saved_route_is_in_force_for_the_next_song(stack) -> None:
    """The real runtime pool: a route change is handed to the running media host in place (`applied: "now"`), and
    the next song that names nothing runs on the newly saved backend and model."""
    route = "/api/gateway/config/capability-defaults/output/music"
    root = _run(stack, "root")
    url = f"/api/gateway/runs/{root['run_id']}/music/generate"
    body = {"prompt": "p", "lyrics": "[verse]\nla", "seconds": 12}

    put = stack.client.put(route, json={"provider": "minimax-music3", "model": MM_8BIT}, headers=stack.headers)
    assert put.status_code == 200 and put.json()["applied"] == "now", put.text
    assert stack.client.post(url, json=body, headers=stack.headers).status_code == 200
    put = stack.client.put(route, json={"provider": "acestep", "model": "ACE-Step/acestep-v15-xl-turbo-diffusers"}, headers=stack.headers)
    assert put.status_code == 200 and put.json()["applied"] == "now", put.text
    assert stack.client.post(url, json=body, headers=stack.headers).status_code == 200
    assert [call["backend"] for call in stack.calls] == ["MiniMaxMusic3Backend", "AceStepBackend"], stack.calls


# What the running host did with a saved default (AbstractRuntime `DefaultsChange`) -------------------------


def _pool() -> Any:
    import abstractgateway.routes.gateway as gateway_routes

    host = gateway_routes.get_gateway_service().host
    return getattr(host.runtime, "_abstractcore_llm_client")


@pytest.mark.parametrize("outcome", ["refused", "after_running_generation"])
def test_a_saved_default_says_what_the_running_host_did(stack, monkeypatch, outcome: str) -> None:
    """A change the media host must be rebuilt for: refused (a model would not unload) answers 409 and the stored
    route is rolled back (stored and running stay one truth); deferred (a model is generating) answers 200 with
    `applied`, `applies_after` and a warning. The runtime's own answer type, with its own report shapes."""
    from abstractruntime.integrations.abstractcore.llm_client import DefaultsChange

    route = "/api/gateway/config/capability-defaults/output/music"
    first = stack.client.put(route, json={"provider": "minimax-music3", "model": MM_8BIT}, headers=stack.headers)
    assert first.status_code == 200, first.text
    assert first.json().get("applied") == "now", first.json().get("runtime_refresh")  # handed to the running host in place

    if outcome == "refused":
        report = {"retired": False, "deferred": False, "refused": True, "reason": "media host settings changed",
                  "unloads": [{"capability": "music", "model": MM_8BIT, "unloaded": False, "reason": "unload_failed",
                               "error": "the MLX runtime did not release its arrays"}]}
        answer = DefaultsChange(False, media_host=report)
    else:
        answer = DefaultsChange(True, media_host={"retired": False, "deferred": True, "refused": False,
                                                  "reason": "media host settings changed", "unloads": []})
    pool = _pool()
    monkeypatch.setattr(pool, "set_default_provider_model", lambda **_kw: answer)

    resp = stack.client.put(route, json={"provider": "acestep", "model": "ACE-Step/acestep-v15-xl-turbo-diffusers"}, headers=stack.headers)
    rows = {r["key"]: r for r in stack.client.get("/api/gateway/config/capability-defaults", headers=stack.headers).json()["routes"]}
    if outcome == "refused":
        assert resp.status_code == 409, resp.text
        body = resp.json()
        assert (body["code"], body["applied"], body["saved"]) == ("capability_defaults_refused", "refused", False)
        assert f"the music model {MM_8BIT} could not be unloaded (unload_failed: the MLX runtime did not release its arrays)" in body["detail"]
        assert (rows["output.music"]["provider"], rows["output.music"]["model"]) == ("minimax-music3", MM_8BIT)
    else:
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert (body["applied"], body["applies_after"]) == ("after_running_generation", "the running generation")
        assert any("applies when that generation ends" in w for w in body["warnings"]), body["warnings"]
        assert (rows["output.music"]["provider"], rows["output.music"]["model"]) == ("acestep", "ACE-Step/acestep-v15-xl-turbo-diffusers")
