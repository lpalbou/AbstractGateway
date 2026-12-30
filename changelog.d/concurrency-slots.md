### Fixed

- **A client that gives up no longer keeps its request slot forever** (`security/gateway_security.py`;
  the 2026-12-30 incident: every `/api/gateway` route answered `429 Too Many Requests` for 10+ hours
  while almost no work ran). A slot was released only when the handler returned, and a handler parked
  on a starved pool after its client timed out held it forever. The middleware now watches the
  connection — from the start for bodyless and buffered requests, and from the moment a
  Content-Length body has been read (an ordinary JSON POST was the incident's most common shape).
  On a real disconnect a read is cancelled and a write finishes server-side ("draining", held by a
  strong reference so the garbage collector cannot destroy it mid-write, with its audit row recording
  the real outcome) — a storm of client timeouts never becomes a storm of half-written changes — and
  the slot frees immediately either way, exactly once. At stop-begin, the documented shutdown
  contract is unchanged: live streams end at once, every other request keeps the bounded drain
  window. A handler that parks without ever reading its body stays unwatched until it returns; that
  residue is visible in the occupancy metadata.
- **A client that hangs up mid chunked upload no longer freezes the gateway** (same layer). The
  body-buffering loop treated `http.disconnect` as "not my message" and kept polling; after a
  disconnect the server's `receive()` answers without suspending, so the loop span the whole event
  loop — health included — until the watchdog killed the process. It now aborts on the first
  disconnect.

### Added

- **The gateway is never blind while saturated.** The `429` names the refusing pool's occupancy
  ("147/256 in flight, oldest held 12s" — the oldest holder's method+path shown to admins only),
  the authenticated probe `GET /api/gateway/ping` never queues behind the pool, and
  `GET /api/health` reports aggregate `slots` (`{used, max, oldest_held_s, draining, streams_used,
  streams_max}`) from outside the security layer.
- **Released-on-disconnect work is bounded.** While as many writes are still draining for gone
  clients as the pool holds, a new write is refused by name ("N writes are still finishing for
  clients that left") — a client that times out and retries in a loop cannot multiply server-side
  work — and a credential's still-draining writes stay charged against its own cap until they
  truly finish.
- **Concurrency limits are flags and stored settings** (ADR 0056): `serve --max-concurrency`
  (default raised 64 → 256), `--max-per-credential` (new: one token, session or app cannot hold the
  whole pool; default 64, 0 = off) and `--max-streams` (default 32), or
  `abstractgateway config set limits.max_concurrency|max_concurrency_per_credential|max_streams N`
  — stored changes apply at the next start, and every settings surface says so.
- **Long-lived streams hold stream-pool slots** (`register_stream_route`, called beside the route
  definition): `/me/events/stream` and `/models/downloads/stream` no longer occupy main-pool slots
  for hours or distort the oldest-held diagnosis. One credential may hold at most half the stream
  pool, so a reconnect leak in one app cannot starve the others.
- **Cost, measured** (synthetic ASGI bench, p50): the authenticated probe got faster (40.0µs
  against 45.1µs — it skips the semaphore); a plain watched GET pays the disconnect-watch
  machinery, 52.5µs → 218.4µs.

### Deprecated

- `ABSTRACTGATEWAY_MAX_CONCURRENCY` and `ABSTRACTGATEWAY_MAX_SSE` still apply when neither a flag nor
  a stored value is set, and warn in the log; use the flags or `limits.*` settings.
