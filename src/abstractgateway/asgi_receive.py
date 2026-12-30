"""ASGI `receive` callables that replay an already-read request body.

Why this module exists (R13.1, the 2026-10-04 21:23 watchdog incident): the
security middleware buffered a request body that arrived WITHOUT a
Content-Length (chunked — the console's /apps/code/ proxy streams bodies) and
handed the app a replay `receive` that, once the body was delivered, returned
``{"type": "http.request", "body": b"", "more_body": False}`` immediately on
every later call. Starlette's ``StreamingResponse`` listens for the client
leaving with ``while True: message = await receive()`` until it sees
``http.disconnect``. A receive that never suspends turns that loop into a
busy loop ON THE EVENT LOOP: the gateway stopped answering everything (health
included) until the watchdog killed it 30 s later.

The rule: after the replayed body, a receive must SUSPEND — hand over to the
real connection's receive (which waits and reports ``http.disconnect`` when
the client goes), or, for an internal sub-request with no client, wait
forever (the response's own task group cancels the wait when it finishes).

Every synthetic receive in the gateway is built here (a structural test keeps
it that way: ``tests/test_asgi_receive_never_spins.py``).
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, MutableMapping, Optional

Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]


def disconnect_tail(disconnected: "asyncio.Event") -> Receive:
    """A receive tail for after a replayed body: suspends until the real
    channel reported the client gone, then yields ``http.disconnect`` —
    repeatedly, the same answer a real server gives after a disconnect, so
    a late ``StreamingResponse`` listener never hangs."""

    async def receive() -> Message:
        await disconnected.wait()
        return {"type": "http.disconnect"}

    return receive


def bodyless_receive(disconnected: "asyncio.Event") -> Receive:
    """The handler's receive while a watcher owns the real channel: one
    empty ``http.request`` (what ASGI servers send for bodyless methods),
    then ``http.disconnect`` once the client is gone — after suspending on
    the event, never answering in a busy loop."""

    state: Dict[str, bool] = {"sent": False}

    async def receive() -> Message:
        if not state["sent"]:
            state["sent"] = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    return receive


def tee_arm_after_body(receive: Receive, disconnected: "asyncio.Event", arm: Callable[[], None]) -> Receive:
    """A Content-Length body: the handler owns the real channel and its
    flow control WHILE the body streams (an eager tee would buffer a 75MB
    upload in middleware memory). The moment the last body chunk passes
    through, ``arm()`` makes the watcher the channel's single reader — so
    a client that leaves after uploading is still seen — and any later
    handler poll (a ``StreamingResponse`` disconnect listener) suspends on
    the watcher's verdict instead: two concurrent readers of a server's
    receive() would race for its messages."""

    state: Dict[str, bool] = {"handed_over": False}

    async def rx() -> Message:
        if state["handed_over"]:
            await disconnected.wait()
            return {"type": "http.disconnect"}
        message = await receive()
        mtype = message.get("type")
        if mtype == "http.disconnect":
            state["handed_over"] = True
            disconnected.set()
            return message
        if mtype == "http.request" and not message.get("more_body", False):
            state["handed_over"] = True
            arm()
        return message

    return rx


def replay_body_receive(body: bytes, then: Optional[Receive] = None) -> Receive:
    """A receive that yields ``body`` once, then suspends.

    ``then``: the connection's own receive (a real request: later calls wait
    on it and see ``http.disconnect`` when the client leaves). ``None`` for an
    internal sub-request without a client: later calls wait until cancelled.
    """

    state: Dict[str, bool] = {"sent": False}
    idle: Dict[str, Optional[asyncio.Event]] = {"event": None}

    async def receive() -> Message:
        if not state["sent"]:
            state["sent"] = True
            return {"type": "http.request", "body": body or b"", "more_body": False}
        if then is not None:
            return await then()
        # No client behind this request: nothing more will ever arrive. Wait
        # (suspending the task, never spinning) until the caller cancels.
        event = idle["event"]
        if event is None:
            event = idle["event"] = asyncio.Event()
        await event.wait()
        return {"type": "http.disconnect"}  # pragma: no cover - the event is never set

    return receive
