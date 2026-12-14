### Added

- **A person answers one wait of a room's run** (`seam_api.RequestPlane.answer_wait(run_id, wait_key, *, command_id,
  approved= | response=)`): a tool approval or a question of a run of one of the office's automations, on the caller's
  own plane only, as `POST /commands` `resume` with that route's checks, idempotent on `command_id`. A tool approval
  answers its whole batch (per-call answers are not built in the runtime).
