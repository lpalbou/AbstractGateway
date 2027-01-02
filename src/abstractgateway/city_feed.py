"""THE CITY FEED: one read-only stream of the city, a projection of the hall.

Backlog 1222; contract: the design room's v1.3 (005500) + the producer
assertion addendum (010500). The rules this module carries, each with a test
that goes red if its line is deleted (tests/test_gateway_city_feed.py):

- The feed is a PROJECTION — every event derives from a source row (hall
  directory, hall holds, seats, presence, the gateway's own run ledger).
  There is no second truth: the projection's own state rebuilds by replaying
  its journal.
- Keys are IDENTITY-STABLE (the rung's channel name). The ladder position
  travels in the payload (`path`, `parent`); a move is ONE `tree` update on
  the same key.
- A tombstone tombs EXACTLY its rung. Archive never cascades; consumers
  prune only rungs themselves tombstoned (v1.2 — ADR 0059's orphan text).
- ARCHIVE NEVER EDITS POWER: projecting an archive emits one `tree`
  tombstone and ZERO `power` events. A hold's only tombstone is `resumed`.
- Power is ONE ENCODING PER FACT: tree rows carry the hold-free baseline,
  `power` events carry hold rows; effective power is the CONSUMER's
  composition (v1.3 §1).
- Coalescing: the journal prunes intermediate states per (kind, key) but
  never a key's LAST state; pruned `delivery` events fold their count into
  the surviving row (`coalesced`). A resume older than the coalesce floor
  gets the typed `resync`.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

__all__ = [
    "CityFeedJournal",
    "CityProjection",
    "EVENT_KINDS",
    "projection_for",
]

EVENT_KINDS = ("tree", "seat", "presence", "power", "run", "delivery", "resync", "health", "situation")
EVENT_OPS = ("add", "update", "tombstone")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    op TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_kind_key ON events(kind, key, seq);
CREATE TABLE IF NOT EXISTS meta (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())


def _health_mark(row: Mapping[str, Any]) -> Any:
    """What the health wire diffs on: state and the reason-CODE set. Volatile
    details refresh in the snapshot without journaling (v1.6 cadence law)."""
    codes = tuple(sorted(str(r.get("code")) for r in (row.get("reasons") or [])))
    return (row.get("scope"), row.get("state"), codes)


def _situation_mark(row: Mapping[str, Any]) -> Any:
    codes = tuple(sorted(str(r.get("code")) for r in (row.get("reasons") or [])))
    return (row.get("weather"), codes)


class CityFeedJournal:
    """The feed's durable record: feed-minted monotonic seq, replay-identical
    within the coalesce floor. One journal per city."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._listeners: List[Callable[[], None]] = []
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        # House sqlite practice: readers and the committing writer must not
        # exclude each other (an hours-lived SSE reader vs a prune commit).
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    # -- listeners (the SSE loop's wake flag; same idiom as UserEventStream)

    def add_listener(self, fn: Callable[[], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(fn)

        def _off() -> None:
            with self._lock:
                try:
                    self._listeners.remove(fn)
                except ValueError:
                    pass

        return _off

    def _notify(self) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn()
            except Exception:
                continue

    # -- writes

    def append(self, kind: str, key: str, op: str, payload: Mapping[str, Any]) -> int:
        if kind not in EVENT_KINDS:
            raise ValueError(f"unknown city feed kind {kind!r}")
        if op not in EVENT_OPS:
            # A typo'd op would journal silently and resurrect the key on
            # replay (any non-tombstone op is a state-set there).
            raise ValueError(f"unknown city feed op {op!r}")
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    "INSERT INTO events(ts, kind, key, op, payload) VALUES (?,?,?,?,?)",
                    (_now_iso(), str(kind), str(key), str(op), json.dumps(dict(payload), ensure_ascii=False)),
                )
                seq = int(cur.lastrowid or 0)
        self._notify()
        return seq

    # -- reads

    def head(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT MAX(seq) AS head FROM events").fetchone()
            return int(row["head"] or 0)

    def coalesce_floor(self) -> int:
        """The oldest seq from which a replay is contract-complete. A resume
        BELOW the floor must get the typed `resync`."""
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE name='coalesce_floor'").fetchone()
            return int(row["value"]) if row else 0

    def meta_get(self, name: str) -> Optional[str]:
        """A meta row's raw value, or None when the row was never written —
        the distinction carries meaning (the root: absent = never observed)."""
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM meta WHERE name=?", (str(name),)).fetchone()
            return str(row["value"]) if row else None

    def meta_set(self, name: str, value: str) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO meta(name, value) VALUES(?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                    (str(name), str(value)),
                )

    def read(self, *, after: int = 0, limit: int = 500) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT seq, ts, kind, key, op, payload FROM events WHERE seq > ? ORDER BY seq LIMIT ?",
                (int(after), int(limit)),
            ).fetchall()
        out = []
        for r in rows:
            event = {"seq": int(r["seq"]), "ts": r["ts"], "kind": r["kind"], "key": r["key"], "op": r["op"]}
            event["payload"] = json.loads(r["payload"])
            out.append(event)
        return out

    # -- coalescing prune

    def prune(self, *, hot_window: int = 2000) -> Dict[str, int]:
        """Collapse history per (kind, key) outside the hot window: a key's
        LAST row always survives; pruned `delivery` rows fold their count
        into the survivor's `coalesced`. Raises the coalesce floor to the
        highest pruned seq + 1 — resumes below it are told to re-snapshot."""
        pruned = 0
        with self._lock:
            with self._connect() as conn:
                head = int(conn.execute("SELECT MAX(seq) AS h FROM events").fetchone()["h"] or 0)
                cutoff = head - int(hot_window)
                if cutoff <= 0:
                    return {"pruned": 0, "floor": self.coalesce_floor()}
                victims = conn.execute(
                    "SELECT e.seq, e.kind, e.key, e.op, e.payload FROM events e WHERE e.seq <= ? AND e.seq < ("
                    "  SELECT MAX(seq) FROM events l WHERE l.kind = e.kind AND l.key = e.key)",
                    (cutoff,),
                ).fetchall()
                if not victims:
                    return {"pruned": 0, "floor": self.coalesce_floor()}
                fold: Dict[tuple, int] = {}
                for v in victims:
                    if v["kind"] == "delivery":
                        n = int(json.loads(v["payload"]).get("coalesced") or 1)
                        fold[(v["kind"], v["key"])] = fold.get((v["kind"], v["key"]), 0) + n
                highest = max(int(v["seq"]) for v in victims)
                conn.executemany(
                    "DELETE FROM events WHERE seq = ?", [(int(v["seq"]),) for v in victims]
                )
                pruned = len(victims)
                for (kind, key), folded in fold.items():
                    row = conn.execute(
                        "SELECT seq, payload FROM events WHERE kind=? AND key=? ORDER BY seq DESC LIMIT 1",
                        (kind, key),
                    ).fetchone()
                    if row is None:
                        continue
                    payload = json.loads(row["payload"])
                    payload["coalesced"] = int(payload.get("coalesced") or 1) + folded
                    conn.execute(
                        "UPDATE events SET payload=? WHERE seq=?",
                        (json.dumps(payload, ensure_ascii=False), int(row["seq"])),
                    )
                floor = max(self.coalesce_floor(), highest + 1)
                conn.execute(
                    "INSERT INTO meta(name, value) VALUES('coalesce_floor', ?) "
                    "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                    (str(floor),),
                )
        # A raised floor is a stream-visible fact: wake the SSE loops so a
        # client whose cursor the journal can no longer honor hears the typed
        # resync NOW, not at the next unrelated append (prune moves no head,
        # so the timeout poll alone would never notice).
        self._notify()
        return {"pruned": pruned, "floor": floor}


class CityProjection:
    """Current city state + the diff engine. Sources push FULL reads (the
    directory, the hold table, seats, presence) or single facts (runs,
    deliveries); the projection emits exactly the difference as typed journal
    events. State rebuilds from the journal, so the journal stays the one
    durable truth the feed owns."""

    def __init__(self, journal: CityFeedJournal) -> None:
        self.journal = journal
        self._lock = threading.Lock()
        self.tree: Dict[str, Dict[str, Any]] = {}
        self.seats: Dict[str, Dict[str, Any]] = {}
        self.presence: Dict[str, Dict[str, Any]] = {}
        self.holds: Dict[str, Dict[str, Any]] = {}
        self.runs: Dict[str, Dict[str, Any]] = {}
        # Per-room activity baselines (v1.5): {room: {"head": N, "at": t|None}}
        # — the hall's per-room head seq and newest-message time, served in
        # the snapshot as the activity BASELINE (counts and a clock, never
        # content). head counts positions ever minted: it never decreases
        # and includes tombstones.
        self.activity: Dict[str, Dict[str, Any]] = {}
        # Presence journaling window (v1.5): an updated_at-only bump journals
        # only once per window; the value is SERVED in the snapshot so a
        # client's staleness inference keys off the live number, never a
        # constant. The live worker overwrites it from its config.
        self.presence_heartbeat_s: float = 60.0
        self._presence_journaled_at: Dict[str, float] = {}
        # The health lane (v1.6): per-rung rows {scope, state, reasons}. A
        # key ABSENT from the lane is UNKNOWN, never ok — `ok` is a row that
        # says so. The wire journals on (state, reason-code-set) change only;
        # volatile details ("mail 41s ago") refresh in the snapshot without
        # journaling (the presence cadence precedent).
        self.health: Dict[str, Dict[str, Any]] = {}
        self._health_marks: Dict[str, Any] = {}
        # The situation (v1.6): the city's weather — null until the FIRST
        # evaluation (an unknown sky, never a fabricated `clear`). Key ""
        # on the wire, never tombstoned; journals on (weather, code-set)
        # change while the snapshot always serves the fresh evaluated_at.
        self.situation: Optional[Dict[str, Any]] = None
        self._situation_mark: Any = None
        # The gateway host's IANA zone (v1.6) — set by the live builder;
        # null when the platform hides it, NEVER a guessed zone.
        self.timezone: Optional[str] = None
        # Census freshness (v1.6): before this, a failing hall read was only
        # LOGGED — now it is recorded, so staleness can drop hall-derived
        # rungs to unknown and ride the weather as feed:census_stale.
        self.census_at: Optional[float] = None
        self.census_failures: int = 0
        # Failed-run clocks for the weather's trailing window — counted from
        # the live run tap since boot (the run LEDGER stays the record; the
        # projection only counts). Process memory, never journaled.
        self._run_failed_at: List[float] = []
        # The designated root (v1.4): named in the snapshot, never journaled
        # as its own kind (a CHANGE rides as a journaled resync instead). It
        # persists in the journal's meta table so a CHANGE ACROSS A RESTART
        # still journals its resync — client cursors survive restarts, so a
        # process-fresh "first observation" would silently recompose every
        # parentless chain under a reconnecting client (round 5, fix-first).
        self._root: Optional[str] = None
        self._root_seen = False
        raw = self.journal.meta_get("root")
        if raw is not None:
            self._root = json.loads(raw)
            self._root_seen = True
        self._replay()

    # -- rebuild (the projection is a fold of its own journal)

    def _replay(self) -> None:
        after = 0
        while True:
            events = self.journal.read(after=after, limit=1000)
            if not events:
                break
            for e in events:
                after = e["seq"]
                if e["kind"] == "delivery":
                    # v1.5: markers carry the room's head; the fold keeps the
                    # latest one as the activity baseline (old journals
                    # without `head` rebuild nothing — the live worker's
                    # first pass re-records every baseline anyway).
                    head = e["payload"].get("head")
                    if isinstance(head, int):
                        self.activity[e["key"]] = {"head": head, "at": e["payload"].get("at")}
                    continue
                if e["kind"] == "situation":
                    # Never tombstoned; the payload at change time is the
                    # rebuilt present until the first live pass refreshes it.
                    self.situation = dict(e["payload"])
                    continue
                target = {
                    "tree": self.tree, "seat": self.seats, "presence": self.presence,
                    "power": self.holds, "run": self.runs, "health": self.health,
                }.get(e["kind"])
                if target is None:
                    continue
                if e["op"] == "tombstone":
                    target.pop(e["key"], None)
                else:
                    target[e["key"]] = dict(e["payload"])
        # What the journal last SAID about each agent's freshness — the
        # heartbeat window (apply_presence) measures from here, so a restart
        # never re-journals every agent on its first pass.
        self._presence_journaled_at = {
            k: _as_float(v.get("updated_at")) for k, v in self.presence.items()
        }
        # Same restart rule for the v1.6 lanes: the marks say what the
        # journal last SAID, so the first pass after a restart re-journals
        # nothing whose state and reason codes are unchanged.
        self._health_marks = {k: _health_mark(v) for k, v in self.health.items()}
        self._situation_mark = _situation_mark(self.situation) if self.situation else None

    # -- directory (tree): full-read diff; ARCHIVE NEVER EDITS POWER

    def apply_directory(self, channels: List[Mapping[str, Any]]) -> int:
        """`channels`: one row per VISIBLE rung: {key, rung, parent, path,
        archived(bool), archived_by?, archived_at?}. A rung missing from the
        read entirely (a private room's archive arrives as directory
        disappearance — v1.2 §5) projects the same tombstone as an archived
        row. Emits tree events ONLY: the producer assertion (010500) — no
        power event is ever born here."""
        emitted = 0
        with self._lock:
            seen: Dict[str, Mapping[str, Any]] = {str(ch["key"]): ch for ch in channels}
            for key, ch in seen.items():
                if bool(ch.get("archived")):
                    if key in self.tree:
                        payload = {
                            "reason": "archived",
                            "parent": self.tree[key].get("parent"),
                            "by": ch.get("archived_by"),
                            "at": ch.get("archived_at"),
                        }
                        self.tree.pop(key, None)
                        self.journal.append("tree", key, "tombstone", payload)
                        emitted += 1
                    continue
                row = {
                    "rung": ch.get("rung"), "parent": ch.get("parent"),
                    "path": ch.get("path"), "baseline": ch.get("baseline", "on"),
                    # v1.5: the building's architect seat id, null ≡ absent
                    # (no third state) — a seating or unseating diffs into
                    # one ordinary tree update on the same key.
                    "architect": ch.get("architect"),
                }
                old = self.tree.get(key)
                if old is None:
                    self.tree[key] = row
                    self.journal.append("tree", key, "add", row)
                    emitted += 1
                elif old != row:
                    self.tree[key] = row
                    self.journal.append("tree", key, "update", row)
                    emitted += 1
            for key in [k for k in self.tree if k not in seen]:
                payload = {"reason": "archived", "parent": self.tree[key].get("parent")}
                self.tree.pop(key, None)
                self.journal.append("tree", key, "tombstone", payload)
                emitted += 1
        return emitted

    # -- power: holds are their own rows; `resumed` IS the hold's tombstone

    def apply_holds(self, holds: List[Mapping[str, Any]]) -> int:
        """`holds`: {key(scope), by, since, reason?, strength?, ...}. v1.3 §1:
        one encoding per fact — a hold's add and its tombstone are the ONLY
        power events. Every field the source serves beyond the key rides the
        payload (the contract page promises reason/strength to consumers)."""
        emitted = 0
        with self._lock:
            seen = {str(h["key"]): h for h in holds}
            for key, h in seen.items():
                row = {k: v for k, v in h.items() if k != "key"}
                old = self.holds.get(key)
                if old is None:
                    self.holds[key] = row
                    self.journal.append("power", key, "add", row)
                    emitted += 1
                elif old != row:
                    self.holds[key] = row
                    self.journal.append("power", key, "update", row)
                    emitted += 1
            for key in [k for k in self.holds if k not in seen]:
                self.holds.pop(key, None)
                self.journal.append("power", key, "tombstone", {})
                emitted += 1
        return emitted

    # -- seats, presence: full-read diffs with the same shape

    def _diff_simple(self, kind: str, state: Dict[str, Dict[str, Any]], rows: List[Mapping[str, Any]]) -> int:
        emitted = 0
        seen = {str(r["key"]): {k: v for k, v in r.items() if k != "key"} for r in rows}
        for key, row in seen.items():
            old = state.get(key)
            if old is None:
                state[key] = row
                self.journal.append(kind, key, "add", row)
                emitted += 1
            elif old != row:
                state[key] = row
                self.journal.append(kind, key, "update", row)
                emitted += 1
        for key in [k for k in state if k not in seen]:
            state.pop(key, None)
            self.journal.append(kind, key, "tombstone", {})
            emitted += 1
        return emitted

    def apply_seats(self, rows: List[Mapping[str, Any]]) -> int:
        with self._lock:
            return self._diff_simple("seat", self.seats, rows)

    def apply_presence(self, rows: List[Mapping[str, Any]]) -> int:
        """v1.5 cadence rule: an agent whose STATE is unchanged journals a
        presence event at most once per `presence_heartbeat_s` — measured on
        the live rig, updated_at-only bumps were 98% of ALL feed events (one
        per agent per poll pass, state never changing). The projection state
        keeps every fresh updated_at regardless, so the SNAPSHOT never goes
        stale; only the wire quiets down. The contract page states the
        matching client rule: silence is not staleness until the served
        window has passed."""
        emitted = 0
        with self._lock:
            seen = {str(r["key"]): {k: v for k, v in r.items() if k != "key"} for r in rows}
            for key, row in seen.items():
                old = self.presence.get(key)
                fresh = _as_float(row.get("updated_at"))
                if old is None:
                    self.presence[key] = row
                    self._presence_journaled_at[key] = fresh
                    self.journal.append("presence", key, "add", row)
                    emitted += 1
                    continue
                state_changed = row.get("state") != old.get("state")
                last = self._presence_journaled_at.get(key, 0.0)
                # A clock that went BACKWARDS (hub restart, skew) is news —
                # staying silent would hold followers on a FUTURE updated_at
                # past the served window, a wrong staleness verdict for an
                # alive agent. An IDENTICAL row never journals, whatever the
                # window says (so window 0 restores the pre-1.5 wire, not a
                # chattier one).
                window_passed = fresh - last >= self.presence_heartbeat_s
                regressed = fresh < last
                changed = row != old
                self.presence[key] = row  # the snapshot is always the present
                if state_changed or (changed and (window_passed or regressed)):
                    self._presence_journaled_at[key] = fresh
                    self.journal.append("presence", key, "update", row)
                    emitted += 1
            for key in [k for k in self.presence if k not in seen]:
                self.presence.pop(key, None)
                self._presence_journaled_at.pop(key, None)
                self.journal.append("presence", key, "tombstone", {})
                emitted += 1
        return emitted

    # -- runs and deliveries: single facts from the gateway's own side

    def apply_run(self, run_id: str, state: str, room_key: Optional[str],
                  *, at: Optional[float] = None) -> int:
        from .events_stream import TERMINAL_STATUSES

        with self._lock:
            key = str(run_id)
            row = {"state": str(state), "room": room_key}
            terminal = str(state) in TERMINAL_STATUSES
            if terminal:
                if key in self.runs:
                    self.runs.pop(key, None)
                    if str(state) == "failed":
                        # The weather's trailing window counts run FAILURES
                        # (v1.6) — recorded on the journaled tombstone, so a
                        # re-reported terminal state never double-counts.
                        self._run_failed_at.append(time.time() if at is None else float(at))
                        del self._run_failed_at[:-1000]
                    return self.journal.append("run", key, "tombstone", row)
                return 0
            old = self.runs.get(key)
            if old == row:
                return 0
            op = "add" if old is None else "update"
            self.runs[key] = row
            return self.journal.append("run", key, op, row)

    def apply_delivery(self, room_key: str, message_id: str, *, count: int = 1,
                       head: Optional[int] = None) -> int:
        """An opaque-id activity marker — never a body (contract §delivery).
        `count` folds a source-side gap (the hall's head seq advanced by n
        since the last pass) into one marker, same semantics as the
        coalescer's own folding. `head` (v1.5) is the room's mail head after
        this advance: a consumer reconciles its total to the head instead of
        doing baseline+increment arithmetic."""
        payload: Dict[str, Any] = {"id": str(message_id), "coalesced": max(1, int(count))}
        if head is not None:
            payload["head"] = int(head)
        return self.journal.append("delivery", str(room_key), "add", payload)

    def apply_activity(self, rows: Mapping[str, Mapping[str, Any]]) -> int:
        """The hall's per-room activity baselines, one full read per pass
        (v1.5): `rows` is {room: {"head": last_seq, "at": last_at|None}}.
        Owns the gap logic the live worker used to keep privately: a head
        that ADVANCED past what the journal knows journals one weighted
        marker carrying the new head and clock. "First sight is a silent
        baseline" is encoded by `prev is None` ALONE — a restart rebuilds
        prev from the journal, so mail that arrived during downtime journals
        its gap instead of being swallowed (the review's lying-baseline
        hole). A room absent from the read drops its baseline (its tree rung
        is tombstoning in the same pass — the snapshot serves the present);
        a head that went BACKWARDS (the hall's epoch broke) is adopted
        silently — the lower head IS the consumer's signal to re-read."""
        emitted = 0
        with self._lock:
            seen: Dict[str, Dict[str, Any]] = {}
            for room, row in rows.items():
                try:
                    head = int(row.get("head"))  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    continue
                seen[str(room)] = {"head": head, "at": row.get("at")}
            for room, row in seen.items():
                prev = self.activity.get(room)
                self.activity[room] = row
                prev_head = prev.get("head") if prev else None
                if isinstance(prev_head, int) and row["head"] > prev_head:
                    self.journal.append(
                        "delivery", room, "add",
                        {"id": str(row["head"]), "coalesced": row["head"] - prev_head,
                         "head": row["head"], "at": row.get("at")},
                    )
                    emitted += 1
            for room in [r for r in self.activity if r not in seen]:
                self.activity.pop(room, None)
        return emitted

    # -- the health lane and the situation (v1.6, design card 153500)

    def run_failures_in(self, window_s: float, *, now: Optional[float] = None) -> int:
        """Failed runs within the trailing window — the weather's
        `runs:failures` input. Counted from the live run tap since boot (a
        restart starts a new weather epoch; the run LEDGER stays the record)."""
        now = time.time() if now is None else float(now)
        with self._lock:
            cutoff = now - float(window_s)
            self._run_failed_at = [t for t in self._run_failed_at if t >= cutoff]
            return len(self._run_failed_at)

    def note_census(self, ok: bool, *, at: Optional[float] = None) -> None:
        """The hall read's outcome, recorded — before v1.6 a failing census
        was only LOGGED, which made the unknown law unenforceable."""
        with self._lock:
            if ok:
                self.census_at = time.time() if at is None else float(at)
                self.census_failures = 0
            else:
                self.census_failures += 1

    def apply_health_pass(self, *, census_fresh: bool, now: Optional[float] = None,
                          activity_fresh_s: float = 600.0) -> int:
        """Recompute every rung's health row from the projection's own state
        and diff it into the lane. Phase 1 (the card's §3, as amended):

        - census stale → NO rows: every hall-derived rung leaves the lane,
          and ABSENCE IS UNKNOWN, never ok (the §0 law). Phase 1 has no
          non-hall rung source, so the lane empties entirely.
        - `feed:orphaned` (the problems-lane registry's one class): a served
          rung whose NAMING parent is absent from the served tree —
          tombstoning a parent never cascades (ADR 0059), so its children
          stay served, orphaned. A parentless top-level rung is NOT an
          orphan. Severity: attention_required.
        - `working`: the rung's mail advanced within `activity_fresh_s`
          (the v1.5 `at` clocks — one clock, no skew).
        - `ok`: a ROW that says so (census fresh, no wired attention source
          names this rung) — never the absence of news.

        The wire journals on (state, reason-code-set) change only; volatile
        details ("mail 41s ago") refresh in the snapshot silently."""
        now = time.time() if now is None else float(now)
        emitted = 0
        with self._lock:
            rows: Dict[str, Dict[str, Any]] = {}
            if census_fresh:
                for key, tree_row in self.tree.items():
                    parent = tree_row.get("parent")
                    if parent and parent not in self.tree:
                        rows[key] = {
                            "scope": "rung", "state": "attention_required",
                            "reasons": [{"code": "feed:orphaned",
                                         "detail": f"parent {parent!r} is not in the served tree"}],
                        }
                        continue
                    at = _as_float((self.activity.get(key) or {}).get("at"))
                    if at > 0 and now - at <= float(activity_fresh_s):
                        rows[key] = {
                            "scope": "rung", "state": "working",
                            "reasons": [{"code": "activity:fresh",
                                         "detail": f"mail {max(0, int(now - at))}s ago"}],
                        }
                    else:
                        rows[key] = {"scope": "rung", "state": "ok", "reasons": []}
            for key, row in rows.items():
                mark = _health_mark(row)
                old = self._health_marks.get(key)
                self.health[key] = row  # the snapshot serves fresh details
                if old is None:
                    self._health_marks[key] = mark
                    self.journal.append("health", key, "add", row)
                    emitted += 1
                elif old != mark:
                    self._health_marks[key] = mark
                    self.journal.append("health", key, "update", row)
                    emitted += 1
            for key in [k for k in self.health if k not in rows]:
                self.health.pop(key, None)
                self._health_marks.pop(key, None)
                # Tombstone = the key LEFT the health lane → unknown, NOT ok.
                self.journal.append("health", key, "tombstone", {})
                emitted += 1
        return emitted

    def apply_situation(self, situation: Mapping[str, Any]) -> int:
        """The city's weather. The snapshot always serves the fresh row
        (evaluated_at moves every pass); the WIRE journals only when the
        weather or the reason-code set changes — the diff law that kept
        presence from machine-gunning (v1.5) applies verbatim here. Never
        tombstoned: the situation is always something, even `clear`."""
        row = {
            "weather": str(situation.get("weather")),
            "reasons": list(situation.get("reasons") or []),
            "evaluated_at": situation.get("evaluated_at"),
        }
        with self._lock:
            mark = _situation_mark(row)
            first = self.situation is None and self._situation_mark is None
            self.situation = row
            if self._situation_mark == mark:
                return 0
            self._situation_mark = mark
            return self.journal.append("situation", "", "add" if first else "update", row)

    # -- the snapshot: the present, seq-stamped; never history

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "seq": self.journal.head(),
                "root": self._root,
                "tree": [{"key": k, **v} for k, v in sorted(self.tree.items())],
                "holds": [{"key": k, **v} for k, v in sorted(self.holds.items())],
                "seats": [{"key": k, **v} for k, v in sorted(self.seats.items())],
                "presence": [{"key": k, **v} for k, v in sorted(self.presence.items())],
                "runs": [{"key": k, **v} for k, v in sorted(self.runs.items())],
                # v1.5: the activity BASELINE (per-room mail heads — counts,
                # never content) and the presence heartbeat window, served so
                # a client's staleness rule follows the live flag value.
                "activity": [{"key": k, **v} for k, v in sorted(self.activity.items())],
                "presence_heartbeat_s": self.presence_heartbeat_s,
                # v1.6: the health lane (a key ABSENT here is unknown, never
                # ok), the weather (null until the FIRST evaluation — an
                # unknown sky, never a fabricated `clear`), and the host's
                # IANA zone (null when the platform hides it, never guessed).
                "health": [{"key": k, **v} for k, v in sorted(self.health.items())],
                "situation": dict(self.situation) if self.situation else None,
                "timezone": self.timezone,
                # v1.6: census freshness is SERVED, not just recorded —
                # `at` is null when THIS process has never read its hall
                # (e.g. a gateway serving without a hub identity replays old
                # journal rows): the consumer's tell to render hall-derived
                # health and the sky as unknown-age history, never the
                # present.
                "census": {"at": self.census_at, "failures": self.census_failures},
            }

    # -- the designated root (v1.4): named in the snapshot, change = resync

    def apply_root(self, root: Any) -> int:
        """The hub's designated root — the city-wide switch's key. None means
        no root is designated OR the feed's seat cannot see it (the hub
        redacts a private root from non-operator readers); both compose the
        same: no city-wide switch. A CHANGE after the first observation EVER
        (meta-absent, not process-fresh) recomposes every parentless chain,
        so it rides as a journaled resync (full envelope, with id) telling
        followers to re-snapshot. Resync BEFORE state, all under the lock: a
        failed append leaves the state unflipped so the next pass retries,
        and a snapshot can never show a new root whose resync does not exist."""
        value = str(root).strip() if isinstance(root, str) and str(root).strip() else None
        with self._lock:
            if self._root_seen and value == self._root:
                return 0
            seq = 0
            if self._root_seen:
                seq = self.journal.append("resync", "", "update", {"reason": "root_changed"})
            self._root = value
            self._root_seen = True
            self.journal.meta_set("root", json.dumps(value))
            return seq

    # -- the source's epoch broke (hub events_reset): tell followers, re-read

    def signal_resync(self) -> int:
        return self.journal.append("resync", "", "update", {})


# One projection per city (per gateway data dir) — the same instance the
# routes serve and the source adapters feed; the journal file makes it
# durable across processes, the cache makes it one per process.
_projections: Dict[str, CityProjection] = {}
_projections_lock = threading.Lock()


def projection_for(data_dir: Path) -> CityProjection:
    key = str(Path(data_dir).resolve())
    with _projections_lock:
        existing = _projections.get(key)
        if existing is not None:
            return existing
        projection = CityProjection(CityFeedJournal(Path(key) / "city" / "feed.sqlite3"))
        _projections[key] = projection
        return projection
