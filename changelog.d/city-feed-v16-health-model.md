### Added

- City feed contract v1.6 (`docs/city-feed.md`): the health model. The
  snapshot gains `health` (per-rung state rows — `ok`/`working`/
  `attention_optional`/`attention_required` with enumerable, source-namespaced
  reasons; a key absent from the lane is **unknown, never ok**), `situation`
  (the city's weather — `clear`/`cloudy`/`storm`, thresholded from named
  gateway inputs, never worst-of-children, with its live reasons riding the
  payload; `null` until the first evaluation) and `timezone` (the host's IANA
  zone, `null` when the platform hides it — never a guess). Two new event
  kinds, `health` and `situation`, journal on state/weather/reason-code
  change only. Per-rung red ships day one via the `feed:*` problems
  registry's first class, `feed:orphaned` (a served rung whose naming parent
  left the served tree). Thresholds are the `--city-health-*` flag family
  with documented defaults; a stale hall census now drops every hall-derived
  rung to unknown and rides the weather as `feed:census_stale`, and census
  freshness is served (`snapshot.census` — `at: null` means the process
  never read its hall, so replayed health rows are history, not the
  present). The console's Swarm tab renders the health window per rung, the
  weather with its reasons, and the timezone.
