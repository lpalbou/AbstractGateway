### Added

- **The office reads what a seat's model call is writing now** (`seam_api.GatewayPlane.run_live_text(run_id, *,
  max_chars=600)`, `live_deltas.LiveDeltaHub.open_call_tail`): the tail of the most recently opened call still open in a
  run's tree, from the gateway's in-memory live stream (no ledger read), for runs of the office's automations only:
  `{call_id, run_id, channel, text_tail, ended}`. Checked with a real streamed call: the tail grew chunk by chunk, then
  read `ended` once the call was recorded.
