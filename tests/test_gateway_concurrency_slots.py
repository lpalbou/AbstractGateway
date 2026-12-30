"""The concurrency limiter reclaims slots from gone clients (2026-12-30 incident).

Port of the two-mode reproduction gates built jointly with the code seat
(untracked/gateway-concurrency/: repro_slot_leak.py, repro_body_spin.py,
gates_extended.py), here as UNCONDITIONAL tests: they assert the FIXED
behavior only, so deleting the fix turns them red — no env toggle.

The incident: `GatewaySecurityMiddleware` released a slot only when the
wrapped handler returned. uvicorn never cancels an in-flight ASGI task on
client disconnect (receive() surfaces it only when polled), so a handler
parked on a starved pool held its slot forever after its client timed out:
64 stuck handlers = 429 on every route for 10+ hours. These tests drive the
real middleware as a plain ASGI callable, the same mechanics as uvicorn's.
"""

from __future__ import annotations

import asyncio
import json

from abstractgateway.security.gateway_security import (
    GatewayAuthPolicy,
    GatewaySecurityMiddleware,
    concurrency_snapshot,
    register_stream_route,
)

TOKEN_A = "test-token-a"
TOKEN_B = "test-token-b"


def _policy(**kw) -> GatewayAuthPolicy:
    base = dict(
        enabled=True,
        tokens=(TOKEN_A, TOKEN_B),
        max_concurrency=4,
        max_concurrency_per_credential=0,  # off unless the test is about it
        max_sse_connections=2,
    )
    base.update(kw)
    return GatewayAuthPolicy(**base)


def _scope(path: str, *, method: str = "GET", token: str = TOKEN_A, headers=()):
    return {
        "type": "http",
        "http_version": "1.1",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "method": method,
        "headers": [(b"authorization", f"Bearer {token}".encode()), *headers],
        "query_string": b"",
        "client": ("127.0.0.1", 40000),
        "server": ("127.0.0.1", 8080),
    }


def _drive(app, path, *, method="GET", token=TOKEN_A, disconnected=False, headers=()):
    """One request as a task; returns (task, statuses, bodies)."""
    statuses: list[int] = []
    bodies: list[bytes] = []

    async def receive():
        if disconnected:
            return {"type": "http.disconnect"}
        await asyncio.sleep(3600)

    async def send(message):
        if message.get("type") == "http.response.start":
            statuses.append(int(message.get("status") or 0))
        if message.get("type") == "http.response.body":
            bodies.append(bytes(message.get("body") or b""))

    task = asyncio.ensure_future(app(_scope(path, method=method, token=token, headers=headers), receive, send))
    return task, statuses, bodies


async def _cleanup(tasks):
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def _stuck_app(stuck: asyncio.Event):
    """Handlers park (the starved heavy pool) unless the path is the probe."""

    async def inner(scope, receive, send):
        path = scope.get("path", "")
        if path.endswith("/ping"):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b'{"ok":true}'})
            return
        await stuck.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"late"})

    return inner


def test_slots_reclaimed_when_disconnected_clients_fill_the_pool():
    """repro_slot_leak, fixed expectations: a pool full of DISCONNECTED
    clients' stuck handlers refuses nobody — the probe AND a plain API
    route both pass (a ping-only bypass cannot green the plain route)."""

    async def _run():
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy())
        held = [_drive(app, "/api/gateway/runs/anything", disconnected=True) for _ in range(4)]
        await asyncio.sleep(0.3)
        # The stuck requests must have been admitted (no early refusal),
        # else nothing was held and this test demonstrates nothing.
        early = [s[0] for _, s, _ in held if s]
        assert not early, f"stuck requests answered {early} before the semaphore — broken setup"

        ping_task, ping_status, _ = _drive(app, "/api/gateway/ping")
        plain_task, plain_status, _ = _drive(app, "/api/gateway/runs/ping")
        await asyncio.sleep(0.3)
        assert ping_status and ping_status[0] == 200, f"ping got {ping_status}"
        assert plain_status and plain_status[0] == 200, f"plain route got {plain_status} — slots not reclaimed"

        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([t for t, _, _ in held] + [ping_task, plain_task])

    asyncio.run(_run())


def test_buffering_loop_returns_on_first_disconnect():
    """repro_body_spin, fixed expectation: a client that hangs up mid
    chunked-POST aborts the body-buffering loop on the FIRST disconnect
    (on uvicorn, `continue` there is a synchronous event-loop spin)."""

    async def _run():
        reached = {"handler": False}

        async def inner(scope, receive, send):
            reached["handler"] = True

        app = GatewaySecurityMiddleware(inner, policy=_policy())
        polls = {"n": 0}

        async def receive():
            polls["n"] += 1
            if polls["n"] == 1:
                return {"type": "http.request", "body": b"{", "more_body": True}
            return {"type": "http.disconnect"}

        async def send(message):
            pass

        # No content-length: the chunked path that buffers via the loop.
        await asyncio.wait_for(app(_scope("/api/gateway/runs/start", method="POST"), receive, send), timeout=5)
        assert polls["n"] <= 3, f"the buffering loop polled a dead client {polls['n']} times"
        assert not reached["handler"], "a dead client's request reached the app"

    asyncio.run(_run())


def test_429_names_occupancy_and_ping_bypasses_a_genuinely_full_pool():
    """With the pool full of LIVE work, the extra request's 429 names the
    occupancy, and the authenticated ping still answers 200."""

    async def _run():
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy())
        held = [_drive(app, "/api/gateway/runs/busy") for _ in range(4)]
        await asyncio.sleep(0.2)

        extra_task, extra_status, extra_bodies = _drive(app, "/api/gateway/runs/extra")
        ping_task, ping_status, _ = _drive(app, "/api/gateway/ping")
        await asyncio.sleep(0.2)
        assert extra_status and extra_status[0] == 429, f"extra got {extra_status}"
        detail = json.loads(b"".join(extra_bodies).decode() or "{}").get("detail", "")
        assert "in flight" in detail, f"429 does not name the occupancy: {detail!r}"
        assert ping_status and ping_status[0] == 200, f"ping got {ping_status} under a full pool"

        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([t for t, _, _ in held] + [extra_task, ping_task])

    asyncio.run(_run())


def test_write_disconnect_releases_the_slot_and_drains_untorn():
    """A write whose client leaves is NOT cancelled (mass client timeouts
    must not become mass half-written state): it drains to completion —
    while its slot frees immediately for the next caller."""

    async def _run():
        finished = {"n": 0}
        proceed = asyncio.Event()

        async def inner(scope, receive, send):
            path = scope.get("path", "")
            if path.endswith("/ping"):
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"{}"})
                return
            # Read the (replayed) body, then do multi-step work.
            msg = await receive()
            assert msg.get("type") == "http.request"
            await proceed.wait()
            finished["n"] += 1
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"done"})

        app = GatewaySecurityMiddleware(inner, policy=_policy(max_concurrency=1))

        sent = {"n": 0}

        async def receive():
            sent["n"] += 1
            if sent["n"] == 1:
                return {"type": "http.request", "body": b"x", "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            pass

        # Chunked write (no content-length): the middleware buffers the body,
        # so the watcher owns the real channel and sees the disconnect.
        write_task = asyncio.ensure_future(app(_scope("/api/gateway/runs/start", method="POST"), receive, send))
        await asyncio.sleep(0.2)
        # The client is gone; the slot must already be free (pool size 1).
        ping_task, ping_status, _ = _drive(app, "/api/gateway/runs/ping")
        await asyncio.sleep(0.2)
        assert ping_status and ping_status[0] == 200, (
            f"next caller got {ping_status} — the draining write still holds the only slot"
        )
        assert finished["n"] == 0, "the write finished before we let it — test ordering broke"
        proceed.set()
        await asyncio.sleep(0.2)
        assert finished["n"] == 1, "the write was cancelled instead of draining"
        await _cleanup([write_task, ping_task])

    asyncio.run(_run())


def test_per_credential_cap_leaves_room_for_other_credentials():
    """Credential A floods to its cap and is refused BY NAME; credential B
    still passes — fairness is per credential, not per principal."""

    async def _run():
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(
            _stuck_app(stuck), policy=_policy(max_concurrency=8, max_concurrency_per_credential=2)
        )
        held = [_drive(app, "/api/gateway/runs/busy", token=TOKEN_A) for _ in range(2)]
        await asyncio.sleep(0.2)

        third_task, third_status, third_bodies = _drive(app, "/api/gateway/runs/busy", token=TOKEN_A)
        other_task, other_status, _ = _drive(app, "/api/gateway/runs/ping", token=TOKEN_B)
        await asyncio.sleep(0.2)
        assert third_status and third_status[0] == 429, f"credential A's 3rd got {third_status}"
        detail = json.loads(b"".join(third_bodies).decode() or "{}").get("detail", "")
        assert "credential" in detail, f"per-credential 429 does not say so: {detail!r}"
        assert other_status and other_status[0] == 200, f"credential B got {other_status}"

        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([t for t, _, _ in held] + [third_task, other_task])

    asyncio.run(_run())


def test_registered_stream_routes_use_the_stream_pool():
    """A route registered with register_stream_route holds a STREAM-pool
    slot: it still answers when the main pool is completely full."""

    async def _run():
        register_stream_route("/zz-test-held/stream")
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy())
        held = [_drive(app, "/api/gateway/runs/busy") for _ in range(4)]
        await asyncio.sleep(0.2)

        stream_task, stream_status, _ = _drive(app, "/api/gateway/zz-test-held/ping")
        await asyncio.sleep(0.2)
        # Sanity: an unregistered path refuses (the pool IS full)...
        assert stream_status and stream_status[0] == 429
        stream2_task, stream2_status, _ = _drive(app, "/api/gateway/zz-test-held/stream")
        await asyncio.sleep(0.2)
        # ...while the registered stream passes on its own pool. (The inner
        # app parks it like the others; the STREAM pool has free slots.)
        assert not stream2_status, f"stream request answered {stream2_status} early instead of running"

        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([t for t, _, _ in held] + [stream_task, stream2_task])

    asyncio.run(_run())


def test_capacity_never_inflates_after_disconnect_cycles():
    """asyncio.Semaphore.release() is unbounded: a double release would
    permanently RAISE the cap — the invisible mirror image of the leak.
    After many disconnect cycles the pool must hold exactly its size."""

    async def _run():
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy(max_concurrency=2))
        for _ in range(6):
            # Reads cancelled on disconnect + a chunked write drained.
            r1 = _drive(app, "/api/gateway/runs/r1", disconnected=True)
            r2 = _drive(app, "/api/gateway/runs/r2", disconnected=True)
            await asyncio.sleep(0.05)
            await _cleanup([r1[0], r2[0]])
        stuck.set()  # any drained writes finish
        await asyncio.sleep(0.1)
        stuck.clear()

        held = [_drive(app, "/api/gateway/runs/busy") for _ in range(2)]
        await asyncio.sleep(0.2)
        extra_task, extra_status, _ = _drive(app, "/api/gateway/runs/extra")
        await asyncio.sleep(0.2)
        assert extra_status and extra_status[0] == 429, (
            f"3rd request on a 2-slot pool got {extra_status} — capacity inflated by a double release"
        )
        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([t for t, _, _ in held] + [extra_task])

    asyncio.run(_run())


def test_health_snapshot_counts_held_and_draining_slots():
    """concurrency_snapshot (exported on /api/health, outside the
    middleware) moves when slots are taken and when a write drains."""

    async def _run():
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy())
        snap0 = concurrency_snapshot()
        assert snap0 is not None and snap0["used"] == 0 and snap0["max"] == 4

        held = [_drive(app, "/api/gateway/runs/busy") for _ in range(3)]
        await asyncio.sleep(0.2)
        snap1 = concurrency_snapshot()
        assert snap1["used"] == 3, snap1
        assert snap1["oldest_held_s"] >= 0.0

        stuck.set()
        await asyncio.sleep(0.2)
        snap2 = concurrency_snapshot()
        assert snap2["used"] == 0, snap2
        await _cleanup([t for t, _, _ in held])

    asyncio.run(_run())


def test_shutdown_keeps_the_get_drain_window():
    """At stop-begin EndStreamsOnShutdown synthesizes http.disconnect to
    every GET. Its documented contract: live streams end at once, every
    other request keeps the bounded drain window. The watcher must NOT
    cancel a not-yet-answering GET during a shutdown."""
    from abstractgateway import shutdown_drain

    async def _run():
        finished = {"n": 0}

        async def inner(scope, receive, send):
            await asyncio.sleep(0.2)  # still working at stop-begin
            finished["n"] += 1
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"done"})

        app = GatewaySecurityMiddleware(inner, policy=_policy())
        shutdown_drain.reset()
        try:
            task, statuses, _ = _drive(app, "/api/gateway/runs/report", disconnected=True)
            shutdown_drain.begin("test")
            await asyncio.wait_for(task, timeout=5)
            assert finished["n"] == 1, "the GET was cancelled at stop-begin instead of draining"
            assert statuses and statuses[0] == 200
        finally:
            shutdown_drain.reset()

    asyncio.run(_run())


def test_content_length_write_disconnect_frees_the_slot_after_body_read():
    """An ordinary JSON POST (Content-Length) whose handler has READ its
    body and then parked: the client leaving must free the slot — this was
    the incident's most common shape. (The tee hands the channel to the
    watcher once the last body chunk passes through; the handler drains.)"""

    async def _run():
        proceed = asyncio.Event()
        finished = {"n": 0}

        async def inner(scope, receive, send):
            path = scope.get("path", "")
            if path.endswith("/ping"):
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"{}"})
                return
            msg = await receive()
            assert msg.get("type") == "http.request"
            await proceed.wait()  # parked on the starved pool
            finished["n"] += 1
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"done"})

        app = GatewaySecurityMiddleware(inner, policy=_policy(max_concurrency=2))

        def _cl_post():
            sent = {"n": 0}

            async def receive():
                sent["n"] += 1
                if sent["n"] == 1:
                    return {"type": "http.request", "body": b"{}", "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                pass

            scope = _scope("/api/gateway/runs/start", method="POST",
                           headers=((b"content-length", b"2"),))
            return asyncio.ensure_future(app(scope, receive, send))

        posts = [_cl_post(), _cl_post()]
        await asyncio.sleep(0.3)
        ping_task, ping_status, _ = _drive(app, "/api/gateway/runs/ping")
        await asyncio.sleep(0.2)
        assert ping_status and ping_status[0] == 200, (
            f"probe got {ping_status} — disconnected Content-Length POSTs still hold every slot"
        )
        proceed.set()
        await asyncio.sleep(0.2)
        assert finished["n"] == 2, "the drained writes were cancelled instead of finishing"
        await _cleanup(posts + [ping_task])

    asyncio.run(_run())


def test_draining_write_survives_garbage_collection():
    """asyncio holds tasks weakly: the drain path must keep a STRONG
    reference, or a draining write awaiting request-local state is
    destroyed mid-write by the garbage collector — a silent torn write."""
    import gc

    async def _run():
        local_gate = {"event": None}
        finished = {"n": 0}

        async def inner(scope, receive, send):
            await receive()  # the replayed body
            # Request-local await state: nothing outside the task holds it.
            local_gate["event"] = asyncio.Event()
            await local_gate["event"].wait()
            finished["n"] += 1

        app = GatewaySecurityMiddleware(inner, policy=_policy(max_concurrency=1))
        sent = {"n": 0}

        async def receive():
            sent["n"] += 1
            if sent["n"] == 1:
                return {"type": "http.request", "body": b"x", "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            pass

        # Chunked write -> buffered body -> watcher owns the channel.
        write_task = asyncio.ensure_future(app(_scope("/api/gateway/runs/start", method="POST"), receive, send))
        await asyncio.sleep(0.2)
        assert write_task.done(), "the middleware should have returned (drain path)"
        gc.collect()
        await asyncio.sleep(0.1)
        assert local_gate["event"] is not None, "the handler never reached its await"
        local_gate["event"].set()
        await asyncio.sleep(0.1)
        assert finished["n"] == 1, (
            "the draining handler was garbage-collected mid-write (no strong reference held)"
        )

    asyncio.run(_run())


def test_stream_pool_429_describes_the_stream_pool():
    """A stream-pool-exhaustion 429 must describe the STREAM pool, not
    name the main pool's oldest holder (the diagnosis must not lie about
    which pool is full)."""

    async def _run():
        register_stream_route("/zz-test-full/stream")
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy(max_sse_connections=1))
        main_held = _drive(app, "/api/gateway/runs/secret-main-work")
        stream_held = _drive(app, "/api/gateway/zz-test-full/stream")
        await asyncio.sleep(0.2)

        extra_task, extra_status, extra_bodies = _drive(app, "/api/gateway/zz-test-full/stream")
        await asyncio.sleep(0.2)
        assert extra_status and extra_status[0] == 429, f"stream extra got {extra_status}"
        detail = json.loads(b"".join(extra_bodies).decode() or "{}").get("detail", "")
        assert "stream limit" in detail, f"stream 429 does not say stream: {detail!r}"
        assert "secret-main-work" not in detail, f"stream 429 names the MAIN pool's holder: {detail!r}"

        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([main_held[0], stream_held[0], extra_task])

    asyncio.run(_run())


def test_unauthenticated_429_is_aggregate_only():
    """Public auth paths (login, onboarding) reach the semaphore without a
    principal: their 429 must carry aggregate numbers only, never another
    request's method+path."""

    async def _run():
        stuck = asyncio.Event()
        app = GatewaySecurityMiddleware(_stuck_app(stuck), policy=_policy(max_concurrency=1))
        held = _drive(app, "/api/gateway/runs/secret-run-name")
        await asyncio.sleep(0.2)

        # An unauthenticated caller on a public auth path.
        statuses: list[int] = []
        bodies: list[bytes] = []

        async def receive():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def send(message):
            if message.get("type") == "http.response.start":
                statuses.append(int(message.get("status") or 0))
            if message.get("type") == "http.response.body":
                bodies.append(bytes(message.get("body") or b""))

        scope = _scope("/api/gateway/session/login", method="POST",
                       headers=((b"content-length", b"2"),))
        scope["headers"] = [(b"content-length", b"2")]  # no Authorization at all
        task = asyncio.ensure_future(app(scope, receive, send))
        await asyncio.sleep(0.2)
        assert statuses and statuses[0] == 429, f"login under a full pool got {statuses}"
        detail = json.loads(b"".join(bodies).decode() or "{}").get("detail", "")
        assert "secret-run-name" not in detail, f"unauthenticated 429 leaks a path: {detail!r}"
        assert "in flight" in detail, f"aggregate numbers missing: {detail!r}"

        stuck.set()
        await asyncio.sleep(0.1)
        await _cleanup([held[0], task])

    asyncio.run(_run())
