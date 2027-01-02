### Added

- City feed contract v1.5 (`docs/city-feed.md`): per-room activity baselines
  (`snapshot.activity` with `head` — positions ever minted, never content —
  and `at`, the newest message time; delivery markers carry both so totals
  reconcile to the served head), the `architect` seat id on tree rows
  (`null` ≡ absent; a seating is one ordinary tree update), and the presence
  cadence rule: an unchanged agent's heartbeat journals at most once per
  `--city-feed-presence-heartbeat-s` (default 60, `0` = every bump), with
  the live window served as `snapshot.presence_heartbeat_s` so clients key
  staleness off the served value. The console's Swarm tab renders the new
  fields: true mail totals with the since-connect weight in the tooltip, and
  the architect named on its rung.
