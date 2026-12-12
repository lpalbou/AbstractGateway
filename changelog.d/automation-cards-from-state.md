### Added

- **`GET /api/gateway/me/waits`** (`routes/me_events.py`, `events_stream.py`, `runner.py`): the waits on you still
  open (questions and approvals waiting on any of your runs) and the stream's `head`, in one read:
  `{head, waits: [{run_id, session_id, wait_key, step_id, kind, wait_kind, record_key, prompt_ref, since}]}`. It is
  the runner's own record of the open waits (kept in the stream state as it records each wait event, now stamped
  with the sequence it includes) plus the wait events after that stamp: the same as folding the history to `head`
  (checked against a full fold), with `since` the wait event's time either way. Instead of replaying ten pages of
  1,000 events (1 s warm, 5.5 to 7 s right after a restart). An older gateway answers `404`.

### Changed

- **The automation list reads each card from its controller's own records** (`routes/automations.py`; needs the
  AbstractRuntime with `latest_occurrence_card`): the newest occurrence from `pending_occurrence` / `last_outcome`,
  its answer's excerpt from the controller's `occurrence_excerpt` while that run exists (a deleted run's words are
  not served), with no ledger read and no occurrence run loaded. The ledger and the run are read only for an
  automation whose state cannot say it (last changed by an older runtime: until its next occurrence). Answers equal
  the ledger-read answers card for card on real automations.
- **A start no longer reads every automation's whole ledger to repair attention events** (`events_stream.py`
  `rebuild_attention`): the controller's `attention_seq` says whether anything is above the stream's floor (a
  decision in flight is read anyway), and only that tail is read (about 2 s of every start for 120 automations).
- **The event stream reads its receipts through the inbox and uses its head as its change token**
  (`events_stream.py`): the inbox writes `index.json` every few dozen appends now.

### Removed

- The run-store introspection of `GET /runs` (`_store_takes`): every run store the gateway is given is one of
  AbstractRuntime's, and all take `exclude_session_kind` and `row_filter`. The `list_attention(latest_seq=)`
  introspection, the gateway's copy of `context_used_tokens`, and the reads of `index.json` behind the inbox.
