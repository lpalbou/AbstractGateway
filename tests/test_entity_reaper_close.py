"""The entity reapers end on stop_reaper() (backlog 0953).

Every EntityVisitHost/EntityChatHost spawns a sweeper thread. Before stop_reaper()
existed the thread was immortal (`while True: sleep(interval)`): a suite
process accumulated one pair per built service and the stragglers kept firing
real work against torn-down state — the deterministic mid-suite hang. These
tests pin the repair's three teeth: stop_reaper() ends the thread promptly (the
Event wakes the wait, no 30s interval ride-out), a stopped host's reap_now()
no-ops, and a close never evicts a NEWER worker's registry row.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

from abstractgateway.entity_chat import EntityChatHost
from abstractgateway.entity_visits import EntityVisitHost
from abstractgateway.worker_registry import (
    register_worker,
    unregister_worker,
    unregister_worker_if,
    workers_snapshot,
)


def _registry_stub(tmp_path):
    return SimpleNamespace(entities_dir=tmp_path)


def test_visit_host_stop_reaper_ends_thread_promptly(tmp_path):
    host = EntityVisitHost(_registry_stub(tmp_path))
    assert host._reaper.is_alive()
    host.stop_reaper()
    # stop_reaper() joins with timeout=2; the Event wakes the 30s wait instantly,
    # so a live thread here means the stop signal is not reaching the loop.
    assert not host._reaper.is_alive()


def test_chat_host_stop_reaper_ends_thread_promptly(tmp_path):
    host = EntityChatHost(_registry_stub(tmp_path))
    assert host._reaper.is_alive()
    host.stop_reaper()
    assert not host._reaper.is_alive()


def test_stopped_visit_host_reap_now_noops(tmp_path):
    # One entity home + a spying repair make the UNSTOPPED sweep count 1 —
    # without that, an empty dir returns 0 either way and deleting the entry
    # guard would leave this test green (a check whose absent-input case is
    # PASS is decoration).
    (tmp_path / "someone").mkdir()
    host = EntityVisitHost(_registry_stub(tmp_path))
    repaired = []

    def _spy(home_dir, slug):
        repaired.append(slug)
        return True

    host._repair_stale_yield = _spy
    assert host.reap_now() == 1
    assert repaired == ["someone"]
    host.stop_reaper()
    # A straggler sweep on a stopped host must return without touching state:
    # 0 acts, the repair not reached, no exception.
    assert host.reap_now() == 0
    assert repaired == ["someone"]


def test_stop_reaper_is_idempotent(tmp_path):
    host = EntityVisitHost(_registry_stub(tmp_path))
    host.stop_reaper()
    host.stop_reaper()
    assert not host._reaper.is_alive()


def test_service_stop_ends_both_reapers(tmp_path):
    """The production half of the fix: _stop_gateway_service_instance's two
    stop_reaper stages. Delete either stage in service.py and the matching
    assert goes red (the conftest stray-closer cannot mask this — the hosts
    are asserted dead BEFORE teardown runs)."""
    from abstractgateway import service as svc_mod

    chat = EntityChatHost(_registry_stub(tmp_path))
    visit = EntityVisitHost(_registry_stub(tmp_path))
    svc = SimpleNamespace(
        telegram_bridge=None,
        email_worker=None,
        push_dispatcher=None,
        agora_bridge=None,
        runner=SimpleNamespace(stop=lambda: None),
        entity_chat_host=chat,
        entity_visit_host=visit,
        entity_registry=None,
        memory_home=SimpleNamespace(close=lambda: None),
    )
    svc_mod._stop_gateway_service_instance(svc)
    assert not chat._reaper.is_alive(), "service stop left the chat reaper running"
    assert not visit._reaper.is_alive(), "service stop left the visit reaper running"


def test_unregister_worker_if_spares_newer_registration():
    old = threading.Thread(target=lambda: None, name="t-old")
    new = threading.Thread(target=lambda: None, name="t-new")
    name = "test-reaper-close-row"
    try:
        register_worker(name, old)
        register_worker(name, new)  # last-writer-wins: the row is now new's
        unregister_worker_if(name, old)
        assert name in workers_snapshot(), "stopping the OLD host evicted the NEW worker's row"
        unregister_worker_if(name, new)
        assert name not in workers_snapshot()
    finally:
        unregister_worker(name)
