### Added

- **A run's commands can be denied the network** (`_runtime.command_network: "none"`, AbstractRuntime and AbstractCore
  `abstractoffice` branches). A client may set it in `/runs/start` and in an automation's target (`CLIENT_RUNTIME_KEYS`):
  it only narrows. Every command of such a run and its child runs then gets no network (on macOS no TCP or UDP,
  loopback included, no listening port, no name resolution; on Linux with bubblewrap a network namespace of its own),
  and where this host's sandbox cannot deny it every command of the run is refused. `command_sandbox.state()` (the
  `command_sandbox` field of the workspace policy and tool discovery reads) gains `network_gate`. The office's try runs
  get it by default (`RequestPlane.start_try_run(..., network=False)`; `True` is the person's grant for the room). The
  default stays open for every other run.
