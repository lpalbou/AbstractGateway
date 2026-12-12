"""What a client needs to start a turn, right after a restart (operator report 2026-12-12: "Could not send
this message: Choose a workflow first." after an update; the gateway "should be much faster to provide the
information for the client to start").

Measured on a scratch gateway (nine accounts, 280 workflow files, 26,000 runs): the operator's workflows,
tools and settings answered 10.3 s after the process started, another account's 12.2 s. Four causes are
covered here:

1. The run index scan (1.3-1.6 s at 15,600 runs) ran inside the runtime build: it now runs beside it
   (`stores.warm_json_run_store_in_background`).
2. `GET /discovery/capabilities` imported lancedb on its first read (2.1 s of 2.3 s): the capability answer
   now checks the package without importing it (`memory_store.memory_backend_unavailable_reason(...,
   import_check=False)`); a failed real import (opening a store) is remembered and reported.
3. The boot's eager rehydration builds every account's runtime one after the other under the same lock as a
   person's own build, a lock that promises no order: it now lets a person's build go first, and waits for a
   run index warm in progress (`service._yield_to_demand_builds`).
4. `GET /me` says whether the person's runtime is ready (`runtime`), so a client can tell "not ready yet"
   from "ready, and no workflow".
(The compile verdicts kept across restarts are in test_gateway_runtime_build_after_restart.py.)
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest

pytestmark = pytest.mark.basic


# ---------------------------------------------------------------- 1. the run index is warmed beside the build


def test_the_run_index_is_warmed_on_its_own_thread_and_answers_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractruntime import JsonFileRunStore
    from abstractruntime.core.models import RunState, RunStatus

    from abstractgateway.stores import build_file_stores, run_store_warms_in_progress, wait_for_run_store_warms
    from abstractgateway.stores import warm_json_run_store_in_background

    plane = tmp_path / "plane"
    seed = JsonFileRunStore(plane)
    for i in range(30):
        seed.save(RunState(run_id=f"r{i}", workflow_id="w", status=RunStatus.COMPLETED, current_node="end",
                           session_id=f"s{i % 3}", parent_run_id=("r0" if i % 5 == 1 else None)))

    gate = threading.Event()
    threads: List[str] = []
    real = JsonFileRunStore.warm_session_index

    def slow_warm(self):
        threads.append(threading.current_thread().name)
        gate.wait(10)
        return real(self)

    monkeypatch.setattr(JsonFileRunStore, "warm_session_index", slow_warm)
    stores = build_file_stores(base_dir=plane)
    t0 = time.monotonic()
    warm_json_run_store_in_background(stores)
    assert time.monotonic() - t0 < 1.0, "the caller (a service build) does not wait for the scan"
    assert run_store_warms_in_progress() == 1
    # A listing that arrives before the warm is done builds what it needs itself: same answer.
    inner = stores.run_store.inner
    early = sorted(r.run_id for r in inner.list_children(parent_run_id="r0"))
    gate.set()
    assert wait_for_run_store_warms(timeout_s=10.0) and run_store_warms_in_progress() == 0
    assert threads == ["run-store-warm"]
    assert early == sorted(r.run_id for r in inner.list_children(parent_run_id="r0")) == ["r1", "r11", "r16", "r21", "r26", "r6"]


def test_a_service_build_starts_the_warm_and_does_not_run_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`create_default_gateway_service` no longer scans the runs on the building thread."""
    from abstractruntime import JsonFileRunStore

    import abstractgateway.service as svc_mod
    from abstractgateway.config import GatewayHostConfig
    from abstractgateway.stores import wait_for_run_store_warms

    monkeypatch.setenv("ABSTRACTGATEWAY_RUNNER", "0")
    seen: List[str] = []
    monkeypatch.setattr(JsonFileRunStore, "warm_session_index", lambda self: seen.append(threading.current_thread().name))
    svc = svc_mod.create_default_gateway_service(config=GatewayHostConfig.from_env())
    try:
        assert wait_for_run_store_warms(timeout_s=30.0)
        assert seen == ["run-store-warm"]
    finally:
        svc_mod._stop_gateway_service_instance(svc)


# ---------------------------------------------------------------- 2. the capability answer never imports lancedb


@pytest.fixture()
def lancedb_state(monkeypatch: pytest.MonkeyPatch):
    from abstractgateway import memory_store

    monkeypatch.setattr(memory_store, "_lancedb_import_error", None)
    return SimpleNamespace(mod=memory_store)


def test_the_capability_check_does_not_import_lancedb(lancedb_state, monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins
    import importlib.util
    import sys

    ms = lancedb_state.mod
    monkeypatch.delitem(sys.modules, "lancedb", raising=False)
    imported: List[str] = []
    real_import = builtins.__import__

    def spy(name, *a, **k):
        if name == "lancedb":
            imported.append(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", spy)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: object() if name == "lancedb" else None)
    assert ms.memory_backend_unavailable_reason("lancedb", import_check=False) is None
    assert imported == [], "installed: available, without importing it (nor starting anything that does)"

    # Not installed: said at once.
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None)
    reason = ms.memory_backend_unavailable_reason("lancedb", import_check=False)
    assert reason and "requires the `lancedb` package" in reason and "No module named 'lancedb'" in reason
    assert imported == []


def test_a_failed_import_is_reported_by_the_capability_check(lancedb_state, monkeypatch: pytest.MonkeyPatch) -> None:
    """Opening a store imports lancedb for real (`import_check=True`, `_memory_store_class`); a broken install
    fails there with its reason, and from then on the capability answer says so too. A later import that
    succeeds (the package repaired) clears it."""
    import builtins
    import importlib.util

    ms = lancedb_state.mod
    real_import = builtins.__import__
    broken = {"on": True}

    def maybe_refuse(name, *a, **k):
        if name == "lancedb" and broken["on"]:
            raise ImportError("libarrow missing")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", maybe_refuse)
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: object() if name == "lancedb" else None)
    assert ms.memory_backend_unavailable_reason("lancedb", import_check=False) is None, "nothing known yet"
    reason = ms.memory_backend_unavailable_reason("lancedb")
    assert reason and "libarrow missing" in reason
    assert ms.memory_backend_unavailable_reason("lancedb", import_check=False) == reason

    broken["on"] = False
    pytest.importorskip("lancedb")
    assert ms.memory_backend_unavailable_reason("lancedb") is None
    assert ms.memory_backend_unavailable_reason("lancedb", import_check=False) is None


def test_the_capability_answer_uses_the_check_without_import(monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.routes import gateway as routes

    calls: List[Any] = []

    def check(backend, **kw):
        calls.append(kw)
        return None

    monkeypatch.setattr(routes, "memory_backend_unavailable_reason", check)
    routes._memory_contract_descriptor({"abstractmemory": {"installed": True}})
    assert calls == [{"import_check": False}]


# ---------------------------------------------------------------- 3. a person's build goes before the boot sweep


@pytest.fixture()
def demand_state(monkeypatch: pytest.MonkeyPatch):
    import abstractgateway.service as svc_mod

    monkeypatch.setattr(svc_mod, "_demand_builds", 0)
    svc_mod._rehydrate_shutdown.clear()
    yield svc_mod
    svc_mod._rehydrate_shutdown.clear()


def test_a_request_build_is_counted_and_a_sweep_build_is_not(demand_state, monkeypatch: pytest.MonkeyPatch) -> None:
    svc_mod = demand_state
    from abstractgateway.security.principal import GatewayPrincipal

    seen: List[int] = []
    monkeypatch.setattr(svc_mod, "_build_principal_service_locked", lambda p: seen.append(svc_mod._demand_builds) or "svc")
    p = GatewayPrincipal(user_id="laurent", roles=("user",), runtime_id="laurent")
    assert svc_mod._build_principal_service(p) == "svc"
    sweep = threading.Thread(target=lambda: svc_mod._build_principal_service(p), name="gateway-eager-rehydrate")
    monkeypatch.setattr(svc_mod, "_rehydrate_thread", sweep)
    sweep.start()
    sweep.join(5)
    assert seen == [1, 0], "a person's build counts while it waits and runs; the sweep's own does not"
    assert svc_mod._demand_builds == 0


def test_the_sweep_waits_for_a_person_s_build_and_for_a_run_index_warm(demand_state, monkeypatch: pytest.MonkeyPatch) -> None:
    svc_mod = demand_state
    from abstractgateway import stores

    monkeypatch.setattr(svc_mod, "_demand_builds", 1)
    released = threading.Event()

    def release() -> None:
        time.sleep(0.3)
        svc_mod._demand_builds = 0
        released.set()

    threading.Thread(target=release, daemon=True).start()
    t0 = time.monotonic()
    svc_mod._yield_to_demand_builds(max_s=10)
    assert released.is_set() and time.monotonic() - t0 >= 0.25

    # A warm in progress holds it too; the wait is bounded and stops at shutdown.
    monkeypatch.setattr(stores, "run_store_warms_in_progress", lambda: 1)
    t0 = time.monotonic()
    svc_mod._yield_to_demand_builds(max_s=0.2)
    assert 0.15 <= time.monotonic() - t0 < 2.0
    svc_mod._rehydrate_shutdown.set()
    t0 = time.monotonic()
    svc_mod._yield_to_demand_builds(max_s=10)
    assert time.monotonic() - t0 < 0.5


def test_the_sweep_builds_a_waiting_person_s_runtime_first(demand_state, monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end on the real sweep: while a person's build waits for the lock the sweep holds, the sweep
    finishes its current account and then lets the person's build run before its next account. (The lock's
    wake-up often gives this order by itself; the yield makes it certain. The two tests above check the
    mechanism; this one checks that the sweep and a person's build never deadlock.)"""
    svc_mod = demand_state
    from abstractgateway.security.principal import GatewayPrincipal
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3"):
        reg.create_user(user_id=uid, roles=["user"])
    monkeypatch.setattr(svc_mod, "_principal_runtime_dir_exists", lambda p: True)
    order: List[str] = []
    first_started = threading.Event()

    def fake_create(*, config: Any = None, **_kw: Any) -> Any:
        rid = str(config.runtime_id)
        order.append(rid)
        if rid == "u1":
            first_started.set()
            time.sleep(0.4)  # the person asks while the sweep builds u1
        return SimpleNamespace(config=SimpleNamespace(runner_enabled=False, data_dir=config.data_dir), runner=None)

    monkeypatch.setattr(svc_mod, "create_default_gateway_service", fake_create)
    with svc_mod._service_lock:
        saved = dict(svc_mod._services_by_principal)
        svc_mod._services_by_principal.clear()
    try:
        sweep = threading.Thread(target=svc_mod._eager_rehydrate_principal_runners, name="gateway-eager-rehydrate")
        monkeypatch.setattr(svc_mod, "_rehydrate_thread", sweep)
        sweep.start()
        assert first_started.wait(5)
        person = GatewayPrincipal(user_id="u3", roles=("user",), runtime_id="u3")
        threading.Thread(target=lambda: svc_mod._build_principal_service(person), name="gw-service-build").start()
        sweep.join(10)
        assert order == ["u1", "u3", "u2"], order
    finally:
        with svc_mod._service_lock:
            svc_mod._services_by_principal.clear()
            svc_mod._services_by_principal.update(saved)


# ---------------------------------------------------------------- 4. GET /me says whether the runtime is ready


def test_caller_runtime_state(monkeypatch: pytest.MonkeyPatch) -> None:
    import concurrent.futures as cf

    import abstractgateway.service as svc_mod

    monkeypatch.setattr(svc_mod, "_boot_state", "starting")
    assert svc_mod.caller_runtime_state() == {"ready": False, "state": "gateway_starting"}
    monkeypatch.setattr(svc_mod, "_boot_state", "failed")
    monkeypatch.setattr(svc_mod, "_boot_error", "RuntimeError: x")
    assert svc_mod.caller_runtime_state() == {"ready": False, "state": "failed", "error": "RuntimeError: x"}

    monkeypatch.setattr(svc_mod, "_boot_state", "ready")
    monkeypatch.setattr(svc_mod, "_resolved_service_target", lambda: ("default:laurent", None, None))
    assert svc_mod.caller_runtime_state() == {"ready": False, "state": "not_built"}
    fut: "cf.Future[Any]" = cf.Future()
    monkeypatch.setitem(svc_mod._build_futures, "default:laurent", fut)
    assert svc_mod.caller_runtime_state() == {"ready": False, "state": "building"}
    fut.set_result(None)
    svc_mod._creating_keys.add("default:laurent")
    try:
        assert svc_mod.caller_runtime_state() == {"ready": False, "state": "building"}, "a build by the boot sweep"
    finally:
        svc_mod._creating_keys.discard("default:laurent")
    monkeypatch.setattr(svc_mod, "_resolved_service_target", lambda: ("default:laurent", object(), None))
    assert svc_mod.caller_runtime_state() == {"ready": True, "state": "ready"}


# ---------------------------------------------------------------- 5. a bearer token's registry scan runs off the loop


def _bearer_mw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: List[Any]):
    from abstractgateway.security.gateway_security import GatewayAuthPolicy, GatewaySecurityMiddleware

    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")

    async def app(scope, receive, send):
        from abstractgateway.security.principal import current_gateway_principal

        p = current_gateway_principal()
        seen.append(getattr(p, "user_id", None))
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})

    return GatewaySecurityMiddleware(app, policy=GatewayAuthPolicy(enabled=True, tokens=(), user_auth_enabled=True))


async def _call(mw: Any, token: str) -> int:
    status: List[int] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        if msg["type"] == "http.response.start":
            status.append(msg["status"])

    scope = {"type": "http", "method": "GET", "path": "/api/gateway/runs", "raw_path": b"/api/gateway/runs", "query_string": b"",
             "headers": [(b"authorization", f"Bearer {token}".encode())], "client": ("10.0.0.9", 5555),
             "server": ("127.0.0.1", 8080), "scheme": "http", "root_path": ""}
    await mw(scope, receive, send)
    return status[0] if status else 0


def test_the_bearer_token_scan_runs_off_the_loop_and_the_loop_keeps_answering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import abstractgateway.users as users_mod
    from abstractgateway.users import GatewayUserRegistry

    seen: List[Any] = []
    mw = _bearer_mw(tmp_path, monkeypatch, seen)
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3"):
        reg.create_user(user_id=uid)
    _, token = reg.create_user(user_id="laurent")
    real_verify = users_mod.verify_gateway_token
    threads: List[str] = []
    calls: List[str] = []

    def slow_verify(tok, token_hash):
        threads.append(threading.current_thread().name)
        calls.append(token_hash)
        time.sleep(0.05)  # stands for PBKDF2's 0.12 s per account
        return real_verify(tok, token_hash)

    monkeypatch.setattr(users_mod, "verify_gateway_token", slow_verify)

    async def scenario():
        loop_thread = threading.current_thread().name
        ticks: List[float] = []

        async def ticker():
            for _ in range(15):
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.01)

        tick = asyncio.ensure_future(ticker())
        # Five requests with the same token at once (a terminal app after a restart), and a wrong token.
        statuses = await asyncio.gather(*(_call(mw, token) for _ in range(5)), _call(mw, "not-a-token-" + "x" * 30))
        await tick
        gaps = [b - a for a, b in zip(ticks, ticks[1:])]
        return loop_thread, statuses, max(gaps)

    loop_thread, statuses, worst_gap = asyncio.run(scenario())
    assert statuses[:5] == [200] * 5 and statuses[5] == 401
    assert seen == ["laurent"] * 5
    assert threads and loop_thread not in threads, "PBKDF2 never runs on the event loop thread"
    # One scan for the five requests (4 records then laurent's = up to 4 accounts checked), one for the wrong token.
    records = len(reg.list_users())
    assert len(calls) <= 2 * records, calls
    assert worst_gap < 0.15, f"the loop stalled {worst_gap:.3f} s"

    # Cached now: no scan at all, answered on the loop.
    del threads[:], calls[:]
    assert asyncio.run(_call(mw, token)) == 200
    assert calls == []


# ---------------------------------------------------------------- 6. the person waiting goes before the gateway's own builds


def test_a_system_build_waits_for_a_waiting_request(demand_state, monkeypatch: pytest.MonkeyPatch) -> None:
    """The model policy apply at boot builds the default runtime (`kept_models`, `service.system_build`):
    while a request waits in the pre-warm middleware (here: counted by hand), it does not take the lock."""
    svc_mod = demand_state
    from abstractgateway.security.principal import GatewayPrincipal

    monkeypatch.setattr(svc_mod, "_waiting_requests", 0)
    order: List[str] = []
    monkeypatch.setattr(svc_mod, "_build_principal_service_locked", lambda p: order.append(p.user_id) or "svc")
    admin = GatewayPrincipal(user_id="admin", roles=("admin",), runtime_id="default")
    svc_mod._waiting_request(+1)

    def system() -> None:
        with svc_mod.system_build():
            svc_mod._build_principal_service(admin)

    t = threading.Thread(target=system)
    t.start()
    time.sleep(0.2)
    assert order == [], "the gateway's own build waits while a person waits"
    order.append("person")
    svc_mod._waiting_request(-1)
    t.join(5)
    assert order == ["person", "admin"]
    assert svc_mod._waiting_requests == 0


def test_the_middleware_counts_a_request_waiting_for_its_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import abstractgateway.service as svc_mod

    monkeypatch.setattr(svc_mod, "_waiting_requests", 0)
    monkeypatch.setattr(svc_mod, "_boot_state", "ready")
    monkeypatch.setattr(svc_mod, "_resolved_service_target", lambda: ("k", None, None))
    seen: List[int] = []

    async def slow_ensure():
        seen.append(svc_mod._waiting_requests)
        return None

    monkeypatch.setattr(svc_mod, "ensure_gateway_service", slow_ensure)

    async def app(scope, receive, send):
        seen.append(svc_mod._waiting_requests)

    mw = svc_mod.ServicePrewarmMiddleware(app)
    asyncio.run(mw({"type": "http", "path": "/api/gateway/bundles", "method": "GET"}, None, None))
    assert seen == [1, 0], "counted while it waits for its runtime, not while the route runs"


def test_the_warm_up_starts_with_the_accounts_used_most_recently(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.service as svc_mod
    from abstractgateway.security.sessions import GatewaySessionStore
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3", "u4"):
        reg.create_user(user_id=uid, roles=["user"])
    store = GatewaySessionStore()
    store.create_session(reg.get_user("u4").to_principal(token_fingerprint_value=""))
    time.sleep(0.01)
    store.create_session(reg.get_user("u2").to_principal(token_fingerprint_value=""))
    order: List[str] = []
    monkeypatch.setattr(svc_mod, "_principal_runtime_dir_exists", lambda p: True)
    monkeypatch.setattr(svc_mod, "get_gateway_service_for_principal", lambda p: order.append(p.user_id) or SimpleNamespace(runner=None))
    monkeypatch.setattr(svc_mod, "_yield_to_demand_builds", lambda *a, **k: None)
    svc_mod._rehydrate_shutdown.clear()
    svc_mod._eager_rehydrate_principal_runners()
    assert order == ["u2", "u4", "u1", "u3"], order


# ---------------------------------------------------------------- 8. behaviours an independent review's mutations showed unpinned


def test_the_sweep_yields_before_each_account_it_builds(demand_state, monkeypatch: pytest.MonkeyPatch) -> None:
    svc_mod = demand_state
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3"):
        reg.create_user(user_id=uid, roles=["user"])
    events: List[str] = []
    monkeypatch.setattr(svc_mod, "_principal_runtime_dir_exists", lambda p: True)
    monkeypatch.setattr(svc_mod, "_yield_to_demand_builds", lambda *a, **k: events.append("yield"))
    monkeypatch.setattr(svc_mod, "get_gateway_service_for_principal", lambda p: events.append(p.user_id) or SimpleNamespace(runner=None))
    svc_mod._eager_rehydrate_principal_runners()
    built = [e for e in events if e != "yield"]
    assert sorted(built) == ["u1", "u2", "u3"]
    for name in built:
        i = events.index(name)
        assert events[i - 1] == "yield", events


def test_the_cap_selects_the_accounts_head_selected_and_busy_planes_go_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With more accounts than the cap, WHO is warmed is the registry's first `cap` (as before); the new
    order only applies within them: scheduled or parked work first, then recent browser use."""
    import abstractgateway.service as svc_mod
    from abstractgateway.security.sessions import GatewaySessionStore
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    monkeypatch.setenv("ABSTRACTGATEWAY_EAGER_REHYDRATE_MAX", "3")
    reg = GatewayUserRegistry()
    for uid in ("u1", "u2", "u3", "u4", "u5"):
        reg.create_user(user_id=uid, roles=["user"])
    registry_order = [r.user_id for r in reg.list_users() if "entity" not in r.roles]
    store = GatewaySessionStore()
    store.create_session(reg.get_user(registry_order[4]).to_principal(token_fingerprint_value=""))  # beyond the cap
    store.create_session(reg.get_user(registry_order[1]).to_principal(token_fingerprint_value=""))
    busy = registry_order[2]
    order: List[str] = []
    monkeypatch.setattr(svc_mod, "_principal_runtime_dir_exists", lambda p: True)
    monkeypatch.setattr(svc_mod, "_plane_has_scheduled_work", lambda p: p.user_id == busy)
    monkeypatch.setattr(svc_mod, "get_gateway_service_for_principal", lambda p: order.append(p.user_id) or SimpleNamespace(runner=None))
    monkeypatch.setattr(svc_mod, "_yield_to_demand_builds", lambda *a, **k: None)
    svc_mod._rehydrate_shutdown.clear()
    result = svc_mod._eager_rehydrate_principal_runners()
    assert sorted(order) == sorted(registry_order[:3]), "the same accounts as before the change"
    assert order == [busy, registry_order[1], registry_order[0]], order
    assert result["skipped_by_cap"] == 2


def test_a_plane_with_a_waiting_run_counts_as_scheduled_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json as _json

    import abstractgateway.service as svc_mod
    from abstractgateway.security.principal import GatewayPrincipal

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    p = GatewayPrincipal(user_id="u1", roles=("user",), runtime_id="u1")
    plane = Path(svc_mod._config_for_principal(p).data_dir)
    plane.mkdir(parents=True)
    sidecar = plane / ".runs_scan_cache.json"
    sidecar.write_text(_json.dumps({"version": 1, "entries": {"r1": [[1, 2, 3], {"status": "completed"}]}}))
    assert svc_mod._plane_has_scheduled_work(p) is False
    sidecar.write_text(_json.dumps({"version": 1, "entries": {"r1": [[1, 2, 3], {"status": "waiting"}]}}))
    assert svc_mod._plane_has_scheduled_work(p) is True


def test_the_sweep_s_total_waiting_is_bounded(demand_state, monkeypatch: pytest.MonkeyPatch) -> None:
    svc_mod = demand_state
    monkeypatch.setattr(svc_mod, "_waiting_requests", 1)  # a request that never stops waiting
    budget = {"left": 0.3}
    t0 = time.monotonic()
    svc_mod._yield_to_demand_builds(max_s=10, budget=budget)
    svc_mod._yield_to_demand_builds(max_s=10, budget=budget)
    assert time.monotonic() - t0 < 1.5 and budget["left"] == 0.0


def test_serve_does_not_wait_for_the_model_host_and_the_runner_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import argparse

    from abstractgateway import cli, model_host

    seen: List[Any] = []

    class Sup:
        nice = 0
        log_path = tmp_path / "log"

        def snapshot(self):
            return {"state": "up", "pid": 1}

    monkeypatch.setattr(model_host, "set_mode", lambda *a, **k: model_host.MODE_PROCESS)
    monkeypatch.setattr(model_host, "start", lambda *a, **k: seen.append((k.get("process_label"), k.get("wait_ready"), k.get("on_ready") is not None)) or Sup())
    args = argparse.Namespace(model_host="process", model_host_memory_gb=1, model_host_nice=0)
    assert cli._start_model_host(args, data_dir=tmp_path, process_label="serve") is None
    assert cli._start_model_host(args, data_dir=tmp_path, process_label="runner").startswith("[INFO] model host")
    assert seen == [("serve", False, True), ("runner", True, False)]


def test_the_warm_up_thread_drops_the_shared_flow_copies_even_when_it_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.service as svc_mod
    from abstractgateway.hosts import bundle_host

    bundle_host.share_flow_json(True)
    bundle_host._flow_json_cache[("sig", "rel")] = b"x"

    def boom():
        raise RuntimeError("sweep failed")

    monkeypatch.setattr(svc_mod, "_eager_rehydrate_principal_runners", boom)
    with pytest.raises(RuntimeError):
        svc_mod._rehydrate_thread_main()
    assert bundle_host._flow_json_sharing is False and bundle_host._flow_json_cache == {}


def test_expired_sessions_do_not_count_as_recent_use(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import datetime

    from abstractgateway.security import sessions as sessions_mod
    from abstractgateway.security.sessions import GatewaySessionStore
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    reg = GatewayUserRegistry()
    reg.create_user(user_id="u1", roles=["user"])
    store = GatewaySessionStore()
    store.create_session(reg.get_user("u1").to_principal(token_fingerprint_value=""), ttl_s=60)
    assert ("default", "u1") in store.last_seen_by_account()
    later = sessions_mod._now() + datetime.timedelta(seconds=3600)
    monkeypatch.setattr(sessions_mod, "_now", lambda: later)
    assert store.last_seen_by_account() == {}


def test_the_model_policy_apply_is_the_gateway_s_own_build(monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.service as svc_mod
    from abstractgateway import kept_models
    from abstractgateway.routes import gateway as routes

    marked: List[bool] = []

    def facade():
        marked.append(bool(getattr(svc_mod._system_build_local, "on", False)))
        return None, "no runtime here"

    monkeypatch.setattr(routes, "_gateway_abstractcore_host_facade", facade)
    kept_models.apply_in_background("a test").join(5)
    assert marked == [True]


def test_a_failed_runtime_build_is_reported_as_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.service as svc_mod

    monkeypatch.setattr(svc_mod, "_boot_state", "ready")
    monkeypatch.setattr(svc_mod, "_resolved_service_target", lambda: ("default:laurent", None, None))
    monkeypatch.setitem(svc_mod._build_errors, "default:laurent", RuntimeError("disk full"))
    assert svc_mod.caller_runtime_state() == {"ready": False, "state": "failed", "error": "RuntimeError: disk full"}
    assert "default:laurent" in svc_mod._build_errors, "peeked, not consumed (the next request still answers it)"
