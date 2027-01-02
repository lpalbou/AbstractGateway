# 1227: A failed service build hangs authenticated requests instead of answering

> Package: AbstractGateway

## Metadata
- Created: 2027-01-02
- Status: Proposed
- Completed: N/A
- Source: observed live during the 1222 acceptance mount (dev gateway
  "boot6"), not yet root-caused.

## Observed

With an import error inside the service build (the dev venv's
abstractruntime 0.27.0 lacked `configure_agora_hub`, raising ImportError on
the service-build thread), the gateway answered health checks and 401s
normally while EVERY authenticated request hung with zero bytes — no 500,
no timeout, for minutes — until the process was restarted with the import
fixed. A client cannot tell this apart from a slow warm; the failure is
silent exactly where it should be loudest.

## Expected

A service build that fails must make authenticated requests FAIL LOUDLY —
a typed 503/500 naming "service failed to build" (identifier-free per the
1225 law) — and the failure should be cached so every subsequent request
answers immediately rather than re-waiting. The backlog-1054 design already
intends this (`_miss_on_loop` raises ServiceStarting or the failed build's
error), so the observed hang means some path around it — possibly the
prewarm middleware's wait, or a per-principal build lane — waits forever on
a build that already died.

## Repro shape

Dev data dir, accounts mode, any exception raised inside
`create_default_gateway_service` (an ImportError is the easy one), then one
authenticated request: it should answer with a typed error in bounded time;
on 2027-01-02 it hung >120 s with zero bytes.

## Exit criteria

- A red gate: a service build that raises makes the next authenticated
  request answer a typed error within seconds, and the Nth request answers
  as fast as the first (the failure is cached, not re-awaited).
- The error body names the condition, never the principal or any wire id.
