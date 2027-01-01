### Fixed

- **Entity reaper threads end with their host instead of living forever** (`entity_visits.py`,
  `entity_chat.py`, `service.py`, `worker_registry.py`; backlog 0953). Every visit host and chat
  host spawns a background sweeper; the sweeper's loop had no stop signal, so a process that
  builds more than one service — an in-process service swap, and above all the test suite, which
  builds hundreds — accumulated sweepers that kept firing real work (visit drives, port probes)
  against the torn-down state of services long gone. In the suite this hung a later test
  deterministically: it blocked on a lock a straggler held, in an uninterruptible acquire that
  even a per-test timeout cannot break. Each host now carries `stop_reaper()` — the sweep's wait
  wakes instantly, the thread is joined, and its liveness row is removed only if still its own
  (a newer host's row under the same name is never evicted). Service shutdown stops both reapers
  after the sessions close; a sweep already in flight when the stop lands finishes nothing
  further. Serving behavior is unchanged: an unstopped host sweeps on the same cadence as before.
