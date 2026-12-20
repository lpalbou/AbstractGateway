### Added

- **`command_network: "loopback"` passes the network gate** (`seam_api.RequestPlane.start_try_run(network="loopback")`,
  `command_sandbox.network_gate`): a run whose commands reach this host's loopback addresses only (a test suite that
  starts its own server on a free port and connects to it; nothing outside), AbstractCore's third sandbox network
  mode, carried by AbstractRuntime's `_runtime.command_network`. A try run takes it as `network="loopback"` (True
  stays the open network, anything else "none"); an automation target may carry the value as it carries "none".
