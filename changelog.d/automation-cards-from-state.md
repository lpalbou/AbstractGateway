### Added

- **`GET /api/gateway/me/waits`** (`routes/me_events.py`, `events_stream.py`, `runner.py`): the waits on you still
  open (questions and approvals waiting on any of your runs) and the stream's `head`, in one read:
  `{head, waits: [{run_id, session_id, wait_key, step_id, kind, wait_kind, record_key, prompt_ref, since}]}`. It is
  the runner's own record of the open waits (kept in the stream state as it records each wait event, now stamped
  with the sequence it includes) plus the events after that stamp: the same as folding the history to `head`
  (checked against a full fold). The runner stamps the stream at its start (a new stream included) and saves the
  stamp again once more than 256 events (`OPEN_WAITS_RESTAMP_AFTER`) are past it, never before it has loaded the
  stored waits, so a read folds at most about 256 events (measured before this bound:
  1,000 events past the stamp 55-65 ms, 10,000 607 ms). `since` is the wait event's time; a wait stored by 0.29.0
  gets it from its raise event at the first start, and it stays `null` when that event was pruned. Instead of
  replaying ten pages of 1,000 events (1 s warm, 5.5 to 7 s right after a restart). An older gateway answers `404`.

### Changed

- **The automation list reads each card from its controller's own records** (`routes/automations.py`; needs the
  AbstractRuntime with `latest_occurrence_card`): the newest occurrence from `pending_occurrence` / `last_outcome`,
  its answer's excerpt from the controller's `occurrence_excerpt` (for that run id only) while that run exists (a
  deleted run's words are not served), with no ledger read and no occurrence run loaded. The ledger and the run are
  read only for an automation whose state cannot say it (last changed by an older runtime: until its next
  occurrence). Answers equal the ledger-read answers card for card on real automations.
- **`last_occurrence.notify` in `GET /automations` is `{title}` or `null`**: it was the whole notification
  (`{title, body}`, with `notify: true` the whole answer again). No client reads the body from a list row
  (AbstractCode web and TUI, AbstractObserver, AbstractAssistant's app, watch and phone read `excerpt`, `status`,
  `index`, `run_id` and the times); the body stays on the occurrence page and in the attention items.
- **A start no longer reads every automation's whole ledger to repair attention events** (`events_stream.py`
  `rebuild_attention`): the controller's `attention_seq` says whether anything is above the stream's floor (a
  decision in flight is read anyway), and only that tail is read (about 2 s of every start for 120 automations).
- **The event stream reads its receipts through the inbox, and its readers wait on its head**
  (`events_stream.py`, `routes/me_events.py`, `push/dispatcher.py`): the inbox writes `index.json` only when 64
  receipts are past it now, so a stat of `index.json` no longer says that something was appended.
- **Split mode: restart both processes together when updating.** A still-running 0.29.0 process detects another
  process's appends by a stat of the inbox's `index.json`, which the new runtime writes only when 64 receipts are
  past it: a 0.29.0 API process beside an updated runner shows new events (SSE, push) only when `index.json` is next rewritten, up to 63 events late, however long that takes.

### Removed

- `UserEventStream.change_token()`: callers compare `head()`.
- The run-store introspection of `GET /runs` (`_store_takes`): every run store the gateway is given is one of
  AbstractRuntime's, and all take `exclude_session_kind` and `row_filter`. The `list_attention(latest_seq=)`
  introspection, the gateway's copy of `context_used_tokens`, and the reads of `index.json` behind the inbox.

