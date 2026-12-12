### Added

- **`GET /api/gateway/me/events?limit=0&state=open_waits`** (`routes/me_events.py`, `events_stream.py`,
  `runner.py`): the waits on you still open at `head` (questions and approvals waiting on any of your runs), each
  `{run_id, session_id, wait_key, step_id, kind, wait_kind, record_key, prompt_ref, since}`, with `head`, in one
  read: the runner's own record of the open waits (kept in the stream state as it records each wait event, now
  stamped with `open_waits_head`, the sequence it includes) plus the wait events after that stamp. The same as
  folding the history to `head` (checked against a full fold). 7 to 13 ms on the reproduction below, instead of
  replaying ten pages of 1,000 events (1 s warm, 5.5 to 7 s right after a restart). Another `limit` or `state`
  answers `422`; a gateway without it answers without the `open_waits` key.

### Changed

- **The automation list reads each card from its controller's own state** (`routes/automations.py`, `runner.py`;
  needs the AbstractRuntime that keeps `occurrence_summary` and `attention_rows`). The newest occurrence (status,
  times, notify, answer excerpt, context size) and the unseen attention items come from what the controller
  recorded when they happened, with no ledger read and no occurrence run loaded; the ledger is read only for a
  state without a valid record. The runner records them once, at its start, for automations created before
  (`backfill_automation_state`: 1.9 s for 120 automations of 150 occurrences, once). On 120 automations of 100 to
  200 occurrences (35,655 run files), `automations?limit=200`: 173 ms the first time after a start instead of
  333 ms, 70 ms after instead of 107 to 138 ms (in-process); a warm reload of AbstractCode 0.18 in 0.18 to 0.35 s;
  the first load after a restart 2.5 s from the moment the gateway answers instead of 5.6 to 8 s. The answers
  equal the ledger-read answers card for card on real automations.
- **A start no longer reads every automation's whole ledger to repair attention events** (`events_stream.py`
  `rebuild_attention`): the controller's `attention_seq` says whether anything is above the stream's floor, and
  only that tail is read (about 2 s of every start for 120 automations).
- **The event stream reads its receipts through the inbox** (`events_stream.py`): the inbox writes `index.json`
  every few dozen appends now, so `index_event_ids()` asks it, and `change_token()` also stats the events folder
  (an append by another process creates its event file there).

### Removed

- The run-store introspection of `GET /runs` (`_store_takes`): every run store the gateway is given is one of
  AbstractRuntime's, and all take `exclude_session_kind` and `row_filter`. The `list_attention(latest_seq=)`
  introspection and the reads of `index.json` behind the inbox's back.
