"""R13.1: a replayed request body never turns `receive()` into a busy loop.

Root cause of the 2026-10-04 watchdog incident: after the buffered body, the
security middleware's replay `receive` answered "empty body" forever without
suspending; StreamingResponse's disconnect listener spun on it on the event
loop. Every synthetic receive in the gateway is now built by
`asgi_receive.replay_body_receive`, which suspends after the body.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from abstractgateway.asgi_receive import replay_body_receive

pytestmark = pytest.mark.basic

SRC = Path(__file__).resolve().parents[1] / "src" / "abstractgateway"


def test_after_the_body_a_replay_hands_over_to_the_connection_receive() -> None:
    async def scenario() -> list:
        calls = []

        async def connection_receive():
            calls.append("connection")
            await asyncio.sleep(0.01)
            return {"type": "http.disconnect"}

        receive = replay_body_receive(b'{"text":"hi"}', then=connection_receive)
        first = await receive()
        second = await receive()
        return [first, second, calls]

    first, second, calls = asyncio.run(scenario())
    assert first == {"type": "http.request", "body": b'{"text":"hi"}', "more_body": False}
    assert second == {"type": "http.disconnect"}
    assert calls == ["connection"]


def test_without_a_client_the_replay_suspends_instead_of_answering_forever() -> None:
    async def scenario() -> bool:
        receive = replay_body_receive(b"")
        await receive()
        try:
            await asyncio.wait_for(receive(), timeout=0.2)
        except asyncio.TimeoutError:
            return True
        return False

    assert asyncio.run(scenario()) is True


def test_a_disconnect_listener_on_a_replay_lets_the_loop_run() -> None:
    """Starlette's listener loop (`while True: await receive()`) must yield to other tasks."""

    async def scenario() -> int:
        receive = replay_body_receive(b"body")
        ticks = 0

        async def listener():
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return

        async def other():
            nonlocal ticks
            for _ in range(5):
                await asyncio.sleep(0.01)
                ticks += 1

        task = asyncio.ensure_future(listener())
        await asyncio.wait_for(other(), timeout=2)
        task.cancel()
        return ticks

    assert asyncio.run(scenario()) == 5


def test_the_disconnect_watch_ends_on_a_channel_that_answers_without_suspending() -> None:
    """The middleware does not control the channel it is handed (a server's, a
    mounted app's, a test's): a receive that answers end-of-body forever must
    not turn the disconnect watch into a busy loop ON the event loop. After
    end-of-body a conforming channel may only deliver http.disconnect, so the
    second end-of-body ends the watch — with no verdict, because the client
    was never seen leaving."""

    async def scenario() -> tuple:
        from abstractgateway.security.gateway_security import _watch_disconnect

        calls = {"n": 0}

        async def receive():
            calls["n"] += 1
            return {"type": "http.request", "body": b"", "more_body": False}

        gone = asyncio.Event()
        await asyncio.wait_for(_watch_disconnect(receive, gone), timeout=2)
        return calls["n"], gone.is_set()

    n, verdict = asyncio.run(scenario())
    assert n == 2
    assert verdict is False


def test_a_request_on_a_non_suspending_channel_still_completes() -> None:
    """The 2027-01-01 suite hang: a GET driven by a hand-rolled receive that
    answers immediately on every call. The watcher armed on that channel spun
    on the event loop and the request never finished. It must complete."""

    from abstractgateway.security.gateway_security import (
        GatewayAuthPolicy,
        GatewaySecurityMiddleware,
    )

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    token = "operator-static-token-0123456789"
    mw = GatewaySecurityMiddleware(app, policy=GatewayAuthPolicy(enabled=True, tokens=(token,)))

    async def scenario() -> int:
        status: list = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg):
            if msg["type"] == "http.response.start":
                status.append(msg["status"])

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/gateway/runs",
            "raw_path": b"/api/gateway/runs",
            "query_string": b"",
            "headers": [(b"authorization", f"Bearer {token}".encode())],
            "client": ("10.0.0.9", 5555),
            "server": ("127.0.0.1", 8080),
            "scheme": "http",
            "root_path": "",
        }
        await asyncio.wait_for(mw(scope, receive, send), timeout=5)
        return status[0] if status else 0

    assert asyncio.run(scenario()) == 200


def test_the_watch_lets_the_loop_run_while_a_violating_channel_floods_chunks() -> None:
    """A non-suspending channel replaying `more_body: True` forever never
    triggers the second-end-of-body rule — the watch's per-message yield is
    the only thing keeping the loop alive. Delete the yield and the sibling
    task starves (this test goes red by hanging)."""

    async def scenario() -> int:
        from abstractgateway.security.gateway_security import _watch_disconnect

        async def receive():
            return {"type": "http.request", "body": b"x", "more_body": True}

        gone = asyncio.Event()
        watch = asyncio.ensure_future(_watch_disconnect(receive, gone))
        ticks = 0
        for _ in range(5):
            await asyncio.sleep(0.01)
            ticks += 1
        watch.cancel()
        return ticks

    assert asyncio.run(scenario()) == 5


def test_buffering_a_violating_chunked_writer_lets_the_loop_run() -> None:
    """The same class one screen above the watch: the chunked-write buffer
    loop. A channel that floods empty `more_body: True` messages without
    suspending never exceeds the size cap, so only the per-message yield
    keeps the loop alive while the middleware buffers."""

    from abstractgateway.security.gateway_security import (
        GatewayAuthPolicy,
        GatewaySecurityMiddleware,
    )

    async def app(scope, receive, send):
        raise AssertionError("the handler must not run: the body never completes")

    token = "operator-static-token-0123456789"
    mw = GatewaySecurityMiddleware(app, policy=GatewayAuthPolicy(enabled=True, tokens=(token,)))

    async def scenario() -> int:
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": True}

        async def send(msg):
            pass

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/gateway/runs/liveness/input",
            "raw_path": b"/api/gateway/runs/liveness/input",
            "query_string": b"",
            "headers": [
                (b"authorization", f"Bearer {token}".encode()),
                (b"transfer-encoding", b"chunked"),
            ],
            "client": ("10.0.0.9", 5556),
            "server": ("127.0.0.1", 8080),
            "scheme": "http",
            "root_path": "",
        }
        request = asyncio.ensure_future(mw(scope, receive, send))
        ticks = 0
        for _ in range(5):
            await asyncio.sleep(0.01)
            ticks += 1
        request.cancel()
        return ticks

    assert asyncio.run(scenario()) == 5


def test_no_other_module_builds_its_own_replay_receive() -> None:
    """The structural guard: a hand-rolled `{"more_body": False}` replay is how the hole came in."""
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name in {"asgi_receive.py", "console_islands.py"}:
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"[\"']more_body[\"']\s*:\s*False", text):
            offenders.append(str(path.relative_to(SRC)))
    assert offenders == [], f"use asgi_receive.replay_body_receive instead: {offenders}"
