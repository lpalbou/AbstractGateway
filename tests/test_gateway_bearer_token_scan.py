"""A bearer token's registry check runs off the event loop, with HEAD's answers for every caller.

The registry check of a bearer token (one PBKDF2-SHA256 of 260,000 iterations per account until the owner is
found) ran on the event loop: up to 1.2 s with nine accounts during which the gateway answered nothing. It now
runs in its own small thread pool (`GatewaySecurityMiddleware._authenticate_token_off_loop`). An independent
review of the first version found that a scan shared between requests could carry one caller's peer and scope
to another (a loopback-only tray token accepted from a remote address) and could hand a request that arrived
after an account was disabled the answer of a scan that started before. These tests pin the corrected shape:

- what depends on the caller (the ephemeral loopback rule, its peer and scope, the shared operator token)
  is decided on that caller's own request, in HEAD's order;
- only the pure registry scan (token against the account registry) runs in a thread and may be shared,
  and only between requests that present the same token and observed the same registry file;
- the scans run in their own pool (at most `AUTH_SCAN_WORKERS` at a time), never in the `light` pool.

Each scenario states the answer HEAD (f6c9ef56, the check on the loop) gives.
"""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from test_gateway_startup_answers import _bearer_mw
from timing import timing_budget

pytestmark = pytest.mark.basic


async def _call(mw: Any, token: str, *, client=("10.0.0.9", 5555), headers: Optional[List[tuple]] = None) -> int:
    status: List[int] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            status.append(msg["status"])

    hdrs = [(b"authorization", f"Bearer {token}".encode())] + list(headers or [])
    scope = {"type": "http", "method": "GET", "path": "/api/gateway/runs", "raw_path": b"/api/gateway/runs", "query_string": b"",
             "headers": hdrs, "client": client, "server": ("127.0.0.1", 8080), "scheme": "http", "root_path": ""}
    await mw(scope, receive, send)
    return status[0] if status else 0


def _mw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: List[Any], tokens=()):
    from abstractgateway.security.gateway_security import GatewayAuthPolicy, GatewaySecurityMiddleware

    mw = _bearer_mw(tmp_path, monkeypatch, seen)
    if tokens:
        mw = GatewaySecurityMiddleware(mw._app, policy=GatewayAuthPolicy(enabled=True, tokens=tuple(tokens), user_auth_enabled=True))
    return mw


@pytest.fixture()
def scan_pool():
    """A fresh scan pool per test (a test that blocks it must not leave it blocked)."""
    from abstractgateway.security import gateway_security as gs

    gs._auth_scan_executor = None
    yield gs
    pool, gs._auth_scan_executor = gs._auth_scan_executor, None
    if pool is not None:
        pool.shutdown(wait=False)


# ---------------------------------------------------------------- every caller class: HEAD's answer


OPERATOR = "operator-static-token-0123456789"


def _cases(gs: Any, reg: Any) -> Dict[str, Dict[str, Any]]:
    """{case: {token, client, headers, expect: (user_id, source) or None}} with HEAD's answers."""
    _, user_tok = reg.create_user(user_id="alice")
    rec_off, off_tok = reg.create_user(user_id="dora")
    tray = "tray-helper-token-" + "t" * 20
    term = "local-terminal-token-" + "l" * 20
    bound_ok = "terminal-for-alice-" + "a" * 20
    bound_off = "terminal-for-dora-" + "d" * 20
    gs.register_ephemeral_loopback_token(tray, label="desktop-tray")
    gs.register_ephemeral_loopback_token(term, label=gs.LOCAL_TERMINAL_LABEL, principal=reg.get_user("alice").to_principal())
    gs.register_ephemeral_loopback_token(bound_ok, label="launch-tui", principal=reg.get_user("alice").to_principal())
    gs.register_ephemeral_loopback_token(bound_off, label="launch-tui", principal=rec_off.to_principal())
    reg.update_user(user_id="dora", enabled=False)
    loop_ = ("127.0.0.1", 4000)
    remote = ("203.0.113.9", 4001)
    host = [(b"host", b"127.0.0.1:8080")]
    return {
        "tray token from this computer": dict(token=tray, client=loop_, expect=("admin", gs.TRAY_SOURCE)),
        "tray token from another address": dict(token=tray, client=remote, expect=None),
        "local terminal token, straight from this computer": dict(token=term, client=loop_, headers=host,
                                                                  expect=("alice", "loopback-ephemeral:" + gs.LOCAL_TERMINAL_LABEL)),
        "local terminal token through a proxy": dict(token=term, client=loop_, headers=host + [(b"x-forwarded-for", b"203.0.113.9")], expect=None),
        "local terminal token from another address": dict(token=term, client=remote, expect=None),
        "terminal opened for an active account": dict(token=bound_ok, client=loop_, expect=("alice", "loopback-ephemeral:launch-tui")),
        "terminal opened for a disabled account": dict(token=bound_off, client=loop_, expect=None),
        "an account's own token, from anywhere": dict(token=user_tok, client=remote, expect=("alice", "user-registry")),
        "a disabled account's token": dict(token=off_tok, client=remote, expect=None),
        "the operator's shared token": dict(token=OPERATOR, client=remote, expect=("admin", "legacy-token")),
        "an unknown token": dict(token="u" * 40, client=remote, expect=None),
    }


def test_every_caller_class_gets_head_s_answer_on_both_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    from abstractgateway.users import GatewayUserRegistry

    gs = scan_pool
    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen, tokens=(OPERATOR,))
    cases = _cases(gs, GatewayUserRegistry())
    try:
        for name, c in cases.items():
            scope = {"type": "http", "client": c["client"], "headers": c.get("headers") or []}
            for path in ("sync", "loop"):
                mw._auth_cache = {}  # each answer computed, not read from the cache
                if path == "sync":
                    got = mw._authenticate_token(c["token"], peer_ip=c["client"][0], scope=scope)
                else:
                    got = asyncio.run(mw._authenticate_token_off_loop(c["token"], peer_ip=c["client"][0], scope=scope))
                answer = None if got is None else (got.user_id, got.source)
                assert answer == c["expect"], (name, path, answer)
    finally:
        for c in cases.values():
            gs.revoke_ephemeral_loopback_token(c["token"])


def test_s1_a_mixed_burst_each_caller_gets_its_own_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen, tokens=(OPERATOR,))
    reg = GatewayUserRegistry()
    tok = {uid: reg.create_user(user_id=uid)[1] for uid in ("alice", "bob", "carol")}
    tok.update(bad="x" * 40, bad2="y" * 40, op=OPERATOR)
    order = ["alice", "bob", "bad", "carol", "alice", "op", "bob", "bad2", "carol", "alice"]

    async def scenario():
        return await asyncio.gather(*(_call(mw, tok[w], client=("10.0.0.%d" % (i + 1), 5000 + i)) for i, w in enumerate(order)))

    out = list(zip(order, asyncio.run(scenario())))
    assert [s for w, s in out if w.startswith("bad")] == [401, 401]
    assert all(s == 200 for w, s in out if not w.startswith("bad"))
    assert sorted(seen) == sorted(["alice"] * 3 + ["bob"] * 2 + ["carol"] * 2 + ["admin"])


def test_s2_a_request_after_a_disable_never_joins_a_scan_that_started_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any
) -> None:
    """HEAD: the request sent after the disable is refused (401). It must not join the scan in flight."""
    import abstractgateway.users as users_mod
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3"):
        reg.create_user(user_id=uid)
    _, token = reg.create_user(user_id="victim")
    real = users_mod.verify_gateway_token
    monkeypatch.setattr(users_mod, "verify_gateway_token", lambda t, h: (time.sleep(0.15), real(t, h))[1])

    async def scenario():
        first = asyncio.ensure_future(_call(mw, token))
        await asyncio.sleep(0.2)  # the first scan is under way
        reg.update_user(user_id="victim", enabled=False)
        second = await _call(mw, token, client=("10.0.0.77", 1))  # sent after the disable
        a = await first
        third = await _call(mw, token)
        return a, second, third

    first, second, third = asyncio.run(scenario())
    assert second == 401, "a request after the disable is refused, as on HEAD"
    assert third == 401
    assert first in (200, 401), "sent before the disable: either answer is a correct order"


def test_s3_a_loopback_only_token_is_never_accepted_from_another_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any
) -> None:
    """A loopback caller's token goes to the registry scan (not registered yet); it is registered while the
    scan is queued; a remote caller presents it. HEAD: 401 for both (the remote one is never the operator)."""
    from abstractgateway.users import GatewayUserRegistry

    gs = scan_pool
    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    GatewayUserRegistry().create_user(user_id="someone")
    token = "tray-helper-token-" + "z" * 30
    from abstractgateway import work_pools

    gate = threading.Event()
    # Every thread that could run the scan is busy, so the scans queue (the scan pool; the `light`
    # pool too, where the first version of this change ran them, so the test shows the bug there).
    work_pools.configure_pools(light=1)
    work_pools.get_pool("light").submit(gate.wait, 10)
    if hasattr(gs, "_auth_scan_pool"):
        pool = gs._auth_scan_pool(mw.AUTH_SCAN_WORKERS)
        for _ in range(mw.AUTH_SCAN_WORKERS):
            pool.submit(gate.wait, 10)

    async def scenario():
        local = asyncio.ensure_future(_call(mw, token, client=("127.0.0.1", 4000)))
        await asyncio.sleep(0.1)
        gs.register_ephemeral_loopback_token(token, label="desktop-tray")
        remote = asyncio.ensure_future(_call(mw, token, client=("203.0.113.9", 4001)))
        await asyncio.sleep(0.1)
        gate.set()
        return await local, await remote

    try:
        local, remote = asyncio.run(scenario())
        alone = asyncio.run(_call(mw, token, client=("203.0.113.9", 4002)))
        again_local = asyncio.run(_call(mw, token, client=("127.0.0.1", 4003)))
    finally:
        gate.set()
        gs.revoke_ephemeral_loopback_token(token)
        work_pools.configure_pools(light=work_pools.DEFAULT_SIZES["light"])
    assert local == 401, "not registered when it arrived (HEAD decides at arrival too)"
    assert remote == 401 and alone == 401, "never the operator from another address"
    assert again_local == 200
    assert seen == ["admin"], seen


def test_s4_a_failing_registry_read_refuses_and_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any
) -> None:
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    _, token = reg.create_user(user_id="laurent")
    real = GatewayUserRegistry.authenticate
    boom = {"on": True}

    def authenticate(self, tok):
        if boom["on"]:
            raise RuntimeError("registry unreadable")
        return real(self, tok)

    monkeypatch.setattr(GatewayUserRegistry, "authenticate", authenticate)

    async def scenario():
        refused = await asyncio.gather(_call(mw, token), _call(mw, token))
        left = len(getattr(mw, "_auth_inflight", {}))
        boom["on"] = False
        return refused, left, await _call(mw, token)

    refused, left, after = asyncio.run(scenario())
    assert refused == [401, 401], "an unreadable registry refuses (HEAD logged and refused too)"
    assert left == 0 and after == 200


def test_s5_the_first_waiter_going_away_does_not_cancel_the_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    import abstractgateway.users as users_mod
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    _, token = GatewayUserRegistry().create_user(user_id="laurent")
    real = users_mod.verify_gateway_token
    monkeypatch.setattr(users_mod, "verify_gateway_token", lambda t, h: (time.sleep(0.3), real(t, h))[1])

    async def scenario():
        first = asyncio.ensure_future(_call(mw, token))
        await asyncio.sleep(0.05)
        second = asyncio.ensure_future(_call(mw, token))
        await asyncio.sleep(0.05)
        first.cancel()
        st = await second
        await asyncio.sleep(0.05)
        return st, len(getattr(mw, "_auth_inflight", {}))

    st, left = asyncio.run(scenario())
    assert st == 200 and left == 0, "the scan finishes for the second caller; a finished scan leaves the map"


def test_s6_a_flood_of_unknown_tokens_stays_in_its_own_small_pool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    """Distinct bad tokens each scan every account. They run at most AUTH_SCAN_WORKERS at a time, on the scan
    pool's own threads: the `light` pool and the loop keep serving, and a cached token answers at once."""
    import abstractgateway.users as users_mod
    from abstractgateway import work_pools
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    for i in range(4):
        reg.create_user(user_id=f"u{i}")
    _, good = reg.create_user(user_id="laurent")
    assert asyncio.run(_call(mw, good)) == 200  # cached from now on
    real = users_mod.verify_gateway_token
    lock = threading.Lock()
    state = {"now": 0, "max": 0, "threads": set()}

    def counted(t, h):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
            state["threads"].add(threading.current_thread().name.split("_")[0])
        try:
            time.sleep(0.02)
            return real(t, h)
        finally:
            with lock:
                state["now"] -= 1

    monkeypatch.setattr(users_mod, "verify_gateway_token", counted)

    async def scenario():
        flood = [asyncio.ensure_future(_call(mw, f"bad-{i}-" + "x" * 30, client=("198.51.100.%d" % (i + 1), 1))) for i in range(12)]
        await asyncio.sleep(0.05)
        t = time.perf_counter()
        cached = await _call(mw, good)
        cached_s = time.perf_counter() - t
        t = time.perf_counter()
        await work_pools.off_loop("light", lambda: 1)
        light_s = time.perf_counter() - t
        pending = sum(1 for f in flood if not f.done())
        statuses = await asyncio.gather(*flood)
        return cached, cached_s, light_s, pending, sorted(set(statuses))

    cached, cached_s, light_s, pending, statuses = asyncio.run(scenario())
    assert statuses == [401] and cached == 200
    assert pending > 0, "the flood was still being checked while the light pool and the cached token answered"
    assert state["max"] <= mw.AUTH_SCAN_WORKERS, state
    assert state["threads"] == {"gw-auth-scan"}, state["threads"]
    timing_budget(cached_s, 0.1, "cached valid token during a flood")
    timing_budget(light_s, 0.1, "light pool work during a flood")


def test_the_loop_keeps_answering_and_one_scan_serves_a_burst(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    import abstractgateway.users as users_mod
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3"):
        reg.create_user(user_id=uid)
    _, token = reg.create_user(user_id="laurent")
    real = users_mod.verify_gateway_token
    threads: List[str] = []
    calls: List[str] = []

    def slow(tok, h):
        threads.append(threading.current_thread().name)
        calls.append(h)
        time.sleep(0.05)
        return real(tok, h)

    monkeypatch.setattr(users_mod, "verify_gateway_token", slow)

    async def scenario():
        loop_thread = threading.current_thread().name
        ticks: List[float] = []

        async def ticker():
            for _ in range(15):
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.01)

        tick = asyncio.ensure_future(ticker())
        statuses = await asyncio.gather(*(_call(mw, token) for _ in range(5)))
        await tick
        return loop_thread, statuses, max(b - a for a, b in zip(ticks, ticks[1:]))

    loop_thread, statuses, worst = asyncio.run(scenario())
    assert statuses == [200] * 5 and seen == ["laurent"] * 5
    assert threads and loop_thread not in threads
    assert len(calls) <= len(reg.list_users()), "five requests, one scan"
    timing_budget(worst, 0.15, "loop gap while a token is checked")


def test_s2b_a_request_after_a_disable_never_joins_a_scan_that_already_read_the_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any
) -> None:
    """The window S2 does not reach: the scan has read the registry (before the disable) and is about to
    hand its answer back; a request sent after the disable must start its own scan (the in-flight key
    carries the registry identity each request observed), so it is refused as on HEAD."""
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    _, token = reg.create_user(user_id="victim")
    real_scan = type(mw)._token_registry_scan
    read = threading.Event()
    release = threading.Event()

    def scan_then_wait(self, tok):
        out = real_scan(self, tok)
        if not read.is_set():
            read.set()
            release.wait(5)  # the answer was read; it has not reached the loop yet
        return out

    monkeypatch.setattr(type(mw), "_token_registry_scan", scan_then_wait)

    async def scenario():
        first = asyncio.ensure_future(_call(mw, token))
        while not read.is_set():
            await asyncio.sleep(0.01)
        reg.update_user(user_id="victim", enabled=False)
        second = asyncio.ensure_future(_call(mw, token, client=("10.0.0.77", 1)))
        await asyncio.sleep(0.1)
        release.set()
        return await first, await second

    first, second = asyncio.run(scenario())
    assert second == 401, "sent after the disable: its own scan, refused"
    assert first == 200, "sent and read before the disable"


def test_s2c_the_request_in_flight_at_the_disable_is_refused_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    """The scan reads the registry, then verifies (seconds with many accounts). The account is disabled
    meanwhile: the scan sees the registry file changed under it, reads it again, and refuses. (HEAD, which
    decided at arrival, answered 200 to that request; a stricter answer, never a more permissive one.)"""
    import abstractgateway.users as users_mod
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3"):
        reg.create_user(user_id=uid)
    _, token = reg.create_user(user_id="victim")
    real = users_mod.verify_gateway_token
    monkeypatch.setattr(users_mod, "verify_gateway_token", lambda t, h: (time.sleep(0.15), real(t, h))[1])

    async def scenario():
        first = asyncio.ensure_future(_call(mw, token))
        await asyncio.sleep(0.2)  # the scan has read the registry and is verifying
        reg.update_user(user_id="victim", enabled=False)
        return await first

    assert asyncio.run(scenario()) == 401
    assert seen == []


def test_the_registry_is_asked_before_the_operator_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any) -> None:
    """HEAD's order: an account's token is that account even if the same string is also the shared operator
    token (registry first, then the operator token)."""
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen, tokens=(OPERATOR,))
    GatewayUserRegistry().create_user(user_id="alice", token=OPERATOR)
    for path in ("sync", "loop"):
        mw._auth_cache = {}
        got = (mw._authenticate_token(OPERATOR, peer_ip="10.0.0.9", scope={"type": "http", "client": ("10.0.0.9", 1), "headers": []})
               if path == "sync" else asyncio.run(mw._authenticate_token_off_loop(OPERATOR, peer_ip="10.0.0.9", scope={})))
        assert (got.user_id, got.source) == ("alice", "user-registry"), path


def test_an_answer_read_after_a_registry_change_is_cached_under_what_it_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any
) -> None:
    """Another account changes while a token is checked: the scan reads the registry again and its answer
    is cached under the registry it read, so the next request is answered from the cache (no new scan)."""
    import abstractgateway.users as users_mod
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    reg.create_user(user_id="u1")
    _, token = reg.create_user(user_id="laurent")
    real = users_mod.verify_gateway_token
    calls: List[int] = []
    changed = threading.Event()

    def verify(t, h):
        calls.append(1)
        if not changed.is_set():
            changed.set()
            reg.update_user(user_id="u1", email="u1@example.org")  # the file changes during this scan
        return real(t, h)

    monkeypatch.setattr(users_mod, "verify_gateway_token", verify)
    assert asyncio.run(_call(mw, token)) == 200
    del calls[:]
    assert asyncio.run(_call(mw, token)) == 200
    assert calls == [], "answered from the cache"


def test_stopping_the_pools_cancels_queued_scans_and_joins_the_scan_threads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scan_pool: Any
) -> None:
    """`work_pools.shutdown_all` stops the scan pool with the others: queued scans are cancelled (a request
    still waiting for one is answered 503 with Retry-After, never left to hang the exit), the threads end
    within the same bound, and the next use starts a new pool."""
    import abstractgateway.users as users_mod
    from abstractgateway import work_pools
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    _, good = reg.create_user(user_id="laurent")
    real = users_mod.verify_gateway_token
    monkeypatch.setattr(users_mod, "verify_gateway_token", lambda t, h: (time.sleep(0.2), real(t, h))[1])

    async def scenario():
        queued = [asyncio.ensure_future(_call(mw, f"bad-{i}-" + "x" * 30, client=("198.51.100.%d" % (i + 1), 1))) for i in range(30)]
        await asyncio.sleep(0.1)
        threads = [t for t in threading.enumerate() if t.name.startswith("gw-auth-scan")]
        t0 = time.monotonic()
        await asyncio.get_running_loop().run_in_executor(None, lambda: work_pools.shutdown_all(timeout_s=2.0))
        took = time.monotonic() - t0
        statuses = await asyncio.gather(*queued)
        return threads, took, statuses

    threads, took, statuses = asyncio.run(scenario())
    assert threads, "scans were running"
    assert took < 3.0, took
    assert not any(t.is_alive() for t in threads), "joined within the bound"
    assert statuses.count(503) >= 20 and set(statuses) <= {401, 503}, statuses
    # The next request gets a new pool.
    assert asyncio.run(_call(mw, good)) == 200
