### Changed

- **`serve --run-index trusted` is the default** (`stores.py`, `cli.py`; framework backlog 1195: 0 mismatches in
  2,344 comparisons on the operator's data, 0 in every comparison on the reproduction below). Run listings answer
  from AbstractRuntime's in-memory run index, with no scan of the run folder: the conversation list took 11 ms
  instead of 0.75 s with `verify`, the archived-count listing 12 ms instead of 0.77 s, on 35,655 run files. The
  index follows every run saved, created or deleted through a run store, in this process or another one (the
  split runner included). What can be stale: the listing fields (status, times, workflow, session) of a run file
  written WITHOUT a run store (a hand edit, a file restored or copied in), until the background reconciliation, a
  full pass over the run folder that runs about 60 s after the folder or the creation log moved and every 600 s at
  most otherwise (0.6 to 1 s on 35,655 files; other threads waited at most 60 ms behind it). A run is never lost:
  opening a run reads its file. A restart rebuilds the index from the disk; there is no command or route that
  forces a reconciliation. `--run-index verify` stays: every listing re-checks the disk and is compared with the
  index (`shadow_mismatches` in `/api/health` `run_index`).

### Fixed

- **A page load no longer waits seconds when the account has many automations** (`routes/gateway.py`,
  `routes/automations.py`, `routes/me_events.py`, `mail/notifications.py`, `automation_attention.py`,
  `work_pools.py`, `cli.py`; the listing and start-up gains need the AbstractRuntime that adds
  `list_run_index(exclude_session_kind=, row_filter=)`, `index_build_in_progress()` and
  `list_attention(latest_seq=)`; with an older one the answers are the same, slower). Measured on a scratch
  gateway with 120 automations of 100 to 200 occurrences each (35,655 run files), ten conversations and a
  5,000-notice outbox, AbstractCode's load replayed as the admin:
  - Warm reload: conversations 59 ms instead of 1.5 to 11 s, all automations 98 to 272 ms instead of 0.6 s; the old
    client's reload (three automation pages and the archived listings) 0.6 s instead of 14.8 to 27.8 s.
  - First load after a restart: everything in 5.6 to 8 s instead of 20 to 25 s (conversations 1.5 to 2.5 s instead
    of 13.8 to 17 s; all automations 3.9 to 4.7 s instead of 10 s).
  - With four other clients listing runs during a load, the seven start reads answered in 0.4 s instead of 10 to
    30 s.
  - The conversation list listed every automation occurrence as a turn root and dropped them all after building
    them, to keep 30 conversation turns: the store now skips automation sessions before it builds a row, only when
    no automation row could be listed (the default `kind`, no `session_kind` filter, no session marked
    `conversation`). The Docs and Notes listings (`kind=docs`, `kind=notes`, and any other purpose) have the store
    apply the listing's own purpose rule to its index: 18 to 30 ms instead of 35 to 77 s (`verify`, before) and
    about 1 s (`trusted`, before). Answers compared request by request before and after: identical, except
    that a purpose listing on a run folder whose file times do not follow the runs' own update times (a
    copied or restored folder) could end on other rows before; it now ends on the same rows as the
    matching `session_kind` listing.
  - Run and automation listings compute in their own pool (`listings`, 4 threads, `serve --pool-listings N`),
    never in front of `workspace/policy` and `discovery/tools`; a listing that arrives while the run index is being
    built waits for it on the event loop, not in a pool thread. A run listing whose every requester left is
    cancelled while it still waits for a thread; once a thread runs it, it stays joinable by the next identical ask.
  - `GET /automations` reads the email outbox once per listing, read-only (it answers on a read-only or locked
    outbox), by an index on `(subject_ref, kind)` that the writers create (a notice queued, the mail worker's
    start), never a read: 0.1 s instead of 0.5 s a page with 5,000 notices. The person's seen cursors are read
    once per listing, and the unseen attention items of an automation never seen are read from the start of its
    ledger, stopping once the page is full.
  - `runs/{id}/input_data` loads its run off the event loop (light pool).
  - `GET /me/events?limit=0` answers the head only (`events: []`, `head`, `more: false`, `next_after` = `after`),
    so a client can learn where the stream stands before it reads a list, and tell afterwards whether anything
    happened in between. `me/events?after=0&limit=1` takes 37 ms instead of 125 ms.
