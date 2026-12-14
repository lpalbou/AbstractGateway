### Added

- **The office reads what its model calls met, per provider and model** (`seam_api.GatewayPlane.model_service_load(*,
  window_s=900)`): over a recent window, from the model-call ledger records of the plane's office runs only, the
  attempts, completed, failed by kind (rate limited, server error, timeout, network, open breaker, ... as AbstractRuntime
  now keeps them), parked on an unreachable endpoint, the latest failure and the latest server-requested wait. Bounded (500
  runs, 2,000 records each). Counts only: the office names what "too small" means.
