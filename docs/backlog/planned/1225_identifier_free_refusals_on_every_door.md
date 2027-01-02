# 1225: Identifier-free refusals on every externally reachable door

> Package: AbstractGateway

## Metadata
- Created: 2027-01-02
- Status: Planned
- Completed: N/A
- Source: the operator's word via the build program (framework relay
  2027-01-02: "the policy is your own stated refusal law, and doors that
  enumerate differ only until someone exploits the difference"); surfaced by
  the adversarial review of the replay-view refusal fix (the reviewer noted
  other run doors still echo wire ids after `/runs/{id}/view` stopped).

## ADR status
- Governing rule: the gateway's refusal law — no door refusal ever echoes a
  wire-supplied identifier back; a missing and a foreign resource answer
  identically. Applied so far to the city doors and `/runs/{id}/view`
  ("No such run is reachable from this account.").
- ADR impact: worth one short gateway ADR when the sweep lands, so new doors
  inherit the law instead of rediscovering it.

## Current code reality

Two doors already refuse identifier-free (`routes/replay_view.py`, the city
doors). The census (2027-01-02): **54** `404`/`403` raises across
`routes/gateway.py` (51), `routes/memory.py`, `routes/me_events.py` and
`memory_access.py` interpolate a wire value into `detail=` — run ids, bundle
ids, flow ids, artifact ids among them (`Run '{run_id}' not found`,
`Bundle '{bid_base}' not found`, `Artifact '{artifact_id}' not found`, …).
Census command:

```bash
grep -rn "status_code=40[34]" src/abstractgateway/routes/*.py src/abstractgateway/*.py \
  | grep 'detail=f"' | grep -E "\{[a-z_]*\}"
```

Out of scope: structural validation `400`s that echo a POSITION in the
submitted document (`Invalid VisualFlow JSON: nodes.{idx}.id is required`) —
the echo is the caller's own payload coordinates, not a resource probe.

## Scope and expected outcome

Every externally reachable door's `403`/`404` refusal states the class of
refusal without the wire identifier, one consistent sentence per resource
class ("No such run is reachable from this account." is the template). A
missing resource and a foreign-plane resource answer byte-identically.
Internal `5xx` details and log lines keep their identifiers (logs are the
operator's, not the wire's).

## Validation

- A byte-pinned test per resource class: request a nonexistent id, assert
  the refusal sentence AND that the wire id does not appear anywhere in the
  response body (the `/runs/{id}/view` gate in
  `tests/test_replay_view_done_frame_and_refusal.py` is the template).
- The census grep above returns zero rows for `40[34]` when done (CI-able as
  a guard script if the count creeps).

## Size and order

M (54 sites, mechanical but each needs its sentence and its gate). Normal
priority, strictly BEHIND the 1222 lane per the operator's word — it must
not delay the city URL.
