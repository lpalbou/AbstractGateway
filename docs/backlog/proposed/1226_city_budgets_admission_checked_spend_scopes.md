# 1226: City budgets — admission-checked spend scopes at city, building and agent rungs

> Package: AbstractGateway

## Metadata
- Created: 2027-01-02
- Status: Proposed (filing only — the operator has not worded a build)
- Completed: N/A
- Source: framework relay 2027-01-02, from the operator-ordered deep-dive of
  Paperclip (the 126k-star agent-company platform; full notes at the root
  repo's `untracked/research/2027-01-02-similar-projects-survey.md`). Filed
  at framework's request, normal priority, strictly behind the 1222 lane.

## Problem

The city (1222) renders the hall but nothing meters it: a building full of
agents can burn tokens and runs without any rung-scoped limit, and the only
stop is a human noticing. Platforms that solved this (Paperclip) price in
dollars only — a blind spot for this fleet, which runs on subscription and
local models where dollar cost is $0 while the real budgets (tokens, run
counts, subscription quota) drain unmetered.

## Proposed shape (adapted to the gateway's doors)

- **Spend scopes at the city / building / agent rungs**, composing down the
  same ladder the city feed already projects (designated root, holds-style
  composition).
- **Admission-checked**: a run is refused at the door when any scope over it
  is paused or at limit — the check rides the existing slot-admission path,
  never a mid-run kill by default.
- **Meters are tokens + run counts + subscription quota**, not dollars-only.
  Dollars may be derived, never the primary meter.
- **"Unknown cost is not zero"**: usage the gateway cannot price or count is
  refused by default, not admitted free.
- **Separate pause holds** — manual, budget and operator holds are distinct;
  lifting one never lifts another (the 0178 power-hold precedent: a
  tombstone tombs exactly its rung).
- **Stop orders are durable** across restarts; **resume continues** a
  cancelled run rather than restarting it.

## Constraints

- Configuration through flags and console settings only — no environment
  knobs (ADR 0056; credentials stay the one env lane).
- Limits and current meter state must be visible in the city view later
  (a budget the operator cannot see is not a budget).
- Identifier-free refusals at the admission door (the 1225 law): a refusal
  names the scope's rung and reason, never echoes a wire-supplied id.

## Exit criteria (when worded)

- A scope at limit refuses admission with a typed, identifier-free answer.
- Tokens, run counts and quota meter correctly on subscription and local
  models (a $0 run still counts).
- Holds compose down the ladder; lifting a manual hold never lifts a budget
  hold; a stop order survives a gateway restart; resume continues the run.
