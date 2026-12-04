"""What the Gateway answers around music, beyond selection (layers below stubbed).

- An error from below reaches the caller as its sentence, without the host's filesystem paths or a
  credential the process holds (the rule every gateway answer follows); the full text is logged.
- A run id or artifact id in a route's path that no store could hold is a 400 naming the rule, never
  a 500 carrying the store's path ("File name too long").
- An unload refused because a generation is running on the model (`in_use`, AbstractMusic) is a 409,
  like a locked model.
- The console lists a music backend's models whether its route names the backend by short name or by
  registered id.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import pytest

from test_gateway_console_offline import _console_script, _node, _slice_function
from test_gateway_model_lock_and_context_endpoints import _client, _patch_facade
from test_music_backend_selection import MM_4BIT, MM_8BIT, MM_BACKEND, NEW_BACKEND, _refused, _run_id, gateway  # noqa: F401

pytestmark = pytest.mark.basic

SECRET = "sk-music-credential-0123456789"


def _leaky(sentence: str) -> str:
    """A sentence from below naming files under the home directory and the gateway's data directory, and a key."""
    data_dir = os.environ["ABSTRACTGATEWAY_DATA_DIR"]
    weights = Path.home() / ".cache" / "huggingface" / "hub" / "models--AbstractFramework--minimax-music3-8bit"
    return f"{sentence} (weights: {weights}; run file: {data_dir}{os.sep}run_x.json; key {SECRET})"


def _assert_public(text: str, sentence: str) -> None:
    assert sentence in text
    assert str(Path.home()) not in text
    assert os.environ["ABSTRACTGATEWAY_DATA_DIR"] not in text
    assert SECRET not in text and "[redacted]" in text
    # The files are still named, relative to the directories cut.
    assert ".cache/huggingface/hub/models--AbstractFramework--minimax-music3-8bit" in text


@pytest.fixture
def credential(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ACME_MUSIC_API_KEY", SECRET)


# Errors from below ----------------------------------------------------------------------------------


@pytest.mark.parametrize("named_by, status", [("request", 400), ("stored_route", 409)])
def test_a_refusal_carries_the_sentence_without_paths_or_credentials(gateway, credential, named_by, status) -> None:
    run_id = _run_id(gateway)
    sentence = "'acme' is not a registered music backend."
    gateway.run.fail_with = _refused(_leaky(sentence), named_by=named_by)
    resp = gateway.client.post(f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p"}, headers=gateway.headers)
    assert resp.status_code == status, resp.text
    _assert_public(resp.json()["detail"], sentence)


def test_a_generation_failure_carries_the_sentence_without_paths_or_credentials(gateway, credential) -> None:
    run_id = _run_id(gateway)
    sentence = "The weights could not be read."
    gateway.run.fail_with = {"failure_kind": "generation_failed", "message": _leaky(sentence)}
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p", "music_provider": MM_BACKEND}, headers=gateway.headers
    )
    assert resp.status_code == 500, resp.text
    _assert_public(resp.json()["detail"], sentence)


def test_a_failure_before_the_child_run_carries_the_sentence_without_paths(gateway, credential) -> None:
    run_id = _run_id(gateway)
    sentence = "The music runtime is not installed."
    gateway.run.raise_now = RuntimeError(_leaky(sentence))
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p", "music_provider": MM_BACKEND}, headers=gateway.headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is False
    _assert_public(resp.json()["error"], sentence)


def test_a_listing_failure_carries_the_sentence_without_paths(gateway, credential, monkeypatch) -> None:
    sentence = "The music registry could not be read."

    def broken(**_kwargs: Any) -> Dict[str, Any]:
        raise RuntimeError(_leaky(sentence))

    monkeypatch.setattr(gateway.discovery, "list_music_providers", broken)
    monkeypatch.setattr(gateway.discovery, "list_music_models", broken)
    for path in ("/api/gateway/audio/music/providers", "/api/gateway/audio/music/models"):
        resp = gateway.client.get(path, headers=gateway.headers)
        assert resp.status_code == 502, resp.text
        _assert_public(resp.json()["detail"], sentence)


# Ids in the path ------------------------------------------------------------------------------------

LONG = "a" * 300


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", f"/api/gateway/runs/{LONG}"),
        ("GET", f"/api/gateway/runs/{LONG}/ledger"),
        ("GET", f"/api/gateway/runs/{LONG}/artifacts"),
        ("GET", f"/api/gateway/runs/{LONG}/after"),
        ("GET", f"/api/gateway/runs/{LONG}/view"),
        ("POST", f"/api/gateway/runs/{LONG}/music/generate"),
        ("GET", "/api/gateway/runs/x%2E%2E/ledger"),
    ],
)
def test_a_run_id_no_store_could_hold_is_a_400_without_a_path(gateway, method: str, path: str) -> None:
    resp = gateway.client.request(method, path, json={"prompt": "p"} if method == "POST" else None, headers=gateway.headers)
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail.startswith("`run_id` is not a run id: letters, digits, '_' and '-', 1 to 200 characters"), detail
    assert os.environ["ABSTRACTGATEWAY_DATA_DIR"] not in resp.text and LONG not in resp.text


def test_an_artifact_id_no_store_could_hold_is_a_400_and_a_well_formed_unknown_run_a_404(gateway) -> None:
    run_id = _run_id(gateway)
    for suffix in ("", "/content"):
        resp = gateway.client.get(f"/api/gateway/runs/{run_id}/artifacts/{LONG}{suffix}", headers=gateway.headers)
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"].startswith("`artifact_id` is not an artifact id")
    # The longest well-formed id is a run that does not exist, not a malformed one.
    resp = gateway.client.get(f"/api/gateway/runs/{'b' * 200}", headers=gateway.headers)
    assert resp.status_code == 404, resp.text


# Unload while a song is being generated -------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        {"ok": False, "error": {"code": "in_use", "message": "A generation is running on this model."}},
        {"success": False, "error": "in_use"},
        # AbstractRuntime's answer: nothing unloaded, why in `reason`, the plugin's sentence in `error`.
        {"ok": False, "unloaded": False, "reason": "in_use", "error": "A generation is running on this model; unload it when it ends."},
    ],
)
def test_an_unload_refused_because_the_model_is_in_use_is_a_409(tmp_path: Path, monkeypatch, answer) -> None:
    class _InUse:
        def unload_model_residency(self, **_kwargs: Any) -> Dict[str, Any]:
            return dict(answer)

    _patch_facade(monkeypatch, _InUse())
    client, headers = _client(tmp_path, monkeypatch)
    with client:
        resp = client.post("/api/gateway/models/unload", json={"provider": "minimax-music3", "model": MM_8BIT}, headers=headers)
    assert resp.status_code == 409, resp.text
    assert resp.json()["error"] == answer["error"]


# The console's model list for a music route ---------------------------------------------------------


def test_the_console_lists_a_backends_models_by_short_name_or_registered_id() -> None:
    source = _console_script()
    fns = "\n".join(
        _slice_function(source, name)
        for name in ("textValue", "arrayValue", "objectValue", "dedupeOptionValues", "catalogProviderFromItem",
                     "catalogModelFromItem", "modelOptionsFromCatalog")
    )
    # What GET /audio/music/models?provider=... answers: records naming their provider and backend.
    payload = {
        "items": [
            {"id": MM_8BIT, "model_id": MM_8BIT, "provider": "minimax-music3", "provider_id": "minimax-music3", "backend_id": MM_BACKEND},
            {"id": "acme/tune-forge-1", "model_id": "acme/tune-forge-1", "provider": "tune-forge", "backend_id": NEW_BACKEND},
        ]
    }
    import json

    out = _node(
        fns
        + f"\nconst payload = {json.dumps(payload)};\n"
        + "const keys = ['music_models', 'models', 'items', 'data', 'provider_models'];\n"
        + "const maps = ['models_by_provider', 'music_models_by_provider'];\n"
        + "console.log(JSON.stringify([\n"
        + "  modelOptionsFromCatalog(payload, 'minimax-music3', keys, maps),\n"
        + f"  modelOptionsFromCatalog(payload, '{MM_BACKEND}', keys, maps),\n"
        + "  modelOptionsFromCatalog(payload, 'elsewhere', keys, maps),\n"
        + "]));\n"
    )
    assert out == [[MM_8BIT], [MM_8BIT], []]


# The lead's review round ----------------------------------------------------------------------------


def test_a_text_provider_is_never_refused_because_a_music_backend_shares_its_name(gateway) -> None:
    """`acme:ollama` is a registered music backend (short name `ollama`); `ollama` is also a text provider."""
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "provider": "ollama", "model": "qwen3:4b"},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text
    assert gateway.run.child_vars[-1] == {"_runtime": {"provider": "ollama", "model": "qwen3:4b"}}
    assert "provider" not in gateway.run.outputs[-1]


@pytest.mark.parametrize(
    "body, words",
    [
        ({"provider": "nope"}, "'nope' is not a text provider this gateway knows (lmstudio, mlx, ollama, openai"),
        ({"provider": "minimax-music3"}, "It is the music backend abstractmusic:minimax-music3: to choose the music backend, send `music_provider`."),
        ({"provider": "minimax-music3", "music_provider": MM_BACKEND}, "'minimax-music3' is not a text provider"),
        ({"provider": "endpoint:nowhere"}, "names no enabled endpoint profile"),
        ({"model": MM_8BIT}, f"{MM_8BIT!r} is a music model ({MM_BACKEND}): send it as `music_model`."),
    ],
)
def test_the_text_fields_are_checked_for_what_they_are(gateway, body, words) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p", **body}, headers=gateway.headers)
    assert resp.status_code == 400, resp.text
    assert words in resp.json()["detail"]
    assert gateway.run.outputs == []
    # Names only: no listing of music providers (whose records probe remote services) was asked for.
    assert not [call for call in gateway.discovery.calls if "providers" in call]


def test_a_music_model_in_the_text_field_is_accepted_when_music_model_is_sent(gateway) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "model": MM_8BIT, "music_model": MM_8BIT},
        headers=gateway.headers,
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize(
    "extra, field",
    [
        ({"seed": 99}, "seed"),
        ({"duration_s": 55}, "duration_s"),
        ({"durationS": 55}, "duration_s"),
        ({"Seconds": 55}, "seconds"),
        ({"task": "text_to_audio"}, "task"),
        ({"keyscale": "C major"}, "keyscale"),
        ({"vocal-language": "fr"}, "vocal_language"),
        ({"fade_out_s": 2}, "fade_out_s"),
        ({"allowEarlyEnd": True}, "allow_early_end"),
    ],
)
def test_extra_cannot_repeat_a_field_of_the_request(gateway, extra, field) -> None:
    run_id = _run_id(gateway)
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": MM_BACKEND, "seconds": 10, "seed": 7, "extra": extra},
        headers=gateway.headers,
    )
    assert resp.status_code == 400, resp.text
    key = next(iter(extra))
    assert resp.json()["detail"] == f"`extra` repeats the request field `{field}` ({key!r}): send it as `{field}` only."
    assert gateway.run.outputs == []


def test_extra_cannot_set_what_the_gateway_sets_and_a_null_is_not_given(gateway) -> None:
    run_id = _run_id(gateway)
    url = f"/api/gateway/runs/{run_id}/music/generate"
    resp = gateway.client.post(url, json={"prompt": "p", "extra": {"tags": {"x": "y"}}}, headers=gateway.headers)
    assert resp.status_code == 400 and "the gateway sets it" in resp.json()["detail"], resp.text
    resp = gateway.client.post(
        url, json={"prompt": "p", "music_provider": MM_BACKEND, "extra": {"model": None, "ar_temperature": 0.9}}, headers=gateway.headers
    )
    assert resp.status_code == 200, resp.text
    spec = gateway.run.outputs[-1]
    assert spec["ar_temperature"] == 0.9
    assert "model" not in spec


def test_every_node_setting_is_a_field_of_the_route(gateway) -> None:
    """One vocabulary across the `generate_music` node, this route and the backend request."""
    run_id = _run_id(gateway)
    body = {
        "prompt": "p", "music_provider": MM_BACKEND, "music_model": MM_8BIT, "lyrics": "[verse]\nla", "seconds": 12,
        "seed": 3, "vocal_language": "en", "negative_prompt": "noise", "bpm": 92, "keyscale": "A minor",
        "timesignature": "4", "sample_rate": 44100, "composition_plan": {"sections": []},
        "positive_styles": ["pop"], "negative_styles": ["metal"], "planning": False, "instrumental": False,
        "fade_out_s": 1.5, "allow_early_end": True, "structure_fill": True, "silence_after_song_end": False,
        "num_inference_steps": 8, "guidance_scale": 3.5, "enhance_prompt": False, "structure_prompt": False,
        "auto_lyrics": False, "text_planner_mode": "off", "extra": {"ar_temperature": 0.9},
    }
    resp = gateway.client.post(f"/api/gateway/runs/{run_id}/music/generate", json=body, headers=gateway.headers)
    assert resp.status_code == 200, resp.text
    spec = gateway.run.outputs[-1]
    expected = {k: v for k, v in body.items() if k not in {"prompt", "music_provider", "music_model", "seconds", "extra"}}
    assert {k: spec[k] for k in expected} == expected
    assert (spec["provider"], spec["model"], spec["duration_s"]) == (MM_BACKEND, MM_8BIT, 12.0)
    assert spec["ar_temperature"] == 0.9


def test_a_saved_default_that_selects_nothing_is_said_with_the_registrys_sentence(gateway) -> None:
    """A same-level mismatch: the backend is registered and the model is declared, by another backend."""
    put = gateway.client.put(
        "/api/gateway/config/capability-defaults/output/music",
        json={"provider": "minimax-music3", "model": "acme/tune-forge-1"},
        headers=gateway.headers,
    )
    assert put.status_code == 200, put.text
    warnings = [w for w in put.json().get("warnings") or [] if "output.music" in w]
    assert len(warnings) == 1 and "does not run model 'acme/tune-forge-1'" in warnings[0], warnings
    # Judged as a stored route (what a run that names nothing would select).
    assert [c["select"] for c in gateway.discovery.calls if "select" in c][-1] == {
        "capability": "music", "provider": None, "model": None,
        "route_backend": "minimax-music3", "route_model": "acme/tune-forge-1"}


@pytest.mark.parametrize("before_the_run", [True, False])
def test_missing_weights_refused_by_the_host_are_a_409_without_paths(gateway, credential, before_the_run: bool) -> None:
    """AbstractMusic types "the weights are not on this machine" as a refusal named by the host: never
    retried, the caller's 409, the sentence without the cache path."""
    sentence = f"The weights of {MM_8BIT} are not on this machine."
    message = _leaky(sentence)

    class WeightsMissing(RuntimeError):
        request_refused = True
        named_by = "host"
        named_by_source = "weights"

    run_id = _run_id(gateway)
    if before_the_run:
        gateway.run.raise_now = WeightsMissing(message)
    else:
        gateway.run.fail_with = _refused(message, named_by="host", named_by_source="weights")
    resp = gateway.client.post(
        f"/api/gateway/runs/{run_id}/music/generate",
        json={"prompt": "p", "music_provider": MM_BACKEND, "music_model": MM_8BIT},
        headers=gateway.headers,
    )
    assert resp.status_code == 409, resp.text
    _assert_public(resp.json()["detail"], sentence)
    assert len(gateway.run.outputs) == 1  # never retried
    # The runtime's typed fields, next to the sentence (no field the runtime does not report).
    body = resp.json()
    assert {k: body.get(k) for k in ("request_refused", "failure_kind", "named_by", "named_by_source")} == {
        "request_refused": True, "failure_kind": "request_refused", "named_by": "host", "named_by_source": "weights"}
    assert "code" not in body


def test_each_listed_model_says_whether_it_is_downloaded(gateway) -> None:
    """Every model the backend declares is listed (the runtime's `declared_models` rows), downloaded or not;
    the record of one that can run now is kept under the row's fields."""
    resp = gateway.client.get("/api/gateway/audio/music/models", params={"provider": "minimax-music3"}, headers=gateway.headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [(i["id"], i["model_id"], i["provider"], i["backend_id"], i["downloaded"], i["usable"]) for i in items] == [
        (MM_4BIT, MM_4BIT, "minimax-music3", MM_BACKEND, False, False),
        (MM_8BIT, MM_8BIT, "minimax-music3", MM_BACKEND, True, True),
        ("MiniMaxAI/MiniMax-Music3", "MiniMaxAI/MiniMax-Music3", "minimax-music3", MM_BACKEND, False, False),
    ]
    assert items[1]["raw_metadata"] == {"cached": True}  # the usable model's own record
    assert {i["download_size_bytes"] for i in items} == {9_600_000_000}  # the plugin's declared download


def test_the_song_is_stored_with_the_type_and_format_the_runtime_reports(gateway, monkeypatch) -> None:
    """No format table in the gateway: the runtime's item names the MIME type and the format."""
    import abstractgateway.routes.gateway as gateway_routes
    from abstractruntime.core.models import RunStatus
    from types import SimpleNamespace

    def mp3(parent_run_id, *, prompt, output, params, child_vars=None):
        store = gateway_routes.get_gateway_service().stores.artifact_store
        meta = store.store(b"ID3 mp3-bytes", content_type="audio/mpeg", run_id="child-music", tags={})
        item = {"modality": "music", "content_type": "audio/mpeg", "format": "mp3", "backend_id": "abstractmusic:elevenlabs-music",
                "artifact_ref": {"$artifact": meta.artifact_id, "artifact_id": meta.artifact_id}}
        return SimpleNamespace(run_id="child-music", status=RunStatus.COMPLETED, error=None,
                               output={"result": {"outputs": {"music": [item]}}})

    monkeypatch.setattr(gateway.run, "generate_music", mp3)
    run_id = _run_id(gateway)
    resp = gateway.client.post(f"/api/gateway/runs/{run_id}/music/generate", json={"prompt": "p"}, headers=gateway.headers)
    assert resp.status_code == 200, resp.text
    ref = resp.json()["music_artifact"]
    assert (ref["content_type"], ref["filename"]) == ("audio/mpeg", "music.mp3")


_PICKER_DOM = r"""
function el(tag) {
  const node = { tag, value: "", disabled: false, children: [], _text: "", className: "",
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); this.children = []; },
    append(...items) { for (const i of items) this.children.push(i); } };
  return node;
}
const document = { createElement: (tag) => el(tag) };
const els = new Map();
function $(id) { if (!els.has(id)) els.set(id, el(id.endsWith("provider") || id.endsWith("model") ? "select" : "div")); return els.get(id); }
const state = { providerLabels: new Map() };
const catalog = {
  providers: ["minimax-music3", "acestep", "tune-forge"],
  models: { "minimax-music3": ["AbstractFramework/minimax-music3-4bit", "AbstractFramework/minimax-music3-8bit"], acestep: ["ACE-Step/Ace-Step1.5"] },
};
const asked = [];
async function fetchDefaultProviders(row) { asked.push(["providers", row.key]); return catalog.providers; }
async function fetchDefaultModels(provider, row) { asked.push(["models", provider, row.key]); return catalog.models[provider] || []; }
const opts = (s) => s.children.map((o) => o.value);
"""


def test_the_console_sandbox_picks_a_music_backend_and_model_from_the_catalog() -> None:
    source = _console_script()
    fns = "\n".join(_slice_function(source, name) for name in ("setSelectOptions", "loadSandboxMusicPickers", "loadSandboxMusicModels"))
    out = _node(
        _PICKER_DOM + fns + r"""
(async () => {
  const row = { key: "output.music", provider: "abstractmusic:minimax-music3", model: "AbstractFramework/minimax-music3-8bit" };
  await loadSandboxMusicPickers(row);
  const first = [opts($("sandbox-music-provider")), $("sandbox-music-provider").value, opts($("sandbox-music-model")), $("sandbox-music-model").value];
  $("sandbox-music-provider").value = "acestep";
  await loadSandboxMusicModels(row);
  const second = [opts($("sandbox-music-model")), $("sandbox-music-model").value];
  console.log(JSON.stringify([first, second, asked]));
})();
"""
    )
    first, second, asked = out
    # Every backend the catalog lists, with the route's own spelling offered and preselected.
    assert first[0] == ["", "abstractmusic:minimax-music3", "minimax-music3", "acestep", "tune-forge"]
    assert first[1] == "abstractmusic:minimax-music3"
    assert first[3] == "AbstractFramework/minimax-music3-8bit"
    assert second == [["", "ACE-Step/Ace-Step1.5"], ""]
    assert asked[0] == ["providers", "output.music"]


def test_the_console_sandbox_sends_lyrics_and_the_picked_backend_and_model() -> None:
    source = _console_script()
    run = _slice_function(source, "runSandbox")
    assert 'const lyrics = mode === "music" ? $("sandbox-lyrics").value.trim() : "";' in run
    assert "if (lyrics) body.lyrics = lyrics;" in run
    assert "const musicProvider = pickedProvider || row.provider;" in run
    assert 'if (musicProvider) body.music_provider = musicProvider;' in run
    assert 'if (musicModel) body.music_model = musicModel;' in run
    # No backend or model name is written into the console.
    for name in ("minimax", "acestep", "stable-audio", "elevenlabs-music", "acemusic"):
        assert name not in source.lower(), name


def test_the_multimodal_grid_says_the_size_a_music_plugin_declares_for_a_download() -> None:
    """A declared music model that is not here is offered for download with the size its plugin states
    (`availability.download_plan.size_bytes`, AbstractCore)."""
    source = _console_script()
    assert "const planSize = uiBytes(objectValue(availability.download_plan)?.size_bytes);" in source
    out = _node(
        "\n".join(_slice_function(source, name) for name in ("uiNum", "uiBytes"))
        + "\nconsole.log(JSON.stringify([uiBytes(9600000000), uiBytes(undefined)]));\n"
    )
    assert out == ["9.6 GB", ""]


@pytest.mark.parametrize(
    "blockers, reason, words",
    [
        (["no_declared_download"], "no_declared_download", "states no download for acme/x"),
        (["shared_repository:abstractmusic:acestep/ACE-Step/Ace-Step1.5"], "shared_repository", "abstractmusic:acestep/ACE-Step/Ace-Step1.5"),
        (["required_by:abstractmusic:acestep/ACE-Step/Ace-Step1.5"], "required_by", "needed by the model abstractmusic:acestep/ACE-Step/Ace-Step1.5"),
        (["loaded_state_unknown:abstractmusic:minimax-music3"], "loaded_state_unknown", "abstractmusic:minimax-music3 holds this model loaded could not be told"),
    ],
)
def test_a_music_model_delete_refusal_is_typed(blockers, reason, words) -> None:
    """AbstractCore's blockers for a plugin-declared model (`no_declared_download`,
    `shared_repository:<backend>/<model>`) reach the caller as their own `reason`, never a bare "refused"."""
    from abstractgateway.core_config import HostActionRefused
    from abstractgateway.model_download_delete import DownloadDeleteRefused, delete_download

    def core_delete(provider, artifact, **_kw):
        raise HostActionRefused(
            f"acme/x is not installed for minimax-music3 (the minimax-music3 backend states no download for acme/x)",
            status_code=409, status="refused", extra={"delete_blockers": blockers},
        )

    with pytest.raises(DownloadDeleteRefused) as caught:
        delete_download("minimax-music3", "acme/x", dry_run=True, resident_rows=lambda: [], active_job=lambda p, a: None, core_delete=core_delete)
    assert caught.value.status_code == 409
    assert caught.value.body["reason"] == reason and words in caught.value.body["message"], caught.value.body
    assert caught.value.body["delete_blockers"] == blockers


@pytest.mark.parametrize("reason", ["unload_failed", "still_loaded", "not_unloaded", "no_outcome"])
def test_an_unload_outcome_passes_through_unchanged(tmp_path: Path, monkeypatch, reason: str) -> None:
    """AbstractRuntime's unload outcome (`ok`, `unloaded`, `reason`) is the answer: never recomputed here."""
    answer = {"ok": False, "unloaded": False, "reason": reason, "error": "The model is still loaded."}

    class _Refusing:
        def unload_model_residency(self, **_kwargs: Any) -> Dict[str, Any]:
            return dict(answer)

    _patch_facade(monkeypatch, _Refusing())
    client, headers = _client(tmp_path, monkeypatch)
    with client:
        resp = client.post("/api/gateway/models/unload", json={"provider": "minimax-music3", "model": MM_8BIT}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["ok"], body["unloaded"], body["reason"], body["success"]) == (False, False, reason, False)


def test_the_run_record_carries_no_host_path_or_credential(gateway, credential) -> None:
    """`GET /runs/{id}` (`run_summary`): `error` and `error_details.message` follow the same rule as the
    music routes' error bodies."""
    from types import SimpleNamespace as NS
    from abstractgateway.service import run_summary

    sentence = "MiniMax-Music3 weights are not complete on this machine."
    message = _leaky(sentence)
    run = NS(run_id="r1", workflow_id="w", status=NS(value="failed"), error=message, vars={},
             error_details={"failure_kind": "request_refused", "named_by": "host", "message": message})
    out = run_summary(run)
    _assert_public(out["error"], sentence)
    _assert_public(out["error_details"]["message"], sentence)
    assert out["error_details"]["named_by"] == "host"


_HOSTS = {
    # home, account home, temp, data dir, Python prefixes, HF cache (None: under the home), Windows, case-insensitive
    "mac": dict(home="/Users/albou", account="/Users/albou", tmp="/var/folders/ab/T", data="/Users/albou/.abstractgateway",
                python=["/Users/albou/venv"], hf=None, windows=False, fold=True),
    "mac-other-HOME": dict(home="/Users/albou/tmp/gw/home", account="/Users/someone", tmp="/var/folders/ab/T",
                           data="/Users/albou/tmp/gw/data", python=["/Users/albou/venv"], hf=None, windows=False, fold=True),
    "linux": dict(home="/home/svc", account="/home/svc", tmp="/tmp", data="/srv/gateway", python=["/usr"], hf=None,
                  windows=False, fold=False),
    "container": dict(home="/root", account="/root", tmp="/tmp", data="/data", python=["/usr/local"], hf="/models/hf",
                      windows=False, fold=False),
    "windows": dict(home="C:\\Users\\albou", account=None, tmp="C:\\Users\\albou\\AppData\\Local\\Temp",
                    data="C:\\Users\\albou\\.abstractgateway", python=["C:\\Python312"], hf=None, windows=True, fold=True),
}

_HUB = "/Users/someone/.cache/huggingface/hub"
_PUBLIC_TEXT_ROWS = [
    # (host, text, expected): the reviewer's pass-11 lines, then the real 409 sentence, then the other forms.
    ("mac", "no complete snapshot in /Users/albou/.cache/huggingface/hub/models--A--b/snapshots (no refs/main).",
     "no complete snapshot in ~/.cache/huggingface/hub/models--A--b/snapshots (no refs/main)."),
    ("mac", "weights at '/Users/albou/.cache/huggingface/hub'", "weights at '~/.cache/huggingface/hub'"),
    ("mac", 'file "/Users/albou/x.wav"', 'file "~/x.wav"'),
    ("mac", "ends with /Users/albou", "ends with ~"),
    ("mac", "/Users/alboum/secret.txt and /Users/albou-old/x and /Users/albou.bak/y", None),
    ("mac", "/users/albou/x (lower case, same folder on macOS)", "~/x (lower case, same folder on macOS)"),
    ("mac", "/Volumes/Backup/Users/albou/music/a.wav", None),
    ("mac", "model AbstractFramework/minimax-music3-8bit, artifact 86b204f726dd77a7917d7e20353aacd5, see ~/notes", None),
    ("mac", "C:\\Users\\albou\\.cache\\huggingface and C:/Users/albou/.cache", None),
    ("mac", "/Volumes/SSD/models/minimax/weights.safetensors is missing", None),
    ("mac", "/private/var/folders/ab/T/gw-123/out.wav and /var/folders/ab/T/x", "<tmp>/gw-123/out.wav and <tmp>/x"),
    ("mac", 'json: {"path": "\\/Users\\/albou\\/x"}', 'json: {"path": "~\\/x"}'),
    ("mac", "/Users/albou/Library/Application Support/x", "~/Library/Application Support/x"),
    ("mac", "open /Users/albou/.abstractgateway/runs/x.json", "open <data-dir>/runs/x.json"),
    ("linux", "GET https://example.com/tmp/report.json answered 500", None),
    ("linux", "POST http://127.0.0.1:8080/usr/login refused", None),
    ("linux", "ffmpeg not found at /usr/bin/ffmpeg or /usr/local/bin/ffmpeg",
     "ffmpeg not found at <python>/bin/ffmpeg or <python>/local/bin/ffmpeg"),
    ("linux", "wrote /tmp/out.wav", "wrote <tmp>/out.wav"),
    ("linux", "see docs/tmp/readme and a/usr/b", None),
    ("linux", "the model card says cache_dir=/home/svc2/x; ours is /home/svc/.cache/x",
     "the model card says cache_dir=/home/svc2/x; ours is ~/.cache/x"),
    ("linux", "/var/tmp/x and /mnt/tmp/y", None),
    ("linux", "/HOME/svc/x (another folder on a case-sensitive file system)", None),
    ("container", "https://huggingface.co/datasets/x/resolve/main/data/train.json answered 404", None),
    ("container", "open /data/runs/1/a.json failed", "open <data-dir>/runs/1/a.json failed"),
    ("container", "the request body field data/items is missing; see /api/gateway/data/x", None),
    ("container", "/models/hf/models--A--b/snapshots missing", "<hf-cache>/models--A--b/snapshots missing"),
    ("container", "/var/root/x and /chroot/y and https://host/root/z", None),
    ("container", "s3://bucket/data/x and /mnt/data/y", None),
    ("container", "/models/other/x.safetensors", None),
    # The real run's 409: the gateway on its own HOME, the Hugging Face cache in the account's home.
    ("mac-other-HOME",
     "MiniMax-Music3 weights for AbstractFramework/minimax-music3-4bit are not complete on this machine: "
     f"AbstractFramework/minimax-music3-4bit: no complete snapshot in {_HUB}/models--AbstractFramework--minimax-music3-4bit/snapshots "
     f"(no refs/main). Downloading them is ~9.6 GB into {_HUB} and happens only when asked: the AbstractMusic CLI.",
     "MiniMax-Music3 weights for AbstractFramework/minimax-music3-4bit are not complete on this machine: "
     "AbstractFramework/minimax-music3-4bit: no complete snapshot in ~/.cache/huggingface/hub/models--AbstractFramework--minimax-music3-4bit/snapshots "
     "(no refs/main). Downloading them is ~9.6 GB into ~/.cache/huggingface/hub and happens only when asked: the AbstractMusic CLI."),
    ("mac-other-HOME", "partial weights (/var/folders/ab/T/hfcache/models--x), see /var/folders/ab/T.",
     "partial weights (<tmp>/hfcache/models--x), see <tmp>."),
    ("windows", "C:\\Users\\albou\\.cache\\huggingface and C:/Users/albou/.cache", "~\\.cache\\huggingface and ~/.cache"),
    ("windows", "c:\\users\\ALBOU\\x and D:\\Users\\albou\\y", "~\\x and D:\\Users\\albou\\y"),
    ("windows", 'json {"p": "C:\\\\Users\\\\albou\\\\x"}', 'json {"p": "~\\\\x"}'),
    ("windows", "temp C:\\Users\\albou\\AppData\\Local\\Temp\\a.wav", "temp <tmp>\\a.wav"),
]


@pytest.mark.parametrize("host, text, expected", _PUBLIC_TEXT_ROWS)
def test_the_public_text_rule_labels_known_directories_as_whole_path_prefixes(monkeypatch, host, text, expected) -> None:
    """`public_text`: a path that starts with a directory the gateway knows reads from that directory's label; a
    URL, a longer path, another user's or another machine's directory stays as written (`expected` None)."""
    from abstractgateway import public_text as pt

    h = _HOSTS[host]
    monkeypatch.setattr(pt, "_home", lambda: h["home"])
    monkeypatch.setattr(pt, "_account_home", lambda: h["account"])
    monkeypatch.setattr(pt, "_temp_dir", lambda: h["tmp"])
    monkeypatch.setattr(pt, "_data_dir", lambda: h["data"])
    monkeypatch.setattr(pt, "_python_prefixes", lambda: list(h["python"]))
    monkeypatch.setattr(pt, "_hf_cache", lambda: h["hf"] or f"{h['account'] or h['home']}/.cache/huggingface/hub")
    monkeypatch.setattr(pt, "_windows", lambda: h["windows"])
    monkeypatch.setattr(pt, "_case_insensitive", lambda: h["fold"])
    # macOS resolves /var to /private/var; the other hosts resolve nothing here.
    monkeypatch.setattr(pt, "_resolved", lambda p: "/private" + p if host.startswith("mac") and p.startswith("/var/") else p)
    for name in [n for n in os.environ if n.upper().endswith(("_TOKEN", "_SECRET", "_API_KEY", "_PASSWORD", "_KEY"))]:
        monkeypatch.delenv(name)
    assert pt.public_text(text) == (text if expected is None else expected)
