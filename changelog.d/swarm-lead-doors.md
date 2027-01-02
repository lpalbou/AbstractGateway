### Added

- The swarm-lead doors (backlog 1223, landing 1): the operator's write hand
  on the city — `POST /api/gateway/city/rungs` (one hall channel create + one
  `channel:meta` write per ladder rung; teardown is the archive tombstone,
  never a delete), charter and first-ask doors, `POST /api/gateway/city/seats`
  (a role seat minted through the hub under the lead alias's `mint`
  delegation, admission `class` as data on the one audit row; the credential
  lands in a 0600 file at `<data dir>/city/seats/<agent>.json` with the room
  and the invite token — joining is the seat's own act — and the door answers
  the path, never the key), and `POST /api/gateway/city/projects`
  (one typed `project:<name>` store row carrying the effort vocabulary —
  backlog 1226 as data: `prototype | standard | fully-featured` with its
  derived-knobs sentence, an optional finish-in-X-hours deadline, tokens
  uncapped by default). Operator-only; refusals are identifier-free (a
  duplicate name answers 409 with a static conflict sentence). Served with
  `serve --city-lead-agent <alias>` (a plain hub seat, deliberately not
  the feed's alias); `--city-hub-url` now routes both city aliases in one
  composed call. Documented at `docs/swarm-lead.md` (v1.0).
