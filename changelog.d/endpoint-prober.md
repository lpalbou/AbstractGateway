### Fixed

- **A run parked on an unreachable model endpoint resumes when the endpoint answers again** (`endpoint_prober.py`, one
  per runner). AbstractRuntime parks such a model call on the wait `endpoint_unreachable:<base_url>` and leaves its
  resumption to "the gateway's endpoint prober", which did not exist: the run stayed parked until a person resumed it.
  The prober opens one TCP connection to each such endpoint's host and port (nothing is sent), backing off from 5 s to 5
  minutes, at most 32 endpoints per pass, and resumes every run parked on an endpoint that answers, through the command
  store, once per park. Checked with a real model call: parked while nothing listened, completed 8 s after a server
  started on the address.

### Added

- **The office reads the model endpoints its runs are parked on** (`seam_api.GatewayPlane.model_services()`): per
  endpoint, the provider, address, models, since when, the cause, the parked runs (the office's own only) and what the
  prober knows.
