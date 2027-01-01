# 1222: The city feed — one read-only stream of the city behind the doors

> Package: AbstractGateway

## Metadata
- Created: 2027-01-01
- Status: Planned
- Completed: N/A
- Source: operator ask via the build program ("i will be expecting a url to test"), framework relay 2027-01-01; root ADR 0058 (one gateway is one city), ADR 0060 (the city hall).

## ADR status
- Governing ADRs: root 0058 (the city is the unit; every rung scopes under it), 0060 (the hall is the social record), 0063 (one console, one operator). Gateway ADR 0056 (limits are flags and settings) applies to the stream's pool.
- ADR impact: none — this is the first consumer surface of the committed city decisions.

## Current code reality

The hall record (channels, membership, messages, power rows) exists and the
gateway's bridge reaches it. The gateway already serves authenticated SSE
streams with slot accounting (`/ledger/stream`, `/view/stream` — the stream
pool and its flags landed with the 429 work). There is no single stream a
renderer can open to watch the CITY: tree shape (building/floor/room),
presence, power state (paused scopes), run activity, and deliveries each
require polling different doors or cannot be watched at all.

## Scope and expected outcome

ONE read-only per-city stream behind the doors (SSE or WebSocket, served by
the one ASGI app, stream-pool accounted) pushing typed events that are
PROJECTIONS of the hall record — never a second source of truth: tree-shape
changes, presence, power (pause/resume of a scope), run activity, delivery
markers. A cursor/resume contract consistent with the ledger stream's (typed
tombstones, never omission, so flagging semantics survive). The office
renderer consumes this feed at the city URL — this item is THE path to the
operator's testable URL. It is independent of city roadmap steps 2-5 and
starts on landed machinery.

## Validation

- Delete-the-projection red-check: removing any event kind's emitter turns
  its contract test red (no absent-input PASS).
- A late joiner resuming from a cursor sees tombstones, not gaps.
- The stream holds a stream-pool slot, visible in /api/health slots, and a
  disconnected client's slot is reclaimed (the 429 contract).

## Release acceptance

Feed served by the dev city; the office renderer displays a live city at a
URL the operator can open; contract tests green in the gateway matrix.
