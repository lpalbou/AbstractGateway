# 1229 — The console's sign-in burst wedges the worker pools for minutes

**State:** proposed · **Owner:** gateway · **Size:** M (measure first)
**Born:** 2027-01-02, measured live on the dev acceptance rig (accounts mode,
:18080, boot11 of the 1223 landing-4 drill).

## The observation (measured, warm session, sequential curls)

On an accounts-mode gateway with a handful of registered users, the console's
sign-in burst fires ~6 parallel admin doors, and several of them each take
minutes — so the worker pools saturate and EVERY later request (including
sub-40ms doors) queues for minutes behind them. The first console experience
is hung tabs with no explanation.

| Door | Time (warm session) |
| --- | --- |
| `GET /admin/users` | >200 s (curl gave up) |
| `GET /voice/defaults` | >200 s (curl gave up) |
| `GET /session/recovery` | 89.3 s |
| `GET /admin/accounts` | 66.6 s |
| `GET /workspace/policy` | 0.03 s |
| `GET /city/snapshot` (quiet gateway) | 0.03 s |
| `GET /city/snapshot` (during the burst) | 80.7 s, then 103.8 s |

Pool snapshot mid-burst (`/api/health`): heavy 4/4 busy + **14 queued**, zero
drain across 60 s; light 8/8 busy + 7 queued. The client (console `api()`)
gives up long before the doors answer, so the gateway log shows client-abort
tracebacks ("No response returned") rather than `[SLOW]` lines — the cost is
nearly invisible in the record.

Bearer-token requests on the same boot answer in ~30 ms when the pools are
quiet: the cost is in the slow door bodies, not the session lane
(`/city/effort-classes` via cookie: 39 ms quiet).

The burst's exact membership, from the page's own network record (a
playwright drill logging every `/api/` request; one real sign-in, warm
session): `session/recovery`, `admin/accounts`, `admin/users`,
`entities/creation-defaults` (fired twice), `config/capability-defaults` all
aborted by the page at their 60 s budget; `voice/defaults` still pending at
96 s. Behind them on the same boot: `host/state` 55 s, `host/runner` 45 s,
`city/snapshot` 44.7 s, `/api/health` 40 s — doors that answer in tens of
milliseconds on a quiet gateway. The aborts also CANCEL the queued pool
futures (starlette "No response returned"), so the aborted door's work never
runs: every later page load pays the full burst again.

## Caveat

The rig runs the swarm branch; the stalled doors are untouched by that lane,
but the pre-existing claim needs one main-baseline reproduction before any
fix lands.

## The exit

1. Reproduce on main with N registered accounts; profile WHERE
   `/admin/users` and `/voice/defaults` spend their minutes (suspect: per-user
   plane/service builds or long-timeout probes inside a listing).
2. A listing door must never build planes or probe providers synchronously —
   list what is known, say what is cold, let detail doors pay detail costs.
3. A red gate: with K registered users, `/admin/users` answers in bounded
   time (seconds) on a cold gateway.
4. Related: [1227](1227_a_failed_service_build_hangs_authenticated_requests.md)
   (hangs from a FAILED build; this item is hangs from SLOW bodies — the
   shared exit is bounded, typed answers).
