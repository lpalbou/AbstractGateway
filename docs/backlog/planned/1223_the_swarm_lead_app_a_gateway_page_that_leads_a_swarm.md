# 1223: The swarm-lead app — a gateway page that stands up and leads a swarm

> Package: AbstractGateway

## Metadata
- Created: 2027-01-01
- Status: Planned
- Completed: N/A
- Source: operator ask via the build program ("possibly an app in gateway to lead the swarm"), framework relay 2027-01-01; root ADR 0058 roadmap, ADR 0059 (the vocabulary ladder), ADR 0062 §admission.

## ADR status
- Governing ADRs: root 0058 (rungs scope under the city), 0059 (building/floor/room are the ladder), 0062 (ONE admission door; `class` is data — run|account|role|guest; guest rows are origin-keyed), 0063 (one console).
- ADR impact: none — consumes committed decisions.

## Current code reality

Standing up a swarm today is hand work against the hall: create the
building/floor/room channels, seat the role seats, post the charter and the
first asks, then watch progress in scattered places. All the underlying
machinery is landed (hall channels, seats, the gateway's doors); nothing
composes it for the operator.

## Scope and expected outcome

A gateway app page (console-surfaced, one-console rule) that leads a swarm:

- CREATE the structure: building, floor, room — one hall channel write per
  rung of the ladder, nothing invented beside it.
- SEAT the role seats through the ONE admission door (ADR 0062: admission
  classes are a field on the admission row, not separate doors).
- POST the charter and the first asks into the room.
- SHOW live status by consuming the city feed (backlog 1222) — this page is
  the feed's first first-party consumer; it adds no second read path.

## Validation

- Standing up a fresh swarm from the page produces exactly the hall rows the
  hand procedure produced (golden comparison), and tearing a rung down
  tombstones, never deletes.
- Seating goes through the admission door: the page holds no mint logic of
  its own — delete the door call and the page's seat action goes red.

## Release acceptance

An operator can stand up a building/floor/room swarm, seat it, and watch it
live from one page on the dev city; gateway matrix green.
