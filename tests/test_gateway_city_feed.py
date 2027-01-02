"""The city feed's contract gates (backlog 1222; design-room contract v1.3 +
the producer assertion addendum).

Every test here asserts EXACT emissions, so deleting the projection rule a
test pins turns it red — the room's standard for a check that checks.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from abstractgateway.city_feed import CityFeedJournal, CityProjection


@pytest.fixture(autouse=True)
def _clean_projection_cache():
    """The projection cache is process-global; a projection rooted in a dead
    tmp dir must never leak into later tests (the run tap would write to it)."""
    from abstractgateway.city_feed import _projections

    yield
    _projections.clear()


@pytest.fixture()
def journal(tmp_path: Path) -> CityFeedJournal:
    return CityFeedJournal(tmp_path / "city" / "feed.sqlite3")


@pytest.fixture()
def projection(journal: CityFeedJournal) -> CityProjection:
    return CityProjection(journal)


def _events(journal: CityFeedJournal, after: int = 0):
    return journal.read(after=after, limit=10_000)


def _rung(key: str, parent=None, path=None, rung="room", **extra):
    row = {"key": key, "rung": rung, "parent": parent, "path": path or [key]}
    row.update(extra)
    return row


# ---------------------------------------------------------------- tree rules


def test_the_producer_assertion_archiving_a_held_rung_emits_no_power_event(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """Addendum 010500: the feed NEVER emits a power tombstone while
    projecting an archive. Archive a HELD rung: exactly one tree tombstone,
    ZERO power events."""
    projection.apply_directory([_rung("hall/a"), _rung("room/x", parent="hall/a")])
    projection.apply_holds([{"key": "room/x", "by": "operator", "since": "t1"}])
    mark = journal.head()

    projection.apply_directory([_rung("hall/a")])  # room/x archived away

    new = _events(journal, after=mark)
    assert [(e["kind"], e["key"], e["op"]) for e in new] == [
        ("tree", "room/x", "tombstone")
    ]
    # The hold is untouched: still in state, no power event was born.
    assert projection.holds == {"room/x": {"by": "operator", "since": "t1"}}


def test_a_tombstone_tombs_exactly_its_rung_children_stay_live(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.2: archive does NOT cascade. The hall tombs; the child rung stays
    in the tree and keeps its row (ADR 0059's orphan degrades visibly,
    never pruned)."""
    projection.apply_directory(
        [_rung("hall/a", rung="hall"), _rung("room/x", parent="hall/a")]
    )
    mark = journal.head()

    projection.apply_directory(
        [
            {**_rung("hall/a", rung="hall"), "archived": True, "archived_by": "op"},
            _rung("room/x", parent="hall/a"),
        ]
    )

    new = _events(journal, after=mark)
    assert [(e["kind"], e["key"], e["op"]) for e in new] == [
        ("tree", "hall/a", "tombstone")
    ]
    assert new[0]["payload"]["reason"] == "archived"
    assert "room/x" in projection.tree  # the orphan is still live


def test_a_move_is_one_update_on_the_same_stable_key(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.1 (office's catch): identity-stable keys — a reparent changes the
    payload's ladder, never the key. One tree update; no tombstone, no add."""
    projection.apply_directory(
        [_rung("hall/a"), _rung("hall/b"), _rung("room/x", parent="hall/a", path=["hall/a", "room/x"])]
    )
    mark = journal.head()

    projection.apply_directory(
        [_rung("hall/a"), _rung("hall/b"), _rung("room/x", parent="hall/b", path=["hall/b", "room/x"])]
    )

    new = _events(journal, after=mark)
    assert [(e["kind"], e["key"], e["op"]) for e in new] == [("tree", "room/x", "update")]
    assert new[0]["payload"]["parent"] == "hall/b"


def test_directory_disappearance_projects_the_archive_tombstone(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.2 §5: a private room's archive arrives as directory disappearance —
    same tombstone, reason archived."""
    projection.apply_directory([_rung("room/private")])
    mark = journal.head()

    projection.apply_directory([])

    new = _events(journal, after=mark)
    assert [(e["kind"], e["key"], e["op"]) for e in new] == [
        ("tree", "room/private", "tombstone")
    ]
    assert new[0]["payload"]["reason"] == "archived"


def test_a_rung_born_archived_never_enters_the_feed(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    projection.apply_directory([{**_rung("room/x"), "archived": True}])
    assert _events(journal) == []
    assert projection.tree == {}


def test_a_reopened_rung_returns_as_an_add_on_the_same_key(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.1: reopen = add on the SAME key — identity survives the archive."""
    projection.apply_directory([_rung("room/x")])
    projection.apply_directory([])  # archived away
    mark = journal.head()

    projection.apply_directory([_rung("room/x")])  # reopened

    new = _events(journal, after=mark)
    assert [(e["kind"], e["key"], e["op"]) for e in new] == [("tree", "room/x", "add")]


# --------------------------------------------------------------- power rules


def test_holds_are_one_encoding_resumed_is_the_tombstone(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.3 §1: a hold's add and its tombstone are the ONLY power events;
    the resume tombstone carries NO payload (resumed IS the tombstone)."""
    projection.apply_directory([_rung("hall/a")])
    mark = journal.head()

    projection.apply_holds([{"key": "hall/a", "by": "operator", "since": "t1"}])
    projection.apply_holds([])  # resumed

    new = _events(journal, after=mark)
    assert [(e["kind"], e["key"], e["op"]) for e in new] == [
        ("power", "hall/a", "add"),
        ("power", "hall/a", "tombstone"),
    ]
    assert new[0]["payload"] == {"by": "operator", "since": "t1"}
    assert new[1]["payload"] == {}


def test_tree_rows_carry_the_hold_free_baseline_untouched_by_holds(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.3 §1 (office's mock catch): the baseline never absorbs a hold, so
    a resume can never poison it."""
    projection.apply_directory([{**_rung("hall/a"), "baseline": "on"}])
    projection.apply_holds([{"key": "hall/a", "by": "op", "since": "t1"}])
    projection.apply_holds([])

    assert projection.tree["hall/a"]["baseline"] == "on"
    snap = projection.snapshot()
    (row,) = snap["tree"]
    assert row["baseline"] == "on"
    assert snap["holds"] == []


# ------------------------------------------------------------ runs, delivery


def test_a_terminal_run_tombstones_and_an_unknown_terminal_emits_nothing(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    projection.apply_run("r1", "running", "room/x")
    projection.apply_run("r1", "running", "room/x")  # no change, no event
    projection.apply_run("r1", "completed", "room/x")
    projection.apply_run("ghost", "completed", None)  # never seen: nothing

    events = _events(journal)
    assert [(e["kind"], e["key"], e["op"]) for e in events] == [
        ("run", "r1", "add"),
        ("run", "r1", "tombstone"),
    ]
    assert projection.runs == {}


def test_deliveries_are_opaque_markers_with_a_count(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    projection.apply_delivery("room/x", "m-1")
    (e,) = _events(journal)
    assert e["kind"] == "delivery" and e["op"] == "add"
    assert e["payload"] == {"id": "m-1", "coalesced": 1}
    assert "body" not in e["payload"]


# ---------------------------------------------------- journal: coalesce, floor


def test_pruning_keeps_every_key_s_last_state_and_folds_delivery_counts(
    journal: CityFeedJournal,
) -> None:
    """The coalescer's law: outside the hot window, intermediates go,
    last-state survives, pruned delivery rows fold into the survivor's
    `coalesced`."""
    for i in range(5):
        journal.append("delivery", "room/x", "add", {"id": f"m-{i}", "coalesced": 1})
    journal.append("tree", "room/x", "add", {"rung": "room"})
    journal.append("tree", "room/x", "update", {"rung": "room", "parent": "hall/a"})
    for i in range(3):
        journal.append("presence", "seat-1", "update", {"state": "awake", "n": i})

    result = journal.prune(hot_window=0)
    assert result["pruned"] == 7  # 4 deliveries + 1 tree add + 2 presence

    remaining = journal.read(after=0, limit=100)
    by_kind_key = {(e["kind"], e["key"]): e for e in remaining}
    assert len(remaining) == 3
    assert by_kind_key[("delivery", "room/x")]["payload"]["coalesced"] == 5
    assert by_kind_key[("tree", "room/x")]["op"] == "update"
    assert by_kind_key[("presence", "seat-1")]["payload"]["n"] == 2


def test_the_coalesce_floor_rises_to_the_highest_pruned_seq_plus_one(
    journal: CityFeedJournal,
) -> None:
    """v1.3 §2: a resume below the floor must get the typed resync — the
    floor is the journal's honest boundary for replay-completeness."""
    assert journal.coalesce_floor() == 0
    for i in range(4):
        journal.append("presence", "s", "update", {"n": i})  # seqs 1..4
    journal.prune(hot_window=0)  # prunes 1..3, keeps 4
    assert journal.coalesce_floor() == 4  # highest pruned (3) + 1

    # Replay from at-or-above the floor is complete; below it is not claimed.
    assert [e["seq"] for e in journal.read(after=3)] == [4]


def test_a_tombstone_that_is_a_key_s_last_state_survives_pruning(
    journal: CityFeedJournal,
) -> None:
    journal.append("tree", "room/x", "add", {"rung": "room"})
    journal.append("tree", "room/x", "tombstone", {"reason": "archived"})
    journal.append("presence", "pad", "update", {})  # so head moves past them

    journal.prune(hot_window=0)
    remaining = journal.read(after=0, limit=100)
    tree_rows = [e for e in remaining if e["kind"] == "tree"]
    assert [(e["key"], e["op"]) for e in tree_rows] == [("room/x", "tombstone")]


def test_prune_wakes_the_listeners(journal: CityFeedJournal) -> None:
    """A raised floor is stream-visible: prune must notify, or an idle client
    whose cursor just died hears nothing until an unrelated append (prune
    moves no head, so the timeout poll can never notice)."""
    for i in range(4):
        journal.append("presence", "s", "update", {"n": i})
    wakes: list = []
    journal.add_listener(lambda: wakes.append(1))

    journal.prune(hot_window=0)
    assert wakes, "prune with victims must wake the stream loops"

    wakes.clear()
    journal.prune(hot_window=0)  # nothing left to prune
    assert not wakes, "a no-op prune must not wake anyone"


def test_hold_payloads_carry_every_field_the_source_serves(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """F3 (docs-truth): the contract page promises reason/strength on power
    events — the projection must pass through what the source collects."""
    projection.apply_holds(
        [{"key": "hall/a", "by": "op", "since": "t1", "reason": "quiet", "strength": "hard"}]
    )
    (e,) = _events(journal)
    assert e["payload"] == {"by": "op", "since": "t1", "reason": "quiet", "strength": "hard"}


def test_the_journal_refuses_an_unknown_kind(journal: CityFeedJournal) -> None:
    with pytest.raises(ValueError):
        journal.append("gossip", "k", "add", {})


def test_the_journal_refuses_an_unknown_op(journal: CityFeedJournal) -> None:
    """A typo'd op would journal silently and resurrect the key on replay."""
    with pytest.raises(ValueError):
        journal.append("tree", "k", "tombston", {})


# ------------------------------------------------------------ rebuild, seats


def test_the_designated_root_rides_the_snapshot_and_a_change_is_a_resync(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.4: `snapshot.root` names the city-wide switch's key (None = no root
    designated, or not visible to the feed's seat). The FIRST observation is
    silent (boot is not a change); a CHANGE journals a resync — recomposing
    every parentless chain deserves a re-snapshot, never a quiet flip."""
    assert projection.snapshot()["root"] is None
    head0 = journal.head()
    assert projection.apply_root("city") == 0  # first observation: silent
    assert journal.head() == head0
    assert projection.snapshot()["root"] == "city"
    assert projection.apply_root("city") == 0  # same value: nothing
    seq = projection.apply_root("plaza")  # a CHANGE: journaled resync
    assert seq == journal.head() > head0
    event = journal.read(after=seq - 1, limit=1)[0]
    assert (event["kind"], event["op"]) == ("resync", "update")
    assert event["payload"] == {"reason": "root_changed"}
    assert projection.snapshot()["root"] == "plaza"
    assert projection.apply_root(None) > seq  # clearing the root recomposes too
    assert projection.snapshot()["root"] is None


def test_a_root_change_across_a_restart_still_journals_its_resync(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """Round 5's fix-first: client cursors survive restarts, so 'first
    observation' must mean meta-absent (first EVER), never process-fresh. A
    root that changed while the gateway was down journals the resync a
    reconnecting cursor-holder needs — and the reborn projection serves the
    LAST KNOWN root before its first hall pass."""
    projection.apply_root("city")
    reborn = CityProjection(journal)  # the restart
    assert reborn.snapshot()["root"] == "city"  # restored, not null, pre-pass
    head0 = journal.head()
    seq = reborn.apply_root("plaza")  # the change that happened while down
    assert seq == journal.head() > head0
    event = journal.read(after=seq - 1, limit=1)[0]
    assert (event["kind"], event["payload"]) == ("resync", {"reason": "root_changed"})


def test_the_projection_rebuilds_itself_from_its_own_journal(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """The journal is the one durable truth: a fresh projection over the same
    journal reproduces the state (a restart loses nothing)."""
    projection.apply_directory([_rung("hall/a"), _rung("room/x", parent="hall/a")])
    projection.apply_holds([{"key": "hall/a", "by": "op", "since": "t1"}])
    projection.apply_seats([{"key": "seat-1", "name": "gateway"}])
    projection.apply_presence([{"key": "seat-1", "state": "awake"}])
    projection.apply_run("r1", "running", "room/x")
    projection.apply_directory([_rung("hall/a")])  # archive room/x

    reborn = CityProjection(journal)
    assert reborn.tree == projection.tree
    assert reborn.holds == projection.holds
    assert reborn.seats == projection.seats
    assert reborn.presence == projection.presence
    assert reborn.runs == projection.runs
    assert reborn.snapshot() == projection.snapshot()


def test_seat_and_presence_diffs_emit_add_update_tombstone(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    projection.apply_seats([{"key": "seat-1", "name": "gateway"}])
    projection.apply_seats([{"key": "seat-1", "name": "gateway-2"}])
    projection.apply_seats([])

    events = [e for e in _events(journal) if e["kind"] == "seat"]
    assert [(e["key"], e["op"]) for e in events] == [
        ("seat-1", "add"),
        ("seat-1", "update"),
        ("seat-1", "tombstone"),
    ]


def test_the_snapshot_is_seq_stamped_and_carries_the_present(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    projection.apply_directory([_rung("hall/a")])
    projection.apply_run("r1", "running", "hall/a")
    snap = projection.snapshot()
    assert snap["seq"] == journal.head()
    assert [r["key"] for r in snap["tree"]] == ["hall/a"]
    assert [r["key"] for r in snap["runs"]] == ["r1"]
    assert snap["runs"][0]["state"] == "running"


def test_a_source_epoch_break_emits_the_typed_resync(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.2: the hub's events_reset is a NORMAL event — the feed tells
    followers to re-snapshot instead of pretending continuity."""
    seq = projection.signal_resync()
    (e,) = _events(journal)
    assert (e["seq"], e["kind"], e["op"]) == (seq, "resync", "update")


# ------------------------------------------------------- cursor rule (v1.3 §2)


def test_the_reconnect_header_wins_over_from_and_no_cursor_means_live_tail() -> None:
    """The contract's pin, deliberately NOT me_events' rule: Last-Event-ID is
    the browser's auto-reconnect and always the later cursor."""
    from abstractgateway.routes.city import city_resolve_start

    assert city_resolve_start(5, "9", head=20, floor=0) == (9, False)
    assert city_resolve_start(5, None, head=20, floor=0) == (5, False)
    assert city_resolve_start(None, None, head=20, floor=0) == (20, False)
    # A garbage header falls back to `from`.
    assert city_resolve_start(5, "not-a-seq", head=20, floor=0) == (5, False)
    # `from=0` is an explicit replay-from-the-start, not the live tail.
    assert city_resolve_start(0, None, head=20, floor=0) == (0, False)


def test_a_cursor_past_the_coalesce_floor_needs_the_typed_resync() -> None:
    from abstractgateway.routes.city import city_resolve_start

    # floor=4: seqs 1..3 were pruned. after=3 replays completely (seq 4...);
    # after=2 would need the pruned seq 3 — resync.
    assert city_resolve_start(3, None, head=10, floor=4) == (3, False)
    start, resync = city_resolve_start(2, None, head=10, floor=4)
    assert (start, resync) == (10, True)


# ----------------------------------------------------------- the SSE generator


def _parse_frames(chunks: list) -> list:
    """SSE bytes -> [{id?, event?, data?}] (comments kept as {'comment': ...})."""
    out = []
    for block in b"".join(chunks).split(b"\n\n"):
        if not block:
            continue
        frame: dict = {}
        for line in block.split(b"\n"):
            text = line.decode("utf-8")
            if text.startswith(": "):
                frame["comment"] = text[2:]
            elif text.startswith("id: "):
                frame["id"] = int(text[4:])
            elif text.startswith("event: "):
                frame["event"] = text[7:]
            elif text.startswith("data: "):
                frame["data"] = __import__("json").loads(text[6:])
        out.append(frame)
    return out


def test_the_feed_catches_up_then_tails_live_appends(journal: CityFeedJournal) -> None:
    import asyncio

    from abstractgateway.routes.city import city_frames

    journal.append("tree", "hall/a", "add", {"rung": "hall"})
    journal.append("power", "hall/a", "add", {"by": "op", "since": "t1"})

    async def main() -> list:
        chunks: list = []

        async def never_disconnected() -> bool:
            return False

        gen = city_frames(
            journal, after=0, heartbeat_s=30.0,
            disconnected=never_disconnected, poll_s=0.05,
        )
        try:
            while sum(c.count(b"\n\n") for c in chunks) < 3:  # comment + 2 frames
                chunks.append(await asyncio.wait_for(gen.__anext__(), timeout=10))
            journal.append("tree", "room/x", "add", {"rung": "room", "parent": "hall/a"})
            while sum(c.count(b"\n\n") for c in chunks) < 4:
                chunks.append(await asyncio.wait_for(gen.__anext__(), timeout=10))
        finally:
            await gen.aclose()
        return chunks

    frames = _parse_frames(asyncio.run(main()))
    assert frames[0] == {"comment": "city feed"}
    assert [(f["id"], f["event"]) for f in frames[1:4]] == [
        (1, "tree"), (2, "power"), (3, "tree")
    ]
    # The data line carries the whole envelope, id == seq.
    assert frames[3]["data"]["key"] == "room/x"
    assert frames[3]["data"]["payload"] == {"rung": "room", "parent": "hall/a"}


def test_a_stale_cursor_gets_the_resync_frame_without_an_id(journal: CityFeedJournal) -> None:
    import asyncio

    from abstractgateway.routes.city import city_frames

    for i in range(4):
        journal.append("presence", "s", "update", {"n": i})
    journal.prune(hot_window=0)  # floor rises to 4

    async def main() -> list:
        chunks: list = []

        async def never_disconnected() -> bool:
            return False

        gen = city_frames(
            journal, after=journal.head(), heartbeat_s=30.0,
            disconnected=never_disconnected, resync_floor=journal.coalesce_floor(),
            poll_s=0.05,
        )
        try:
            while sum(c.count(b"\n\n") for c in chunks) < 2:
                chunks.append(await asyncio.wait_for(gen.__anext__(), timeout=10))
        finally:
            await gen.aclose()
        return chunks

    frames = _parse_frames(asyncio.run(main()))
    resync = frames[1]
    assert resync["event"] == "resync"
    assert "id" not in resync  # the dead cursor must not be re-armed
    assert resync["data"]["payload"]["reason"] == "cursor_past_window"
    assert resync["data"]["payload"]["floor"] == 4


# ------------------------------------------------------- the doors (real app)


def test_the_city_doors_are_operator_only_and_the_snapshot_serves_the_present(
    tmp_path, monkeypatch
) -> None:
    """Through the real app + auth middleware: 401 without a principal, 403
    for a plain user (v1's 'never widens' guard), the present for the
    operator."""
    from test_gateway_principal_isolation_matrix import _client, _create_user

    from abstractgateway.city_feed import projection_for

    client = _client(tmp_path, monkeypatch)
    with client:
        user = _create_user(client, "alice")
        admin = {"Authorization": "Bearer admin-token"}

        assert client.get("/api/gateway/city/snapshot").status_code == 401
        assert client.get("/api/gateway/city/snapshot", headers=user).status_code == 403
        assert client.get("/api/gateway/city/feed", headers=user).status_code == 403

        projection = projection_for(tmp_path / "runtime")
        projection.apply_directory([{"key": "hall/a", "rung": "hall", "parent": None, "path": ["hall/a"]}])
        projection.apply_holds([{"key": "hall/a", "by": "operator", "since": "t1"}])

        r = client.get("/api/gateway/city/snapshot", headers=admin)
        assert r.status_code == 200, r.text
        snap = r.json()
        assert snap["seq"] == projection.journal.head()
        assert [row["key"] for row in snap["tree"]] == ["hall/a"]
        assert [row["key"] for row in snap["holds"]] == ["hall/a"]

        # ONE city per gateway: an admin ACCOUNT (whose own service lives in
        # its user plane) sees the SAME city as the operator — the door keys
        # on the root data dir, never the caller's plane (the dev-mount bug:
        # every account got its own empty city).
        r2 = client.post(
            "/api/gateway/admin/users",
            headers=admin,
            json={"user_id": "mayor", "tenant_id": "default", "roles": ["admin"], "runtime_id": "mayor"},
        )
        assert r2.status_code == 200, r2.text
        mayor = {"Authorization": f"Bearer {r2.json()['token']}"}
        snap2 = client.get("/api/gateway/city/snapshot", headers=mayor)
        assert snap2.status_code == 200, snap2.text
        assert [row["key"] for row in snap2.json()["tree"]] == ["hall/a"]


def _read_city_sse(port: int, headers: dict, *, want: int, path: str, timeout: float = 15.0) -> list:
    """Read `want` SSE frames (id?, event, data) then close. The socket
    timeout is the hang bound."""
    import http.client

    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("GET", path, headers=headers)
    resp = conn.getresponse()
    assert resp.status == 200, resp.read()
    assert resp.getheader("content-type", "").startswith("text/event-stream")
    out: list = []
    cur: dict = {}
    try:
        while len(out) < want:
            line = resp.fp.readline().decode("utf-8").rstrip("\n")
            if line.startswith("id: "):
                cur["id"] = int(line[4:])
            elif line.startswith("event: "):
                cur["event"] = line[7:]
            elif line.startswith("data: "):
                cur["data"] = __import__("json").loads(line[6:])
            elif line == "" and cur:
                out.append(cur)
                cur = {}
    finally:
        conn.close()
    return out


def test_the_feed_door_honors_the_contract_cursor_rule_on_the_wire(
    tmp_path, monkeypatch
) -> None:
    """Rule 6 at the real door (the red gate the resolver test alone is not):
    catch-up from ?from, Last-Event-ID WINS over ?from, no cursor = live
    tail, a stale cursor gets the resync frame."""
    import threading

    import uvicorn

    from test_gateway_principal_isolation_matrix import _client

    from abstractgateway.city_feed import projection_for

    client = _client(tmp_path, monkeypatch)
    with client:
        admin = {"Authorization": "Bearer admin-token"}
        projection = projection_for(tmp_path / "runtime")
        projection.apply_directory([
            {"key": "hall/a", "rung": "hall", "parent": None, "path": ["hall/a"]},
            {"key": "room/x", "rung": "room", "parent": "hall/a", "path": ["hall/a", "room/x"]},
        ])
        projection.apply_holds([{"key": "hall/a", "by": "op", "since": "t1"}])  # seqs 1..3

        from abstractgateway.app import app

        import socket

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            deadline = time.time() + 10
            while not server.started and time.time() < deadline:
                time.sleep(0.05)
            assert server.started

            # Catch-up from ?from=0: every event, ids = seqs.
            first = _read_city_sse(port, admin, want=3, path="/api/gateway/city/feed?from=0")
            assert [e["id"] for e in first] == [1, 2, 3]
            assert [e["event"] for e in first] == ["tree", "tree", "power"]
            assert first[0]["data"]["key"] == "hall/a"

            # Last-Event-ID WINS over ?from (the contract's rule, not me_events').
            later = _read_city_sse(
                port, {**admin, "Last-Event-ID": "2"}, want=1, path="/api/gateway/city/feed?from=0"
            )
            assert [e["id"] for e in later] == [3]

            # No cursor: the live tail — only what happens after the connect.
            timer = threading.Timer(
                0.5, lambda: projection.apply_seats([{"key": "seat-1", "name": "gateway"}])
            )
            timer.start()
            live = _read_city_sse(port, admin, want=1, path="/api/gateway/city/feed")
            assert [(e["id"], e["event"]) for e in live] == [(4, "seat")]

            # A stale cursor (past the coalesce floor) gets the typed resync.
            # (STATE changes: v1.5 journals an unchanged state at most once
            # per heartbeat window.)
            for i in range(30):
                projection.apply_presence([{"key": "s", "state": f"awake-{i}"}])
            projection.journal.prune(hot_window=0)
            assert projection.journal.coalesce_floor() > 2
            stale = _read_city_sse(port, admin, want=1, path="/api/gateway/city/feed?from=1")
            assert stale[0]["event"] == "resync"
            assert "id" not in stale[0]
            assert stale[0]["data"]["payload"]["reason"] == "cursor_past_window"
        finally:
            server.should_exit = True
            thread.join(10)


# ------------------------------------------------- v1.5: stats and cadence


def test_presence_heartbeat_an_unchanged_state_journals_once_per_window(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """The cadence rule (v1.5): updated_at-only bumps journal at most once
    per heartbeat window — measured on the live rig they were 98% of ALL
    feed events. The SNAPSHOT still carries every fresh updated_at: silence
    quiets the wire, never the present. Delete the rule in apply_presence
    and the zero-new-events assertions go red."""
    assert projection.presence_heartbeat_s == 60.0  # the served default
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 1000.0}])
    mark = journal.head()

    # Two in-window bumps, state unchanged: ZERO events, fresh snapshot.
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 1005.0}])
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 1059.0}])
    assert _events(journal, after=mark) == []
    snap = projection.snapshot()
    assert snap["presence"] == [{"key": "s", "state": "active", "updated_at": 1059.0}]
    assert snap["presence_heartbeat_s"] == 60.0  # served, never a constant

    # A state CHANGE journals immediately, whatever the clock says.
    projection.apply_presence([{"key": "s", "state": "idle", "updated_at": 1060.0}])
    (changed,) = _events(journal, after=mark)
    assert (changed["kind"], changed["op"], changed["payload"]["state"]) == ("presence", "update", "idle")
    mark = journal.head()

    # The window measures from the last JOURNALED row: +59.9 stays silent,
    # +60 journals the staleness heartbeat.
    projection.apply_presence([{"key": "s", "state": "idle", "updated_at": 1119.9}])
    assert _events(journal, after=mark) == []
    projection.apply_presence([{"key": "s", "state": "idle", "updated_at": 1120.0}])
    (beat,) = _events(journal, after=mark)
    assert beat["payload"] == {"state": "idle", "updated_at": 1120.0}
    mark = journal.head()

    # Disappearance still tombstones immediately.
    projection.apply_presence([])
    (tomb,) = _events(journal, after=mark)
    assert (tomb["kind"], tomb["op"]) == ("presence", "tombstone")


def test_activity_baselines_serve_gaps_journal_and_vanished_rooms_drop(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """Delta A (v1.5): the first sight of a room's head is a silent baseline
    the SNAPSHOT serves; an advance journals ONE weighted marker carrying
    the new head and clock; a backwards head (epoch break) is adopted
    silently; a vanished room drops its baseline."""
    projection.apply_activity({"room/x": {"head": 3, "at": None}})
    assert [e for e in _events(journal) if e["kind"] == "delivery"] == []
    assert projection.snapshot()["activity"] == [{"key": "room/x", "head": 3, "at": None}]

    projection.apply_activity({"room/x": {"head": 8, "at": 99.0}})
    (d,) = [e for e in _events(journal) if e["kind"] == "delivery"]
    assert d["key"] == "room/x"
    assert d["payload"] == {"id": "8", "coalesced": 5, "head": 8, "at": 99.0}
    assert projection.snapshot()["activity"] == [{"key": "room/x", "head": 8, "at": 99.0}]
    mark = journal.head()

    # Backwards (the hall's epoch broke): adopt silently — the resync lane
    # tells consumers to re-read, and a lower head IS that signal to them.
    projection.apply_activity({"room/x": {"head": 2, "at": None}})
    assert _events(journal, after=mark) == []
    assert projection.snapshot()["activity"] == [{"key": "room/x", "head": 2, "at": None}]

    # The room left the census (archived): its baseline leaves the present.
    projection.apply_activity({})
    assert _events(journal, after=mark) == []
    assert projection.snapshot()["activity"] == []


def test_the_projection_rebuilds_v15_state_from_its_own_journal(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """A restart rebuilds activity heads from delivery markers and measures
    the presence window from what the journal last SAID — the first pass
    after a restart must not re-journal every agent."""
    projection.apply_activity({"room/x": {"head": 3, "at": None}})
    projection.apply_activity({"room/x": {"head": 8, "at": 99.0}})
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 1000.0}])

    reborn = CityProjection(journal)
    assert reborn.snapshot()["activity"] == [{"key": "room/x", "head": 8, "at": 99.0}]
    mark = journal.head()
    reborn.apply_presence([{"key": "s", "state": "active", "updated_at": 1030.0}])
    assert _events(journal, after=mark) == []  # within the window: silent
    assert reborn.snapshot()["presence"] == [{"key": "s", "state": "active", "updated_at": 1030.0}]

    # Mail that arrived during DOWNTIME journals its gap on the rebuilt
    # baseline — first sight is a silent baseline only when the journal
    # knows NOTHING (prev is None), never a suppression of a known delta
    # (the review's lying-baseline hole: a suppressed gap leaves resumed
    # cursors understated until the room's next message).
    reborn.apply_activity({"room/x": {"head": 12, "at": 120.0}})
    (gap,) = _events(journal, after=mark)
    assert gap["payload"] == {"id": "12", "coalesced": 4, "head": 12, "at": 120.0}


def test_presence_clock_regression_journals_and_identical_rows_never_do(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """Two review holes, pinned: a hub clock that went BACKWARDS journals
    immediately (silence would hold followers on a FUTURE updated_at and a
    wrong staleness verdict), and an IDENTICAL row never journals even at
    window 0 (the flag's floor restores the pre-1.5 wire, not a chattier
    one)."""
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 1000.0}])
    mark = journal.head()

    # The hub restarted; its clock regressed. News, immediately.
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 400.0}])
    (back,) = _events(journal, after=mark)
    assert back["payload"] == {"state": "active", "updated_at": 400.0}
    mark = journal.head()

    # Window 0 = journal every BUMP — but an identical row is not a bump.
    projection.presence_heartbeat_s = 0.0
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 400.0}])
    assert _events(journal, after=mark) == []
    projection.apply_presence([{"key": "s", "state": "active", "updated_at": 401.0}])
    (bump,) = _events(journal, after=mark)
    assert bump["payload"]["updated_at"] == 401.0


def test_the_architect_rides_the_tree_row_and_a_seating_is_one_update(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """Delta C (v1.5): the tree row carries `architect` (null ≡ absent, no
    third state). A seating or unseating is ONE ordinary tree update on the
    same key; an unchanged null never churns."""
    projection.apply_directory([_rung("hq", rung="building")])
    (born,) = _events(journal)
    assert born["payload"]["architect"] is None
    mark = journal.head()

    # The same null again: a stable diff, zero events.
    projection.apply_directory([_rung("hq", rung="building")])
    assert _events(journal, after=mark) == []

    projection.apply_directory([_rung("hq", rung="building", architect="architect-seat")])
    (seated,) = _events(journal, after=mark)
    assert (seated["kind"], seated["op"]) == ("tree", "update")
    assert seated["payload"]["architect"] == "architect-seat"
    assert seated["payload"]["rung"] == "building"  # the whole row rides
    mark = journal.head()

    projection.apply_directory([_rung("hq", rung="building")])
    (unseated,) = _events(journal, after=mark)
    assert unseated["payload"]["architect"] is None


# ----------------------------------------------- v1.6: the health model


def test_absence_is_unknown_a_stale_census_empties_the_health_lane(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """The card's §0 law as a delete-the-rule red: `ok` is a ROW that says
    so, and a census the feed cannot read DROPS every hall-derived rung from
    the lane (tombstone → unknown). A lane that lingered would dress
    blindness as ok."""
    projection.apply_directory([_rung("hq", rung="building"), _rung("ops", parent="hq")])
    assert projection.apply_health_pass(census_fresh=True, now=1000.0) == 2
    assert projection.snapshot()["health"] == [
        {"key": "hq", "scope": "rung", "state": "ok", "reasons": []},
        {"key": "ops", "scope": "rung", "state": "ok", "reasons": []},
    ]
    # Unchanged state journals nothing on the next pass (the diff law).
    mark = journal.head()
    assert projection.apply_health_pass(census_fresh=True, now=1005.0) == 0
    assert journal.head() == mark
    # The census goes stale: the lane EMPTIES, each key tombstoned.
    assert projection.apply_health_pass(census_fresh=False, now=1010.0) == 2
    tombs = [e for e in _events(journal, after=mark) if e["kind"] == "health"]
    assert sorted(t["key"] for t in tombs) == ["hq", "ops"]
    assert all(t["op"] == "tombstone" for t in tombs)
    assert projection.snapshot()["health"] == []


def test_feed_orphaned_is_phase_1_rung_red_and_clears_by_update(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """Framework's countersign amendment (the problems-lane registry's one
    class): archive a parent and its still-served child goes
    attention_required with feed:orphaned — the wire saying what office's
    city view used to derive client-side. The parent's return clears the
    row by UPDATE on the same key; a parentless top-level rung is never an
    orphan."""
    projection.apply_directory([_rung("hq", rung="building"), _rung("ops", parent="hq")])
    projection.apply_health_pass(census_fresh=True, now=1000.0)
    # The parent archives; archive never cascades, ops stays served.
    projection.apply_directory([
        {"key": "hq", "rung": "building", "parent": None, "path": ["hq"], "archived": True},
        _rung("ops", parent="hq"),
    ])
    mark = journal.head()
    projection.apply_health_pass(census_fresh=True, now=1005.0)
    events = [e for e in _events(journal, after=mark) if e["kind"] == "health"]
    # ops turns red; hq LEFT the lane with its rung (tombstone → unknown).
    assert {(e["key"], e["op"]) for e in events} == {("ops", "update"), ("hq", "tombstone")}
    (ops,) = [e for e in events if e["key"] == "ops"]
    assert ops["payload"]["state"] == "attention_required"
    assert ops["payload"]["reasons"] == [
        {"code": "feed:orphaned", "detail": "parent 'hq' is not in the served tree"}
    ]
    # An orphan with FRESH mail is still red: the problems lane outranks
    # `working` (the review's priority pin — a busy orphan is not fine).
    projection.apply_activity({"ops": {"head": 9, "at": 1004.0}})
    projection.apply_health_pass(census_fresh=True, now=1006.0, activity_fresh_s=600.0)
    (row,) = [r for r in projection.snapshot()["health"] if r["key"] == "ops"]
    assert row["state"] == "attention_required"
    # The parent returns: the orphan clears by UPDATE; hq re-enters the lane.
    projection.apply_directory([_rung("hq", rung="building"), _rung("ops", parent="hq")])
    mark = journal.head()
    projection.apply_health_pass(census_fresh=True, now=1010.0)
    events = [e for e in _events(journal, after=mark) if e["kind"] == "health"]
    assert {(e["key"], e["op"]) for e in events} == {("ops", "update"), ("hq", "add")}
    (ops,) = [e for e in events if e["key"] == "ops"]
    # With its parent back (and its mail fresh), the room is red no more.
    assert ops["payload"]["state"] == "working"
    assert [r["code"] for r in ops["payload"]["reasons"]] == ["activity:fresh"]


def test_working_rides_the_activity_clocks_and_details_never_journal(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """`working` keys off the v1.5 `at` clocks (one clock, no skew), and the
    wire journals on (state, reason-code-set) change ONLY: the aging
    `mail Ns ago` detail refreshes in the snapshot without an event — the
    cadence law that ended the presence machine-gun, applied to health."""
    projection.apply_directory([_rung("ops")])
    projection.apply_activity({"ops": {"head": 4, "at": 990.0}})
    projection.apply_health_pass(census_fresh=True, now=1000.0, activity_fresh_s=60.0)
    assert projection.snapshot()["health"] == [{
        "key": "ops", "scope": "rung", "state": "working",
        "reasons": [{"code": "activity:fresh", "detail": "mail 10s ago"}],
    }]
    mark = journal.head()
    projection.apply_health_pass(census_fresh=True, now=1030.0, activity_fresh_s=60.0)
    assert journal.head() == mark  # same state, same code: a silent wire…
    assert projection.snapshot()["health"][0]["reasons"][0]["detail"] == "mail 40s ago"
    # The clock ages past the window: the state flips and THAT journals.
    projection.apply_health_pass(census_fresh=True, now=1100.0, activity_fresh_s=60.0)
    (flip,) = [e for e in _events(journal, after=mark) if e["kind"] == "health"]
    assert flip["op"] == "update" and flip["payload"]["state"] == "ok"


def test_the_situation_starts_unknown_and_journals_on_weather_or_code_change_only(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """An unevaluated sky is UNKNOWN: the snapshot serves situation null,
    never a fabricated `clear`. Once evaluated, the wire journals on
    (weather, reason-code-set) change only, the snapshot always carries the
    fresh evaluated_at and details, and the situation is never tombstoned."""
    assert projection.snapshot()["situation"] is None
    assert projection.apply_situation({"weather": "clear", "reasons": [], "evaluated_at": 1.0}) > 0
    mark = journal.head()
    assert projection.apply_situation({"weather": "clear", "reasons": [], "evaluated_at": 6.0}) == 0
    assert journal.head() == mark
    assert projection.snapshot()["situation"]["evaluated_at"] == 6.0
    reasons = [{"code": "runs:failures", "detail": "1 failed run(s) in 600s"}]
    assert projection.apply_situation({"weather": "cloudy", "reasons": reasons, "evaluated_at": 11.0}) > 0
    mark = journal.head()
    worse = [{"code": "runs:failures", "detail": "2 failed run(s) in 600s"}]
    assert projection.apply_situation({"weather": "cloudy", "reasons": worse, "evaluated_at": 16.0}) == 0
    assert journal.head() == mark
    assert projection.snapshot()["situation"]["reasons"] == worse  # fresh detail, silent wire
    sits = [e for e in _events(journal) if e["kind"] == "situation"]
    assert [e["op"] for e in sits] == ["add", "update"]
    assert all(e["key"] == "" for e in sits)


def test_v16_state_rebuilds_from_the_journal_and_a_restart_journals_nothing(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """The projection stays a fold of its own journal: health rows and the
    situation rebuild on replay, and the rebuilt marks mean a restart's
    first unchanged pass re-journals NOTHING (the presence restart rule)."""
    projection.apply_directory([_rung("hq", rung="building"), _rung("ops", parent="hq")])
    projection.apply_activity({"ops": {"head": 4, "at": 990.0}})
    projection.apply_health_pass(census_fresh=True, now=1000.0, activity_fresh_s=60.0)
    projection.apply_situation(
        {"weather": "cloudy", "reasons": [{"code": "feed:census_stale", "detail": "x"}], "evaluated_at": 1000.0}
    )
    before = projection.snapshot()

    reborn = CityProjection(journal)
    snap = reborn.snapshot()
    assert snap["health"] == before["health"]
    assert snap["situation"]["weather"] == "cloudy"
    mark = journal.head()
    # The worker's real restart order: activity baselines re-record BEFORE
    # the health pass (a never-journaled baseline does not replay — v1.5's
    # "the first pass re-records every baseline" rule is what feeds this).
    reborn.apply_activity({"ops": {"head": 4, "at": 990.0}})
    assert reborn.apply_health_pass(census_fresh=True, now=1000.0, activity_fresh_s=60.0) == 0
    assert reborn.apply_situation(
        {"weather": "cloudy", "reasons": [{"code": "feed:census_stale", "detail": "y"}], "evaluated_at": 1005.0}
    ) == 0
    assert journal.head() == mark


def test_run_failures_count_in_the_window_and_census_outcomes_are_recorded(
    projection: CityProjection,
) -> None:
    """The weather's runs:failures input counts journaled FAILURE tombstones
    only — a re-reported terminal never double-counts, a cancel is not a
    failure — and the census outcome is recorded, not just logged (what
    makes the unknown law enforceable)."""
    projection.apply_run("r1", "running", None)
    projection.apply_run("r1", "failed", None, at=100.0)
    projection.apply_run("r1", "failed", None, at=101.0)  # re-reported terminal
    projection.apply_run("r2", "running", None)
    projection.apply_run("r2", "cancelled", None, at=102.0)
    assert projection.run_failures_in(600.0, now=110.0) == 1
    assert projection.run_failures_in(600.0, now=800.0) == 0  # out the window
    assert projection.census_at is None and projection.census_failures == 0
    # Freshness is SERVED, not just recorded (the card's own sentence): a
    # null `at` is the consumer's tell that this process never read its
    # hall — replayed health rows are history, never the present.
    assert projection.snapshot()["census"] == {"at": None, "failures": 0}
    projection.note_census(False)
    projection.note_census(False)
    assert projection.census_failures == 2
    assert projection.snapshot()["census"] == {"at": None, "failures": 2}
    projection.note_census(True, at=50.0)
    assert projection.census_failures == 0 and projection.census_at == 50.0
    assert projection.snapshot()["census"] == {"at": 50.0, "failures": 0}
