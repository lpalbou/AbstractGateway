### Added

- The city feed (backlog 1222): `GET /api/gateway/city/snapshot` (the city's
  present — tree, holds, seats, presence, live runs — stamped with the feed's
  sequence) and `GET /api/gateway/city/feed` (the changes as server-sent
  events: `id: <seq>`, `event: <kind>`, envelope
  `{seq, ts, kind, key, op, payload}`). Keys are identity-stable; a move is
  one update, an archive tombs exactly its rung and never touches holds; a
  reconnecting client's `Last-Event-ID` wins over `?from`, and a cursor older
  than the journal's coalesce floor receives a typed `resync` frame telling
  it to re-snapshot. Operator-only in v1.
