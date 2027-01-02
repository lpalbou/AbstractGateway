"""The city feed's live wiring (backlog 1222): hall source, worker, run tap.

The hall is the agora hub. The hub's own design makes its event stream
invalidation HINTS and the read surfaces authoritative ("a tree mirror
re-reads the directory row it owns" — agorahub service.py), so v1 is a
one-pass reader on an interval: `GET /channels?include_members=true&
include_archived=true` (the 0193 census read — one request serves the tree,
the holds, the seats AND the per-room head seq) plus `GET /presence`. The
WS hint follower (families `channel_meta`/`store_write`, `events_reset`) is
the queued latency upgrade, not a semantic change: the projection diffs
full reads, so cadence only delays events, never corrupts them.

IDENTITY (H8, the agora bridge's rule): this module threads a NON-secret
agent alias; the hub address and the key are runtime's agora toolset
configuration (`agora_base_url`, `AGORA_API_KEY__<ALIAS>` resolved at call
time). Secrets never rest in gateway config or state.

CONFIGURATION is flags, never env: `abstractgateway serve
--city-hub-agent <alias> [--city-feed-poll-s N]` calls `configure(...)`
before the service builds (the `--flows-dir` precedent).

FAIL LOUDLY (the seams rule): the first read probes the hub for
`include_members` (agora-0193). A hub that serves rows without member
lists on rooms we are told we are a member of predates the census read —
the worker refuses to start instead of projecting a city with no seats.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .city_feed import CityProjection, projection_for
from .city_health import CityHealthConfig, WeatherEvaluator, gather_gateway_facts, gateway_timezone

logger = logging.getLogger("abstractgateway.city_feed")

__all__ = [
    "CityFeedLiveConfig",
    "CityFeedWorker",
    "HallSource",
    "build_city_feed_worker",
    "configure",
    "configured",
    "observe_run",
    "route_city_aliases",
    "start_city_feed_worker",
    "stop_city_feed_worker",
]


@dataclass(frozen=True)
class CityFeedLiveConfig:
    agent_alias: str
    poll_s: float = 5.0
    hub_url: Optional[str] = None  # None = the toolset's default hub
    prune_every_passes: int = 720  # with poll_s=5: about once an hour
    prune_hot_window: int = 2000
    # v1.5 cadence: an unchanged-state presence row journals at most once per
    # window. 0 journals every bump (the pre-1.5 wire). Served in the
    # snapshot so clients key staleness off the live value.
    presence_heartbeat_s: float = 60.0
    # v1.6: the health model's thresholds — the --city-health-* flag family.
    health: CityHealthConfig = field(default_factory=CityHealthConfig)


_config: Optional[CityFeedLiveConfig] = None


def configure(agent_alias: str, *, poll_s: float = 5.0, hub_url: Optional[str] = None,
              presence_heartbeat_s: float = 60.0,
              health: Optional[CityHealthConfig] = None) -> None:
    """Called by the CLI (`serve --city-hub-agent [--city-hub-url]`), before
    the service builds. The hub ADDRESS is configuration and arrives here as
    a parameter (the agora toolset's own rule — env carries only the
    `AGORA_API_KEY*` credentials)."""
    global _config
    alias = str(agent_alias or "").strip()
    if not alias:
        raise ValueError("--city-hub-agent requires a non-empty agent alias")
    # Below half a second the interval is a hub-hammering busy loop, not a
    # poll; the clamp keeps a typo'd 0 from becoming one.
    _config = CityFeedLiveConfig(
        agent_alias=alias,
        poll_s=max(0.5, float(poll_s)),
        hub_url=(str(hub_url).strip().rstrip("/") or None) if hub_url else None,
        presence_heartbeat_s=max(0.0, float(presence_heartbeat_s)),
        health=health if health is not None else CityHealthConfig(),
    )


def configured() -> Optional[CityFeedLiveConfig]:
    return _config


def route_city_aliases(hub_url: Optional[str], *aliases: Optional[str]) -> None:
    """THE one composed `configure_agora_hub` call in the serve process —
    REPLACE semantics makes it a single-owner function (round 4's fragility
    note, now load-bearing: the feed alias and the lead alias both route
    here; a second independent caller would silently wipe the first's
    route). Every other alias (bridge residents) keeps the toolset default."""
    url = (str(hub_url).strip().rstrip("/") or None) if hub_url else None
    routed = [str(a).strip() for a in aliases if a and str(a).strip()]
    if not url or not routed:
        return
    from abstractruntime.integrations.abstractcore.agora_tools import configure_agora_hub

    configure_agora_hub(alias_urls={alias: url for alias in routed})


class HallSource:
    """One-pass reads of the hall, as the configured hub identity."""

    def __init__(self, alias: str) -> None:
        # The import IS the seam: runtime's agora toolset owns the hub
        # address and the per-alias key resolution. Renamed or absent, this
        # raises at build — never a silently hall-less feed.
        from abstractruntime.integrations.abstractcore.agora_tools import _request

        self._alias = alias
        self._request = _request
        self._members_seen = False
        self._status_blind = False  # loud-once latch for an unreadable GET /status

    def read(self) -> Dict[str, Any]:
        """The census: tree, holds, seats, deliveries from ONE directory
        read (0193), presence from its own endpoint."""
        rows = self._request(
            "GET", "/channels",
            query={"include_members": "true", "include_archived": "true"},
            alias=self._alias,
        )
        if not isinstance(rows, list):
            raise RuntimeError(f"the hub's /channels answered {type(rows).__name__}, not a list")
        if rows and not any("members" in r for r in rows):
            # agora-0193: member lists attach to every row the caller is a
            # member of, and to ALL rows for the operator. A census with no
            # list anywhere means either a hub that predates
            # include_members, or an alias that holds no seat and is not the
            # operator — both project a city with no seats, silently.
            raise RuntimeError(
                "the hub's census carries no member lists: either the hub "
                "predates include_members (agora-0193) or the configured "
                "alias holds no seat and is not the hub operator. Use an "
                "operator alias (or join rooms); the feed refuses to run "
                "half-blind."
            )
        by_name: Dict[str, Mapping[str, Any]] = {str(r.get("name")): r for r in rows}

        def _parent(name: str) -> Optional[str]:
            # The ladder's structure fields ride TOP-LEVEL on the census row
            # (the hub's 0173 `_structure_of` spread) — there is no `meta`
            # key on the wire.
            parent = by_name[name].get("parent")
            return str(parent) if parent else None

        def _path(name: str) -> List[str]:
            chain, cursor = [name], name
            for _ in range(32):  # the hub's own parent-walk bound
                parent = _parent(cursor)
                if not parent or parent in chain or parent not in by_name:
                    break
                chain.append(parent)
                cursor = parent
            return list(reversed(chain))

        channels: List[Dict[str, Any]] = []
        holds: List[Dict[str, Any]] = []
        seats: Dict[str, List[Dict[str, Any]]] = {}
        deliveries: Dict[str, Dict[str, Any]] = {}
        for name, r in by_name.items():
            # The census row's archive fact is the boolean `archived` — the
            # row never carries archived_at/by (those live behind the
            # per-room door). Only PUBLIC archived rooms appear (operator
            # census); a PRIVATE room that archives VANISHES for everyone,
            # and a non-operator's census delists all archived rooms — both
            # reach the same tombstone through the disappearance diff.
            # (Countersigned: agorahub swarm 474fab2, room post 033000.)
            archived = bool(r.get("archived"))
            # The architect (v1.5): the census serves it top-level, null when
            # unset — null ≡ absent, NO third state (hub's normal form; a
            # non-string or empty value projects the same null). The field
            # rides the tree row, so a seating reaches consumers as one
            # ordinary tree update on the same key.
            architect = r.get("architect")
            architect = architect if isinstance(architect, str) and architect.strip() else None
            channels.append(
                {
                    "key": name,
                    "rung": r.get("kind"),
                    "parent": _parent(name),
                    "path": _path(name),
                    "archived": archived,
                    "baseline": "on",  # the hub has no non-hold power: absence = on
                    "architect": architect,
                }
            )
            power = r.get("power_own")
            if isinstance(power, dict) and not power.get("on", True):
                hold = {
                    "key": name,
                    "by": power.get("switched_by"),
                    "since": power.get("since"),
                }
                # reason/strength are optional on the wire: present when the
                # switch carries them, never a None placeholder.
                for field in ("reason", "strength"):
                    if power.get(field) is not None:
                        hold[field] = power.get(field)
                holds.append(hold)
            for m in r.get("members") or []:
                agent = str(m.get("id") or "")
                if agent:
                    seats.setdefault(agent, []).append({"room": name, "role": m.get("role")})
            if not archived:
                # v1.5 activity baseline: head = positions ever minted
                # (monotonic, tombstones included); at = newest message
                # time, null for a message-less room. Counts and a clock,
                # never content.
                deliveries[name] = {"head": int(r.get("last_seq") or 0), "at": r.get("last_at")}

        presence_rows = self._request("GET", "/presence", alias=self._alias)
        presence = [
            {"key": str(p.get("agent_id")), "state": p.get("state"), "updated_at": p.get("updated_at")}
            for p in (presence_rows if isinstance(presence_rows, list) else [])
            if p.get("agent_id")
        ]
        seat_rows = [
            {"key": agent, "rooms": sorted(rooms, key=lambda x: str(x["room"]))}
            for agent, rooms in seats.items()
        ]
        # The designated root (v1.4) rides the hub's GET /status — a bearer
        # door for operators and REPORTING delegates; the hub serves null for
        # an undesignated root AND for a private root it redacts from this
        # reader. A seat that cannot read the door at all degrades LOUDLY
        # (one warning, root stays null) rather than refusing the feed: the
        # census itself needs only a seated alias.
        root: Optional[str] = None
        try:
            status = self._request("GET", "/status", alias=self._alias)
        except RuntimeError as e:
            # _request maps HTTP and transport failures to RuntimeError —
            # exactly the refused/unreachable door this lane tolerates. A
            # bug in our own mapping below must NOT land here: it crashes
            # the pass (boot refusal on the first read) instead of hiding
            # behind a permissions warning.
            if not self._status_blind:
                self._status_blind = True
                logger.warning(
                    "city feed: the hub's GET /status is not readable by alias %r "
                    "(operators and reporting delegates only) — the designated "
                    "root stays unknown and the snapshot serves root: null (%s)",
                    self._alias,
                    e,
                )
        else:
            self._status_blind = False
            raw = status.get("root") if isinstance(status, dict) else None
            root = str(raw).strip() if isinstance(raw, str) and str(raw).strip() else None
        return {
            "channels": channels,
            "holds": holds,
            "seats": seat_rows,
            "presence": presence,
            "deliveries": deliveries,
            "root": root,
        }


class CityFeedWorker:
    """One background thread: read the hall, diff into the projection, prune.

    A hall read failure after start is logged and retried at the next tick
    (the hub being down must not take the gateway down); the FIRST read runs
    at start() and raises — a misconfigured feed refuses loudly at boot."""

    def __init__(self, *, source: HallSource, projection: CityProjection, config: CityFeedLiveConfig,
                 facts_source: Optional[Callable[[], Dict[str, Any]]] = None) -> None:
        self.source = source
        self.projection = projection
        self.config = config
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._passes = 0
        # v1.6: the weather's gateway-local inputs and thresholds. The facts
        # source is injectable so gates drive the evaluation with named
        # inputs instead of this process's live pools.
        self._facts_source = facts_source or gather_gateway_facts
        self._evaluator = WeatherEvaluator(config.health)

    def _pass(self) -> None:
        try:
            data = self.source.read()
        except Exception:
            # The census outcome is RECORDED, not just logged (v1.6): the
            # staleness rule and feed:census_stale key off this counter.
            self.projection.note_census(False)
            raise
        self.projection.note_census(True)
        # Root first: a changed root journals the resync BEFORE this pass's
        # diffs, so a follower's re-snapshot never precedes the recomposition.
        self.projection.apply_root(data.get("root"))
        self.projection.apply_directory(data["channels"])
        self.projection.apply_holds(data["holds"])
        self.projection.apply_seats(data["seats"])
        self.projection.apply_presence(data["presence"])
        # The projection owns the activity baselines and the gap logic
        # (v1.5): first sight of a room is a silent baseline (prev is None),
        # while a restart's rebuilt baselines journal the downtime gap.
        self.projection.apply_activity(data["deliveries"])
        self._health_pass()
        self._passes += 1
        if self._passes % max(1, self.config.prune_every_passes) == 0:
            pruned = self.projection.journal.prune(hot_window=self.config.prune_hot_window)
            if pruned["pruned"]:
                logger.info("city feed pruned %s rows (floor %s)", pruned["pruned"], pruned["floor"])

    def _health_pass(self, *, now: Optional[float] = None) -> None:
        """The v1.6 evaluation, once per census pass (the card's §4 cadence):
        rung rows from the projection's own state, then the weather from the
        gateway facts — both diff-law, so an unchanged city journals nothing."""
        cfg = self.config.health
        now = time.time() if now is None else float(now)
        failures = self.projection.census_failures
        stale = failures >= max(1, cfg.census_stale_fails)
        self.projection.apply_health_pass(
            census_fresh=not stale, now=now, activity_fresh_s=cfg.activity_fresh_s,
        )
        situation = self._evaluator.evaluate(
            self._facts_source(),
            run_failures=self.projection.run_failures_in(cfg.run_window_s, now=now),
            census_stale=stale,
            census_detail=(f"{failures} consecutive hall census failures" if stale else None),
            now=now,
        )
        self.projection.apply_situation(situation)

    def start(self) -> None:
        if self._thread is not None:
            return  # already polling; a second start must not grow a twin thread
        self._pass()  # loud: a boot that cannot read its hall refuses
        self._thread = threading.Thread(target=self._loop, name="city-feed-hall", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.config.poll_s):
            try:
                self._pass()
            except Exception:  # noqa: BLE001 - hub down must not kill the loop; next tick retries
                logger.warning("city feed hall read failed; retrying next tick", exc_info=True)
                # The health lanes still speak while the hall is dark: enough
                # consecutive failures drop every hall-derived rung to
                # unknown and put feed:census_stale on the weather (v1.6).
                try:
                    self._health_pass()
                except Exception:  # noqa: BLE001 - diagnostics must not kill the loop either
                    logger.warning("city health pass failed after census failure", exc_info=True)

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None:
            t.join(timeout=10.0)
            self._thread = None


def build_city_feed_worker(data_dir: Path) -> Optional[CityFeedWorker]:
    """A worker when `--city-hub-agent` was given, None otherwise (the doors
    still serve the gateway's own projection)."""
    cfg = configured()
    if cfg is None:
        return None
    # Hub routing happens ONCE, in the CLI serve handler via
    # route_city_aliases — never here: this build runs at boot, AFTER the
    # composed call, and a second configure_agora_hub call (REPLACE
    # semantics) would silently wipe the lead alias's route.
    projection = projection_for(Path(data_dir))
    # The projection SERVES the window (snapshot.presence_heartbeat_s) and
    # enforces it in apply_presence; the flag's value flows in here.
    projection.presence_heartbeat_s = cfg.presence_heartbeat_s
    # v1.6: the host's IANA zone, read once at build — null when the
    # platform hides it, never a guessed zone (an unconfigured projection
    # serves null too, which composes the same).
    projection.timezone = gateway_timezone()
    return CityFeedWorker(
        source=HallSource(cfg.agent_alias),
        projection=projection,
        config=cfg,
    )


# The hall worker is GATEWAY-WIDE, never per service (the backlog exec runner
# and the entity mailbox workers set the precedent): in multi-user mode the
# per-principal services are built lazily on first request, so anything a
# service owned would never start at boot — and a worker built per principal
# service would plant a parasitic journal inside each user's plane.
_worker: Optional[CityFeedWorker] = None
_worker_lock = threading.Lock()


def start_city_feed_worker(root_data_dir: Path) -> Optional[CityFeedWorker]:
    """One hall worker per process, keyed on the ROOT data dir — one city per
    gateway. Idempotent. The first call runs the first hall read inline and
    raises on a hub the feed cannot read: a boot refusal, never a quiet
    empty city."""
    global _worker
    if configured() is None:
        return None
    with _worker_lock:
        if _worker is None:
            _worker = build_city_feed_worker(Path(root_data_dir))
        if _worker is not None:
            try:
                _worker.start()
            except Exception:
                _worker = None  # a refused boot leaves no half-dead singleton behind
                raise
        return _worker


def stop_city_feed_worker() -> None:
    global _worker
    with _worker_lock:
        worker = _worker
        _worker = None
    if worker is not None:
        worker.stop()


def observe_run(run: Any) -> None:
    """The run tap (events_stream.record_run_* call it): every ACTIVE
    projection learns the run's state. The feed is a projection, never the
    record — a journal failure degrades the feed and is said out loud, it
    never fails the run path."""
    from .city_feed import _projections

    if not _projections:
        return
    rid = str(getattr(run, "run_id", "") or "")
    raw = getattr(run, "status", None)
    status = str(getattr(raw, "value", raw) or "").strip().lower()
    if not rid or not status:
        return
    for projection in list(_projections.values()):
        try:
            projection.apply_run(rid, status, None)
        except Exception:  # noqa: BLE001 - the feed is a projection, the run store is the record
            logger.warning("city feed run tap failed for run %s", rid, exc_info=True)
