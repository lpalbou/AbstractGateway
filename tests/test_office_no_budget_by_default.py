"""A room created through a real gateway with NO budget has no budget (the owner's rule: "by default, there should be
ZERO TOKEN BUDGET or ZERO TIMEOUT"; a limit exists only when a person set it).

The gateway's own settings table serves its defaults when nothing is stored, and the office reads the budget
ceilings through `GatewayPlane.admin_setting` (`runtime_config.OFFICE_SETTINGS`, `max_room_budget_tokens` and
`max_room_budget_turns`): up to 185c0a57 those defaults were 20,000,000 tokens and 1,000 turns, so a room created
with no budget got them as its limits, said at creation. Now both default to 0 = no ceiling.

The gateway under test is the real app with the real office package attached (`office_installed`: the `abstractoffice`
this environment imports, the checkout's `src`), its runner on, its model calls pointed at a loopback stub that no
request reaches here (a room with no request makes no turn). The room is created through the office's own route."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("abstractoffice.gateway", reason="the room package (abstractoffice) is not importable here")

pytestmark = [pytest.mark.basic, pytest.mark.office_installed]


class _Loopback(BaseHTTPRequestHandler):
    """An OpenAI-shaped provider on this machine; it records what reaches it (nothing should)."""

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
        type(self).calls.append(self.path)
        self._send({"id": "c", "object": "chat.completion", "created": 0, "model": req.get("model"),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "Final answer: done."}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


@pytest.fixture()
def loopback():
    _Loopback.calls = []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Loopback)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


@pytest.fixture()
def office_gateway(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, loopback: int):
    from automations_fixtures import gateway_env

    from abstractgateway import abstractoffice_seam as seam

    gateway_env(monkeypatch, tmp_path, runner=True)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{loopback}/v1")
    for name in ("ABSTRACTGATEWAY_LLM_PROVIDER", "ABSTRACTGATEWAY_LLM_MODEL", "ABSTRACTCORE_DEFAULT_PROVIDER",
                 "ABSTRACTCORE_DEFAULT_MODEL", "ABSTRACTCORE_SERVER_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    seam._reset_for_tests()
    # The runtime's trigger-source registry is discovered once per process from the entry points: a test before this
    # one that put the stub package (tests/office_seam_stub.py) in place of `abstractoffice` leaves `office.hub`
    # recorded as unavailable (its `abstractoffice.source` could not be imported then), and every seat's trigger
    # connection would be refused `unknown_trigger_source`. Discovered again here, against the real package.
    from abstractruntime.triggers.registry import reset_trigger_registry, trigger_sources

    reset_trigger_registry()
    hub = [s for s in trigger_sources() if (s.get("descriptor") or {}).get("id") == "office.hub" or s.get("name") == "office.hub"]
    assert hub and hub[0]["available"], f"the real office's trigger source office.hub@1 is discoverable here: {hub}"
    from abstractgateway.app import app

    with TestClient(app) as c:
        yield c
    seam._reset_for_tests()
    reset_trigger_registry()


def _seat(role: str, thinking: str = "medium") -> dict:
    return {"role": role, "n": 1, "profile": {"provider": "openai", "model": "gpt-4o", "thinking": thinking}, "policy": {"tools": []}}


def _create(c: TestClient, request_id: str, title: str, headers: dict) -> dict:
    """POST /office/rooms with NO budget field: the form the app sends when the person set nothing."""
    body = {"template": "small-software@1.0.10", "request_id": request_id, "title": title, "delegate": False,
            "seats": [_seat("manager", "high"), _seat("developer"), _seat("reviewer")]}
    assert "budget" not in body
    r = c.post("/api/gateway/office/rooms", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_room_created_with_no_budget_has_none_unless_an_administrator_set_a_ceiling(office_gateway: TestClient) -> None:
    from automations_fixtures import HEADERS

    c = office_gateway
    templates = c.get("/api/gateway/office/templates", headers=HEADERS)
    assert templates.status_code == 200, f"the real office is attached to this gateway: {templates.text}"
    settings = c.get("/api/gateway/admin/runtime-config", headers=HEADERS).json()["office"]
    assert (settings["max_room_budget_tokens"]["value"], settings["max_room_budget_turns"]["value"]) == (0, 0), settings

    created = _create(c, "no-budget-1", "No budget", HEADERS)
    assert created["budget"]["tokens"] is None and created["budget"]["turns"] is None, created["budget"]
    assert created["budget"]["said"] is None, "no ceiling stood in: nothing to say"
    rooms = {r["room"]: r for r in c.get("/api/gateway/office/rooms", headers=HEADERS).json()["rooms"]}
    row = rooms[created["room"]]
    assert row["budget_hold"] is False, row
    assert row["budget_used"]["limit"] is None and row["budget_used"]["tokens_limit"] is None, row["budget_used"]

    # The contrast, the same create once an administrator set the token ceiling: the ceiling stands in for the
    # missing figure and the answer says so; the turn ceiling, still 0, stands in for nothing.
    r = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={"office.max_room_budget_tokens": 20_000_000})
    assert r.status_code == 200, r.text
    with_ceiling = _create(c, "no-budget-2", "Under a ceiling", HEADERS)
    assert with_ceiling["budget"]["tokens"] == 20_000_000 and with_ceiling["budget"]["turns"] is None, with_ceiling["budget"]
    assert "20,000,000 tokens" in (with_ceiling["budget"]["said"] or ""), with_ceiling["budget"]
    assert _Loopback.calls == [], "a room with no request makes no model call"
