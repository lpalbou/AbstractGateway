### Fixed

- The replay view's `done` frame now carries the final cursor as its SSE
  `id:`, so the closing frame names where the stream ended and a browser's
  automatic reconnect resumes there even when `done` was the only frame it
  kept. The token is read before the drain check, so `done` never names a
  state whose frames were not sent.
- The view door's 404 is identifier-free: "No such run is reachable from
  this account." — it no longer echoes the requested run id back.
