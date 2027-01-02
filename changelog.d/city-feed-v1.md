### Added

- The city feed (backlog 1222): `GET /api/gateway/city/snapshot` (the city's
  present — tree, holds, seats, presence, live runs — stamped with the feed's
  sequence) and `GET /api/gateway/city/feed` (the changes as server-sent
  events: `id: <seq>`, `event: <kind>`, envelope
  `{seq, ts, kind, key, op, payload}`). Keys are identity-stable; a move is
  one update, an archive tombs exactly its rung and never touches holds; a
  reconnecting client's `Last-Event-ID` wins over `?from`, and a cursor older
  than the journal's coalesce floor receives a typed `resync` frame telling
  it to re-snapshot — including mid-stream, when history is trimmed past a
  connected client's cursor. Operator-only in v1. Served live from the agora
  hub with `serve --city-hub-agent <alias>` (one census read projects the
  tree, holds, seats and per-room activity; presence from its own endpoint;
  a configured feed that cannot read its hall refuses to boot), and the
  gateway's own runs ride the feed through the run ledger tap. The hub's
  address is a flag (`--city-hub-url`, routed per alias — other residents
  keep the toolset's default hub; only the `AGORA_API_KEY__<ALIAS>`
  credential stays in the environment). One city per gateway: the hall
  worker is gateway-wide and the journal lives at the root data dir, in
  accounts mode too — every admin account sees the same city, and a user
  plane never grows its own journal. The snapshot names the designated root
  (`root`, contract v1.4 — the city-wide switch's key, read from the hub's
  `GET /status`; null when none is designated or the feed's seat cannot see
  it), and a root change rides the stream as a journaled `resync`. The
  consumer contract is documented at `docs/city-feed.md` (versioned, v1.4).
