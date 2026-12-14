### Added

- **The office can restore a closed room** (`seam_api.RequestPlane.unarchive_automation(automation_id, *,
  command_id)`). This is the runtime's own `automation.unarchive` for one of the caller's own automations: it
  clears the archive and brings the automation back paused. It is idempotent on `command_id`. The answer is 404
  for an automation that is not the caller's, and 409 `invalid_state` for one that is not archived. The office's
  `POST …/office/rooms/{room}/restore` is a person-level write.
