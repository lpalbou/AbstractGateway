### Added

- **A person approves some calls of a waiting tool batch** (AbstractRuntime `abstractoffice`: a wait records which
  calls asked; an answer `{approved: true, tool_ids: [...], reason?}` runs the named asking calls and those that did
  not ask, and refuses the others with the reason). `POST /commands` `resume` for an automation's run now accepts
  `reason` (text, at most 500 characters) beside `tool_ids`, and refuses at the door (422, `field: payload.tool_ids`)
  ids that are not calls of the waiting batch, `tool_ids` with `approved: false`, or a batch whose calls have no
  distinct ids (the runtime's own check). `seam_api.RequestPlane.answer_wait` gains `tool_ids=` and `reason=`; the
  attention waits give each call its `id` and `asks`.
