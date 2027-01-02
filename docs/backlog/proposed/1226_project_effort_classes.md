# 1226: Project effort classes — prototype | standard | fully-featured, with loud limits

> Package: AbstractGateway

## Metadata
- Created: 2027-01-02 (reshaped same day by the operator's ruling: effort, not budget)
- Status: Proposed (filing only — the operator has not worded a build)
- Completed: N/A
- Source: framework relay 2027-01-02. First filed as "city budgets" from the
  operator-ordered Paperclip deep-dive (the 126k-star agent-company platform;
  notes at the root repo's `untracked/research/2027-01-02-similar-projects-survey.md`);
  reshaped by the operator: "more than budget... it's effort we want to spend
  on each project; we had an abstraction like this, something like:
  prototype, standard, fully featured... it could be in terms of time: finish
  in X hours, X days. it could be in terms of tokens, but by default, i would
  leave that uncapped. (silent) truncations are violations of our ADR."

## Problem

The city (1222) renders the hall but nothing shapes how much WORK a project
deserves: a throwaway prototype and a flagship build get the same unbounded
depth, iteration and polish from every agent, and the only regulator is a
human noticing. Dollar budgets (Paperclip's model) are the wrong primary
abstraction for this fleet — subscription and local-model runs cost $0 while
the real spend is agent effort and calendar time.

## Proposed shape (the operator's ruling)

- **Primary: an EFFORT CLASS per project/building** —
  `prototype | standard | fully-featured` — that shapes how much depth,
  iteration and polish agents spend (review rounds, adversarial passes,
  documentation depth, test breadth), composing down the city ladder the
  1222 feed already projects.
- **Second dimension: TIME** — "finish in X hours / X days" per project;
  a deadline the agents plan against, not just a kill timer.
- **Tokens: an optional cap, UNCAPPED BY DEFAULT.** Dollars at most derived,
  never the meter.
- **The iron rule: every limit that triggers is LOUD** — a visible pause or
  refusal at the door plus an incident row. A silent truncation anywhere
  (output clipped, iteration quietly skipped, run quietly shortened) is an
  ADR violation, full stop.
- **Enforcement substrate** (from the Paperclip notes, UNDER the effort
  class): admission-checked at the existing slot-admission path (refusal at
  the door, no mid-run kill by default); separate pause holds — manual,
  effort/limit and operator — where lifting one never lifts another (the
  0178 power-hold precedent); stop orders durable across restarts; resume
  CONTINUES a stopped run rather than restarting it.

## Prior art in this framework (the abstraction the operator remembers)

- **abstractflow's deep-research effort profiles** — the closest ancestor:
  one `effort` pin with `effort_values: ["quick", "standard", "thorough"]`
  deriving a whole settings object per class — `max_iterations` (3/6/10),
  `deadline_minutes` (8/20/45), `max_sources` (12/28/64),
  `max_review_rounds` (1/2/3) and a `quality_profile` sentence — with loose
  alias normalization ("fast"→quick, "deep"/"exhaustive"→thorough).
  `abstractflow/scripts/build_deep_research_workflows.py` (profiles at
  ~90–137, pin values at ~1911). The effort class IS this pattern promoted
  from one workflow to the project rung.
- **The reasoning-effort ladder** — per-run model effort:
  `REASONING_EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high",
  "xhigh")` in `abstractassistant/abstractassistant/preferences.py` (~59),
  pinned per run as `_runtime.thinking`. A project's effort class may set
  its default, never silently lower a user's explicit choice.

## Constraints

- Configuration through flags and console settings only — no environment
  knobs (ADR 0056; credentials stay the one env lane).
- The effort class, deadline and any caps must be visible in the city view
  later, with current state (an effort class the operator cannot see is
  not a policy).
- Identifier-free refusals at the admission door (the 1225 law): a refusal
  names the rung and the reason, never echoes a wire-supplied id.

## Exit criteria (when worded)

- A project carries an effort class and agents' work visibly scales with it
  (review rounds, iteration depth) — prototype work is genuinely cheaper.
- A deadline ("finish in X hours/days") reaches the agents as plannable
  context and, on expiry, triggers a LOUD pause — never a silent wind-down.
- Tokens stay uncapped unless a cap is explicitly set; a triggered cap
  refuses admission with a typed, identifier-free answer and an incident row.
- No lane anywhere truncates silently under any limit (gate: every limit
  path asserts its visible artifact).
- Holds compose down the ladder; lifting a manual hold never lifts an
  effort hold; a stop order survives a restart; resume continues the run.
