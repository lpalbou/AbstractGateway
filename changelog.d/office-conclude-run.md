### Added

- **The office can conclude a seat's turn instead of cancelling it** (`seam_api.GatewayPlane.conclude_run(run_id,
  *, command_id, note=None)`). This is the gateway's own `POST /commands {type: "conclude"}` for a run of the
  office's automations, delivered on the steer lane to the run's live descendants. The agent loop takes it before
  its next model call and runs its tool-free conclusion, so the turn ends with an answer and the stop reason
  `operator_conclude`. It is idempotent on `command_id`. The answer is 404 for another run and 409 for an
  automation's controller run.
