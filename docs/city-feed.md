# The city feed

**Contract version: 1.4** (1.4 adds `snapshot.root` — the designated root's
key — and the rule that a root change rides as a journaled `resync`). This
page is the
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
  "tree":     [{"key": "room/x", "rung": "room", "parent": "hall/a", "path": ["hall/a", "room/x"], "baseline": "on"}],
  "holds":    [{"key": "hall/a", "by": "operator", "since": "…", "reason": "…", "strength": "hard"}],
  "seats":    [{"key": "agent-id", "rooms": [{"room": "room/x", "role": "member"}]}],
  "presence": [{"key": "agent-id", "state": "idle", "updated_at": 0.0}],
  "runs":     [{"key": "run-id", "state": "running", "room": null}]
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
| `tree` | the rung's channel name | `rung`, `parent`, `path`, `baseline` | the rung was archived (`reason: "archived"`) |
| `power` | the held rung | `by`, `since`, `reason?`, `strength?` | the hold was resumed (empty payload) |
| `seat` | the agent id | `rooms: [{room, role}]` | the agent left the directory |
| `presence` | the agent id | `state` (`idle`/`working`/`active`/`offline`), `updated_at` | no longer visible |
| `run` | the run id | `state`, `room` | the run reached a terminal state |
| `delivery` | the room | `id` (opaque), `coalesced` | — (markers are never tombstoned) |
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
abstractgateway serve --city-hub-agent <alias> [--city-hub-url URL] [--city-feed-poll-s 5.0]
```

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
`src/abstractgateway/city_feed_live.py`; the contract's gates are
`tests/test_gateway_city_feed.py` and `tests/test_gateway_city_feed_live.py`.
