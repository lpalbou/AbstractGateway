"""A model call carries an output-token limit only when someone set one.

Through the gateway, with a real AbstractCore provider client whose HTTP goes to a loopback stub (no
request leaves the machine), the request the provider receives is recorded:

- no client, host or node limit: no `max_tokens` (nor `max_completion_tokens` / `max_output_tokens`)
  is sent, for a plain LLM Call node (docs-qa), an agent (basic-agent, whose agent node runs child
  runs), and an automation's occurrence, whether the default model is one AbstractCore's capability
  table knows (gpt-4o) or one it does not;
- a client's `_limits.max_output_tokens` at /runs/start is sent and holds for every child run.

On 0.30.0 (runtime 0.26.0) a plain LLM Call was capped at the default model's output capability
(16384 for gpt-4o, 4096 for an unknown model), and a client limit did not reach an agent's calls.
"""

from __future__ import annotations

import json
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BUNDLES = Path(__file__).resolve().parents[1] / "flows" / "bundles"
TOKEN = "t"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
LIMIT_KEYS = ("max_tokens", "max_completion_tokens", "max_output_tokens")
INPUTS = {
    "basic-agent": {"prompt": "Say done."},
    "docs-qa": {"prompt": "What is it?", "docs": "It is a probe."},
}


class _Provider(BaseHTTPRequestHandler):
    requests: list = []

    def log_message(self, *a):
        pass

    def _send(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send({"object": "list", "data": [{"id": m, "object": "model"} for m in ("gpt-4o", "zz-unknown-model")]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        type(self).requests.append({"path": self.path, "model": req.get("model"), **{k: req.get(k) for k in LIMIT_KEYS}})
        self._send({"id": "c", "object": "chat.completion", "created": 0, "model": req.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "Final answer: done."}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


@pytest.fixture()
def provider():
    _Provider.requests = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _gateway(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, port: int, default_model: str) -> None:
    from abstractgateway import workflow_folder
    import abstractgateway.core_config as core_config

    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", BUNDLES.resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", TOKEN)
    monkeypatch.setenv("ABSTRACTGATEWAY_POLL_S", "0.05")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    for name in ("OPENAI_BASE_URL", "LMSTUDIO_BASE_URL"):
        monkeypatch.setenv(name, f"http://127.0.0.1:{port}/v1")
    monkeypatch.setenv("OLLAMA_BASE_URL", f"http://127.0.0.1:{port}")
    for name in ("ABSTRACTGATEWAY_LLM_PROVIDER", "ABSTRACTGATEWAY_LLM_MODEL", "ABSTRACTCORE_DEFAULT_PROVIDER",
                 "ABSTRACTCORE_DEFAULT_MODEL", "ABSTRACTCORE_SERVER_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    row = {"key": "output.text", "kind": "output", "modality": "text", "provider": "openai", "model": default_model,
           "base_url": f"http://127.0.0.1:{port}/v1"}
    monkeypatch.setattr(core_config, "gateway_capability_defaults_payload",
                        lambda **_kw: {"ok": True, "authority": "abstractcore.gateway_runtime", "writable": True, "routes": [row], "errors": []})


def _latest(bundle_id: str) -> tuple[str, str]:
    best = None
    for f in sorted(BUNDLES.glob("*.flow")):
        with zipfile.ZipFile(f) as z:
            m = json.loads(z.read("manifest.json"))
        if m["bundle_id"] != bundle_id:
            continue
        ver = str(m.get("bundle_version", "0"))
        key = tuple(int(x) if x.isdigit() else 0 for x in ver.split("."))
        if best is None or key > best[0]:
            best = (key, ver, m.get("default_entrypoint") or m["entrypoints"][0]["flow_id"])
    assert best is not None, bundle_id
    return best[1], best[2]


def _finished(store, run_id: str):
    """The run once it ended, or once it waits on something other than its own child runs. An agent's run waits on
    its agent child (`subworkflow:<child>`) while the child calls the model: that is the run still going, not an end
    (taking it for one failed this test whenever the provider answered slower than the first poll, as under a full
    suite's load)."""
    deadline = time.time() + 40
    while time.time() < deadline:
        run = store.load(run_id)
        status = str(getattr(run.status, "value", run.status))
        waiting = getattr(run, "waiting", None)
        on_child = status == "waiting" and str(getattr(waiting, "wait_key", "") or "").startswith("subworkflow:")
        if status in ("completed", "failed", "cancelled") or (status == "waiting" and not on_child):
            return run
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} did not finish")


def _tree_output_limits(store, run_id: str) -> list:
    out, seen, queue = [], set(), [run_id]
    while queue:
        rid = queue.pop()
        if rid in seen:
            continue
        seen.add(rid)
        run = store.load(rid)
        out.append(((run.vars or {}).get("_limits") or {}).get("max_output_tokens"))
        queue.extend(getattr(ch, "run_id", ch) for ch in store.list_children(parent_run_id=rid))
    return out


def _start(c: TestClient, bundle_id: str, input_data: dict):
    from abstractgateway.service import get_gateway_service

    ver, flow = _latest(bundle_id)
    r = c.post("/api/gateway/runs/start", headers=HEADERS, json={
        "bundle_id": bundle_id, "bundle_version": ver, "flow_id": flow, "session_id": "s1", "input_data": input_data})
    assert r.status_code == 200, r.text
    store = get_gateway_service().host.run_store
    run = _finished(store, r.json()["run_id"])
    assert str(getattr(run.status, "value", run.status)) == "completed", run.error
    return store, run


@pytest.mark.parametrize("default_model", ["gpt-4o", "zz-unknown-model"])
@pytest.mark.parametrize("bundle_id", ["docs-qa", "basic-agent"])
def test_no_limit_is_sent_when_nobody_set_one(tmp_path, monkeypatch, provider, default_model, bundle_id):
    _gateway(monkeypatch, tmp_path, provider, default_model)
    from abstractgateway.app import app

    with TestClient(app) as c:
        store, run = _start(c, bundle_id, dict(INPUTS[bundle_id]))
        assert _Provider.requests, "the provider received no call"
        for req in _Provider.requests:
            assert req["model"] == default_model
            assert all(req[k] is None for k in LIMIT_KEYS), req
        assert set(_tree_output_limits(store, run.run_id)) == {None}


@pytest.mark.parametrize("bundle_id", ["docs-qa", "basic-agent"])
def test_a_client_limit_is_sent_and_holds_for_children(tmp_path, monkeypatch, provider, bundle_id):
    _gateway(monkeypatch, tmp_path, provider, "gpt-4o")
    from abstractgateway.app import app

    with TestClient(app) as c:
        store, run = _start(c, bundle_id, {**INPUTS[bundle_id], "_limits": {"max_output_tokens": 1000}})
        assert _Provider.requests, "the provider received no call"
        assert all(req["max_tokens"] == 1000 for req in _Provider.requests), _Provider.requests
        tree = _tree_output_limits(store, run.run_id)
        assert tree and set(tree) == {1000}, tree


@pytest.mark.parametrize("default_model", ["gpt-4o", "zz-unknown-model"])
def test_an_occurrence_sends_no_limit_when_nobody_set_one(tmp_path, monkeypatch, provider, default_model):
    _gateway(monkeypatch, tmp_path, provider, default_model)
    monkeypatch.setenv("ABSTRACTGATEWAY_RUNNER", "1")
    from abstractgateway.app import app

    with TestClient(app) as c:
        ver, flow = _latest("docs-qa")
        r = c.post("/api/gateway/automations", headers=HEADERS, json={
            "request_id": "limit", "title": "limit",
            "target": {"bundle_ref": f"docs-qa@{ver}", "flow_id": flow, "input_data": dict(INPUTS["docs-qa"])},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        assert r.status_code == 200, r.text
        aid = r.json()["automation_id"]
        assert c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS,
                      json={"command_id": "limit-go", "type": "automation.run_now", "payload": {}}).status_code == 200
        deadline, rows = time.time() + 40, []
        while time.time() < deadline:
            rows = c.get(f"/api/gateway/automations/{aid}/occurrences", headers=HEADERS).json()["items"]
            if rows and rows[0]["status"] in ("completed", "failed"):
                break
            time.sleep(0.2)
        assert rows and rows[0]["status"] == "completed", rows
        assert _Provider.requests, "the provider received no call"
        assert all(all(req[k] is None for k in LIMIT_KEYS) for req in _Provider.requests), _Provider.requests
