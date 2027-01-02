"""The city feed's live wiring gates (backlog 1222): the hall source's
mapping, the 0193 refusal, the worker's pass semantics, the run tap, and the
mid-stream resync (the review's S2)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from abstractgateway.city_feed import CityFeedJournal, CityProjection, _projections
from abstractgateway.city_feed_live import (
    CityFeedLiveConfig,
    CityFeedWorker,
    HallSource,
    configure,
    configured,
    observe_run,
)


@pytest.fixture(autouse=True)
def _clean_projection_cache():
    """The projection cache is process-global; a projection rooted in a dead
    tmp dir must never leak into later tests (the run tap would write to it)."""
    yield
    _projections.clear()


@pytest.fixture()
def journal(tmp_path: Path) -> CityFeedJournal:
    return CityFeedJournal(tmp_path / "city" / "feed.sqlite3")


@pytest.fixture()
def projection(journal: CityFeedJournal) -> CityProjection:
    return CityProjection(journal)


def _hall_source(
    rows: List[Dict[str, Any]],
    presence: List[Dict[str, Any]],
    *,
    root: Any = None,
    status_refused: bool = False,
) -> HallSource:
    source = HallSource.__new__(HallSource)  # skip the agora_tools import: the fake IS the hub
    source._alias = "test-city"

    def _request(method: str, path: str, **kwargs: Any) -> Any:
        if path == "/channels":
            return rows
        if path == "/presence":
            return presence
        if path == "/status":
            # The hub's bearer status door: operators and reporting delegates
            # read it; anyone else is refused (the feed degrades loudly).
            if status_refused:
                raise RuntimeError("403 fleet status is for operators and reporting delegates")
            return {"root": root, "fleet": {}, "agents": []}
        raise AssertionError(f"unexpected hub call {method} {path}")

    source._request = _request
    source._members_seen = False
    source._status_blind = False
    return source


def _hub_row(name: str, **extra: Any) -> Dict[str, Any]:
    """One census row EXACTLY as the hub serves it (the pinned seam shape):
    `archived` is a bool (never archived_at), the 0173 structure fields
    (kind/parent/delegate/architect) ride top-level (never a `meta` key),
    `members` attaches only where visible, and the service layer adds
    power_own/power_effective."""
    row = {
        "name": name, "private": False, "created_by": "op", "member": True,
        "member_count": 1, "last_seq": 0, "last_at": None, "archived": False,
        "kind": None, "parent": None, "delegate": None, "architect": None,
        "power_own": None, "power_effective": {"on": True},
        "members": [{"id": "op", "role": "owner"}],
    }
    row.update(extra)
    return row


# ------------------------------------------------------------- the hall source


def test_the_census_read_maps_hub_rows_to_contract_rows() -> None:
    rows = [
        _hub_row("hall/a", kind="hall"),
        _hub_row(
            "room/x",
            kind="room",
            parent="hall/a",
            power_own={"on": False, "switched_by": "op", "since": "t1", "reason": "quiet", "strength": "hard"},
            members=[{"id": "op", "role": "owner"}, {"id": "seat-b", "role": "member"}],
            last_seq=7,
            last_at=42.5,
            architect="architect-seat",
        ),
        _hub_row("room/old", archived=True, members=[]),
        # A blank architect normalizes to null — null ≡ absent, no third state.
        _hub_row("hall/b", architect="   "),
    ]
    presence = [{"agent_id": "op", "state": "idle", "updated_at": 1.0}]
    data = _hall_source(rows, presence).read()

    by_key = {c["key"]: c for c in data["channels"]}
    assert by_key["room/x"]["parent"] == "hall/a"
    assert by_key["room/x"]["path"] == ["hall/a", "room/x"]
    assert by_key["room/x"]["rung"] == "room"
    assert by_key["room/x"]["baseline"] == "on"  # holds never ride the tree row
    assert by_key["room/old"]["archived"] is True
    assert data["holds"] == [
        {"key": "room/x", "by": "op", "since": "t1", "reason": "quiet", "strength": "hard"}
    ]
    seats = {s["key"]: s["rooms"] for s in data["seats"]}
    assert [r["room"] for r in seats["op"]] == ["hall/a", "hall/b", "room/x"]
    assert [r["room"] for r in seats["seat-b"]] == ["room/x"]
    assert data["presence"] == [{"key": "op", "state": "idle", "updated_at": 1.0}]
    # The architect (v1.5) rides the tree row: pass-through when a non-empty
    # string, null otherwise — null ≡ absent, no third state.
    assert by_key["room/x"]["architect"] == "architect-seat"
    assert by_key["hall/a"]["architect"] is None
    assert by_key["hall/b"]["architect"] is None
    # Activity baselines (v1.5): {head, at} per LIVE room only — head counts
    # positions ever minted; at is the newest message time (null = no mail).
    assert data["deliveries"] == {
        "hall/a": {"head": 0, "at": None},
        "room/x": {"head": 7, "at": 42.5},
        "hall/b": {"head": 0, "at": None},
    }


def test_the_census_read_carries_the_designated_root() -> None:
    """v1.4: the root rides GET /status (bearer door). A blank/absent root is
    None; a refused status door degrades LOUDLY to None instead of refusing
    the feed (the census needs only a seated alias)."""
    rows = [_hub_row("hall/a")]
    assert _hall_source(rows, [], root="hall/a").read()["root"] == "hall/a"
    assert _hall_source(rows, [], root=None).read()["root"] is None
    assert _hall_source(rows, [], root="  ").read()["root"] is None
    blind = _hall_source(rows, [], status_refused=True)
    assert blind.read()["root"] is None
    assert blind._status_blind is True  # the loud-once latch armed


def test_the_worker_pass_carries_the_root_into_the_snapshot(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    worker = CityFeedWorker(
        source=_hall_source([_hub_row("hall/a")], [], root="hall/a"),
        projection=projection,
        config=CityFeedLiveConfig(agent_alias="test-city"),
    )
    worker._pass()
    assert projection.snapshot()["root"] == "hall/a"


def test_a_hub_without_include_members_is_refused_loudly() -> None:
    """agora-0193 is the seam: a census with no member list anywhere means
    the hub predates the census read — the feed refuses, never projects a
    city with no seats."""
    rows = [{k: v for k, v in _hub_row("hall/a").items() if k != "members"}]
    with pytest.raises(RuntimeError, match="include_members"):
        _hall_source(rows, []).read()


def test_a_blind_alias_is_refused_not_half_blind() -> None:
    """An alias that holds no seat and is not the operator gets every row
    with `members` stripped — the feed must refuse, not silently project a
    city with no seats forever."""
    rows = [
        {k: v for k, v in _hub_row("hall/a", member=False).items() if k != "members"},
        {k: v for k, v in _hub_row("room/x", member=False).items() if k != "members"},
    ]
    with pytest.raises(RuntimeError, match="operator alias"):
        _hall_source(rows, []).read()


# ----------------------------------------------------------------- the worker


class _ScriptedSource:
    def __init__(self, passes: List[Dict[str, Any]]) -> None:
        self.passes = list(passes)
        self.reads = 0

    def read(self) -> Dict[str, Any]:
        data = self.passes[min(self.reads, len(self.passes) - 1)]
        self.reads += 1
        return data


def _pass_data(**over: Any) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "channels": [{"key": "hall/a", "rung": "hall", "parent": None, "path": ["hall/a"], "baseline": "on"}],
        "holds": [], "seats": [], "presence": [],
        "deliveries": {"hall/a": {"head": 3, "at": None}},
    }
    data.update(over)
    return data


def test_the_first_pass_records_the_delivery_baseline_without_emitting(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """History is not activity: the worker's first sight of a room's head seq
    is a baseline, not a burst of markers."""
    source = _ScriptedSource([_pass_data(), _pass_data(deliveries={"hall/a": {"head": 8, "at": 99.0}})])
    worker = CityFeedWorker(
        source=source, projection=projection,  # type: ignore[arg-type]
        config=CityFeedLiveConfig(agent_alias="t", poll_s=0.01),
    )
    worker._pass()
    deliveries = [e for e in journal.read(after=0, limit=100) if e["kind"] == "delivery"]
    assert deliveries == []
    # The baseline still SERVES (v1.5): silent for the wire, present for the
    # snapshot.
    assert projection.snapshot()["activity"] == [{"key": "hall/a", "head": 3, "at": None}]

    worker._pass()
    (d,) = [e for e in journal.read(after=0, limit=100) if e["kind"] == "delivery"]
    assert d["key"] == "hall/a"
    # seqs 4..8 folded; the marker carries the new head and clock (v1.5).
    assert d["payload"] == {"id": "8", "coalesced": 5, "head": 8, "at": 99.0}
    assert projection.snapshot()["activity"] == [{"key": "hall/a", "head": 8, "at": 99.0}]


def test_the_worker_prunes_on_its_cadence(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    source = _ScriptedSource([_pass_data()])
    worker = CityFeedWorker(
        source=source, projection=projection,  # type: ignore[arg-type]
        config=CityFeedLiveConfig(agent_alias="t", poll_s=0.01, prune_every_passes=2, prune_hot_window=0),
    )
    # Build pruneable history: one key updated repeatedly (STATE changes —
    # v1.5 journals an unchanged state at most once per heartbeat window).
    for i in range(5):
        projection.apply_presence([{"key": "s", "state": f"awake-{i}"}])
    worker._pass()   # pass 1: no prune
    assert journal.coalesce_floor() == 0
    worker._pass()  # pass 2: prune fires
    assert journal.coalesce_floor() > 0


# ----------------------------------------------------------------- the run tap


def test_the_run_tap_reaches_every_active_projection(tmp_path: Path) -> None:
    from abstractgateway.city_feed import projection_for

    projection = projection_for(tmp_path)
    run = SimpleNamespace(run_id="r1", status=SimpleNamespace(value="running"))
    observe_run(run)
    assert projection.runs == {"r1": {"state": "running", "room": None}}

    run_done = SimpleNamespace(run_id="r1", status="completed")
    observe_run(run_done)
    assert projection.runs == {}
    events = projection.journal.read(after=0, limit=10)
    assert [(e["kind"], e["op"]) for e in events] == [("run", "add"), ("run", "tombstone")]


def test_the_run_tap_is_inert_with_no_active_projection() -> None:
    observe_run(SimpleNamespace(run_id="r9", status="running"))  # no raise, no state


def test_a_malformed_run_is_ignored(tmp_path: Path) -> None:
    from abstractgateway.city_feed import projection_for

    projection = projection_for(tmp_path)
    observe_run(SimpleNamespace(run_id="", status="running"))
    observe_run(SimpleNamespace(run_id="r1", status=None))
    assert projection.runs == {}


# ------------------------------------------------------------- the mid-stream resync


def test_a_prune_during_a_live_stream_yields_the_resync_frame(
    journal: CityFeedJournal,
) -> None:
    """The review's S2: a floor raised past a live client's cursor must say
    so (the typed resync) instead of silently replaying across pruned ground."""
    import asyncio

    from abstractgateway.routes.city import city_frames

    journal.append("tree", "hall/a", "add", {"rung": "hall"})

    async def main() -> list:
        chunks: list = []

        async def never_disconnected() -> bool:
            return False

        gen = city_frames(journal, after=0, heartbeat_s=30.0, disconnected=never_disconnected, poll_s=0.05)
        try:
            # Catch up (comment + the one event): cursor now 1.
            while sum(c.count(b"\n\n") for c in chunks) < 2:
                chunks.append(await asyncio.wait_for(gen.__anext__(), timeout=10))
            # While the client is idle, history grows and is pruned past it.
            for i in range(10):
                journal.append("presence", "s", "update", {"n": i})
            journal.prune(hot_window=0)
            assert journal.coalesce_floor() > 2
            while sum(c.count(b"\n\n") for c in chunks) < 3:
                chunks.append(await asyncio.wait_for(gen.__anext__(), timeout=10))
            # After the resync the stream rides from head: a new event arrives.
            journal.append("tree", "room/x", "add", {"rung": "room"})
            while sum(c.count(b"\n\n") for c in chunks) < 4:
                chunks.append(await asyncio.wait_for(gen.__anext__(), timeout=10))
        finally:
            await gen.aclose()
        return chunks

    blob = b"".join(asyncio.run(main()))
    frames = [b for b in blob.split(b"\n\n") if b]
    assert b"event: resync" in frames[2]
    assert b"id:" not in frames[2]  # the dead cursor is not re-armed
    assert b"cursor_past_window" in frames[2]
    assert b'"key":"room/x"' in frames[3]  # live again from head


# ----------------------------------------------------------------- the config


def test_configure_refuses_a_blank_alias() -> None:
    with pytest.raises(ValueError):
        configure("  ")


def test_configure_clamps_a_busy_loop_interval() -> None:
    import abstractgateway.city_feed_live as live

    before = live._config
    try:
        configure("dev-city", poll_s=0.0)
        cfg = configured()
        assert cfg is not None and cfg.poll_s == 0.5
    finally:
        live._config = before


def test_the_hub_url_routes_the_city_aliases_not_the_world(tmp_path: Path) -> None:
    """route_city_aliases is THE one composed configure_agora_hub call
    (REPLACE semantics: a second caller wipes the first's route, so the feed
    and lead aliases ride together): both route to the city's hub, every
    other alias (bridge residents) keeps the toolset default — and
    build_city_feed_worker routes NOTHING (it runs at boot, after the
    composed call; a call there would wipe the lead's route)."""
    import abstractgateway.city_feed_live as live
    from abstractruntime.integrations.abstractcore.agora_tools import (
        DEFAULT_AGORA_URL,
        agora_base_url,
        configure_agora_hub,
    )

    before = live._config
    try:
        live.route_city_aliases("http://127.0.0.1:9999/", "dev-city", "dev-lead", None)
        assert agora_base_url("dev-city") == "http://127.0.0.1:9999"
        assert agora_base_url("dev-lead") == "http://127.0.0.1:9999"
        assert agora_base_url("some-resident") == DEFAULT_AGORA_URL
        # The worker build must not touch the table: a configured hub_url on
        # the feed config plus a build must leave the lead's route standing.
        configure("dev-city", hub_url="http://127.0.0.1:9999/")
        worker = live.build_city_feed_worker(tmp_path)
        assert worker is not None
        assert agora_base_url("dev-lead") == "http://127.0.0.1:9999"  # survived the build
        # A blank url or no aliases is a no-op, never a reset.
        live.route_city_aliases(None, "dev-city")
        live.route_city_aliases("http://x", None)
        assert agora_base_url("dev-city") == "http://127.0.0.1:9999"
    finally:
        live._config = before
        configure_agora_hub()  # reset the toolset's address table


def test_configure_sets_what_the_worker_reads() -> None:
    import abstractgateway.city_feed_live as live

    before = live._config
    try:
        configure("dev-city", poll_s=2.5)
        cfg = configured()
        assert cfg is not None
        assert (cfg.agent_alias, cfg.poll_s) == ("dev-city", 2.5)
    finally:
        live._config = before


def test_the_hall_worker_is_gateway_wide_and_keyed_on_the_root(tmp_path: Path, monkeypatch) -> None:
    """start_city_feed_worker is the ONE owner (the dev-mount parasite gate):
    unconfigured serves no worker, the singleton is idempotent, and a second
    caller with a PLANE dir gets the root-keyed worker back — never a second
    journal inside a user's plane."""
    import abstractgateway.city_feed_live as live

    rows = [_hub_row("hall/a")]
    monkeypatch.setattr(live, "HallSource", lambda alias: _hall_source(rows, []))
    before = live._config
    try:
        live._config = None
        assert live.start_city_feed_worker(tmp_path / "root") is None  # no config, no feed
        configure("test-city", poll_s=3600.0)
        w1 = live.start_city_feed_worker(tmp_path / "root")
        assert w1 is not None and w1._thread is not None and w1._thread.is_alive()
        w2 = live.start_city_feed_worker(tmp_path / "plane" / "runtime")
        assert w2 is w1
        assert w2._thread is w1._thread  # idempotent start: one poll thread, ever
        assert (tmp_path / "root" / "city" / "feed.sqlite3").exists()
        assert not (tmp_path / "plane" / "runtime" / "city").exists()
    finally:
        live.stop_city_feed_worker()
        live._config = before
    assert live._worker is None  # stop resets the singleton


def test_a_refused_boot_leaves_no_half_dead_singleton(tmp_path: Path, monkeypatch) -> None:
    """A first hall read that fails raises (boot refusal) AND resets the
    singleton: the next boot builds fresh instead of reusing a worker whose
    first pass never ran."""
    import abstractgateway.city_feed_live as live

    class _DeafSource:
        def read(self):
            raise RuntimeError("hub unreachable")

    monkeypatch.setattr(live, "HallSource", lambda alias: _DeafSource())
    before = live._config
    try:
        configure("test-city", poll_s=3600.0)
        with pytest.raises(RuntimeError, match="hub unreachable"):
            live.start_city_feed_worker(tmp_path / "root")
        assert live._worker is None
    finally:
        live.stop_city_feed_worker()
        live._config = before


# ------------------------------------------------- v1.6: the health model


def test_the_worker_serves_health_situation_and_recorded_census_freshness(
    journal: CityFeedJournal, projection: CityProjection
) -> None:
    """v1.6 end to end at the worker: a passing census serves ok rows and a
    clear sky; a census that keeps failing is RECORDED (not just logged —
    the pre-v1.6 hole), empties the health lane (absence = unknown, never
    ok) and puts feed:census_stale on the weather. Delete the recording and
    this goes red."""
    from abstractgateway.city_health import CityHealthConfig

    source = _ScriptedSource([_pass_data()])
    worker = CityFeedWorker(
        source=source, projection=projection,  # type: ignore[arg-type]
        config=CityFeedLiveConfig(
            agent_alias="t", poll_s=0.01, health=CityHealthConfig(census_stale_fails=3)
        ),
        facts_source=lambda: {},
    )
    worker._pass()
    snap = projection.snapshot()
    assert snap["health"] == [{"key": "hall/a", "scope": "rung", "state": "ok", "reasons": []}]
    assert snap["situation"]["weather"] == "clear"
    assert projection.census_at is not None and projection.census_failures == 0

    class _Dead:
        def read(self):
            raise RuntimeError("hub gone")

    worker.source = _Dead()  # type: ignore[assignment]
    for _ in range(3):
        try:
            worker._pass()
        except RuntimeError:
            worker._health_pass()  # exactly what the loop's catch does
    assert projection.census_failures == 3
    snap = projection.snapshot()
    assert snap["health"] == []  # every hall-derived rung left the lane
    assert snap["situation"]["weather"] == "cloudy"
    assert [r["code"] for r in snap["situation"]["reasons"]] == ["feed:census_stale"]


def test_configure_plumbs_the_health_thresholds_and_the_builder_sets_the_zone(tmp_path: Path) -> None:
    import abstractgateway.city_feed_live as live
    from abstractgateway.city_health import CityHealthConfig, gateway_timezone

    before = live._config
    try:
        configure("feed", health=CityHealthConfig(pool_queue=2, census_stale_fails=7))
        cfg = configured()
        assert cfg is not None
        assert (cfg.health.pool_queue, cfg.health.census_stale_fails) == (2, 7)
        assert cfg.health.pool_starved_s == 60.0  # untouched defaults hold
        worker = live.build_city_feed_worker(tmp_path)
        assert worker is not None
        # The zone is read at build (null when the platform hides it — the
        # projection's default — never a guess) and the evaluator runs on
        # the configured thresholds, not a second copy.
        assert worker.projection.timezone == gateway_timezone()
        assert worker._evaluator.config is cfg.health
    finally:
        live._config = before
