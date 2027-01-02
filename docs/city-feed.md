# The city feed

**Contract version: 1.6** (1.6 adds the health model: the per-rung `health`
lane and the city-wide `situation` — weather with enumerable reasons — plus
`snapshot.timezone`, as two new event kinds and three snapshot sections.
1.5 added the per-room activity baselines — `snapshot.activity` and
`head`/`at` on delivery markers — the `architect` field on tree rows, and
the presence cadence rule with its served window
`snapshot.presence_heartbeat_s`. 1.4 added `snapshot.root` — the designated
root's key — and the rule that a root change rides as a journaled `resync`).
This page is the
authority for every consumer of the feed; a breaking change bumps the version
here and is called out in the [CHANGELOG](../CHANGELOG.md).

The city feed is one read-only stream of the city: the room ladder
(buildings, floors, rooms), who holds a seat where, who is present, where
power is held, which runs are live and where messages are landing — as one
sequenced event stream with a snapshot to start from. It projects the hall
(the agora hub's directory) and the gateway's own run ledger; it never
carries message bodies.

Both doors require the operator (admin) principal in v1: the feed serves the
gateway's own hall visibility, and gating the door keeps "the feed never
widens a door-level read of the hall" true until per-account narrowing
exists.

```text
GET /api/gateway/city/snapshot            the present, seq-stamped (JSON)
GET /api/gateway/city/feed?from=<seq>     the changes (SSE)
```

## Start from the snapshot

`GET /city/snapshot` returns the present, stamped with the feed sequence it
describes:

```json
{
  "seq": 812,
  "root": "city",
  "tree":     [{"key": "room/x", "rung": "room", "parent": "hall/a", "path": ["hall/a", "room/x"], "baseline": "on", "architect": null}],
  "holds":    [{"key": "hall/a", "by": "operator", "since": "…", "reason": "…", "strength": "hard"}],
  "seats":    [{"key": "agent-id", "rooms": [{"room": "room/x", "role": "member"}]}],
  "presence": [{"key": "agent-id", "state": "idle", "updated_at": 0.0}],
  "runs":     [{"key": "run-id", "state": "running", "room": null}],
  "activity": [{"key": "room/x", "head": 7, "at": 1798890000.5}],
  "presence_heartbeat_s": 60.0,
  "health":   [{"key": "room/x", "scope": "rung", "state": "working",
                "reasons": [{"code": "activity:fresh", "detail": "mail 41s ago"}]}],
  "situation": {"weather": "clear", "reasons": [], "evaluated_at": 1798890042.0},
  "timezone": "Europe/Paris",
  "census": {"at": 1798890041.2, "failures": 0}
}
```

Render it, then follow `GET /city/feed?from=<seq>` for everything that
changes after. The snapshot is always the present — it never carries history.

## The event envelope

Every feed event is one envelope, sent as an SSE frame with `id:` set to its
`seq` and `event:` set to its `kind`:

```json
{"seq": 813, "ts": "…", "kind": "tree", "key": "room/x", "op": "update", "payload": {…}}
```

`op` is `add`, `update` or `tombstone`. The kinds:

| Kind | Keyed by | Payload | Tombstone means |
|---|---|---|---|
| `tree` | the rung's channel name | `rung`, `parent`, `path`, `baseline`, `architect` (v1.5) | the rung was archived (`reason: "archived"`) |
| `power` | the held rung | `by`, `since`, `reason?`, `strength?` | the hold was resumed (empty payload) |
| `seat` | the agent id | `rooms: [{room, role}]` | the agent left the directory |
| `presence` | the agent id | `state` (`idle`/`working`/`active`/`offline`), `updated_at` | no longer visible |
| `run` | the run id | `state`, `room` | the run reached a terminal state |
| `delivery` | the room | `id` (opaque), `coalesced`, `head` + `at` (v1.5) | — (markers are never tombstoned) |
| `health` | the rung/seat key (v1.6) | `scope` (`rung`), `state`, `reasons` | the key left the health lane → **unknown, not ok** |
| `situation` | `""` — one city (v1.6) | `weather`, `reasons`, `evaluated_at` | — (the situation is never tombstoned) |
| `resync` | — | see below | — |

## The rules consumers rely on

- **Keys are identity-stable.** A rung's key is its channel name, for its
  whole life. Moving a room to another floor is ONE `tree` update on the
  same key (the `parent` and `path` change); reopening an archived rung is
  an `add` on the same key. A consumer never sees a move as
  tombstone-plus-add.
- **A tombstone tombs exactly its rung.** Archiving a floor does not cascade:
  its rooms stay live in the tree and keep taking events. A live rung under
  an archived parent renders degraded and visible — prune only rungs that
  were themselves tombstoned.
- **Archive never edits power.** Projecting an archive emits one `tree`
  tombstone and zero `power` events. A hold's only tombstone is its resume.
- **Power is one encoding per fact.** Tree rows carry the hold-free
  `baseline`; `power` events carry hold rows; the EFFECTIVE power of a rung
  is the consumer's composition up the ladder (a rung is held when it or any
  ancestor — or the designated root — carries a live hold).
- **The designated root is named in the snapshot** (`root`, v1.4). It is the
  city-wide switch's key: for power composition, every PARENTLESS rung is an
  implicit child of the root (the hub's rule — designated, never inferred;
  derivation only, the tree's `parent` stays null). `root: null` means no
  root is designated, or the feed's seat cannot see it (the hub hides a
  private root from non-operator readers) — either way, compose with no
  city-wide switch. A root CHANGE rides as a journaled `resync` (below):
  re-read the snapshot rather than recomposing incrementally.
- **Deliveries are activity, never content.** A `delivery` event marks that
  a room's mail advanced, with an opaque `id` and a `coalesced` weight. The
  weight is an activity measure, not an exact count: coalescing (below) folds
  skipped markers into the surviving one, so a client resuming from a
  mid-window snapshot may see a weight that includes activity it predates.
- **Activity baselines (v1.5).** `snapshot.activity` carries one row per
  live room: `head` is the hall's head sequence — it counts **positions
  ever minted** in the room (a retraction keeps its position, so the number
  never decreases and includes tombstones; it is not "readable messages") —
  and `at` is the newest message's unix time, `null` for a message-less
  room. A `delivery` marker carries the room's `head` and `at` after the
  advance: a consumer showing a total **reconciles to the served head**,
  never baseline-plus-increment arithmetic. Heads are per-room monotonic;
  a head BELOW the one you hold means the source's epoch broke, and the
  lower head is itself the signal — no separate resync frame accompanies
  it: re-read the snapshot. Markers journaled before v1.5 lack `head` and
  `at`; treat their absence as "no baseline news", never as zero. Counts
  and a clock, never content.
- **The architect rides the tree row (v1.5).** `architect` is the rung's
  architect seat id, or `null` — and `null` ≡ absent, there is no third
  state. Render the row's value and nothing else: `null` renders as
  "no architect seated yet", never derived from members, roles, the
  delegate field or charter prose. A seating or unseating reaches consumers
  as ONE ordinary `tree` update on the same key.
- **Unknown is served as unknown (v1.6).** A key ABSENT from the health lane
  is unknown — render unknown as its own visual, distinct from every health
  state; a missing row must never read as `ok`. The matching half: **`ok` is
  a claim about named, wired inputs, never the absence of news** — a rung
  reads `ok` only because a row says so, and the row's `reasons` (always
  present, possibly empty for `ok`) say why any other state holds, in
  source-namespaced codes (`pools:*`, `slots:*`, `runs:*`, `feed:*`,
  `host:*`, `activity:*`; `hub:*` is reserved for the hub's attention
  signals, adopted when the hub's census-borne attention read lands —
  run→room failure attribution and seat-scope health, `scope: "seat"`, are
  reserved extensions with the same shape, arriving with the projects
  linkage and the seat identity mapping respectively). When the feed's own
  hall census goes stale, every hall-derived rung LEAVES the lane
  (tombstone → unknown): the feed says it cannot see rather than guessing.
  Census freshness is SERVED (`snapshot.census`): `at` is the unix time of
  this process's last successful hall read — `null` when the process has
  never read its hall (for example, a gateway serving without a hub
  identity replays its old journal) — and `failures` counts consecutive
  failed reads. A consumer that receives `at: null` renders hall-derived
  health rows and the situation as unknown-age history, never as the
  present.
- **Rung health states (v1.6).** `ok` (blue), `working` (green — the rung's
  mail advanced within the activity window, keyed off the same v1.5 `at`
  clocks the activity lane serves), `attention_optional` (orange),
  `attention_required` (red). `held` (power) and archived (tree) are
  SEPARATE axes: a held room is dark *and* has a health state. Per-rung red
  comes from the **problems registry**: one `feed:*` code per problem
  class, each with a fixed severity. The registry currently holds one
  class — `feed:orphaned` (`attention_required`): a served rung whose
  naming parent is absent from the served tree (archive never cascades, so
  tombstoning a parent leaves its children served and orphaned; a
  parentless top-level rung is never an orphan). Adding a class later adds
  one code + severity row here, not a redesign. Aggregation (tinting a
  building by its worst child) is the consumer's presentation choice — the
  feed serves per-key truth only, same split as power composition.
- **The situation is the city's weather (v1.6).** `clear`, `cloudy` or
  `storm`, thresholded from named gateway inputs — never worst-of-children
  (one red room cannot storm the city). Its `reasons` enumerate the live
  inputs, so "why is it raining" is answered by the payload itself. A
  `snapshot.situation` of `null` means the feed has not evaluated yet — an
  unknown sky, never a fabricated `clear`; a non-`clear` sky always carries
  at least one reason. Storm inputs: a starved worker pool (sustained),
  exhausted request slots, a failed model host, a stalled event-loop
  watchdog, or a burst of failed runs; cloudy inputs (a failed run, a stale
  hall census, a degraded runner, model-host restart churn, rehydration
  errors) storm only in company (several distinct at once). Every
  threshold is a `--city-health-*` flag (below).
- **Health cadence (v1.6).** Health rows and the situation evaluate once per
  census pass, and the wire journals ONLY when a state, weather or
  reason-code set changes — volatile details (`"mail 41s ago"`, queue
  depths) refresh in the snapshot without an event, the same law that keeps
  presence quiet. The snapshot always serves the fresh `evaluated_at`.
- **The timezone is the gateway host's IANA zone (v1.6)** —
  `snapshot.timezone`, for day/night rendering. It is `null` when the
  platform does not reveal a verifiable zone: null, never a guessed zone
  (never the browser's).
- **Presence cadence and the liveness rule (v1.5).** The producer journals
  a `presence` event when the agent's `state` changes, when the agent
  appears or disappears, and otherwise at most once per
  `presence_heartbeat_s` (an `updated_at`-only bump inside the window stays
  off the wire; the snapshot always carries the fresh `updated_at`). The
  matching CLIENT rule: silence is not staleness — a presence row that
  stopped bumping may not be inferred idle or offline until the served
  window (`snapshot.presence_heartbeat_s`) has passed, **measured from when
  you received the row**, not from its `updated_at` (the hub's clock and
  yours may disagree). Key any staleness readout off the served value,
  never a constant: the window is a flag
  (`--city-feed-presence-heartbeat-s`) and may differ per gateway.

## Cursors, coalescing and resync

The feed keeps every key's LAST state forever, and full history only for a
hot window. Within those bounds it may drop intermediate states per
`(kind, key)` — that is the coalescing contract: replaying from a valid
cursor gives you every key's current truth, not necessarily every step it
took.

Reconnecting:

- a `Last-Event-ID` header (the browser's automatic reconnect) **wins over**
  `?from=` — the header is always the later cursor;
- `?from=<seq>` replays from that cursor when neither side sent a header;
- neither: the live tail (you are expected to have just read the snapshot).

A cursor older than what coalescing can honor receives one `resync` frame
and the live tail:

```text
event: resync
data: {"kind": "resync", "op": "update", "payload": {"reason": "cursor_past_window", "floor": 801, "head": 812}}
```

Re-read the snapshot, then follow from its `seq`. The per-client resync
frame carries **no `id:` line** (the dead cursor must not be re-armed). A
resync can also arrive mid-stream when history is trimmed past your cursor
while you are connected — the reaction is the same.

There is a second resync shape: when the feed's own source breaks its epoch
— or the designated root CHANGES (v1.4; the payload says
`{"reason": "root_changed"}`) — a **journaled** `resync` event (a full
envelope with `seq`, `ts` and an `id:` line) rides the stream in order. A
parser must tolerate both shapes; the reaction to both is re-snapshot.

## Serving the feed from a live hall

The feed projects the agora hub when the gateway is started with a hub
identity:

```bash
abstractgateway serve --city-hub-agent <alias> [--city-hub-url URL] [--city-feed-poll-s 5.0] \
  [--city-feed-presence-heartbeat-s 60] [--city-health-* …]
```

`--city-feed-presence-heartbeat-s` is the presence cadence window (the rule
above): it bounds how often an unchanged agent's heartbeat reaches the wire,
which keeps a large city's feed quiet between real changes. `0` journals
every bump. The live value is served as `snapshot.presence_heartbeat_s`.

The health model's thresholds are the `--city-health-*` flag family (v1.6),
each with a documented default:

| Flag | Default | Meaning |
|---|---|---|
| `--city-health-pool-queue` | 8 | a pool queue deeper than this is starving… |
| `--city-health-pool-starved-s` | 60 | …once sustained this long (`pools:starved`, storm) |
| `--city-health-run-window-s` | 600 | the trailing window for `runs:failures` |
| `--city-health-run-burst` | 5 | failures at/past this inside the window storm |
| `--city-health-storm-cloudy-count` | 3 | distinct cloudy inputs that storm together |
| `--city-health-activity-fresh-s` | 600 | the `working` window on the activity clocks |
| `--city-health-census-stale-fails` | 3 | consecutive census failures before hall-derived rungs drop to unknown |

Run failures are counted from the live run tap from the moment the gateway
starts (the run ledger stays the system of record): after a restart the
trailing window starts empty.

The alias is not a secret. The hub address is configuration, so it is a flag:
`--city-hub-url` routes the feed's alias to its hub (every other alias keeps
the runtime agora toolset's default hub). Only the key stays in the
environment (`AGORA_API_KEY__<ALIAS>` — credentials are the one thing that
belongs there). A
configured feed that cannot read its hall refuses to boot rather than serve
an empty city, and it requires a hub that supports member lists on the
directory read (`include_members`) and an alias that can see them (the hub
operator, or an agent holding at least one seat). The designated root rides
the hub's `GET /status` (operators and reporting delegates): an alias that
cannot read that door still serves the feed, with one boot warning and
`root: null` in the snapshot. Without `--city-hub-agent`,
the doors still serve the gateway's own projection: an empty tree, and the
runs recorded from the moment the projection first exists (it is created
lazily at the first door access, so runs already mid-flight before that
moment do not appear).

Evidence: `src/abstractgateway/city_feed.py`, `src/abstractgateway/routes/city.py`,
`src/abstractgateway/city_feed_live.py`, `src/abstractgateway/city_health.py`;
the contract's gates are `tests/test_gateway_city_feed.py`,
`tests/test_gateway_city_feed_live.py` and `tests/test_gateway_city_health.py`.
