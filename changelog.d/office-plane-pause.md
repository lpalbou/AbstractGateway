### Added

- **The office sees the gateway's pause** (`seam_api.GatewayPlane.is_paused()` and `on_resume(callback)`). While
  the tray's or the console's Pause holds, the runner ticks no run, and a seam package's own fixed code can now hold
  too. It may queue what arrives and act again when it is called back on resume. The listener is held weakly, as the
  runner's own is.
