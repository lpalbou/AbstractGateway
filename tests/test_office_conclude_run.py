"""`GatewayPlane.conclude_run(run_id, *, command_id, note)`: the office asks a run of its automations to conclude.

On a real gateway, a basic-agent run whose scripted provider (a loopback stub, no request leaves the machine) keeps
asking for tools, slowly: the run is concluded through the seam member; it ends `completed` with the agent's stop
reason `operator_conclude`, and after the command is taken exactly ONE more model call is made, the tool-free
conclusion (it is offered no tools, or its last message says "Do NOT call tools"); no reasoning call follows it. The run view carries the
stop reason. Other runs are refused."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from test_token_limit_only_when_set import HEADERS, _gateway, _latest

pytestmark = pytest.mark.basic


class _Slow(BaseHTTPRequestHandler):
    calls: list = []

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
        self._send({"object": "list", "data": [{"id": "gpt-4o", "object": "model"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        msgs = req.get("messages") or []
        last = json.dumps(msgs[-1]) if len(msgs) > 2 else ""
        concluding = not req.get("tools") or "Do NOT call tools" in last
        type(self).calls.append({"at": time.time(), "tools": bool(req.get("tools")), "concluding": concluding})
        time.sleep(0.4)
        n = len(type(self).calls)
        if concluding:
            msg = {"role": "assistant", "content": "Final answer: what I had."}
        else:
            msg = {"role": "assistant", "content": "Looking.", "tool_calls": [
                {"id": f"call_{n}", "type": "function", "function": {"name": "list_files", "arguments": json.dumps({"directory_path": f"d{n}"})}}]}
        self._send({"id": f"c{n}", "object": "chat.completion", "created": 0, "model": req.get("model"),
                    "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}})


@pytest.fixture()
def slow():
    _Slow.calls = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _wait(fn, timeout=60.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_a_concluded_agent_run_ends_with_operator_conclude_and_makes_only_its_conclusion_call(tmp_path: Path, monkeypatch, slow):
    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    _gateway(monkeypatch, tmp_path, slow, "gpt-4o")
    from abstractgateway.app import app

    with TestClient(app) as c:
        svc = get_gateway_service()
        ver, flow = _latest("basic-agent")
        r = c.post("/api/gateway/runs/start", headers=HEADERS, json={
            "bundle_id": "basic-agent", "bundle_version": ver, "flow_id": flow, "session_id": "s1",
            "input_data": {"prompt": "Look around.", "_limits": {"max_iterations": 40}}})
        assert r.status_code == 200, r.text
        root = r.json()["run_id"]
        store = svc.host.run_store
        # This run stands for a seat's occurrence: the gateway's office test answers yes for this tree only.
        real = seam_api.GatewayPlane._require_office_run

        def as_office(self, rid):
            run = store.load(rid)
            while run is not None and run.parent_run_id:
                run = store.load(run.parent_run_id)
            if run is None or run.run_id != root:
                return real(self, rid)

        monkeypatch.setattr(seam_api.GatewayPlane, "_require_office_run", as_office)
        plane = seam_api.plane_for_service(svc, local_admin_principal())
        _wait(lambda: len(_Slow.calls) >= 2)  # the loop is reasoning, call after call
        receipt = plane.conclude_run(root, command_id="conclude-1", note="Just say what you found.")
        assert receipt["accepted"] is True and receipt["duplicate"] is False, receipt
        assert plane.conclude_run(root, command_id="conclude-1")["duplicate"] is True
        sent_at = time.time()

        def ended():
            run = store.load(root)
            return run if str(getattr(run.status, "value", run.status)) in ("completed", "failed", "cancelled") else None

        run = _wait(ended)
        assert str(getattr(run.status, "value", run.status)) == "completed", run.error
        agent = None
        for ch in store.list_children(parent_run_id=root):
            child = store.load(getattr(ch, "run_id", ch))
            if isinstance((child.output or {}).get("stop_reason"), dict):
                agent = child
        assert agent is not None, "the agent child carries the stop reason"
        assert agent.output["stop_reason"]["code"] == "operator_conclude", agent.output["stop_reason"]
        # At most the call in flight when the command was sent, then exactly one tool-free conclusion; nothing after.
        after = [x for x in _Slow.calls if x["at"] >= sent_at]
        concluding = [x for x in _Slow.calls if x["concluding"]]
        assert len(concluding) == 1, _Slow.calls
        assert _Slow.calls[-1] is concluding[0], "no model call after the conclusion"
        assert len([x for x in after if not x["concluding"]]) <= 1, after
        # The run view carries the stop reason (runtime 67ea85c2), as the office reads it.
        view = plane.run_view(root)
        reasons = [rr.get("stop_reason") for rr in view["runs"] if rr.get("stop_reason")]
        assert any(rs["code"] == "operator_conclude" for rs in reasons), view["runs"]


def test_conclude_run_refuses_other_runs_and_bad_input(tmp_path: Path, monkeypatch, slow):
    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    _gateway(monkeypatch, tmp_path, slow, "gpt-4o")
    from abstractgateway.app import app

    with TestClient(app):
        plane = seam_api.plane_for_service(get_gateway_service(), local_admin_principal())
        with pytest.raises(seam_api.SeamError) as e:
            plane.conclude_run("not-a-run-of-the-office", command_id="x")
        assert (e.value.status, e.value.reason_code) == (404, "run_not_found")
        for bad in ({"command_id": ""}, {"command_id": "y", "note": "x" * 2001}):
            with pytest.raises(seam_api.SeamError) as e2:
                plane.conclude_run("r", **bad)
            assert e2.value.status == 422
