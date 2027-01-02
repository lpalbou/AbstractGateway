"""A page load beside many automations (2026-12-12, operator: "even reloading, it takes 14 s").

The operator's store: 123 automations, each with 100-200 occurrences, and a handful of
conversations. Reproduced on 120 automations x 100-200 occurrences (35,600 run files) and ten
conversations: a warm reload took 10-27 s. These tests pin what the fixes changed:

1. a conversation listing asks the store to skip automation sessions (`exclude_session_kind`),
   only when no automation row could be listed, with the same answer;
2. run and automation listings compute in their own pool (`listings`), so a page's start reads
   (`workspace/policy`, `discovery/tools` in the heavy pool) never queue behind them; a listing
   whose every requester left is cancelled while still queued;
3. `GET /automations` reads the email outbox through ONE connection per computation, with an
   index on what it asks, and the principal's seen cursors ONCE (they were read per row);
4. `runs/{id}/input_data` loads its run off the event loop.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from automations_fixtures import HEADERS, chat_run, controller_run, gateway_env, occurrence_run, save_runs


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gateway_env(monkeypatch, tmp_path)
    from abstractgateway.app import app
    from abstractgateway.routes import automations as R

    R._LIST_MEMO.clear()
    with TestClient(app) as c:
        yield c
    R._LIST_MEMO.clear()


def _store_calls(monkeypatch: pytest.MonkeyPatch) -> List[Dict[str, Any]]:
    from abstractruntime.storage.json_files import JsonFileRunStore

    calls: List[Dict[str, Any]] = []
    real = JsonFileRunStore.list_run_index

    def spy(self, **kw):
        calls.append({**kw, "_thread": threading.current_thread().name})
        return real(self, **kw)

    monkeypatch.setattr(JsonFileRunStore, "list_run_index", spy)
    return calls


def _seed_conversations_and_occurrences() -> Dict[str, List[str]]:
    controller = controller_run(title="Watch")
    occ = [occurrence_run(str(controller.run_id), index=i, session_id=f"occ:{i}", created_at=f"2026-09-28T10:{i:02d}:00+00:00") for i in range(1, 41)]
    chats = [chat_run(session_id=f"chat-{i}", created_at=f"2026-09-27T0{i}:00:00+00:00") for i in range(3)]
    save_runs(controller, *chats, *occ)
    return {"chats": [str(r.run_id) for r in chats], "occurrences": [str(r.run_id) for r in occ]}


def test_a_conversation_listing_leaves_automation_rows_to_the_store(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    made = _seed_conversations_and_occurrences()
    calls = _store_calls(monkeypatch)
    page = client.get("/api/gateway/runs?root_only=true&include_ledger_len=false&limit=100", headers=HEADERS)
    assert page.status_code == 200, page.text
    assert {i["run_id"] for i in page.json()["items"]} == set(made["chats"])
    # The one-time session-kind migrations read every turn row (limit 10,000,000): not the listing.
    listing = [c for c in calls if c.get("root_only") and int(c.get("limit") or 0) < 1_000_000]
    assert listing and all(c.get("exclude_session_kind") == "automation,occurrence" for c in listing), [{k: v for k, v in c.items() if v is not None} for c in listing]


@pytest.mark.parametrize("query", [
    "kind=all", "kind=automation", "kind=conversation,automation", "kind=notes",
    "session_kind=automation,occurrence",
])
def test_a_listing_that_may_list_automation_rows_skips_nothing(client: TestClient, monkeypatch: pytest.MonkeyPatch, query: str) -> None:
    _seed_conversations_and_occurrences()
    calls = _store_calls(monkeypatch)
    r = client.get(f"/api/gateway/runs?root_only=true&include_ledger_len=false&limit=100&{query}", headers=HEADERS)
    assert r.status_code == 200, r.text
    assert [c for c in calls if int(c.get("limit") or 0) < 1_000_000] and all("exclude_session_kind" not in c for c in calls), calls


def test_a_session_marked_conversation_keeps_every_row(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """No writer marks a session `conversation` (the default needs no mark); if a mark file
    says so anyway, its automation rows may be conversation rows: nothing is skipped."""
    from abstractgateway.routes.gateway import conversation_listing_excludes

    assert conversation_listing_excludes(archive_filter=True, kinds=None, want_kinds=frozenset({"conversation"}), kinds_map={}) == ("automation", "occurrence")
    assert conversation_listing_excludes(archive_filter=True, kinds=None, want_kinds=frozenset({"conversation"}), kinds_map={"s": "conversation"}) is None
    assert conversation_listing_excludes(archive_filter=False, kinds=None, want_kinds=frozenset({"conversation"}), kinds_map={}) is None


def test_listings_compute_in_their_own_pool(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import work_pools

    from abstractgateway.routes import automations as R

    _seed_conversations_and_occurrences()
    calls = _store_calls(monkeypatch)
    lists: List[str] = []
    real_list = R._list
    monkeypatch.setattr(R, "_list", lambda *a, **kw: (lists.append(threading.current_thread().name), real_list(*a, **kw))[1])
    assert client.get("/api/gateway/runs?root_only=true&limit=10", headers=HEADERS).status_code == 200
    assert client.get("/api/gateway/automations?limit=200", headers=HEADERS).status_code == 200
    threads = {c["_thread"] for c in calls if int(c.get("limit") or 0) < 1_000_000}  # the migrations scan aside
    assert threads and all(t.startswith("gw-listings") for t in threads), threads
    assert lists and all(t.startswith("gw-listings") for t in lists), lists
    assert "listings" in work_pools.pool_stats()


def test_start_reads_answer_while_four_slow_listings_run(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator's case: four listings of other clients take seconds each (here: held until
    released) while a page asks its start reads. `workspace/policy` and `discovery/tools` still
    answer at once. Before: the listings filled the heavy pool (4 threads) those reads use, and
    they waited for the listings to finish (17 to 30 s on the reproduction)."""
    from abstractruntime.storage.json_files import JsonFileRunStore

    _seed_conversations_and_occurrences()
    release = threading.Event()
    entered: List[str] = []
    real = JsonFileRunStore.list_run_index

    def slow(self, **kw):
        if kw.get("root_only") and int(kw.get("limit") or 0) < 1_000_000:
            entered.append(threading.current_thread().name)
            release.wait(30)
        return real(self, **kw)

    monkeypatch.setattr(JsonFileRunStore, "list_run_index", slow)
    timer = threading.Timer(12.0, release.set)  # a bound only a broken gateway reaches
    timer.start()
    queries = ["limit=50", "limit=60&kind=all", "limit=70&kind=notes", "limit=80&kind=docs"]
    listings = [threading.Thread(target=client.get, args=(f"/api/gateway/runs?root_only=true&include_ledger_len=false&{q}",), kwargs={"headers": HEADERS}) for q in queries]
    try:
        for t in listings:
            t.start()
        deadline = time.time() + 10
        while len(entered) < 2 and time.time() < deadline:  # the listing threads are busy
            time.sleep(0.02)
        assert len(entered) >= 2, entered
        for path in ("/api/gateway/workspace/policy", "/api/gateway/discovery/tools"):
            t0 = time.perf_counter()
            r = client.get(path, headers=HEADERS)
            assert r.status_code == 200, (path, r.text)
            assert time.perf_counter() - t0 < 5.0, f"{path} waited behind the listings"
        assert not release.is_set()
    finally:
        release.set()
        timer.cancel()
        for t in listings:
            t.join(30)


def test_a_listing_nobody_waits_for_is_cancelled_while_queued() -> None:
    from abstractgateway import work_pools
    from abstractgateway.routes import gateway as G

    ran: List[str] = []
    release = threading.Event()

    async def scenario() -> None:
        pool = work_pools.get_pool("listings")
        blockers = [pool.submit(release.wait, 30) for _ in range(work_pools.pool_sizes()["listings"])]
        waiter = asyncio.ensure_future(G._coalesced_runs_listing("test-key-abandoned", lambda: ran.append("computed") or {}))
        await asyncio.sleep(0.05)
        waiter.cancel()  # the client left
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert "test-key-abandoned" not in G._runs_list_inflight
        release.set()
        await asyncio.get_running_loop().run_in_executor(None, lambda: [b.result(10) for b in blockers])
        await asyncio.sleep(0.1)

    asyncio.run(scenario())
    assert ran == []  # it never ran for nobody


def test_a_listing_still_wanted_by_another_request_is_not_cancelled() -> None:
    from abstractgateway.routes import gateway as G

    async def scenario() -> Any:
        gate = threading.Event()
        first = asyncio.ensure_future(G._coalesced_runs_listing("test-key-shared", lambda: (gate.wait(10), {"ok": 1})[1]))
        second = asyncio.ensure_future(G._coalesced_runs_listing("test-key-shared", lambda: {"other": 1}))
        await asyncio.sleep(0.05)
        first.cancel()
        await asyncio.sleep(0.05)
        gate.set()
        return await second

    assert asyncio.run(scenario()) == {"ok": 1}


def _automations(n: int) -> List[str]:
    runs = [controller_run(title=f"A{i}", attention_seq=0, created_at=f"2026-09-27T09:{i:02d}:00+00:00") for i in range(n)]
    save_runs(*runs)
    return [str(r.run_id) for r in runs]


def test_automations_read_the_outbox_once_with_an_index(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3

    from abstractgateway.mail.accounts import plane_for_service_config
    from abstractgateway.mail.notifications import NotificationOutbox
    from abstractgateway.service import get_gateway_service

    ids = _automations(12)
    # The email worker's interval tick delivers queued notices (failing them
    # here: no account is connected). This test asserts the PRE-delivery
    # state, so delivery is frozen for its duration — the race was real: the
    # worker could run between the listing read and the detail read.
    monkeypatch.setattr(NotificationOutbox, "deliver", lambda self, *a, **kw: 0)
    outbox = NotificationOutbox(plane_for_service_config(get_gateway_service().config))
    outbox.enqueue("k1", "automation_result", "s", "t", subject_ref=f"automation:{ids[3]}")
    outbox.enqueue("k2", "automation_result", "s2", "t2", subject_ref=f"automation:{ids[3]}")
    connects: List[int] = []
    real_connect = sqlite3.connect

    def counting(target, *a, **kw):
        if "outbox.sqlite3" in str(target):
            connects.append(1)
        return real_connect(target, *a, **kw)

    monkeypatch.setattr(sqlite3, "connect", counting)

    body = client.get("/api/gateway/automations?limit=200", headers=HEADERS).json()
    assert len(body["items"]) == 12
    assert len(connects) == 1, len(connects)  # was one per row
    by_id = {i["automation_id"]: i for i in body["items"]}
    assert by_id[ids[3]]["last_notification"]["status"] == "queued"
    assert all(by_id[a]["last_notification"] is None for a in ids if a != ids[3])
    monkeypatch.setattr(sqlite3, "connect", real_connect)
    with sqlite3.connect(str(outbox.path)) as conn:
        plan = " ".join(str(r) for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM notices WHERE subject_ref=? AND kind=? ORDER BY rowid DESC LIMIT 1", ("a", "b")))
    assert "idx_notices_subject_kind" in plan, plan
    # One automation's own read (the detail route) says the same.
    assert client.get(f"/api/gateway/automations/{ids[3]}", headers=HEADERS).json()["summary"]["last_notification"] == by_id[ids[3]]["last_notification"]


def test_automations_read_the_seen_cursors_once_and_stay_exact(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.automation_attention import AttentionPreferenceStore
    from abstractgateway.routes import automations as R
    from abstractgateway.service import get_gateway_service
    import types

    runs = [controller_run(title=f"A{i}", attention_seq=3, created_at=f"2026-09-27T09:{i:02d}:00+00:00") for i in range(6)]
    save_runs(*runs)
    principal = types.SimpleNamespace(tenant_id="default", user_id="admin")
    store = R.attention_store_for(get_gateway_service(), principal)
    store.mark_seen(str(runs[0].run_id), 3)
    store.mark_seen(str(runs[1].run_id), 1)
    reads: List[int] = []
    real = AttentionPreferenceStore._read
    monkeypatch.setattr(AttentionPreferenceStore, "_read", lambda self: (reads.append(1), real(self))[1])
    monkeypatch.setattr(R, "_unseen_items", lambda svc, aid, seen, latest: [])
    R._LIST_MEMO.clear()
    body = client.get("/api/gateway/automations?limit=200", headers=HEADERS).json()
    assert len(reads) == 1, len(reads)  # was one per row
    unseen = {i["automation_id"]: i["attention"]["unseen_count"] for i in body["items"]}
    assert unseen[str(runs[0].run_id)] == 0 and unseen[str(runs[1].run_id)] == 2
    assert all(unseen[str(r.run_id)] == 3 for r in runs[2:])


def test_input_data_loads_its_run_off_the_event_loop(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractruntime.storage.json_files import JsonFileRunStore

    run = chat_run(session_id="s1")
    save_runs(run)
    where: List[str] = []
    real = JsonFileRunStore.load

    def load(self, run_id):
        if run_id == str(run.run_id):
            where.append(threading.current_thread().name)
        return real(self, run_id)

    monkeypatch.setattr(JsonFileRunStore, "load", load)
    r = client.get(f"/api/gateway/runs/{run.run_id}/input_data", headers=HEADERS)
    assert r.status_code == 200, r.text
    assert where and all(name.startswith("gw-light") for name in where), where


def _seed_purposes() -> Dict[str, List[str]]:
    """Conversations, automation occurrences, Docs chats (docs-qa), Note captures and an AbstractNote
    automation's processing occurrences (notes/process purposes by workflow), and a chat marked docs."""
    from abstractgateway.service import get_gateway_service
    from abstractgateway.session_kinds import mark_session_kind

    made = _seed_conversations_and_occurrences()
    docs = []
    for i in range(3):
        r = chat_run(session_id=f"docs-{i}", created_at=f"2026-09-29T0{i}:00:00+00:00")
        r.workflow_id = "docs-qa@1.0.0:docs-qa"
        docs.append(r)
    notes = []
    for i in range(3):
        r = chat_run(session_id=f"note-{i}", created_at=f"2026-09-29T1{i}:00:00+00:00")
        r.workflow_id = "abstractnote@0.2.0:capture"
        notes.append(r)
    nctrl = controller_run(title="Process my notes")
    procs = []
    for i in range(1, 6):
        occ = occurrence_run(str(nctrl.run_id), index=i, session_id=f"proc-{i}", created_at=f"2026-09-30T0{i}:00:00+00:00")
        occ.workflow_id = "abstractnote@0.2.0:note-process"
        procs.append(occ)
    marked = chat_run(session_id="marked-docs", created_at="2026-09-29T05:00:00+00:00")
    save_runs(*docs, *notes, nctrl, *procs, marked)
    mark_session_kind(get_gateway_service().config.data_dir, "marked-docs", "docs")
    made.update(docs=[str(r.run_id) for r in docs] + [str(marked.run_id)], notes=[str(r.run_id) for r in notes],
                process=[str(r.run_id) for r in procs])
    return made


@pytest.mark.parametrize("kind,expect", [("docs", "docs"), ("notes", "notes"), ("process", "process"), ("notes,process", None)])
def test_a_purpose_listing_is_filtered_by_the_store_with_the_same_answer(client: TestClient, monkeypatch: pytest.MonkeyPatch, kind: str, expect: Any) -> None:
    from abstractgateway.routes import gateway as G

    made = _seed_purposes()
    url = f"/api/gateway/runs?root_only=true&include_ledger_len=false&limit=100&kind={kind}"
    calls = _store_calls(monkeypatch)
    with_filter = client.get(url, headers=HEADERS).json()
    listing = [c for c in calls if int(c.get("limit") or 0) < 1_000_000]
    assert listing and all(callable(c.get("row_filter")) and c.get("row_filter_key") for c in listing), listing
    ids = {i["run_id"] for i in with_filter["items"]}
    want = set(made[expect]) if expect else set(made["notes"]) | set(made["process"])
    assert ids == want
    # The same listing answered by the gateway's own filters alone (the store given no filter): identical.
    monkeypatch.setattr(G, "purpose_row_filter", lambda **kw: None)
    without = client.get(url, headers=HEADERS).json()
    assert without == with_filter


def test_a_started_listing_is_joined_by_the_next_identical_ask_after_its_client_left() -> None:
    """Reviewer finding 1: a listing a thread is already running cannot be stopped; dropping it
    from the map made the reload's identical ask compute it a second time. It stays joinable."""
    from abstractgateway.routes import gateway as G

    gate = threading.Event()
    runs: List[int] = []

    def compute() -> Dict[str, Any]:
        runs.append(1)
        gate.wait(10)
        return {"ok": len(runs)}

    async def scenario() -> Any:
        first = asyncio.ensure_future(G._coalesced_runs_listing("test-key-started", compute))
        for _ in range(200):  # until a thread runs it
            await asyncio.sleep(0.01)
            if runs:
                break
        first.cancel()  # the page was reloaded
        with pytest.raises(asyncio.CancelledError):
            await first
        assert "test-key-started" in G._runs_list_inflight
        second = asyncio.ensure_future(G._coalesced_runs_listing("test-key-started", lambda: {"second": True}))
        await asyncio.sleep(0.05)
        gate.set()
        return await second

    assert asyncio.run(scenario()) == {"ok": 1}
    assert runs == [1]  # computed once


def test_a_real_client_disconnect_during_a_slow_listing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through a real server and socket: the client closes its connection while its listing
    runs; the identical ask that follows joins the computation in flight (one computation), and
    both the disconnect and the join are observed, not assumed."""
    import http.client
    import socket

    import uvicorn

    from abstractgateway.app import app
    from abstractgateway.routes import gateway as G
    from abstractruntime.storage.json_files import JsonFileRunStore

    _seed_conversations_and_occurrences()
    client.get("/api/gateway/runs?root_only=true&limit=3", headers=HEADERS)  # session kinds migrated
    release = threading.Event()
    entered: List[str] = []
    real = JsonFileRunStore.list_run_index

    def slow(self, **kw):
        if kw.get("root_only") and int(kw.get("limit") or 0) < 1_000_000:
            entered.append(threading.current_thread().name)
            release.wait(20)
        return real(self, **kw)

    monkeypatch.setattr(JsonFileRunStore, "list_run_index", slow)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    path = "/api/gateway/runs?root_only=true&include_ledger_len=false&limit=41"
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        first = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        first.request("GET", path, headers=HEADERS)
        while not entered and time.time() < deadline:
            time.sleep(0.02)
        assert entered, "the listing never started"
        task = next(t for k, t in G._runs_list_inflight.items() if k.endswith("limit=41"))
        first.sock.shutdown(socket.SHUT_RDWR)
        first.close()  # the page went away
        time.sleep(0.5)
        disconnect_cancelled_the_handler = G._runs_list_waiters.get(id(task), 0) == 0
        second = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        second.request("GET", path, headers=HEADERS)
        time.sleep(0.3)
        release.set()
        r = second.getresponse()
        assert r.status == 200
        body = json.loads(r.read())
        assert len(entered) == 1, entered  # one computation served the reload
        assert isinstance(body.get("items"), list)
        print(f"real disconnect cancelled the handler: {disconnect_cancelled_the_handler}")
    finally:
        release.set()
        server.should_exit = True
        thread.join(10)


def _outbox_without_index(tmp_path: Path):
    """An outbox as an older gateway left it: notices with subject_ref, no subject index."""
    import sqlite3
    import types

    from abstractgateway.mail import notifications as N

    plane = types.SimpleNamespace(email_dir=tmp_path / "email")
    ob = N.NotificationOutbox(plane)
    conn = ob._connect()
    with conn:
        for i in range(50):
            conn.execute("INSERT INTO notices(idempotency_key, kind, subject, text, html, created_at, subject_ref, state)"
                         " VALUES (?,?,?,?,?,?,?, 'sent')", (f"k{i}", "automation_result", "s", "t", "h", "2026-12-12T00:00:00", f"automation:a{i % 5}"))
    conn.execute("DROP INDEX IF EXISTS idx_notices_subject_kind")
    conn.commit()
    conn.close()
    N._SUBJECT_INDEXED.discard(str(ob.path))
    return ob


def _indexes(path: Path) -> List[str]:
    import sqlite3

    with sqlite3.connect(str(path)) as conn:
        return [r[1] for r in conn.execute("PRAGMA index_list(notices)")]


def test_an_outbox_read_never_changes_the_schema_and_the_writer_adds_the_index(tmp_path: Path) -> None:
    ob = _outbox_without_index(tmp_path)
    got = ob.last_for_many(["automation:a1", "automation:none"], "automation_result")
    assert set(got) == {"automation:a1"} and got["automation:a1"]["idempotency_key"] == "k46"
    assert "idx_notices_subject_kind" not in _indexes(ob.path)  # a read built nothing
    ob.recover_interrupted()  # the mail worker's start (a writer)
    assert "idx_notices_subject_kind" in _indexes(ob.path)


def test_an_outbox_read_answers_on_a_read_only_file(tmp_path: Path) -> None:
    import os
    import stat

    ob = _outbox_without_index(tmp_path)
    os.chmod(ob.path, stat.S_IRUSR)
    os.chmod(ob.path.parent, stat.S_IRUSR | stat.S_IXUSR)
    try:
        got = ob.last_for_many(["automation:a2"], "automation_result")
        assert got["automation:a2"]["idempotency_key"] == "k47"
        assert ob.last_for("automation:a3", "automation_result")["idempotency_key"] == "k48"
    finally:
        os.chmod(ob.path.parent, stat.S_IRWXU)
        os.chmod(ob.path, stat.S_IRUSR | stat.S_IWUSR)


def test_an_outbox_read_answers_while_a_writer_holds_the_lock(tmp_path: Path) -> None:
    import sqlite3

    ob = _outbox_without_index(tmp_path)
    writer = sqlite3.connect(str(ob.path), timeout=1)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("INSERT INTO notices(idempotency_key, kind, subject, text, created_at, subject_ref, state) VALUES ('new','automation_result','s','t','x','automation:a0','queued')")
    try:
        t0 = time.perf_counter()
        got = ob.last_for_many(["automation:a0"], "automation_result")
        assert time.perf_counter() - t0 < 2.0
        assert got["automation:a0"]["idempotency_key"] == "k45"  # the committed newest, not the pending one
        # A writer that cannot get the lock leaves the index for later, without failing.
        assert ob.ensure_subject_index() is False
    finally:
        writer.rollback()
        writer.close()
    assert ob.ensure_subject_index() is True


def test_listings_wait_for_the_index_build_on_the_loop_not_in_a_pool_thread(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reviewer finding 4: listings that arrive while the run index is being built (the boot's
    warm-up) wait for it without holding a `listings` thread, so the pool stays free for the rest
    (before: each held a thread inside the build wait; two filled the pool)."""
    from concurrent.futures import TimeoutError as FutureTimeout

    from abstractgateway import work_pools
    from abstractgateway.service import get_gateway_service
    from abstractruntime.storage.json_files import JsonFileRunStore

    _seed_conversations_and_occurrences()
    client.get("/api/gateway/runs?root_only=true&limit=3", headers=HEADERS)  # migrations done
    rs = get_gateway_service().host.run_store
    inner = getattr(rs, "inner", None) or rs
    assert inner._trust_index is True  # the default mode
    go, started = threading.Event(), threading.Event()
    real_scan = JsonFileRunStore._scan_active_ids

    def slow_scan(self):
        started.set()
        go.wait(20)
        return real_scan(self)

    monkeypatch.setattr(JsonFileRunStore, "_scan_active_ids", slow_scan)
    with inner._active_lock:
        inner._active_built = False  # as right after a start: the index is being built
    builder = threading.Thread(target=inner.rescan_active_index, daemon=True)
    builder.start()
    assert started.wait(10)
    answers: List[int] = []
    asks = [threading.Thread(target=lambda q=q: answers.append(client.get(f"/api/gateway/runs?root_only=true&include_ledger_len=false&limit={q}", headers=HEADERS).status_code))
            for q in (11, 12, 13)]
    try:
        for t in asks:
            t.start()
        time.sleep(0.5)
        try:
            assert work_pools.get_pool("listings").submit(lambda: 1).result(timeout=3) == 1
        except FutureTimeout:
            raise AssertionError("the listings pool was held by listings waiting for the index build")
    finally:
        go.set()
        builder.join(20)
        for t in asks:
            t.join(20)
    assert answers == [200, 200, 200]
