# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Unreleased changes live in [`changelog.d/`](changelog.d/README.md), one file per pull request;
`python scripts/changelog.py assemble X.Y.Z` writes them here at release.

## [Unreleased]

## [0.30.2] - 2026-12-14

### Changed

- **The conversation list reads each conversation's counts instead of recounting them** (`run_metrics.py`,
  `stores.py`; needs AbstractRuntime with `JsonlLedgerStore.metrics_many`). `GET /runs?include_metrics=true`
  totals each listed turn and every run below it. On the file store it loaded each sub-run's whole state file
  (only to learn its id) and parsed each sub-run's whole ledger, and kept the result in memory only: the first
  list after every restart, and every list for a conversation still open, did it all again (measured on test
  data: 24 s for 30 conversations with 5,536 sub-runs; 8 s inside a page load for 12 of them). Sub-runs are now
  named by the run store's index and each ledger's counters are kept beside it (AbstractRuntime), extended only
  by what was appended. The gateway's boot brings them up to date in a separate process at a lower priority,
  after the run indexes (measured on a thread of the gateway's own process, the first page load after the
  upgrade took 24 s instead of 1.7 s: every request waited its turn for the interpreter lock behind the
  parsing), so the first list after an update reads them. The first start on this version counts every
  existing ledger once, in that process; it is ended at shutdown and never delays another account's runner.

- **The reads a client's first page makes pay their one-time costs at boot, and three of them no longer run
  on the event loop** (`routes/gateway.py` `warm_start_reads`, `service.py`). Measured on the first call after a
  start: `discovery/tools` 1.2-2.6 s, `discovery/capabilities` 1.3-2.4 s, `bundles` 0.9-1.6 s,
  `config/capability-defaults` 0.9-1.5 s, `workflow-catalog` 0.9-1.5 s (AbstractCore's tool plugins, the
  capability registry, the configuration manager and package metadata imported and built on first use), and
  `bundles`, `workflow-catalog` and `discovery/tools` ran their whole body on the event loop, so every other
  request, the app proxy's hops among them, waited for them: the seven reads AbstractCode waits for before its
  first message all answered at the same instant. The boot now runs those one-time costs on a thread of its own
  (`[INFO] start reads warmed in 0.5s (tools 0.49s, ...)` in the service log; the capabilities' provider probes are
  not among them: a boot never starts a provider's program), and the three handlers run in the watchers pool. Measured on test data, the seven reads of a first page 6 s after a start: about 0.4 s (before: 0.77 s
  after 20 s, 1.5-2 s sooner); through the app proxy with every request of the page sent at once, 0.4-0.5 s.
  No answer is kept: every request computes its own, as before.

### Fixed

- **A slow read is named in the service log at every log level** (`app.py`). A request over
  `ABSTRACTGATEWAY_SLOW_REQUEST_MS` (default 1000) was logged as a warning, which the default console level
  (errors only) hides: the log of a gateway that kept a page waiting said nothing. A read (GET, HEAD) is now a
  `[SLOW] 2026-12-14T19:08:03Z GET /api/gateway/... -> 200 in 21034 ms` line (the time in UTC, the path, never
  the query); other requests, long by nature, keep the warning.

## [0.30.1] - 2026-12-14

### Changed

- **The console's Sandbox chat keeps a failed request as "Not sent", with Retry** (`console.py`; the islands
  bundle is rebuilt from AbstractUIC ui-kit 0.9.34 with panel-chat 0.9.19, it was ui-kit 0.9.19). A request the
  gateway refuses or fails is no longer an "Error" message in the thread: the person's message stays as
  "Not sent" with the gateway's reason and Retry, Edit and Delete. A failed message with attached files is
  not kept that way (Retry would resend the words only): its words and files go back in the message box, after
  anything typed or attached meanwhile, the line under the chat says "Not sent: <reason>. Your message and its
  files are back in the box." until the next edit or send, and Send sends both again. A request that timed out stays an error in the thread,
  since the gateway may still be generating. An answer that arrived is never shown as "Not sent". While
  scrolling, two round buttons at the bottom right go to the beginning or the latest message; they show for a
  moment after a scroll and never cover text. The Docs assistant's send button can turn into Stop.

## [0.30.0] - 2026-12-13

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

## [0.29.0] - 2026-12-12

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

## [0.28.0] - 2026-12-12

### Added

- **`GET /api/gateway/me` says whether your runtime is ready** (`runtime`): `{"ready": true, "state": "ready"}`, or
  `ready: false` with `state` `gateway_starting`, `building`, `not_built` or `failed` (with `error`: the gateway's
  start or this runtime's last build failed). `ready` means no request waits for the runtime any more; each answer
  still takes its own time (the first capability read 0.2 to 0.3 s). It answers at once, also while the gateway
  starts. Right after a start, the routes that need the runtime (workflows, tools,
  capabilities, settings, runs) wait for it and then answer in full, never an empty or partial list: a client
  that shows "getting ready" reads `runtime.ready`, and an empty workflow list with `ready: true` means there is
  no workflow.

### Changed

- **After a restart, the apps get the workflows, tools and settings they need to start a turn in 5.4 s instead of
  9.3 s** (`hosts/compile_verdicts.py`, `hosts/bundle_host.py`, `stores.py`, `memory_store.py`, `service.py`,
  `model_host.py`, `cli.py`; measured with AbstractRuntime 0.24.1 and AbstractCore 2.43.2; this release pins
  AbstractRuntime 0.24.2, which adds one fix, and AbstractCore 2.43.2).
  Measured on a scratch gateway with nine accounts, 280 workflow files and 26,000 stored runs, from the process
  start to the last of the answers AbstractCode reads before its first turn (`bundles`, `workspace/policy`,
  `discovery/tools`, `discovery/capabilities`, `workflow-catalog`, `config/capability-defaults`,
  `bundles?executable_for=`), one person signing in, median of the undisturbed starts, taken in turn with the
  previous release and its pins (AbstractRuntime 0.24.0, AbstractCore 2.43.0): 5.38 s instead of 9.34 s; the
  gateway listens after 2.65 s instead of 3.09 s; the conversation list 7.14 s instead of 10.84 s. (Those timings
  ran with AbstractCore 2.43.0 plus the change released as 2.43.2; 2.43.2 also contains 2.43.1, which they did
  not include.) An independent review measured 10.0 s to 6.1 s on its own runs before the two package updates.
  With two people waiting at once, the slower of the two has its answers in 7.3 s instead of 12.4 s (the review:
  12.8 s to 8.5 s; both before the package updates); the faster one is not always the same person as before
  (see the warm-up order below). The first restart after most updates gets a smaller gain: any new version of
  AbstractRuntime, AbstractCore, AbstractAgent, the capability plugins, pydantic, RestrictedPython or Python, or
  an edit of the gateway's `hosts/bundle_host.py`, compiles every workflow again once (1.2 to 2 s more; the
  review: 7.6 s against 6.4 s), so the first restart after installing this release is one of them.
  The causes:
  - Every restart compiled every workflow version in the workflow folder again before the first account's
    runtime could answer (2.4 s of a 3.8 s build, imports the first compile triggered included; keeping the
    results saves 1.2 to 2 s). Whether each file compiles is now kept for the next start
    (`<data dir>/cache/workflow_compile_verdicts.json`), keyed by the file's path and content (SHA-256: 14 ms for
    280 files) and by the compiler: the Python version, the versions of the packages the compile path imports
    (AbstractRuntime, AbstractCore, AbstractAgent, AbstractVoice, AbstractMusic, AbstractVision, Abstract3D,
    pydantic, pydantic-core, RestrictedPython), for those installed from a source checkout the size and time of
    each of their files, and the gateway's `hosts/bundle_host.py`. A file that did not change is registered at
    once and compiled the first time a run or page needs it, as a second runtime of one process already did. A
    changed file (even with the same size and time), another compiler, a file that failed to compile and a full
    reload (`POST /bundles/reload {"full": true}`) are compiled for real. Should a recorded workflow still fail
    at its first use, the run says so, its record is dropped at once, and the next restart leaves the bundle
    out with its reason, as before; temp files a crashed write left are removed.
  - The scan of the stored runs that builds the run index (1.1 to 1.6 s at 15,600 runs) ran inside each
    runtime's build, so the workflow list waited for it. It now runs on its own thread once the runtime is
    built; a listing that arrives first builds what it needs itself.
  - The first `GET /discovery/capabilities` after a start imported lancedb to say whether the memory store can
    open (2.1 s of 2.3 s). It now checks that the package is installed without importing it; a failed import
    when a store opens (a broken install) is reported by every later answer.
  - `serve` waited for the model host child to say it was ready (0.45 s, every start) before importing its
    routes: the child now starts beside the gateway's own start, and a model request waits for it. The model
    host's banner line is printed when the child is ready.
  - While the warm-up after a start builds every account's runtime, each bundle file's flows are read once:
    the later runtimes get their own copy from the first one's (`marshal`, 0.5 ms instead of 2.1 ms per
    bundle file; nothing is shared between runtimes; the copies are dropped when the warm-up ends).
  - The warm-up lets a person's own build go first, also a request that arrived while the gateway was still
    starting, and waits for a run index scan in progress (each wait at most 120 s, 300 s in all). It warms the
    same accounts as before (the registry's order decides which, under the cap of 32), in a new order: accounts
    with a waiting or running run first, then the accounts used most recently in a browser, then the others.
    The model policy applied at a start (idle unload, kept loaded), which builds the default runtime, waits for
    those people too (at most 120 s). With two people signing in at the same moment, either may now go first.
- **This release pins AbstractRuntime 0.24.2**. 0.24.1: a copied, restored or moved run folder is parsed again once
  instead of at every start (with 0.24.0 every start after such a copy took 3.1 s instead of 1.1 s for 15,600 runs).
  0.24.2: a listing that needs the run index while the warm is building it no longer waits 300 s when that build
  ends without an index (the warm now runs beside the first listings, so an older AbstractRuntime could leave a
  person's first listing waiting; this gateway's tests met it about once in three runs).
- **This release pins AbstractCore 2.43.2** (which contains 2.43.1): importing the tools no longer imports pandas
  (0.47 s off the first runtime build after a start).

### Fixed

- **A bearer token's first check no longer stops the gateway** (`security/gateway_security.py`). Checking a token
  against the user registry runs one PBKDF2 (260,000 iterations, 0.12 s) per account until it finds the owner, and it
  ran on the event loop: the first request of a terminal app after a start held every other request for up to
  1.2 s with nine accounts, and a burst of unknown tokens for a minute (40 tokens: 62 s). Only that registry scan
  now leaves the loop, to its own pool of two threads; everything that depends on the caller (the loopback-only
  tokens of the tray and the terminal apps with that caller's address, the cache, the shared operator token) is
  decided on the caller's own request as before, with the same iterations and constant-time compare. Requests
  with the same token share one scan only when they read the same registry file (a request after an account was
  disabled starts its own). The same 40-token burst: 41 s, the loop answering throughout (worst pause 0.14 s) and
  the other worker pools untouched. A valid token that is not cached yet still waits behind such a burst (the
  queue has no cap; see security.md "Bearer tokens under a flood of unknown tokens"). At a stop, queued checks
  are cancelled and the pool ends with the others (30 queued checks: the process ended in 2.9 s, not 26 s).

## [0.27.1] - 2026-12-09

### Changed

- **An admin can update the installed apps from any computer** (`runtime_config.allow_app_update_for_caller`,
  `AppsManager.update_allowed`). The console's Apps page offers **Update to x.y.z** for Code, Observer and the
  other browser apps to an admin signed in from another computer, and `POST /api/gateway/apps/{id}/update`
  accepts it: an update replaces a browser app the gateway already runs with a newer published version of the
  same package (never an older one; the desktop Assistant and the terminal apps keep the install rule). Before, only someone at the gateway machine (or every caller of a gateway listening on this machine
  only) saw the action, so a remote admin of a VPS gateway could not update its apps. An admin who stored
  `allow_engine_install: false` stops updates too, and installing an app that is not installed yet keeps the
  `allow_engine_install` rule.

## [0.27.0] - 2026-12-04

### Added

- **Every registered music backend is listed, with every model it declares** (`GET /api/gateway/audio/music/providers`).
  One item per backend AbstractCore's registry holds, whatever plugin registered it (AbstractMusic 0.3.0:
  `abstractmusic:minimax-music3` among seven), with `backend_id`, `usable` (it can run on this machine now),
  `registered`, `models` and `downloaded_models`. A backend that cannot run here is listed with `usable: false`.
- **The music response says what ran** (`POST /api/gateway/runs/{run_id}/music/generate`): `provider`, `model`,
  `backend_id` and the backend's `metadata` (duration, seed, settings sources), next to `music_artifact`. A song a
  flow made says it too: `producer.backend`, `producer.model` and `producer.model_id_source` on its item in
  `GET /runs/{run_id}/artifacts`, and the node's ledger step carries `backend_id`, `model` and `metadata`.
- **The music route takes every setting of the `generate_music` node, by the same name and type**: `lyrics`,
  `seconds` (or `duration_s`), `seed`, `vocal_language`, `bpm`, `keyscale`, `timesignature`, `instrumental`,
  `negative_prompt`, `sample_rate`, `num_inference_steps`, `guidance_scale`, `enhance_prompt`, `structure_prompt`,
  `auto_lyrics`, `planning`, `text_planner_mode`, `fade_out_s`, `allow_early_end`, `structure_fill`,
  `silence_after_song_end`, `composition_plan`, `positive_styles`, `negative_styles`, `format`; `extra` carries a
  backend's own options (`ar_temperature` ...).
- **A failed run says why, typed** (`GET /api/gateway/runs/{run_id}`): `error_details` next to `error`
  (`failure_kind` `request_refused` when the run named something the layers below refuse, such as a `generate_music`
  node pinned to a backend no plugin registers, else `generation_failed`; `named_by`, `named_by_source`,
  `capability`, `message`); `null` for any other run.
- **Saving a music or sound default that selects nothing says so**
  (`PUT /api/gateway/config/capability-defaults/output/music`, `output/sound`): the route is checked the way a run
  resolves it (AbstractRuntime's `resolve_capability_selection`, no backend built); a backend no plugin registers, a
  model the backend does not run or a model no backend declares is saved (it may be installed later) with a
  `warnings` entry carrying the registry's sentence.
- **The console's Sandbox makes songs**: in Music and SFX mode a Backend and a Model picker, filled from the music
  catalog routes with the Multimodal route preselected (left empty, the route applies), and in Music mode a
  multi-line Lyrics field (section tags such as `[verse]` kept as typed). The Multimodal grid's download button for a
  music model names the size its plugin declares.

### Changed

- **A music request reaches exactly the backend and model it names.** `music_provider` takes the registered id
  (`abstractmusic:minimax-music3`) or the short name (`minimax-music3`); `music_model` alone selects the backend that
  declares it; what the request names wins over the stored `output.music` route. No other backend is ever used in its
  place. **Migration**: a request that relied on another backend serving a name it did not resolve now fails; name a
  backend `GET /audio/music/providers` lists in `music_provider`, and a model in `music_model`.
- **`provider` / `model` on the music route are the run's TEXT model** (the one that plans captions and lyrics), and
  are checked for what they are, with no probe of any provider: a `provider` that is not a text provider
  AbstractCore's provider registry names (or a configured `endpoint:<id>` profile) answers 400 naming the known ones,
  adding "to choose the music backend, send `music_provider`" when it is a music backend; a `model` a music backend
  declares, sent while `music_model` is absent, answers 400. **Migration**: an unknown text `provider` is a 400; a
  music backend or model goes in `music_provider` / `music_model`.
- **`extra` may not repeat a field of the request, under any spelling, nor name the music backend or model**: 400
  naming the key and the field to use. A null value in `extra` is not given. **Migration**: a setting sent both at the
  top level and in `extra` (the top-level value used to win silently) is sent once, in its own field.
- **A refused music request is the caller's error, typed.** A backend no plugin registers, or a model the backend does
  not run, answers 400; a value the host's settings or a stored default named (missing weights included) answers 409;
  never retried, also when the model runs in the model host process. The body carries `detail` (the sentence) and
  `request_refused: true`, `failure_kind`, `named_by`, `named_by_source` and `capability` as the runtime reports them.
  Other failures stay 500. **Migration**: a client that read these failures as a 500 or `ok: false` reads the 4xx.
- **`GET /api/gateway/audio/music/models?provider=` lists every model the backend declares, downloaded or not**, one
  item each: `id`, `model_id`, `label`, `provider`, `backend_id`, `downloaded` (true, false, or null when not known),
  `usable` (it can run here now), `remote` and `download_size_bytes` (the explicit download the plugin declares).
  `provider` takes the full backend id or the short name; one no registered backend has answers 400 with the typed
  body above. **Migration**: `items` are no longer only the models that can run now: filter on `usable`.
- **No output format is sent unless the request names one**: the model writes its own (MiniMax-Music3 WAV,
  ElevenLabs Music MP3), and the song is filed with the MIME type and format the runtime reports. **Migration**: a
  client that needs WAV from any backend sends `"format": "wav"`.
- **A music model is downloaded and deleted through its plugin's declaration** (AbstractCore 2.43.0):
  `POST /api/gateway/models/download` (`{"provider": "minimax-music3", "artifact": "AbstractFramework/minimax-music3-4bit"}`,
  `dry_run` for the plan and size) fetches what the plugin declares, with progress like any download;
  `POST /api/gateway/models/delete-download` refuses with a typed `reason`: `resident` (loaded, in this gateway or its
  model host process; matched by the backend's short name, registered id or, through `huggingface`, the repository),
  `no_declared_download`, `shared_repository`, `required_by`, `loaded_state_unknown` or `remote_engine`.
- **A music model kept loaded after a generation is listed, protected and unloadable** (AbstractRuntime 0.24.0,
  AbstractMusic 0.3.0): `GET /api/gateway/models/loaded?task=music_generation` shows it (`provider`, `model`,
  `resident`, `size_bytes`: the weights the backend holds) also when it runs in the model host process, both delete
  routes refuse its files while it is loaded, a request for a model whose weights are missing leaves it loaded, and
  `POST /models/unload` releases it.
- **Saving a capability default says when it takes effect** (`PUT` / `DELETE /config/capability-defaults/...`,
  `apply-recommended`): `applied: "now"` (the running media host takes a new route in place, no unload, the next
  request uses it), `"after_running_generation"` with `applies_after` and a `warnings` entry, or 409
  `capability_defaults_refused` when a model would not unload: nothing changes and the stored route is put back.
- **An unload refused because a generation is running on the model answers 409** (`reason: "in_use"`, the plugin's
  sentence in `error`), like a locked model; the runtime's `ok`, `unloaded` and `reason` are passed through unchanged.
- **Pins**: AbstractCore 2.43.0 and AbstractRuntime 0.24.0 (exact, in the base install and every extra). The gateway
  refuses to start on a runtime without `resolve_capability_selection`.

### Fixed

- **A workflow whose only model use is a media node runs.** A bundle with `generate_music` (or another media or
  decision node) and no LLM or agent node got a runtime without the AbstractCore effect handlers, and every run
  failed with "No effect handler registered for llm_call".
- **No host path or credential in an error from below**: the music routes' answers and the run record
  (`GET /runs/{run_id}`: `error`, `error_details.message`) keep the sentence and write a path from the known
  directory it is under (`~` for the user's home, also when the gateway runs with another `HOME`; `<hf-cache>`,
  `<data-dir>`, `<python>`, `<tmp>`) when the path starts with it (never inside a URL or a longer path; any letter
  case on macOS and Windows, both Windows separators, JSON-escaped slashes); an API key the request carried, or a credential
  in the gateway's environment, reads `[redacted]`. The gateway log keeps the full message.
- **A run id or artifact id that no store could hold answers 400.** A 300-character `run_id` (or one with characters
  AbstractRuntime never issues) answered 500 with the run store's absolute path ("File name too long"); every route
  with `{run_id}` or `{artifact_id}` in its path now answers 400 naming the rule (letters, digits, `_` and `-`, at
  most 200 characters) before any store is read.
- **The admin `POST /models/delete` refuses a model loaded in the model host process** (409 `resident`,
  `delete_blockers: ["loaded"]`; `force` overrides), with the check `POST /models/delete-download` makes: AbstractCore
  in the gateway process cannot see a model the model host holds.
- **The console lists a music backend's models when its route names the backend by its registered id**
  (`abstractmusic:minimax-music3`): the model picker matched the short name only and offered nothing.

## [0.26.0] - 2026-11-30

### Changed

- **After a restart, each person's runtime is ready in about half a second instead of one to one and a half**
  (`hosts/bundle_host.py`, `service.py`). Every runtime used to compile every workflow version in the workflow
  folder again, one runtime after the other, and each build ran full garbage collections over everything built
  before it. Now a bundle file is compiled once per gateway process: the first runtime that reads it compiles it,
  and every other runtime compiles a workflow the first time one of its runs or pages needs it (a few
  milliseconds). `serve --gc-tuning on` (the default) now raises the garbage collector's thresholds when the
  gateway starts, not only once it has started. Measured with nine accounts, 26,000 stored runs and 283 workflow
  files: all runtimes built 7 s after the start instead of 13 s, requests answered two to three times faster
  meanwhile, and the gateway keeps 1.5 million objects in memory instead of 4.1 million. A full reload
  (`POST /bundles/reload {"full": true}`) still compiles everything at once.
- **The Apps page draws without waiting for the internet** (`console_ui.py`). It used to wait for the registries
  (npm, GitHub) to say which versions are the newest before it showed anything: half a second on a good
  connection, four seconds or more on a slow one or without internet. It now shows what is installed and running
  immediately (`GET /api/gateway/apps?latest=false`), then checks for updates and says "Checking for updates…"
  in the toolbar until the answer arrives. When that check fails, the toolbar says "Could not check for
  updates." with the reason, over the cards; when a later refresh fails altogether (the gateway does not
  answer), it says "This list could not be refreshed: what is shown may be out of date." Measured: the page
  draws in 0.01 to 0.1 s instead of 0.6 s (4.1 s with npm unreachable); as the first page after a restart, in
  2.6 s instead of 5.8 s (7.5 s with npm unreachable), the rest being the wait for the gateway and your runtime
  to start. Opening the console straight on the Apps page asked for the list twice at the same time; it now
  asks once, and refreshes asked while one is on its way share a single read after it.
- **What the console is reading shows a spinning wheel with the words for it** (`console.py`, `console_ui.py`,
  `console_skills_mcp.py`, `console_push.py`, `console_triggers.py`). These showed a line of text only, or
  nothing: the Workflows, Runtimes, Skills and MCP tables, the entity roster on its first opening, the provider
  connections, the capability defaults, the Apps, Network, OpenAI API and engines pages, the apps, default
  workflows, skills shelf and Continuum settings, the run, log, artifact and skill windows, an account's keys,
  preferences and activity, the devices and the push forwarder, the gateway's state on Resources. The wheel is
  there before anything is asked, the answer or an error in words replaces it, and a new try after a failure
  shows it again. It stands still for people who asked their system for reduced motion. Not covered: the
  drop-down lists that say "Loading models...", the buttons that say "Checking..." while they refresh a page
  already drawn, and the parts of the Providers, Multimodal and Sandbox pages that AbstractCore and the UI kit
  draw.
- **A command that fails says so** (AbstractCore 2.41.0, AbstractRuntime 0.22.1). When one command of a pipeline
  fails, the whole command is reported as failed. `cargo build 2>&1 | grep error | head` used to be reported as a
  success when the build had failed, because only the last command of the line counted. This is for macOS and
  Linux, where the shell has this rule (a result says so when its shell does not); on Windows commands run in
  `cmd.exe`, which has no such rule, and the result says so. A long failing output keeps its beginning and its
  end, since a command usually says why it failed at the end.
- **A failed command in a shell session is a failed tool call** (AbstractCore 2.41.0, AbstractRuntime 0.22.1).
  Where the shell session tools (`shell_exec`, `shell_write_stdin`) are enabled, a command that exits with an
  error, times out or ends the session is recorded as a failed call (`success: false`, with the error and what
  the command printed); the run itself goes on. It used to be recorded as a successful call whose text had to be
  read to see the failure. For a client that reads tool results from a run's ledger: the result of these two
  tools is now an object instead of text (`success`, `error`, `exit_code`, `session_ended`, `rendered` and more;
  `shell_exec` also has `timed_out`), and the text is its `rendered` field.
- **An agent that sends a failed call again is told what happened the first time** (AbstractAgent 0.7.0). The call
  is still not run a second time. The agent now reads in which step the call ran, the error it returned, and that
  it runs again once a different call has been made. In an ordinary run it is also warned before its turn is
  ended for repeating itself (an entity visit carries no such warning). The note that guessed a cause and a fix
  from words found in the error is gone: after a failed call the agent reads the tool's own error and nothing
  else.
- **Pins**: AbstractCore 2.41.0 (was 2.39.0), AbstractRuntime 0.22.1 (was 0.22.0) and AbstractAgent 0.7.0 (was
  0.6.1), in the base install and in every extra. `pip install -U abstractgateway` brings them. A gateway started
  with an older AbstractRuntime refuses to start and names the version to install. AbstractCore 2.41.0 needs
  AbstractVision 0.3.39. With the `apple` profile (`pip install -U "abstractgateway[apple]"`) that installs
  MLX-Gen 0.40.4 or later; with an earlier one no Bonsai image generation could complete. The base install and
  the `gpu` profile install no MLX-Gen.
- **Image requests through the OpenAI-compatible endpoint follow AbstractCore 2.40.0** (`/v1/images/generations`,
  `/v1/images/edits`, when the endpoint is on). They accept `memory_mode` (`default`, `low`, `lowest`) and
  `quantize`; a value the model cannot honour is refused with 422 before any model loads. Every error body has
  `error.code`. Image generation on the gateway's computer (not through a remote provider) runs one request at a
  time: a second request waits for its turn. No response carries a path of the gateway's disk.

### Fixed

- **An entity's window belongs to one entity at a time** (`console.py`). The window is shared by every entity,
  and opening a second one after a first had three defects. It kept the first one's phase, work order, finished
  tasks, instructions preview, mind, voice, the "Dream pass" box, the "Empty phase means no tools" switch and
  what you had typed on screen until each of its own reads answered, and the work order could be saved
  meanwhile: the first entity's task could be given to the second. An answer that arrived late for the first
  entity repainted the second one's window: its tools shown and then saved as the second entity's, its state
  deciding what "Personal time" did to the second, "Intact: nothing was altered." under the second one's name,
  and "Not saved" lines of the first. And a tool box ticked less than half a second before leaving the window
  was never saved. Now every panel shows the wheel when the window opens, everything you can set in it is
  cleared, and the work order field, its buttons, the two switches and the mind and voice choices cannot be
  used until their own read has answered. Every action of the window (work order, tools, awake, personal time,
  freeze, mind, voice, voice sample, instructions, memory index, verify, visit) is tied to the window it was
  started in: its answer changes nothing in another entity's window and asks nothing for it. A box ticked just
  before leaving is saved for the entity it was ticked for.
- **A work order that could not be read can be read again** (`console.py`): "Work order unavailable" now has a
  "Try again" button. The field used to stay locked until the window was closed and opened again.
- **A live read no longer frees a switch whose own action is still running** (`console.py`): the Awake and
  Personal time switches keep their busy state until their action answers, so a second click cannot send the
  action twice.
- **Two runs of the same workflow no longer mix their values** (AbstractRuntime 0.22.1). The gateway works on
  several runs at the same moment. Two runs of one workflow could finish with each other's step results or
  variables, or stop with a false "Data edge cycle detected" error; an agent's answer could be written into
  another run. Each run now keeps its own values.
- **A workflow's fixed values stay what its author wrote** (AbstractRuntime 0.22.1). A list or an object written
  in a workflow (a literal value, a variable's default, a schema, a question's settings) was handed as it was to
  every run, so a run that changed it changed it for every later run of that workflow. Each run now gets its own
  copy.
- **A failed step records its own failure** (AbstractRuntime 0.22.1). A step that failed before it could run was
  recorded with the result it had the last time it ran, in this run or in an earlier one: a failed run could show
  a success, with another run's values beside its error.
- **After a command that timed out, a shell session answers for the next command** (AbstractCore 2.40.0 and
  2.41.0). A timed-out command that kept running could leave what it printed to the command sent after it. The
  next command now gets its own output, and the session is kept when the timed-out command has ended on its own.

## [0.25.0] - 2026-11-29

### Added

- **A terminal on the gateway's computer runs `abstractcode` with nothing to set up** (`local_terminal.py`). Each
  start keeps one sign-in for this computer in `<data folder>/auth/local-terminal.json` (readable by the gateway's
  own account only; the same token from one start to the next, the address updated when the port changes), and
  AbstractCode finds it through `~/.abstractframework/gateway.json`. It signs in as the gateway's admin account
  (`default/admin`, the account a new gateway creates), and only from this computer: a request relayed by
  `tailscale serve` or any other proxy is refused, and so is one from another computer, even with the token. While the
  admin account is missing or disabled there is no such sign-in. An admin's Code card says so once AbstractCode
  0.16.0 or newer (the first that signs in by itself) is installed. Delete the file and restart the gateway for a
  new token (rotating the admin's token or password does not renew it). "Open in Terminal" still opens AbstractCode
  signed in as the person who clicked.
- **The gateway proves it holds that sign-in before AbstractCode sends it** (`POST /api/gateway/local-terminal/proof`,
  `routes/local_terminal.py`): a program of another account listening on the gateway's port while it is down never
  receives the token. No sign-in needed; it answers only on this computer.
- **The audit log says where a credential came from** (`principal_source`): an action made with this computer's
  terminal sign-in is told apart from the admin's own token.
- **Failed automations have their own group, and can be edited, turned back on and archived**
  (`automation_order.py`, `routes/automations.py`). `section` is now `active`, `failed`, `paused` or
  `archived`, in that order (`failed` = the automation itself stopped; `completed` stays in `active`), and the
  list answer carries `failed_automations_count`, counted like the paused one. The list cursor encodes the
  section rank, so its prefix is now `auto3:`: an older `auto2:` cursor is a 422 instead of a wrong page.
  `capabilities` of a failed automation are `revise`, `resume`, `archive`, `discuss` (without `resume` when its
  schedule is over); of a completed one `archive`, `discuss`; the command door lets exactly those through. A
  failed automation's summary carries `failed_reason`, one plain sentence of what happened and when ("It stopped
  on 7 Nov while starting run #38."), never error text or an instruction, and `failed_detail`, the stored
  technical error for a Details view; every summary
  `flow_missing` (true when the workflow it pins is not loaded on this gateway). A failed automation whose
  stranded run never started serves `current_occurrence: null`.
- **Release: needs the next AbstractRuntime.** `routes/automations.py` and `hosts/bundle_host.py` import names
  that AbstractRuntime 0.21.0 does not have (`resumable`, `stopped_facts`,
  `recover_stopped_automations`, `revive_dead_controller`, `start_failure_details`, the `START_FAILURE_*` codes); the three AbstractRuntime pins in `pyproject.toml`
  must be raised to that release with this one.
- **The live line of a run in progress** (`automation_live.py`). `GET /automations/{id}` serves
  `summary.current_occurrence.live = {started_at, state, tool, attempt, steps_done}`, folded from the replay
  view the gateway already keeps for the run (`starting`, `thinking`, `tool` with the running call, `waiting`
  for a person; only `llm` and `tool` activities count). Tool arguments are bounded to what one line needs (8
  scalar arguments, strings cut at 200 characters). Detail read only, never the list; absent when it cannot be
  computed (it exists only while the occurrence is `running`); between two steps the state is `thinking`.

- **An occurrence row serves `task`**: the run's own task text, without the runtime's
  `[Trigger … · occurrence N · fired …]` line (`user_turn` keeps the framed text for the Context view).

- **The run a stopped automation died on is served as failed, never running**: its occurrence row has
  `status: failed`, `not_started: true`, `failure.reason_code: occurrence_not_started` with a plain
  `failure.message` and the technical text as `failure.detail`, an empty answer, no files and no `ledger_url`/`workspace_url` (that run does not exist: its run routes
  answer 404); `last_occurrence` agrees (`not_started: true`).

### Changed

- **The gateway writes the local gateway pointer when there is none** (`gateway_pointer.py`), whatever its data
  folder: a gateway run as a service from a source checkout with its own data folder is found by the apps on this
  computer too. A pointer that names another data folder is still never taken over while that folder exists; one
  whose folder is gone is taken back.
- **The sign-in line for a terminal on another computer says both ways in**: your token, or your account name and
  password (`--account` instead of `--token`).
- **A failure never turns an automation off.** A run whose workflow is not installed (or not allowed) fails once with
  its reason and the automation stays active, with all its controls, and tries again at its next scheduled time;
  `paused_reason` only ever says why the gateway paused an automation (an administrator made its workflow
  unavailable), never a failure.
- **An automation that stopped on an error comes back by itself** (`runner.py`). When the runner starts, and after any
  tick that leaves it stopped (its tick failed, or an effect failed without raising), the automation is brought back:
  the run it was on is shown with its real outcome or as failed, a run still going is followed to its end, a time
  missed while it was down runs once when it is back, then its normal times; one that stops at every attempt tries
  once per scheduled time, each attempt shown as a failed run. One a person stopped, paused or archived stays so. A
  stopped automation (archived or not) never shows a run as running. Requires AbstractRuntime 0.22.0 (now the pinned version; an older runtime is refused at start with the reason).
- **The workflow folder is now the optional `--flows-dir` parameter of `serve` and `runner`**
  (`cli.py`, `config.py`, `workflow_folder.py`). `abstractgateway serve --flows-dir <folder>`
  (and `abstractgateway runner --flows-dir <folder>`) names the folder of `.flow` workflows to
  serve. The environment variables `ABSTRACTGATEWAY_FLOWS_DIR`, `ABSTRACTFRAMEWORK_WORKFLOWS_DIR`
  and `ABSTRACTFLOW_FLOWS_DIR` are no longer read: this is a breaking change for anyone who set
  them. Pass `--flows-dir` instead (once is enough: the folder is remembered).

### Removed

- **`abstractgateway apps tui-command`** (and `POST /api/gateway/apps/{id}/tui-command`): a terminal on the gateway's
  computer now runs `abstractcode` directly.

### Fixed

- **"Open in Terminal" is there for everyone signed in on the gateway's computer** (`routes/apps.py`,
  `apps_manager.py`, `security/authorization.py`): it was an admin's only, so a person signed in with their own
  account saw no button. It opens AbstractCode signed in as that person, never more; installing and updating the
  terminal app stay an admin's; an entity's account, or one that is not active, never opens it. One window opens
  at a time per person (409 `terminal_opening` while its sign-in code is unused).
- **Your account answers at once after a restart** (`service.py`, `admin_accounts.py`): `GET /me`, `GET /me/accounts`
  and `GET /workspace/policy` waited for the person's whole runtime to be built (and for the gateway's start to
  finish) although they read only the account and its files: about 5 s on a test gateway with 300 runs, now about
  half a second. The runtime is still built when something that needs it is asked.
- **The Accounts page shows that it is loading** (`console.py`): the console's loading row until the list
  arrives, a sentence in the table when it cannot be loaded, and the tint legend only with the rows; the list is
  requested right after sign-in, no longer behind the provider settings, and an admin's two lists at once.
- **A run's files are the person's files only** (`automation_files.py`, `routes/automations.py`). An occurrence
  row's `artifacts` listed every artifact stored for the run, named by its id: the runtime's storage offloads
  (the agent's scratchpad, a sub-run's state, a trace copy of the context) showed as
  `62736d734fb3a58eefd061cd82b34f5d application/json`. It now lists the references in the run's input (what the
  trigger carried) and output (what the agent returned) at a display path (`attachments`, `files`, `artifacts`,
  `media`, `*_artifact`; the shared chat's `displayArtifactPath` rule), with a real file name; storage offloads,
  workflow snapshots, evidence records, internal and voice-transport artifacts are never listed (typed metadata),
  and an output the runtime offloaded whole is read so the files inside it are found. A file made in a sub-run is
  served from its own run. Same field shape (`artifact_id`, `name`, `mime_type`, `url`); none = `[]`.
- **A catalog workflow refused at dispatch fails that run, not the automation** (`hosts/bundle_host.py`): the
  refusal is typed (`start_failure: workflow_not_allowed`, not retryable). An occurrence row whose attempt never started
  shows the recorded reason in `failure.message` instead of "failed".
- **The gateway keeps using the same workflow folder, whatever copy of its code runs**
  (`workflow_folder.py`, `config.py`, `service.py`). An automation no longer stops with
  "Workflow '…' not found in registry" because the gateway was started from another copy of the
  code: the data folder remembers the workflow folder in `<data dir>/config/workflow-folder.json`
  and a start without `--flows-dir` uses it.
- **After an AbstractNote upgrade, automations on an older note version keep running**
  (`abstractnote_seam.py`): every AbstractNote version packed in the data folder stays loaded, the
  installed one first.

### Security

- **The terminal launcher no longer trusts anything from the request** (`routes/apps.py`, `apps_manager.py`,
  `tui_signin.py`). "Open in Terminal" took the gateway's address from the browser's Host header, counted any
  name starting with `127.` (and any `*.localhost`) as this computer, and the sign-in helper started AbstractCode
  with the variable name, flag and address the server's answer chose. Someone able to send one request from this
  computer with a made-up Host could have pointed the launcher at their own server and run code as the account the
  gateway runs as, outside the command sandbox, with no click. In AbstractGateway 0.24.1 and earlier the route was
  for admins only, so only someone holding an admin sign-in could have done it; it was opened to every member only
  in this release's development, where it is now fixed: the launcher uses the gateway's own loopback address, the
  helper keeps only a token of the expected shape and starts the app with its own fixed variable and flag, and "this
  computer" is one strict rule (loopback peer, no proxy header, one Host naming a loopback address; `127.x` names and
  `*.localhost` no longer count).
- **A terminal window's sign-in follows the account** (`security/gateway_security.py`): it kept working after its
  account was disabled or archived, with the roles it had when the window opened, until the gateway restarted. It is
  now refused once the account is disabled or archived, and a role change applies at the next request. A person
  holds at most three such sign-ins (a new one drops the oldest).

## [0.24.1] - 2026-11-25

### Fixed

- **Update works on Windows from the tray, the web console, the terminal console and `abstractgateway
  update`** (`self_update.py`). Check for Updates answered "AbstractFramework X is available, but not from
  here" and sent the person to a PowerShell line, because Windows keeps a running program's files locked and
  the installer must stop the gateway first. Update now hands off: the checked `scripts/install.ps1` (from the
  same commit as the release manifest, its sha256 shown in the confirmation and required to start) and a small
  runner are written to `<data dir>\update\`, and a short-lived launcher opens the runner in its own
  PowerShell window and exits, so the installer runs outside the gateway's process tree (the installer ends
  that tree). The installer stops the gateway, updates everything and starts it again with start at login as
  it was (`-NoOpen -NoModifyPath -DataDir <data dir>`). `windows-update.json` records the hand-off and the
  runner writes the installer's exit code next to it, so the gateway that comes back reports the outcome: the
  job is `completed` (with what moved), `failed` (the exit code and the log folder, or no report within 45
  minutes while the installer no longer holds its lock), or `running` while the installer finishes; the tray
  follows it and says once how it went. A failure is reported by the gateway that started the update too (the
  installer can fail before it stops the gateway), and the next check offers the update again. The runner
  checks the confirmed sha256 of `install.ps1` again right before it runs it, ignores Ctrl+C, always records
  the result, and starts the gateway again (`serve`) if a failed installer had stopped it; the update folder is
  restricted to the account. A second update is refused while one runs, and a window that could not be opened
  leaves no record. The update window stays open when the installer fails, with the path of its log. While
  the installer runs the job is `running` with `job.handoff` set (every client already follows a running job);
  the new job state is `completed`.

## [0.24.0] - 2026-11-25

### Added

- **The command-sandbox state names the drives Windows cannot protect** (`command_sandbox.py`). On a
  Windows host, the `sentence` of `command_sandbox` (shown as the console's tooltip and by every client) ends
  with "Not protected: drive D: has no permissions (exFAT): commands can read and change it" for each drive
  without permissions or network share AbstractCore reports (through the runtime facade's
  `host_unprotected_volumes`, AbstractRuntime with it and AbstractCore 2.39.0; nothing with older ones).
- **Rename a conversation**: `PUT /api/gateway/sessions/{session_id}/title` with `{"title": "..."}` (the
  session's owner or an admin; one line, cut at 120 characters; an empty title or `null` clears it and the
  opening message names the conversation again; audited as `session.titled`). Every `GET /api/gateway/runs`
  row of a renamed session carries `session_title`, the archived listing and the keyword search included (the
  search also finds a conversation by its title), and the title survives a restart.
  `GET /api/gateway/discovery/capabilities` says `capabilities.session_titles: true` so a client offers
  "Rename" only on a gateway that can store it. Format characters that hide text or imitate another title
  (bidirectional controls, zero-width and other invisible characters) are removed, a title with no visible
  character clears, and only the first 4,096 characters of a title are read. A titles file that cannot be read
  never takes the conversation list down: `GET /runs` and the search answer without titles and carry
  `session_titles_error`; a damaged file is kept aside as `session_titles.damaged-<UTC>.json` by the next
  rename, which starts a new one and says so (`store_reset`); a file in another encoding or schema is never
  touched. A rename that cannot be saved answers 500 `session_titles_unwritable`, one that waits too long for
  another writer 503 `session_titles_busy`.

### Changed

- **What you see on Windows.** The command-sandbox line (console, under Accounts; the terminal console's
  Workspaces page; `GET /api/gateway/workspace/policy` and `/discovery/tools`) reads `Commands sandboxed: Windows
  restricted token`, state `sandboxed` instead of `partial`, and the tool cards of `execute_command` and the other
  process tools read "Sandboxed to this run's workspaces" with no "otherwise commands refused". Runs set to
  "Deny everything, allow listed workspaces" or to read-only by default now run their commands, confined, instead
  of refusing them. A drive without permissions (FAT, exFAT) or a network share is named in the line's tooltip and
  in each command's result.
- **Pins:** AbstractCore 2.39.0 (the Windows command sandbox for every workspace setting, and the drives it cannot
  protect), AbstractRuntime 0.21.0 (`command_sandbox_host.host_unprotected_volumes`), in the base install and every
  extra. `ABSTRACTRUNTIME_FLOOR` is 0.21.0: on an older runtime the gateway refuses to start and says the
  command-sandbox state would not name unprotected drives.
- **On Windows, commands are sandboxed under every workspace shape** (`docs/security.md`, `docs/console.md`,
  `docs/api.md`, `docs/troubleshooting.md`, `docs/configuration.md`, `serve --help`). With AbstractCore 2.39.0
  the console's state line reads `Commands sandboxed: Windows restricted token` (state `sandboxed`, no longer
  `partial`) and the commands of runs set to "Deny everything, allow listed workspaces" or to read-only by default
  run confined instead of being refused. "On Windows" in `docs/security.md` says what each setting lets a command
  read and write, its limits (drives without permissions and network shares, what stays readable under "Deny
  everything", names on the way to a workspace, the two-runs-one-folder guarantee and its two narrow exceptions,
  content with permissions of its own, Git Bash, Windows' own `ssh-keygen`, Windows' TLS, the places Windows
  marks Low), what the
  sandbox leaves on your folders, and each message of a command that does not run with what to do; `partial` is
  now only Linux Landlock without bubblewrap.
- **The command-sandbox tests know a Windows host that sandboxes both postures**
  (`tests/test_r12w2_command_sandbox.py`, `tests/test_r12w2_e2e_command_sandbox.py`). The state test reads
  `Commands sandboxed: Windows restricted token` (state `sandboxed`, tool card "Sandboxed to this run's
  workspaces") when AbstractCore reports a Windows sandbox for both postures. The end-to-end test has a scenario
  of its own for "Deny everything, allow listed workspaces" and for "Allow everything" with read-only by default
  on Windows (one run through `POST /runs/start` and the real tool path: refused rows, `.ssh` and an unlisted
  folder unwritable, the reopened child, a read-only row and the run's own folder with its `TEMP` as positive
  controls, unlisted user data hidden under the allow-list and readable otherwise). It runs when AbstractCore's
  Windows sandbox enforces those shapes (`host_sandbox_kind("allowed_only")`, abstractcore 2.39.0) and skips,
  naming that version, before. AbstractCore's views of the real machine (user data roots, Low places, its state
  folder, the drive probe) are replaced by test folders and the launcher's policy is checked before each launch.

### Fixed

- **Archiving a conversation, or the first conversation list of an account, no longer hangs the whole gateway
  when the account's data folder refuses new files** (a read-only folder, Windows Controlled Folder Access, an
  access-list deny). Archiving answers 500 `session_archive_unwritable` at once; the list is served and its
  one-time session-kind migrations are tried again a minute later (`POST /runs/start` answers 500
  `session_kinds_unwritable` when a session's kind cannot be saved); every other request keeps being served. The
  archive and session-kind files are read and written off the event loop, and a write that waits more than 5
  seconds for another writer answers 503 (`session_archive_busy`, `session_kinds_busy`) instead of holding a
  worker. A draft-test purge that removes a session's last run also drops its archive mark. A save refused for a moment
  because another program holds the file open (antivirus, indexer, backup) is retried briefly, two gateway
  processes on one data folder no longer lose each other's changes, temp files left by a crash are removed by
  the next save, and error messages no longer show the data folder's absolute path.

## [0.23.0] - 2026-11-24

### Added

- **Agents' commands run on Windows, inside a sandbox** (`command_sandbox.py`; AbstractCore 2.38.0,
  AbstractRuntime 0.20.0). On Windows `execute_command` and the local helpers were refused ("Refused: no
  command sandbox on this host"). They run inside AbstractCore's Windows sandbox for runs set to "Allow
  everything, refuse listed workspaces" with read & write by default, the posture of a fresh gateway: refused
  workspaces and the built-in refusals (the data folder, credential folders) are closed to the command, a
  read-only workspace cannot be written, and the run's own folder works. The console, the terminal console and
  the apps' tool cards show the host's state: `Commands sandboxed: Windows restricted token (Allow everything,
  refuse listed workspaces); otherwise commands refused`. A run set to "Deny everything, allow listed
  workspaces", or to a read-only default, has its commands refused with that reason, since the Windows sandbox
  cannot express either. What it enforces and its limits: `docs/security.md`, "On Windows".

### Changed

- **Pause is a kill switch: while the gateway is paused, nothing moves forward** (`host_control.py`). Pause used
  to stop the workflow runner only: a paused gateway still ran the entity sweeps (an idle sleep embedded memories
  and wrote titles, summaries and briefs, which loaded the embedding model and the summaries model again after
  they were unloaded), served generations on `/v1` and the gateway API, polled its bridges and mailboxes, and left
  entities' own-time loops running. Now, while paused:
  - no model work leaves the gateway: the model host proxy refuses every generation, embedding, speech stream,
    prompt-cache operation and model load (`GatewayPaused`: `409` `gateway_paused`; `503` with the OpenAI error
    envelope on `POST /v1/...`), and so do the two calls that go straight to an endpoint (the remote embeddings
    route, the triage LLM assist). Reading what is loaded and unloading it stay available;
  - the entity sweeps (repair, need-check, idle sleep, authoring), the queue sweeper, the Telegram and Agora
    bridges, the mail and feed watchers, the push dispatcher and the backlog runner wait for Resume;
  - a visit, chat turn, summon, meet, speech or re-embed is refused at its door before anything is written, and
    so is a sleep with its maintenance pass;
  - an entity's own-time loop freezes at its next boundary and continues the same day at Resume (it reads the
    pause file the gateway names in `ABSTRACTRUNTIME_HOST_PAUSE_FILE`; needs the AbstractRuntime that has
    `identity.life.host_pause`, and with an older one the loop is not started while paused);
  - a client built in the model host loads no model (an embeddings client, whose build loads its model, is not
    built until Resume), and **Keep loaded** and a new default model are recorded and applied at Resume.

  Work that was in flight is not failed by a pause: a workflow step, or a pass a sweep started, waits at its
  next model call and continues at Resume. A model call already running when the pause lands finishes.
- **The command-sandbox state names the posture a host sandboxes, whichever it is** (`command_sandbox.state`,
  `GET /api/gateway/workspace/policy`, `GET /api/gateway/discovery/tools`). The `partial` state described
  Linux Landlock only. It reads the same way for any sandbox that expresses one posture: `Commands sandboxed:
  <kind> (<posture>); otherwise commands refused` (or `otherwise unsandboxed commands allowed (flag)`), and the
  tool rows say `Sandboxed to this run's workspaces (<posture>); otherwise …`. `--unsandboxed-commands` applies
  wherever the host cannot sandbox a command.
- **Dependency pins**: AbstractCore 2.38.0 (the Windows command sandbox; 2.37.0: streamed native tool calls
  arrive once and complete), AbstractRuntime 0.20.0 (the read-only default on Windows, local helper commands
  on Windows, host pause).

### Fixed

- **An idle entity with nothing new is no longer put to sleep every 24 hours** (`entity_idle_sleep.sleep_due`).
  The hours threshold fired on the clock alone, so an entity nobody visited and nobody gave time to slept once a
  day forever, each night embedding, dreaming and writing a brief over the same memories. The clock now counts
  only when at least one memory formed since his last completed sleep (as the fragmented-share threshold already
  required). His first sleep still comes `sleep.after_hours` after his birth, because what his birth formed has
  never been consolidated.
- **An own-time status that cannot be read is said, and nothing is started over it** (`entity_phase.py`,
  `entity_idle_sleep.py`, `entity_loop.py`, `routes/entities.py`). When the read of an entity's `loop_status`
  raised, the phase bar folded it into "His own time is not running. Retry to start it.", and each Retry met the
  same error (on Windows every read raised: `module 'os' has no attribute 'WNOHANG'`, fixed in AbstractRuntime).
  A status nobody can read is unknown, never "not running": the bar now answers `blocked.code
  own_time_status_unreadable` ("His own-time status can't be read (<kind of error>). Nothing was started or
  stopped.", no Retry; the detail is in `warnings`), reconcile and Retry start nothing over it, the idle sweep
  writes no sleep over it, a remembered return to own time is kept, and turning own time off no longer answers
  500: the grant is revoked and the stop is enqueued for a loop that may be there. Stop works as before.
- **One liveness probe for an entity's loop** (`entity_phase._pid_liveness`): the gateway's own copy called
  `os.waitpid(pid, os.WNOHANG)` and `os.kill(pid, 0)`, neither of which works on Windows. It now asks the
  runtime's probe (`abstractruntime.identity.life._pid_state`; needs the AbstractRuntime release that carries
  `utils.os_process` to work on Windows).
- **Quit from the tray stops the gateway at once and removes its icon** (`host_control.py`, `tray/app.py`,
  `tray/events.py`). Quit (and Restart) from the tray or the console set uvicorn's `should_exit` without
  beginning the bounded stop of `shutdown_drain.py`, so the tray's own `/me/events/stream` held every
  requested exit for the whole 10 s drain ("Cancel 1 running task(s), timeout graceful shutdown exceeded").
  A requested exit now ends live streams the moment it is asked for, as a stop signal does. On Windows the
  icon then stayed in the notification area as a ghost: the tray's `stop()` stopped its event follower
  first, whose `resp.close()` waited for the lock the blocked stream read held (Windows does not wake that
  read on `shutdown()`), so `Icon.stop()` was never reached and the gateway terminated the helper after 3 s
  with its icon still registered. The tray now removes its icon first and the follower's `stop()` never
  blocks. Measured on Windows 10 (a `serve`-shaped stub gateway with the real tray): Quit to icon removed
  went from 13.2 s, with the helper killed and its icon left behind, to 0.3 s with the icon deleted and the
  helper exiting 0.

## [0.22.0] - 2026-11-18

### Added

- **Windows: an AbstractGateway icon on the desktop and in the Start menu** (`abstractgateway shortcut
  install|remove`). It starts the gateway when it is not running (log file, tray icon, the Network setting's
  address) and opens the console.

### Changed

- **A new gateway asks for its admin password first, on every OS.** While the gateway is unclaimed, `claim` /
  `claim-url` (which the installers run), `service install`, the tray's Open Console and the desktop icon open
  `/console#setup=<setup code>`: "Set up your gateway" with the setup code already given, so only the password is
  chosen. Once the password is set they open a one-time sign-in link, as before. `serve` prints the command instead
  of a sign-in link for a new gateway. `claim --json` gains `kind` (`setup` | `sign_in`).
- **A terminal app opened from the console starts in your home folder**, like a terminal you open yourself.
- **AbstractFramework dependencies are exact pins** (`==`, in the base install and in every extra) of the
  versions this release was validated with: AbstractCore 2.36.0, AbstractRuntime 0.19.7, AbstractAgent 0.6.1,
  AbstractMemory 0.5.2, AbstractVoice 0.21.1, AbstractSkill 0.3.13 and abstractavatar 0.2.0. Third-party
  dependencies keep their ranges. Installing another version of one of these packages beside the gateway now
  conflicts with it; upgrade the gateway instead.

### Fixed

- **Windows: the model host starts reliably** (`parent_pipe.py`). The watcher of the parent's stdin pipe polls it
  instead of blocking in a read, which on Windows prevented extension modules such as NumPy from loading.
- **A model host that does not answer no longer blocks the gateway** (`host_status_cache.py`, `model_host.py`):
  status probes give up after 1 s (memory) or 8 s (residency, session caches) and report that section as degraded,
  and the memory probe has a 30 s deadline.
- **The model host answers every request**, including one whose call raised an `OSError`; the gateway no longer
  waits for an answer that never comes.
- **Windows: "Open in Terminal" reports success when the terminal opened** (`apps_manager._open_terminal`).
- The route dialog recognises a stored model that carries its engine prefix and saves it in the listed form.

## [0.21.1] - 2026-11-14

### Changed

- Requires AbstractRuntime 0.19.6, AbstractCore 2.35.2 and AbstractMemory 0.5.2.

### Fixed

- Hugging Face model searches request bounded summaries; **Details and versions** fetches only the selected repository. Rate-limit notices show when to retry and preserve cached results.
- Windows Start at login uses a compact, verified bootstrap configuration within the Run command length limit. Broken legacy commands and missing or damaged configuration are reported for repair with `abstractgateway service enable`. Windows integration remains experimental pending native login validation.
- Close-time question-resolution notices survive visit history, are deduplicated in ledger order and omit private titles.
- Docker Compose defaults and local-build examples use the current Gateway release for both image tags and the installed package.

## [0.21.0] - 2026-11-10

(0.20.3 was prepared but never published; its changes are part of this release.)

### Added

- **Each step's tools and files on the replay stream** (`entity_step_tools.py`, root backlog 1204; the Entity
  app's ledger rows read it, its backlog 0035). Every finished step that ran at least one tool is followed by one
  host marker `{kind: "step_tools", run_id, turn_id, tools, tool_count, files_read, files_written}`, after the
  step's own rows, on `GET /entities/{name}/replay` and the live tail: `tools` are the calls that ran, in call order
  (a refused call did not run); `files_read` counts `read_file` / `skim_files` and `files_written` `write_file` /
  `edit_file`, through one table until AbstractCore declares a file effect on its tools; a step with no tool has no
  marker, and the marker is never one of the card's moments. A visit step's calls are noted by the door's tool
  handler and written at the step's answer; an own-time step (the runtime's loop process, no run ledger) is read
  from its episode's `tools_used` when a stream read reaches it, counted from the home's first stream read on this
  version (no backfill). The sleep's passes run no tool, so a sleep has none. `record_host_marker` dedups on several
  fields together (`dedup_field` takes a tuple).
- **`GET /entities/{name}/self-brief`** serves the entity's self-knowledge brief (`<home>/self_brief.md`, written
  by AbstractRuntime 0.19.1 at the end of a sleep's topics stage and placed in his prompt prefix) as `{text,
  written_at, version, tokens}`; 404 `no_brief` before the first sleep that wrote one. The Entity app shows it on
  his Identity page (operator 2026-11-10: the Files view lists only his workspace, so the brief was invisible).
- **The conversation's agent stays out of what is addressed to entities** (operator agreed 2026-11-09).
  `POST /runs/start` takes `mentions`: the entities the message mentions (the composer's chips, the
  same names the client sends to `POST /sessions/{id}/mentions`; never parsed from the text). Each is
  resolved like the mention door does (a hidden or missing one is 404 `entity_not_found`), and the
  agent reads one line after the conversation's history: "The mentioned entities (<names>) answer for
  themselves; answer only the part addressed to you, or say nothing with an empty reply." Whether the
  message also addresses it is the agent's own judgment. The line rides `_runtime.mentions`
  (`{entities: [{entity_id, name}], line}`), written by the gateway only (a client copy is dropped),
  and is never replayed into a later turn. An empty reply shows no answer: the turn keeps the person's
  words and the entities' answers follow it.
- **Needs** AbstractAgent 0.6.1 (a dependency floor), whose ReAct loop takes an empty reply as its answer when
  `_runtime.mentions` is set instead of asking again ("Your previous response was empty"), and clients that send
  `mentions` with the turn.
- **An entity's cognition profile: what each part of its thinking uses, and how many memories a turn brings to
  mind** (`entity_cognition_profile.py`, `routes/entities.py`, `docs/entities.md`). `GET
  /api/gateway/entities/{name}/cognition-profile` answers, for `summaries`, `understanding` and `extraction`, the
  stored `choice` (`{"inherit": "mind"}` by default, or `{provider, model, thinking, max_input_tokens}`), the
  `effective` model and its `source` (`profile` or `mind`); `recall` (`shelf_size`, default 50, `source`,
  `applies_to_running_loop: "on restart"`); `rebuild` (`sensitivity` 0.5, `cap_per_turn` 3, `source`, `sources`);
  `lookback` (`context`: `day` by default or `tick`, what the end-of-tick look-back sees; `source`); and the `mind`. `PUT` takes any subset of `capabilities`, `recall` and `rebuild`: an absent field keeps its value,
  `null` returns it to its default. It is checked like the mind's route: the reasoning-effort words, `max_input_tokens`
  4096 to 140000, `shelf_size` a whole number 1 to 400, `sensitivity` 0 to 1, `cap_per_turn` a whole number 0 to 10
  (text, decimals and true/false are refused), `lookback.context` `day` or `tick` ("Look-back context must be day or
  tick."), an `endpoint:` provider that is an enabled connection, and for the
  entity's creator a model the gateway offers (`403 not_offered`; a capability saved unchanged is kept). Refusals are
  sentences such as "Memories per turn must be a whole number from 1 to 400.". Each change records a
  `cognition_profile_changed` marker (old, new, by, as) in the entity's history before the file changes; when the
  marker cannot be recorded the answer is 503 and nothing is written. The route is an entity setting (an admin or
  the creator; "Only an admin or <name>'s creator can change how it thinks."), and the console names the marker
  "Thinking settings changed". Requires the AbstractRuntime release that ships `identity.cognition_profile`.
- **`communities_changed` on the replay stream**: when a new version of his
  topics passes through the stream (memory's community records), the gateway records ONE host marker per version,
  payload `{kind: "communities_changed", version_seq}`, anchored where the version's records stand; every reader
  and the live tail see it, so the Entity app re-reads `/communities` instead of polling. Community records keep
  memory's replay projection: their binding draws the revision chain only, never an edge per member.
- **`cut`: the words were cut when they were saved**. Every record block the Entity app reads now says whether its words were cut by a retired
  writer when it saved them: the replay stream's record blocks (`display.cut`) and recall blocks
  (`display.recalled[].cut`), the record read (`GET …/records/{graph_id}/verbatim`) and the card's record
  briefs. The flag comes from the writer of the words shown, never from their text (no marker is looked
  for): the flow brain's `mechanical-flow-v1` episodes, and a session reflection still in the words it was
  formed with under no recorded author (until ADR 0054, AbstractRuntime 0.19.0, that writer cut its digest
  at 280 characters and stamped nobody). A rewrite in his sleep clears it. The app can then show the title
  and "Older record: its summary was cut when saved; he rewrites it in his sleep."
- Known gap: on a machine that ran a pre-release AbstractRuntime build with ADR 0054 but before titles and summaries
  were authored at formation (both ship in 0.19.0), reflections formed then were whole but are also unstamped, so they read `cut: true` until rewritten.
- **`GET /entities/{name}/graph`: his memory graph in one read**. The
  Entity app drew the graph by folding the whole replay through the live door. This route serves `{version,
  journal_seq, communities_version, communities, nodes, edges}`: every open formed record but the community records
  (the latest display block of its binding, resolved for the operator exactly as the replay serves it), its
  community `key`, `via` and seat from memory's communities read (the payload itself rides along unchanged), and
  the formation edges between nodes. Folded once per process and home, then only the replay's tail since
  `journal_seq` (a new memory, a closure, the night's new version); the app tails the live stream from there.
  Measured on a scratch copy of a long-lived entity's home (895 nodes, 2947 edges, 14 topics, 1.9 MB): the first read 2.1-2.4 s (once
  per process and home), then 5 ms; after a new memory formed, 62 ms (the tail only).
- **An idle entity sleeps on its Mind's thresholds** (operator 2026-11-09). The cognition
  profile gains `sleep: {after_hours: 24, after_events: 500}` (served and set through `…/cognition-profile`;
  hours 1 to 720, events 1 or more; AbstractRuntime 0.19.0). The gateway's sweep puts an IDLE entity to sleep once
  either is reached since its last completed sleep (AbstractMemory `records_since_maintenance`, seeded with the home's
  own last completed maintenance so existing homes do not all sleep at once). The sleep is its own (`kind: self`,
  the reason names the threshold), runs its maintenance pass and ends idle; host marker `idle_sleep` records the
  threshold, the counts and which clock fired (`boundary_source`). One home sleeps per sweep, the one waiting
  longest first. An idle home under its thresholds gets the authoring drainer instead.
- **`@entity` from any chat window: `POST /sessions/{session_id}/mentions`** (`entity_mentions.py`,
  `routes/session_mentions.py`, docs/entities.md "Mentioning an entity from any chat"). Body `{entity, text,
  mention_index}`; 200 `{run_id, turn_id, author, session_id, mention_index, reply, visit: {run_id, turn_id, visit_id,
  entity_id, reused}}`. The mention runs through the VISIT DOOR as the signed-in person: the entity's live visit is
  reused when it is bound to this session, else a visit is opened bound to it (channel `mention`, closed by the
  reaper after the seat's 5 idle minutes, reflection included); `text` is a visit turn, so the entity's HOME holds
  the episode (ledger, memory formation, artifacts). The reply is recorded as a turn of the session (a completed root
  run, workflow `entity-mention`, `_meta.author` the entity, `_meta.prompt_author` the person, `_meta.mention` the
  home's visit run/turn ids). One session's mentions are serialized. `repeat_of` (optional, the person's own turn of
  this conversation carrying the same words) marks the mention turn `_meta.repeat_of` so clients show the words once
  (the prompt is kept: replay stays whole pairs); 422 `repeat_of_unknown` otherwise. The mention turn's `created_at`
  is when the words arrived, `updated_at` when the reply came. In a VISIT lane (the session is another entity's live
  visit) the reply is mirrored into that visit as a turn spoken by the mentioned entity (door join:
  `EntityVisitHost.join_participant` re-signs the stamp with the new participant, then `turn` with that speaker and
  the words `<name> (entity): <reply>`); the visited entity answers it, its home ledger keeps it; listed under
  `mirrors`. Only the VISITED entity's own visit is mirrored into (a visit the mention door opened never is: two
  entities mentioned in one chat do not mirror into each other). The mentioned entity READS the conversation: its
  visit turn is the session's newest whole turns quoted with their authors (`<person>: ...`, `Agent (<name>): ...`,
  `<Name> (entity): ...`, from the turn rows' `author` fields), at most 12 turns / 8,000 tokens whichever first,
  then the person's words; the answer's `context` states the bound. Visit runs carry `_meta.author` (the entity's
  display name, identity ref, look). The 404 sentence names the entity only (no server folder path). Errors `{detail, code}`: 404 `entity_not_found` for an unknown or a hidden entity alike (members
  mention only the entities they created; same sentence, same code); 409 `in_another_conversation` naming
  the conversation holding the visit (`session_id`); the visit door's own 409 codes; 503 `entity_cannot_answer`
  (mind unresolvable: the visit door's substrate refusal now carries code `mind_unresolved`; or no reply).
- **Who speaks, on every turn surface: `author` / `prompt_author`** (`service.run_summary`, `events_stream`,
  `session_history_bloc.py`, AbstractRuntime `core.turn_author`). `{kind: entity|agent|person, name, entity_id,
  identity_ref, avatar}` (every key present) on `GET /runs/{id}`, history bloc rows (and each bundle's `run`), the
  replay view's user/assistant messages, the `run.started`/`run.finished` pointer events (`author`) and every live
  reply frame on `/runs/{id}/ledger/stream` (`llm.delta`/`llm.delta_end`, snapshot and synthetic ends: the root
  turn's `author`, resolved once per root by the delta sink, so it rides split-mode files too). `/runs/start`
  stamps the person under the account's display name and drops a client-sent author; a summon stamps the entity as
  its answer's author. The history replayed to the next agent run renders an entity's reply `<name> (entity): ...`.
- **The kill switch: `POST /api/gateway/entities/{name}/lifecycle`** `{action: "stop" | "resume" | "retry"}`
  (operator ruling 2026-11-08; admin-only).
  - `stop` is instant and unconditional, in a fixed order:
    1. The home's lifecycle `generation` is bumped first. This is the fence.
    2. `paused` is written.
    3. Cancellation is signalled at once: the loop's durable stop command, the summon seat's run tree, an in-flight
       visit turn's run tree, and the queued admissions (failed with "Stopped. Resume him first.").
    4. Each teardown then runs on its own: the loop gets SIGTERM, then SIGKILL after 3 s; the durable visit closes with
       `closed_by=pause`; the hosted chat closes without reflection.
  - The response lists one row per item (`run`, `visit`, `chat`, `loop`, `maintenance`, `queue`) with a stable
    `outcome` and, on failure, a `code` and a sentence. It also carries `complete`.
  - A repeated Stop retries whatever is still outstanding.
  - Every writer that began before a Stop gives up instead of undoing it: the unbounded visit wait (both lanes), the
    home-lease wait, an operator sleep's maintenance pass (`finally`), and a mention's answer (neither recorded in the
    session nor mirrored).
  - `resume` clears stopped, writes awake (never a sleep) and restarts own time when `personal` is on.
  - `retry` re-runs the gateway's own-time reconcile.
- `entity_seat.cancel_run_tree_outcomes`: one outcome per run (`cancelled`, `already_terminal`, `missing`, `failed`
  with `run_cancel_failed` or `run_children_unknown`) instead of a log line. `cancel_run_tree` keeps its shape.

- **`GET /entities/{name}/life_state` serves the phase bar**.
  - `phase` is exactly one of `visit | work | personal | sleep | stopped | idle`, and comes from ONE derivation
    (`entity_phase.derive`) that `/cognition`, the tile and `POST /state`'s settled answer now share.
  - New fields: `toggles {work, personal}`, `stopped`, `since` (the phase's entry), `sentence` (one plain line,
    no clock time), `next`, `blocked {code, sentence, action}`, `can {visit, sleep_now, toggle_work,
    toggle_personal}` (each `{allowed, sentence}`), and the `visit`, `work` and `sleep` sub-objects.
  - `rev` versions the whole snapshot: it is monotonic per home and survives restarts (sidecar
    `entities/.life_phase/<slug>.json`). Each new rev is announced once as a `phase_changed` host marker on the
    replay stream. If the announcement is missed, the next read sends it.
  - An unknown entity answers 404 `entity_not_found` with `life_state: null`.
- **`PUT /entities/{name}/life_state/toggles`** `{work?, personal?}` (admin-only).
  - The toggles are permissions. Personal on starts own time when nothing else holds the phase.
  - Personal off ends own time at the loop's next boundary and never puts him to sleep. The old gate's
    leftover sleep (`grant-gate`/`day-gate`) is written back to awake (root 1178).
  - Work off refuses new work, 409 `work_off`, at the summon door (direct and queued), the task inbox and the
    work order (clearing an order is never refused). The current run finishes.
  - A person principal's own summon (`caller_kind: human`) is a visit and is not gated. The declaration alone
    never qualifies.
  - The body is validated by the handler: 422 `invalid_body` or `invalid_toggles`. While stopped: 409
    `stopped_use_resume`.

- **Own time is the operator's to give; the gateway restores it after an interruption** (operator
  clarification 2026-11-09).
  - The sidecar's `resume_to` (`personal | work | null`, one writer) names the own-time phase an interruption took
    over: a visit or chat, a sleep, a request, a Stop.
  - Reconcile RESTORES it only while that phase's grant is still on. It does so after a visit or chat closes (normal
    or idle reaper), a spontaneous sleep ends, a request ends (runner hook), the work order is cleared, an operator
    sleep's maintenance is done, a resume, or a wake.
  - It never starts own time from idle by itself. Only the operator's own act does: the personal toggle, `loop/start`,
    `PUT /personal-grant`, retry.
  - Never under a visit (open or opening), a running sleep, live work, the kill switch, or an archived entity.
  - Never twice: a spawn claim in the sidecar. A Stop that lands during the spawn kills the new loop.
  - A crashed loop is never restarted without the operator: the read shows `blocked {loop_crashed, action: retry}`.
  - A graceful stop that completes ends own time and clears `resume_to`. Gateway shutdown never starts own time.
- **`next.phase` says where an interruption returns** (the Entity app 0.12.0). During a visit, a sleep or a request,
  `next.phase` is `personal` or `work` (the remembered own-time phase, while its grant is on), `sleep` for a visit that
  interrupted a sleep, else `idle`. A grant revoked meanwhile reads `{phase: "idle", sentence: "Own time is off; he
  stays awake."}`. The remembered phase retires when that interruption ends. Visit status (both lanes) carries the
  interrupted `prior_state`.
- **The vendored phase spec is v23** (the Entity app 0.12.0, the privilege rule: personal is entered only by the
  operator's grant or resume, or by returning to it). The drifted-spec pin is green again; the edge-ops tests use v23's
  causes and edges.
- **A visit's close returns to the previous phase**. An interrupted sleep continues as the same sleep, keeping
  who chose it (`written_by`), its wake time and its original `since`. Both lanes restore `written_by`.
- **An operator sleep wakes when its maintenance is done** (`POST /state {state: sleep, dream: true}`). The
  sleep is announced before the pass. When the pass returns he wakes and the gateway reconciles, unless a Stop moved
  the generation (nothing written) or a visit took the posture (the wake then runs at the visit's close). The response
  carries `maintenance: woke | after_visit | stopped | not_ours`.
- **The replay stream observes changes made inside the loop**. When the home's `state`, `loop_status` or
  `phases.yaml` moves, and on every heartbeat, an open `/replay/stream` re-derives the snapshot. A new rev reaches the
  client as its `phase_changed` envelope, and a reconnect with `Last-Event-ID` redelivers it.
- **A visit's tool results rest whole in the entity's home, and three routes serve them** (`entities.py`,
  `entity_visits.py`, `routes/entity_replay.py`, `docs/entities.md`; root backlog 1145 steps 1 and 2, operator
  2026-11-08: no activity, human or entity, outside the runtime). The gateway's visit tool handler now passes the home's
  artifact store and the lane's context to the runtime's `execute_tool_elections`, so every tool result during a visit
  (the search output, a fetched page, the whole file behind a bounded `read_file` view, an image's bytes, a command's
  output) is kept whole, content-addressed, in `<home>/artifacts`; the result text ends with `[artifact: <id>]`, the
  ledger's `tool_calls` rows carry `artifact_id`, and the visit transcript's `tool_details` carry it too. New reads,
  from the home's own store and with no file path in any answer: `GET /api/gateway/entities/{name}/artifacts?run_id=
  &tool=&turn_id=&limit=&cursor=` (metadata rows, newest first, bounded), `…/artifacts/{id}/meta` (one row) and
  `…/artifacts/{id}` (the bytes with their stored content type; an image is served as an image); 404 for an unknown id.
  Needs AbstractRuntime 0.19.0 (`keep_tool_result_artifact`; a dependency floor).
- **Files attached to an entity visit turn, as data** (`routes/entities.py`, `entity_visits.py`, `docs/entities.md`;
  operator 2026-11-08: images already work with every other client, so they must work for entities too).
  `POST /api/gateway/entities/{name}/visit/{run_id}/turn` takes `attachments: [{"path": "shared/x.png"}]` beside `text`
  and `speaker`; `path` is workspace-relative, the string `POST .../workspace/file` returned when the file was placed
  (`mounts/<name>/…` allowed). Each path is resolved through the entity's own workspace rules and recorded on the turn
  as `{path, bytes, sha256, content_type}` (type from the bytes for PNG/JPEG/GIF/WEBP, else from the name). Refusals come
  before any state moves, each with a `code`: 404 `attachment_not_found`; 403 `attachment_outside_workspace` (one fixed
  sentence for a path outside the workspace or an unknown or refused mount — the mount whitelist is never listed to a
  visit client); 400 `attachment_is_directory` / `attachment_path_required` / `attachment_unreadable` (an embedded NUL,
  a name too long, a symlink loop — never a 500); 413 `attachment_too_large` (the 20 MB per-file workspace cap, or a
  turn whose files total more than 64 MB, the total in the detail); at most 64 files per turn. The records ride the
  visit run's resume payload as structured data — nothing is parsed from the text — and
  `GET .../visit/{run_id}/transcript` serves them on the user turn as `attachments`. Meets pass none.
  `GET .../visit/{run_id}/ledger` serves media paths workspace-relative (a `read_file` result's `output.media`, an
  `llm_call` payload's `media`); the home store keeps the record as written.
- **An idle entity also sleeps when too much of him is fragmented** (operator 2026-11-10; AbstractRuntime
  `sleep.after_fragmented_share`, default 0.15; AbstractMemory `records_since_maintenance(...).fragmented`). Beside
  `after_hours` and `after_events`, the idle sweep puts him to sleep once more than that share of his memories are
  not yet whole (placed provisionally in a topic, without a vector, or with a title or summary still being
  written), as long as something formed since his last completed sleep; the sleep's reason says it ("18 % of his
  memories are not yet in a topic") and the receipt carries memory's `fragmented` counts. One home per sweep, as
  before.
- **A gateway iteration default, `agents.max_iterations`** (operator 2026-11-08). How many cycles an agent run may take when
  the app sets no limit of its own: a whole number of 1 or more, unset by default (each workflow's own limit applies, 20 for
  the built-in agent). Read and written on `GET/POST /api/gateway/admin/runtime-config` (`{value, source: stored|default}`;
  a bool, a decimal or a word is refused with a sentence; no upper limit, a `warning` line past 200) and with
  `abstractgateway config set|get|unset agents.max_iterations`; the web console shows it as *Iteration limit* under
  Workflows → Settings (saved, then read back). Every app reads it from `GET /discovery/capabilities`
  (`agent_limits.max_iterations`).
- **`limits` on every `POST /runs/start` answer**: `{max_iterations, source: request|gateway_default|builtin}`, also kept on
  the run as `input_data._gateway_limits`. The app's value wins, else the gateway default is written to
  `_limits.max_iterations`, else the workflow decides. `POST /backlog/maintain` and `POST /backlog/advisor` follow the same
  ladder with their former built-in 12 and 10 and return `limits` too.
- **"Keep the Mac awake while the gateway runs" is a user setting** (`keep_awake.py`, `runtime_config.py`,
  `routes/keep_awake.py`, the web console's Gateway card, the tray's Settings submenu; backlog 1149, operator
  2026-11-08 — the 2026-11-02 "no switch" ruling is superseded). The idle-sleep assertion the gateway holds on macOS
  is now governed by the stored setting `host.keep_awake` (default on, so existing installs behave the same), read at
  serve start and changed live: off releases the assertion at once, on holds it again, no restart.
  `serve --keep-awake on|off` sets it for one run (no environment variable; the saved value applies at the next
  start). `GET /api/gateway/host/runner` carries `keep_awake: {value, source: flag|stored|default, held,
  platform_supported[, stored_value]}`; `PUT /api/gateway/host/keep-awake {enabled}` (admin) stores it, applies it
  and returns the same shape. The web console shows a switch beside "Start at login" on the Gateway card with the
  same words as the tray ("Keep the Mac awake while the gateway runs"; pressed = on), verified by a fresh read after
  every click; the tray's Settings submenu has the check item right under "Start at login", bound to the same
  route. On a system without such an assertion the row says so and the setting still stores. The terminal console's
  row is a separate crate and comes later. Independent check on a Mac: `pmset -g assertions` lists `AbstractGateway`
  under PreventUserIdleSystemSleep while held.
- **Every memory is formed with its authored title and summary** (AbstractRuntime 0.19.0, operator
  rulings 2026-11-09):
  - In a durable visit, the formation step's authoring call (an `LLM_CALL` tagged `capability: summaries`) goes to the
    entity's summaries model, never its mind. `open_entity_runtime(capability_handlers=)` is wired for it.
  - The LLM_CALL handlers forward `response_schema` / `response_schema_name` as structured output, and the parsed
    object comes back in `result.data`. A schema the converter refuses is a failed call, never an unstructured answer.
  - A hosted chat session knows its capability models (`ChatSession.llm_for_capability`). Without them every turn
    formed pending records.
  - When a durable visit closes on a home with no own time running, the titles and summaries a failed authoring call
    left pending are authored. This runs beside the close, bounded by `rebuild.cap_per_turn`, under the home's writer
    lease taken at once or not at all.
  - The own-time process receives the private resolution of every capability model on a provider connection
    (`spawn_loop_process(capability_endpoint_profiles=)`), so its summaries client works there too.
- **Who took his own time back is recorded** (AbstractRuntime 0.19.0 `write_personal_grant(revoked_by=)`). The
  Stop (and a Resume cancelling a grant armed meanwhile) revokes with `revoked_by: kill_switch`; the operator's own
  revoke (the personal toggle off, the personal-grant door, the loop stop's revoke) with `revoked_by: operator`;
  the next grant clears it. The life state serves `personal_revoked_by` (null while own time is given), so a
  client can say "own time revoked by the operator" or "by Stop".
- **One memory says which of his topics it is in.** The record read (`GET .../records/{graph_id}/verbatim`) and
  the card's record briefs (interests, lessons, key moments) carry `community`: `{key, title, pending,
  provisional, via}` (AbstractMemory `community_of` through the runtime facade for the record read; the same
  communities read `/communities` serves for the card), or `null` when no version holds the memory, so a hover
  card or the Detail tab can say "in topic …". A diary record's read is unchanged.
- **`session_totals` on `GET /api/gateway/runs`** (`routes/gateway.py`; operator 2026-11-08). Code's sidebar said
  "≥4 turns" because a listing page holds a few runs of a session, never all of them. Every listing page now carries
  `session_totals`: for each `session_id` on the page, `{"turns": <what the listing shows as turns of the whole session:
  parent-less runs that are not automation controllers, plus occurrences>, "runs": <its runs>}` — the session's
  internal `session_memory_<id>` bookkeeping run counts in neither (a one-turn conversation reads as 1) — under the same
  `session_kind` filter as the page (a conversation listing counts conversation runs), read from
  the file store's session and children indexes — no run file and no ledger is read, and only the sessions on the page
  are counted (measured on an 11,500-run, 2,114-session store copy: 5.4 ms median for a page naming 50 sessions,
  about 10 ms for 200, on top of the index the gateway already builds at boot). The key is absent when the page names
  no session, or when the run store is not the file-backed one (no such index: nothing is guessed).
- **Session kinds `automation` and `process`** (`session_kinds.py`, `GET /runs`, `POST /runs/start`, `GET /host/runs`;
  backlog 1166, operator 2026-11-08: "conversations, docs, notes, automations, processes; a probe is a process; a
  visit is a conversation with an entity"). A session's purpose is now one of `conversation` (the default), `docs`,
  `notes`, `automation` (an occurrence of an automation a person created: the controller's and its occurrences'
  sessions, by their run attribution) or `process` (work the framework runs for its own treatments: AbstractNote's
  `note-process`, `note-reflect` and `note-consolidate` occurrences by exact flow id; the phone and watch voice probes
  and model-host verifications when their client starts them with `kind: "process"`). Note's captures and drains stay
  `notes`; a discussion stays a conversation; there is no `visit` kind. `POST /runs/start` takes the new kinds (with a
  `session_id`) and marks the session before the run starts. Turn listings take `kind=` as a comma list
  (`kind=conversation,automation`) beside `all`; the default stays conversations, so automation occurrences leave the
  default list; a listing that asks for the automation attribution (`session_kind=automation,occurrence`, what the
  Observer and AbstractCode send) keeps listing those sessions whatever `kind` says. Every row carries `kind` and
  `session_kind`. The first listing after the upgrade runs the one-time migrations `process_sessions_v1` and
  `automation_sessions_v1` (recorded in `session_kinds.json` like `docs_qa_bundle_v1`); later occurrences are
  classified at read time, never written to the file. `GET /host/runs` lists automation sessions by default and takes
  `kind=process` / `kind=automation`; processes stay out of its default like notes. The client halves (the Assistant's
  probes sending `process`, the Code and Observer kind chips) are separate items.
- **What a memory stores about its own words, on every surface the Entity app reads** (`entity_understanding.py`,
  `routes/entity_replay.py`, `routes/entities.py`, `docs/entities.md`). AbstractMemory now rewrites a record's words
  in place and keeps every earlier reading as a version; the gateway serves its fields under memory's own names, every
  key present and `null` when the store holds none: `digest`, `digest_method`, `digest_version`, `version_count`,
  `authored_by` `{kind, id}`, `reader` `{provider, model, thinking}`, `understood_at`, `cause`; world-model cards
  `target`, `target_type`, `card_revision`, `source_count`; dreams `narrated`, `narration_version`; a superseded record
  `replaced_by`. `GET /api/gateway/entities/{name}/records/{graph_id}/verbatim` carries the current reading and
  `versions` (every reading, oldest first). Replay `snapshot` envelopes carry `display.recalled`, one block per recalled
  record, describing the reading that entered that context (the payload is unchanged; with `enrich=false` nothing is
  added). `GET .../card` interest, lesson and key-moment briefs carry the current reading. Every non-diary record carries them whatever its
  visibility (a private lesson included). Diary records gain nothing: their words still leave only through the diary
  door. Requires the AbstractMemory release with
  `MemorySystem.record_understanding` and `versions` (memory 0059).
- **`POST /entities/{name}/summon` takes `mentions`**, with the `POST /runs/start` semantics: the composer's chips
  (never parsed from the text), resolved like the mention door and written host-only as `_runtime.mentions
  {entities, line}` (a client copy is dropped). The bundle host adds the line after the history, right before the
  person's words: the summoned entity answers only what is addressed to it, or says nothing with an empty reply.
  Naming the summoned entity itself mentions nobody else; an unknown name is 404 `entity_not_found`. The request
  model used to drop the key silently.
- **HTTPS on the Tailscale name, automatic** (`tailscale_https.py`). While it runs, `serve` serves
  `https://<host>.<tailnet>.ts.net` itself (`tailscale serve` started in the foreground as the gateway's
  child), so phones and other computers on the tailnet get voice, camera and the clipboard with no setup.
  The address exists only while the gateway is up: Tailscale removes it when the command ends, and a
  watchdog ends the command within a second when the gateway stops abruptly. When it cannot be served yet
  (Tailscale down, HTTPS certificates off), the gateway checks again every 30 s, so Tailscale coming up
  later needs no restart. An existing `tailscale serve` or `tailscale funnel` on port 443 is never
  replaced. On by default; `serve --tailscale-https off` turns it off. `GET /api/gateway/network` reports
  `tailscale_https` (`off | unavailable | taken | starting | active | failed`, url, target, reason), and the
  console's Network page (web and terminal) shows it instead of the manual `tailscale serve --bg`
  instruction.
- **A lean entity tile read: `GET /entities/{name}/tile`** (`entity_tile.py`, backlog 1012). One small card about an entity
  read the whole identity card (up to 90 KB and 0.5-1 s warm for a long life). The tile serves exactly what a
  card shows a person, about 2 KB: name, look, age, its model; what it is doing now and since when (the same phase
  `/cognition` folds, busy, and a warning when its own time stopped after repeated failures); its newest interests, its newest
  open problem or question, its latest lesson, its last meaningful moment (a closed set of kinds: visits, sleeps, its own
  time, phase and model changes, never the operator reading its diary or the birth recording of its identity) and counts.
  `now.state` tells the resting default (awake, nothing running) from sleep. A source that cannot be read costs its facts
  with a labelled warning, never the tile.
  The roster (`GET /entities`) and the discovery contract (`common.entities.tile`) advertise it; clients fall back to the
  card on older gateways. Measured on a copy of a long-lived entity's home: 5-9 ms warm (0.5-1 s on the first read after its life grew).

### Changed

- Dependency floor: AbstractRuntime 0.19.3 (0.19.3: the own-time withdrawal rule, the turn in flight finishes then nothing
  runs, which the toggle's sentence promises; 0.19.1: `identity.self_brief.read_self_brief`, the brief the new route
  serves; 0.19.2: the visit ledger's activity fields the Entity app's live activity panel reads, `topic` on recall
  handles, `iteration`/`max_iterations` on the reason call, `hits` on memory searches, and the membership-only topic
  read `memory_facade.community_keys_of`; the host-build check names each when missing). The visit lane's tool-result
  entries copy `hits` from the runtime's election beside `artifact_id`.
- **The line the conversation's agent gets when a message mentions entities is imperative and last** (the agent read the softer line and still answered for the mentioned entity after a long workspace search). It is
  now "The mentioned entities (<names>) answer this message themselves. Unless the user addressed you directly,
  reply with an empty message.", the last system instruction before the person's words. The mentions are the
  composer's chips, never read from the text. A real model may still answer: whether the agent takes part at all
  is an operator decision still pending (an opt-in agent).
- **Identity looks follow the avatar catalog's retired and ready designs** (abstractavatar 0.2.0,
  `entity_identity.py`). A stored or requested design the catalog retired is accepted and drawn as its
  replacement (`eye` as `watch-well`, the retired robots as `watch-hover`, `watch-shape-wave` as
  `watch-wave`, the others as `watch-halo`): never refused, never drawn blank. The record keeps the id it
  was given; identity payloads (`GET /entities/{name}/identity`, the list rows, `GET /sessions/{sid}/identity`)
  serve the drawn design as `avatar.style`, the stored id as `avatar.style_requested`, and the drawn
  design's `watch_code`. An unknown design is refused with the ready designs only, never the experimental
  ones (still accepted by id). The legacy appearance shapes write ready designs: `wave` -> `watch-wave`,
  `kitty` and `face` -> `watch-halo` (read back as `planet`); `planet` over a shape design (`watch-wave`
  reads as `wave`) writes the entity's default orb when it is ready, else `watch-halo`. A missing or
  incompatible abstractavatar native library answers 503 on identity sets and reads instead of a 500. A gateway with an abstractavatar older than
  0.2.0 answers 503 naming the version instead of mis-resolving.
- **A new entity's unnamed spark items are authored at birth** (AbstractMemory 0.5.0 `engram(author=)`). Creation
  hands memory the entity's summaries capability as the author (the call kept as a home artifact, under the birth's
  admission fence), so a purpose, trait or limit without a name gets an authored title instead of the "trait-N"
  stand-in; when the capability fails, the record forms with its title pending (a task the drainer and the sleep
  repair take) and its authoring-failure line.
- **Visits, summons and own time use the entity's own recall width** (`entity_chat.py`, `entity_visits.py`,
  `entity_gate.py`, `entity_loop.py`, `routes/entities.py`). When a request names no `shelf_size`, a visit
  (`chat/open`), a durable visit, a summon and the start of the entity's own time take `recall.shelf_size` from its
  cognition profile, else 50 as before; a request's own value still wins. `loop_spawn.json` now records only a width
  the start request named, so a restart after a crash reads the profile again.
- **Dependency floors for this release** (`pyproject.toml`): AbstractRuntime 0.19.0 (the Stop fence, the one
  iteration default, registered skill roots, the entity life cycle), AbstractMemory 0.5.0 (the task queue every
  entity home opens with, the fragmented-memory counts the idle sleep reads), AbstractCore 2.35.0 (the runtime's own
  floor), abstractavatar 0.2.0 (retired designs and resolved styles), abstractagent 0.6.1 and abstractskill 0.3.11.
  The `apple` and `gpu` profiles and the `embeddings` extra follow. The abstractvoice floor stays 0.20.0.
- **A newborn entity starts idle** (operator ruling 2026-11-09). It is awake and reachable, with nothing of its own
  running, and own time starts when the operator gives it. Before, newborns were born asleep (the c1503 birth sleep).
- **The own-time process is told where it returns** (AbstractRuntime `spawn_loop_process(return_to=)`, 2026-11-09).
  The operator's own start (personal on, `loop/start`, Retry) says `personal`; a restore after an interruption names
  the phase it took over (`personal` or `work`).
- **There is no work switch; jobs drive work** (operator 2026-11-09). `life_state.toggles` is
  `{personal}`; `can.toggle_work` and the `work_off` refusals are gone, and `PUT …/life_state/toggles` with `work`
  answers 422 `unknown_field`, "There is no work switch: work starts when a job is queued." `life_state.work` is
  always `{jobs_queued, current}` (`current`: `{kind, run_id, since}`, kinds `summon`, `automation`, `work_order`,
  `task`). A work order or a task queued on an idle entity starts the loop for work (`return_to: work`) without the
  personal grant; a job during own time interrupts it, and when all jobs are done he returns to own time only while
  it is still given, else idle. A loop that ends on its own with jobs left is not respawned by that end.

- **Stop takes own time back; Resume is idle** (operator 2026-11-09). `POST …/lifecycle
  {action: "stop"}` also revokes the personal grant (marker `personal_grant_revoked`, `revoked_by: kill_switch`) and
  forgets the phase to return to. When a grant was on, its answer carries `own_time_revoked: true` and the row
  `{item: "own_time", code: "revoked", outcome: "done", sentence: "Own time was revoked."}`.
  `resume` writes awake and the entity is `idle`: nothing from before the Stop is restored, and own time starts only
  when the operator turns personal on again.
- **The runtime owns the job queue and the way back** (AbstractRuntime 0.19.0). `work.jobs_queued`
  is the runtime's `read_job_queue` (the work order, then taken and pending tasks). `resume_to` is read and written
  only through the runtime's `read_resume_to` / `write_resume_to` bucket, which the loop and the kill switch write too.
  A loop started for queued jobs is told no `return_to` (its gate works the queue). `jobs_done` is a requested end
  (a clean idle, never a crash).
- **Canonical phase spec v25** re-vendored byte for byte (the Entity app 0.12.0): the newborn is idle, the
  `work->personal#operator` edge is gone, and the guards into work are `job_queued`.
- **A job never erases the own time it interrupted**. The queue's work day no longer overwrites
  `resume_to = personal`, and a remembered `work` return is never turned into own time just because the grant
  stands.
- **Nothing gives own time back across a Stop**. The deprecated `PUT …/personal-grant` is
  refused while stopped (409 `stopped_use_resume`), checked and armed in one step under the lifecycle lock; Resume
  forgets the way back and revokes any grant armed meanwhile, so it always lands in idle.
- **A visit waits; it is never refused for another visit** (root ADR-0027). A visit door that
  finds another person's visit or a drawer session on the entity waits, without a deadline, for it to end (only
  Stop ends the wait). The same visitor opening from another conversation is a handoff: their visit there closes
  and this conversation's visit opens. Participants stay isolated: nobody joins another person's visit.
- **Stop never takes an unknown process for a dead one**. The loop's liveness is alive, dead or
  unknown (EPERM, an unreadable start time): unknown is not signalled and not counted as stopped, the Stop's loop
  row says `loop_unverified`, and pressing Stop again retries.
- **One lock and one generation with the runtime** (AbstractRuntime 0.19.0). The gateway's
  lifecycle lock now holds the runtime's home state lock inside it, so every gateway check-then-write is serialized
  with the loop's own state and `phases.yaml` writes; the lifecycle generation is the runtime's
  (`read_lifecycle_generation`, bumped by every Stop through `bump_lifecycle_generation` and by the runtime's hard
  stop). The operator's state write (`POST …/state`) is fenced on it: a Stop landing meanwhile is never written over.
- **Stop reaches every effect boundary** (AbstractRuntime 0.19.0). A hosted chat turn checks
  the lifecycle generation at each boundary (`ChatSession.cancel_check`): after a Stop it runs no further tool, model
  call, formation or authoring, and its record says cancelled, by the operator (the turn answers 409
  `stopped_use_resume`). The operator's maintenance pass stops at its next stage on a Stop or a visitor
  (`should_continue`), and the authoring drainer stops before any further call or write (`should_stop`).
- **A mirrored mention is admitted in one step**. The mentioned entity's generation check and
  its join to the other visit happen under its lifecycle lock, and the generation is checked again right before the
  mirrored turn: a Stop of the mentioned entity carries none of his words into another visit. (A Stop landing
  while the visited entity is already answering cannot cancel that other entity's turn.)
- **Visit admission is fenced end to end**. A visit's run becomes visible to Stop in one fenced
  step with the generation its preflight saw (a Stop in between refuses the open and cancels the run). A visit
  taking the phase while own time is being started is not a Stop: the new loop holds at the visiting posture and
  keeps its grant and its way back, instead of being hard-stopped.
- **Stopped is the one visit refusal** (operator 2026-11-09: a visit never fails). Both visit doors and the mention door
  answer 409 `{"detail": "Stopped. Resume to visit.", "code": "stopped_use_resume"}`.
  - `entity_asleep` is gone: an open visit's turns are never refused because of a sleep.
  - `entity_paused` is replaced by `stopped_use_resume`.
  - Hosted-chat refusals that carry a code are served as `{detail, code}` with the `X-Gateway-Error-Code` header.
- The durable visit status (`GET /entities/{name}/visit`) also carries `participants` and `created_at`.
- **Idle is served as `idle`, stopped as `stopped`.** `/life_state`, `/cognition` and the tile no longer fold
  "awake with nothing running" into `sleep` (the c203 IDLE-IS-SLEEP rule is retired by the 2026-11-08 ruling). Under
  the kill switch, `phase` is `stopped` instead of `null`. The tile's last moment skips a `phase_changed` echo of an
  act that is its own moment.
- The summon door's paused refusal also carries `reason_code: stopped_use_resume` and a `message`.
- **Operator sleep only changes the phase**. It no longer disarms the personal grant or clears the standing
  work order: v17's OPERATOR-SLEEP-IS-ABSOLUTE composite is retired by the 2026-11-08 ruling.

- `POST /entities/{name}/state {state: "sleep"}` is refused during a visit (409 `in_visit`, "He is in a visit; end
  it to let him sleep."; it no longer tears the visit down) and while already asleep (409 `already_asleep`).
  `POST /state awake` hands the phase back to the toggles (reconcile).
- The kill switch records `personal_frozen` when it killed a live loop. It calls the runtime's hard stop only when a
  loop is alive: the hard stop writes the status as the calling process, and a second one would signal the gateway.
- **The gateway's sleeps run the runtime's night** (AbstractRuntime 0.19.0 `build_consolidator(embedder=)`). The
  operator's sleep (`POST /entities/{name}/state` asleep with the dream pass) and the idle sweep's sleep called
  memory's `sleep_pass` alone, so they skipped the night's metadata repair, the topics stage and the night voice.
  They now run the same night the own-time loop runs: memory's sleep pass, then the repair of titles and summaries,
  then his topics (`topics.sleep_communities`: what has no vector is embedded, then memory forms the night's version
  of his communities), then the night voice. It runs under the pass's lifecycle fence (a Stop ends it at the next
  step, nothing is written after it), with the home's own embedder (memory refuses a rewrite of a vectored record
  without it), the entity's summaries capability and mind clients, and the night's lines in the home's
  `own_time.log`. The sleep's result is the runtime's night (`formed`, `dream_record_id`, `authoring`,
  `communities`, `engine`: memory's own report); `abstractgateway entity state ... --dream` says the dream and the
  topics version.
- **His topics are memory's communities, formed while he sleeps** (AbstractMemory
  `community_index.communities`, AbstractRuntime `memory_facade.communities`). `GET /entities/{name}/communities`
  keeps its URL and serves memory's payload version 2 unchanged: `{version: 2, version_seq, first_sleep_pending,
  algorithm, communities: [{id, key, title, summary, pending, verdict, size, kinds, members: [{id, via}],
  provisional_ids, cohesion, layout: {xy, radius, seats}, centroid_stale, facts}], links: [{a, b, weight}]}`. Titles
  and summaries are authored (or honestly `pending`), never keyword labels. Nothing is computed on GET: the runtime's
  request-time Louvain (`abstractruntime.identity.communities`, retired) is no longer called; a home with no version
  yet answers `first_sleep_pending: true` with no communities, never a stand-in partition. Cached per home and journal
  seq, so a memory placed since the version shows in `provisional_ids` at the next read.
- **The `topics` tool reaches visits**: the door's tool executor wires AbstractRuntime's `HomeMemoryReader.topics`
  beside `search_memory`/`read_memory`/`recent_memories`.
- **`sleep.after_fragmented_share` in the cognition profile** (AbstractRuntime 0.19.0): `GET/PUT
  /entities/{name}/cognition-profile` serve and accept the share of his memories not yet in a topic past which an idle
  entity sleeps (default 0.15, `0 < share <= 1`, the runtime's sentence for a value outside it; null resets it).
- **A dev server an agent starts lives as long as its conversation** (operator decision 2026-11-09; needs
  AbstractRuntime 0.19.0). AbstractRuntime now keeps a `local_helper_start` helper for the session instead
  of closing it when the turn's run ends, so a server started in one Code turn still answers in the next.
  The gateway ends it with the conversation: `POST /sessions/{id}/archive` stops the session's helpers
  (`helpers_stopped: N` in its answer), and the gateway's stop stops every helper (shutdown stage
  "local helpers stop"); the agent or the operator can still stop one (`local_helper_stop`).
- Known gap: with a separate runner process (split mode) the helpers live in the runner, and an archive
  answered by the HTTP process does not reach them; they stop with the runner.
- **The iteration default is 50, read from AbstractRuntime** (operator 2026-11-08: "By default, set it to 50
  everywhere"). Unset `agents.max_iterations` now means the framework default, `DEFAULT_MAX_ITERATIONS` (50), imported
  by name: the runtime-config read carries `default: 50`, `capabilities.agent_limits.max_iterations.default` is 50
  (`source: "default"`), a `POST /runs/start` without a value answers `limits: {max_iterations: 50, source: "builtin"}`
  (it was `null`), and `POST /backlog/maintain` / `/backlog/advisor` lose their own 12 and 10. The console field reads
  "Not set: the framework default (50)" and its clear button is *Use the default*.
- **No gateway text cap refuses a title any more** (`automation_defaults.py`, `events_stream.py`,
  `admin_runtimes.py`; root ADR 0054, operator 2026-11-08 — the runtime removed its own stored-text caps the same day).
  A visual flow's `automation_defaults.title` was refused past 120 characters and a flow's published event `title`
  past 200: both are now stored whole (a title is a non-empty, trimmed string; nothing else). The desktop tray's
  Sessions rows keep their 60-character fold as a display choice: `GET /host/runs` rows carry `title` folded with a
  visible "…" and the whole first line beside it as `title_whole`, so nothing is cut silently. A published event's
  `body` (was refused past 4,000 characters) and `subject` (past 200) are stored whole too: text is the only rule
  (ADR 0026/0054: stored text has no length caps).
- **The gateway half of the Stop fence** (AbstractRuntime 0.19.0). Every
  runtime state writer the gateway calls carries a fence: the kill switch writes with `KILL_SWITCH`, Resume with
  `RESUME`, everything else with the `LifecycleFence` of its admission (a door's generation, or the generation read
  under the lifecycle lock for a write decided in that step).
  - The sidecar is written only from inside `fenced()` / `fenced_here()`: `write_record` takes only the record such a
    block yielded, while it is open; anything else is a `TypeError`.
  - `read_record` fails closed: an unreadable `phases.yaml` is an unknown generation (never the sidecar's old number),
    and nothing is admitted on it. The life_state read is still served, with a `#FALLBACK` warning and nothing recorded.
  - The hosted chat opens its home and its `ChatSession` with the visit's fence (the session's every model call,
    tool and effect checks it; `cancel_check` is gone). The close's restore and an aborted open's restore are fenced on
    the visit's admission, like the durable visit's terminal restore (its generation is stamped in `_visit.generation`).
  - The registry opens each entity runtime with a fence admitted at the home's generation and keeps it; a door that
    admits new work after a Stop readmits it at its own generation (`runtime_for_admission`, AbstractRuntime
    `EntityRuntime.readmit`), Resume readmits a cached one, and a visit run admitted before a Stop is refused at its
    door. A run the fence cancelled is answered with "Stopped. Resume to visit.", never its error line.
  - The registry's shared home (`EntityHome`) gives memory a commit guard and the book a guard that check the fences
    of the act in progress (`entity_phase.acting_under`): the operator sleep's and the idle sleep's night run under the
    pass's fence (every commit refused after a Stop, memory's `cancelled=` checks the fence and re-reads
    `phases.yaml`, fail closed), and a Stop refusing a commit ends the night as stopped by the operator, never failed.
  - Reconcile has no spawn claim with a clock: a start in progress is the runtime's reservation (loop_status phase
    `starting`) or this process's own decision-to-reservation window; the runtime's "already starting" / "already in
    progress" refusals read as `spawning`, its `StoppedByOperator` as `stopped`. The idle sleep reads the same.
  - The visit waits check the runtime fence (a compare plus one stat), never a sidecar and `phases.yaml` re-parse
    every 250 ms.
  - The Stop's receipt carries a `signal` row (`failed lifecycle_signal_unwritten`) when the runtime moved the
    generation but could not write its signal file (`LifecycleSignalUnwritten`): the Stop stands, other processes
    see it at their next read. The start doors answer a start the Stop overtook (`StoppedByOperator`) with
    "Stopped. Resume him first." and a start another one beat ("already starting", `LoopAlreadyRunning`) as
    `already_running`, never `start_failed`.
- Tests stub only the loop's process creation: `subprocess.Popen` answers the runtime spawn's
  own argv with a fake child (its pid beyond any pid_max), so the spawn lock, the start refusal, the lifecycle fence
  and the reservation run in every test; `loop_spawns` records the loops a test's code tried to create.
- **A mention mirrored into another entity's visit carries nothing after the mentioned entity's Stop**: the
  join and the mirrored turn run under the source's fence beside the visited entity's own, and
  the visit door re-checks every acting fence under the visited home's writer lease right before it runs anything.
- **The authoring drainer never runs after a Stop it was admitted before**: its fence is
  admitted before the paused check, the lease and the runtime lookup, revalidated under the lease, the runtime it
  drains through is the one admitted at that generation, and its writes run under the fence; a Stop refusing a write
  ends the drain as `stopped`, never an authoring failure.
- **A hosted chat opened across a Stop is never left live**: its registration is one locked step
  with the check of the visit's original admission; a session refused there is disposed (home closed, lease released,
  nothing restored over the Stop), and a Stop during the pending look-back is a refusal, never a failure line.
- **A busy visited home never holds up a mentioned entity's Stop**: the mirror waits for the
  visited home's writer lease outside every lifecycle lock (the wait ends on the mentioned entity's Stop); only the
  brief check-and-join runs under its lifecycle lock.
- **An unreadable loop status is never taken for a stopped loop**: a status file that exists but
  is denied or malformed is `failed loop_unverified` on the Stop's receipt (incomplete, a repeated Stop retries), and
  nothing is signalled; only a missing file reads as no loop.
- **Visit doors keep one admission and serve arrivals oldest first**: the generation read at a
  door's arrival runs through every wait and retry of its open (checked on each wait's exit and again once the open
  lock is held), so a Stop followed by a Resume during a wait still ends the open; and a door takes a ticket on
  arrival and opens only at the head of its home's line (`entity_visits.ARRIVALS`, shared by the durable visit and the
  hosted chat), so a newcomer never overtakes a visitor already waiting. The same visitor rejoining his own live visit
  takes no ticket.
- **The same visitor hands over a visit whatever it waits on**: a visit parked on a tool approval
  or a question is settled explicitly (cancelled with the handover's reason, the pending tool never runs, its history
  and ledger kept, its terminal duty run) and the new conversation's visit opens, instead of `not_waiting`.
- `GET /entities/{name}/tile` serves `look.style` as the design DRAWN (a retired avatar id resolves to its replacement, an unknown id to the catalog default, as the identity route does) and adds `look.style_requested`, the id as stored.
- **A turn's notices are served beside its reply, unchanged** (AbstractRuntime 0.19.0, the Entity app
  owner's contract 2026-11-09: `[{kind, record_id, title, text?, staged?, visibility?}]`; the served reply
  carries no bracket markers, the stored words keep them).
  - The visit door answers the turn's served reply (`_turn.reply`), no longer the visit history's stored
    words, and its probe carries `reply_notices` (`notices` stays the operator's log lines).
  - The visit close answers `notices`: each election the visit's turns staged (lesson, interest,
    realization) that the close formed, with the formed record's graph id, read from the run's own ledger,
    so a "forming" badge resolves to its record.
  - The hosted chat turn answers `reply_notices` beside `reply`.
  - A mention answers `notices` and records them on its session turn (`output.notices`, read by the session
    turn rows of history bundles); a mirrored turn's row carries the visited entity's `notices`.
- Needs AbstractRuntime 0.19.0 (a dependency floor). The visit run's own session row gets no close
  notices until the runtime's visit output names them.
- **The console's kit islands and themes come from the published ui-kit 0.9.19** (`console_islands.py`,
  `console_themes.py`, synced from the AbstractUIC v0.10.6 release; they were at 0.9.15). The entity Mind
  picker resets reasoning and MTP on a model change and offers MTP only for capable models; an
  "OpenAI-compatible endpoint" can be tested and saved without an API key. The console
  now carries the same kit version as the apps: its voice picker is the kit's rebuilt VoiceSettings
  (on the shared `useVoiceSample`, `voiceChoices` and `voiceChoicePatch` helpers; the kit says behaviour
  is unchanged) and the kit's latest component styles.
- **The identity card is computed once per state of a life** (`EntityHome.engine_card`). The engine compositor's result and
  the newest model stamp are cached per (home directory, memory file, journal seq, parameters) — the communities rule,
  tenant-safe, and a home restored from a backup never meets the old life's card —
  bounded to 64 entries; and the merged host moments per (home, marker and state-history file size and time). A repeated
  card read of an unchanged life costs 6-12 ms instead of 0.2-0.6 s (two long-lived entities); a grown life recomputes once.
  `/cognition` and `/tile` share one live fold of the phase (`_live_now`). Host-marker moments now carry `details.change`
  for a work-order change (`set` or `cleared`).
- **Notification emails show the automation's text formatted, not as raw Markdown** (`mail/mail_markdown.py`,
  `mail/notifications.py`; backlog 1011). An automation result email showed `**First, the technology story**`
  with its asterisks. The model-written body of an automation result and of a flow's Notify me step is now
  rendered by a CommonMark parser (`markdown-it-py`, now a declared dependency, `>=4.0.0`: its parser bounds
  the table cells it completes): headings, bold and italic, lists, quotes, code, tables and links, each
  element styled inline in the layout's palette (Gmail and Outlook drop `<style>` blocks). Line breaks inside
  a paragraph are kept. The plain-text part still carries the text exactly as written, the model's title is
  never formatted, and the digest of held-back notices keeps its plain lines.
- **A notification email never grows wider than its layout**: the layout's column is fixed to its width,
  a wide table scrolls inside its own box and long words, links and code wrap, so a long briefing reads on
  a 400 px phone screen.
- **Whose voices an entity may speak with, said in the refusal.** An entity lives and speaks in its
  creator's plane, so it may speak with the gateway's shared voices (built-in, made or shared by an
  administrator) and its creator's own voices; another person's own voice, or an unknown id, is
  refused with "it isn't a qwen3-tts voice <name> can use. An entity speaks with this gateway's shared
  voices and its creator's own voices; another person's own voice stays theirs until an administrator
  shares it with everyone." (docs/entities.md, "Whose voices an entity may speak with").
- **AbstractNote's own work is `notes`, never a conversation or a user automation**
  (`session_kinds.py`, `routes/automations.py`). Conversation lists showed "Conversation note-wat…"
  sessions and the turn listing `GET /runs?root_only=true` was mostly `abstractnote@…:note-drain`
  occurrences; every Automations list showed "Process my notes", "Reflect on my notes" and
  "Consolidate my notes". A session whose turn root runs an AbstractNote workflow (the
  `abstractnote` bundle id, matched exactly) is now `kind: "notes"`, like the Docs assistant's
  `docs`: `POST /runs/start` marks it (a capture from Note, its phone or watch), a one-time
  migration (`abstractnote_bundle_v1`) marks the existing ones, and the sessions Note's
  automations open are `notes` by their workflow. Turn listings and `GET /sessions/search` leave
  them out by default and list them with `kind=notes` (a search runs the migration too). The
  host-wide `GET /host/runs` (the tray's Conversations and Automations menus) leaves them out unless
  `kind=notes` or `kind=all`, and each row carries `kind`. `GET /automations` takes `kind=user`
  (the default), `notes` or `all`, every row carries `kind`, and the paused and archived counts
  count the listed kind. A purpose, never the creating client. AbstractNote reads its automations
  by id, so its Processing page is unchanged. A docs-qa run named by a namespaced `flow_id`
  (without `bundle_id`) is now marked `docs` too.
- **Birth records are authored under the entity's name** (`entities.py`). AbstractRuntime 0.19.0's summaries briefing
  names whose memories these are (`entity_name`, a required argument): the birth author passes the entity's name as
  its home holds it (`spark.yaml`'s `name`, else the entity id), so a new entity's first records refer to it by name.
- **Mentions decide who answers** (`routes/gateway.py`, `routes/entities.py`, `entity_mentions.py`; operator
  2026-11-10). `mentions` on `POST /runs/start` that name entities but not the reserved chip `agent` start no agent run:
  the person's turn is recorded on the session (a completed turn with the person's words and no answer), the answer
  says `agent: "not_addressed"` with that turn's `turn_id` (the session turn row's id, equal to its `run_id`; every start
  answers it), and the turn carries `agent_addressed: false` on its
  `GET /runs` row, `GET /runs/{run_id}`, the session history bloc and its replay view; the entities answer through
  `POST /sessions/{session_id}/mentions` with `repeat_of` = that `turn_id` (it takes the turn id or the run id; a
  `session_id` is required, 400 without one).
  `agent` with entities starts the agent as before, told the entities answer for themselves; `agent` alone, or no
  mentions, is a plain agent turn; those starts answer `agent: "started"`. The summon door follows the same rule:
  chips that name only other entities start no summon run. No entity can be named `agent` (creating one answers 409
  `name_reserved`); the mention door answers it as no entity (404). Known limit: the rule applies where a message
  starts a turn; while a reply is running, an entity-only message still steers the agent (the steer path), and clients
  hide the "stays out" hint then.
- **The fragmentation threshold's refusal speaks in percent** (`entity_cognition_profile.py`), as the Mind panel's
  field does: "The fragmentation threshold must be between 1 % and 100 % (stored as a fraction, 0.15 = 15 %)."

### Deprecated

- **The old lifecycle routes are mapped onto the phase model** and answer `Deprecation: true` with a successor `Link`:
  - `POST /entities/{name}/state {state: "paused"}` and `POST .../loop/stop {mode: "freeze"}` ARE the kill switch.
    They keep their old keys (`state`, `prior`, `closed_visit_run`, `marker_seq`; `frozen`, `pid`, `was_running`,
    `escalated_to_sigkill`) beside the stop report.
  - `restore`, or `awake` while stopped, IS resume.
  - A graceful `loop/stop` also turns personal off. Otherwise the gateway would restart own time at the next visit's
    close.
  - `POST .../loop/start` is personal on. It remembers its parameters for the gateway's reconcile. It is DEFERRED
    (200 `{started: false, deferred: true, life_state}`) while a visit, work or a sleep holds the phase: a running
    sleep is never cut short. While stopped it answers `stopped_use_resume`.
  - `PUT .../personal-grant` is the personal toggle: it reconciles and its answer carries `life_state`.

### Fixed

- The runtime version gate reads an EDITABLE abstractruntime (a source checkout) by its pyproject.toml, not by the
  stale metadata of the moment it was installed (a dev stack said 0.18.4 while the checkout was 0.19.4 and the gateway
  refused to build the runtime after a respawn, 2026-11-11).
- A visit attachment that is a symlink loop is refused 400 `attachment_unreadable` on every Python: on 3.13
  `Path.resolve()` no longer raises on a loop and `is_file()` swallowed the ELOOP, so the door said 404 "no file"
  (found by the 0.21.0 release gate's 3.13 shard); the validator now stats once before classifying.
- **An authored summary is never shown as cut** (two visit-close summaries the summaries
  capability authored at formation served `cut: true`). A reading whose `digest_method` is `authored:<capability>`,
  whose record carries a `metadata_authored` stamp covering the summary, or whose formation provenance is
  `authored:<capability>`, is whole, whatever writer formed the record.
- **Setting the `kitty` or `face` appearance shape no longer fails** after abstractavatar 0.2.0 removed
  the `watch-shape-*` designs (`PUT /entities/{name}/appearance`, `appearance` on `POST /entities`).
- **An unreadable AbstractCore settings file is a 503 that names it** (AbstractCore 2.35.0 `ConfigParseError`: the
  file is not JSON, or not an object; Core never runs on defaults then). The routes that read Core settings answered
  500 "Internal error"; they answer 503 `core_config_unreadable` with the file's path and the parse error, the file is
  left exactly as it is, and the rest of the gateway keeps serving.
- **A gateway on an AbstractRuntime older than 0.19.0 says which version it needs** (`runtime_config.py`,
  `live_deltas.py`, `cli.py`). The iteration default is read from the runtime when it is first needed, so the
  app still loads on an older runtime, and the startup check refuses it by name: "this gateway needs
  abstractruntime>=0.19.0 ... Upgrade it: pip install -U 'abstractruntime>=0.19.0'", listing what is missing (the
  iteration default, the Stop fence, registered skill roots). It used to stop with an ImportError at import.
- **The kill switch's hard stop is safe and honest**.
  - It runs once per home at a time, across threads and processes.
  - It reads the raw status, not the folded `running`, so a live loop behind a stale heartbeat is still stopped.
  - It never signals this gateway's own pid.
  - Before any signal it verifies the target's incarnation (pid plus the OS start time the loop stamped).
  - It reports a kill only when the death is confirmed: the runtime's `killed` when it says so, else the gateway's own
    check of that exact incarnation (zombies count as gone).
  - A loop spawned across a Stop is stopped the same way.
- **Stop fences first and never waits on cognition**. The interrupted phase is noted under the lock: no
  publish, no restore before the fence. An in-flight hosted chat turn is told to yield at its next model or tool
  boundary (`ChatSession.yield_check`) and is never waited on. The chat leaves the live index at once and closes, with
  no reflection, when the turn lets go (row `chat: cancel_requested`).
- **A repeated Stop retries what the last one could not finish**. Each failed run row records its store
  (`gateway` or `home`), and the next Stop cancels it there before the outstanding list is replaced.
- **One admission arbitration per home**. Every state write by a visit door, a visit restore and the
  maintenance pass is checked and written in one step under the lifecycle lock:
  - against the generation the writer saw at its entry (both doors' posture writes and their wait's hold, the
    restores after a close or an aborted open, the pass's own writes);
  - a Stop landing between a check and a write is never overwritten;
  - the unbounded visit wait also ends on a Stop followed by a Resume (generation, not only `paused`).
  - A visit taking the phase moves `admission_seq`, so an own-time spawn in progress is stopped and the visit wins.
- **A sleep never tears down a visit admitted during its maintenance pass**. The old post-pass teardown is
  gone; the sleep is refused up front while a visit is live (`in_visit`).
- **A failed maintenance pass completes with a receipt**. He wakes, and the sidecar records
  `last_maintenance {status: failed, error}`. A pass whose home was taken before it began is `superseded`. A stale
  completion never touches a newer pass's record.
- Test fake loops carry the loop module in their argv: the runtime's hard stop now checks the command line before it
  signals.
- **Mentions are fenced by the kill switch at every persistence step**. The answer is recorded under the
  lifecycle lock, against the generation the door saw. A Stop that landed since means nothing is recorded and
  nothing is mirrored. Each mirror is admitted only while the mentioned entity is not stopped.
- **`mention_id` is durable**. One record per conversation and `mention_id` in the plane's data folder,
  written atomically with the answer before the session turn is saved, with the mirrors' completion recorded
  separately. A resend reads it directly (no bounded scan) and re-saves a session turn a crash left unsaved.
- `stopped_use_resume` passes through the mention door's refusal mapping intact.
- **No visit refusal outside the kill switch at the doors**.
  - A live summon makes both doors wait, without a deadline, for its turn to end; it is no longer a 409
    `summon_seat_live`.
  - Another visit still opening makes the door wait until that open registers or goes, then pass every gate again;
    no more "retry shortly".
  - The same visitor opening their own live visit again (a reload, a second window) joins it: 200 `joined: true`,
    still exactly one run.
  - Every wait ends only on a Stop (generation).
  - A different person opening while someone else's visit is live still answers 409 `visit_already_open`.
- **A request that interrupted own time keeps the way back**. Only an own-time work day ending clears
  `resume_to`; a summon or automation ending is the end of an interruption, so a read racing the run's end hook now
  restores own time instead of erasing it.
- **The self-repair sweeper no longer respawns crashed or culled loops**. It records the death once,
  tells the operator and marks the biography; the loop stays down (`blocked {loop_crashed, action: retry}`) until the
  operator's Retry. The loop-less need-check (work orders) is unchanged pending the work redesign.
- **A reused mention in a visit lane never re-quotes the lane**. A per-entity, per-visit cursor kept with
  the conversation's mention record skips the lane turns the mentioned entity's visit already holds, mirrored turn
  included.
- **The kill switch keeps the ledger clean** (operator 2026-11-09: "the ledger must be kept clean"). Every run, visit,
  turn and pass it ends leaves one clean terminal record: status `cancelled`, reason `kill_switch: stopped by the
  operator`, by the operator. Never a failure, never a half-written entry.
  - Runs are cancelled with `cancelled_by="operator"` (the runtime closes an in-flight effect's ledger record as
    `cancelled`).
  - An open durable visit, parked or mid-turn, is cancelled, never "completed" by a hard-freeze close; its
    `session_closed` marker says `status: cancelled` and the reason.
  - A hosted chat closes with `status: cancelled, closed_by: kill_switch, by: operator`.
  - A maintenance pass ends with the receipt `last_maintenance {status: cancelled, reason: kill_switch, by: operator}`.
- **Own time that ends on purpose is not a crash.** A loop that stopped because work was turned off, a step was
  removed, or it had no own time to return to (`work_off`, `edge_removed`, `no_return`) leaves the entity awake and
  `idle` with no `loop_crashed` block; the sleep the loop's gate wrote is repaired at once.
- **A refused hard stop says why.** When AbstractRuntime refuses to signal a process (it stops only a verified loop of
  this home) or the process survives, the Stop receipt's loop row carries the runtime's reason.
- **A failed model call no longer ends a visit, and a mention says so plainly** (AbstractRuntime 0.19.0). A visit
  turn whose model call failed is answered by the runtime with the error and the visit stays open; the visit door's
  turn answer now carries `turn_error`. A mention whose own answer failed is still 503 `entity_cannot_answer` with the
  plain sentence (the error is never shown to the caller). A mirrored turn the visited entity could not answer shows
  "This turn could not be answered: …" as its `reply`, with `turn_error`.
- **His own sleep says when it ends.** The entity's own sleep carries no clock (AbstractRuntime 0.19.0); its
  `life_state.sleep.ends` is now "when maintenance is done" instead of `null`.
- **A summoned entity re-reads its own replies as it said them.** The session history seeded into a summon names
  the summoned entity as the reader (`session_chat_messages(reader_entity_id=)`): its own earlier replies replay
  as the exact bytes, other entities' replies keep their "<name> (entity):" label.
- **The diary handlers know their home.** The entity door passes `home_dir` to the diary handlers, so a public entry
  projected without a gist is recorded in that home's title-failure file.
- **An image attached in a visit reaches the entity's model as an image** (`entities.py`). The door's LLM handler
  dropped the payload's `media`, so a vision-capable mind never saw a screenshot the visitor attached: it received a
  path, and `read_file` on it returned the runtime's binary refusal. The handler now forwards `media` (absolute file
  paths) to `generate`, the way every other client's attachments travel; a vision error stays loud. The tool handler
  serves a `read_file` result that shows an image as the dict abstractagent's sight lane reads,
  `{"rendered": <the result text>, "media": [<absolute path>]}` (runtime's `tool_result_media`), so the image rides the
  entity's next model call; other tool results stay plain strings, and the transcript's `tool_details` serve the
  rendered text. Needs AbstractRuntime 0.19.0 (`tool_result_media`; a dependency floor).
- **A fresh install stores the iteration limit 50** (operator decision, 2026-11-09: "50 everywhere").
  The limit ladder puts a workflow's own budget above the framework default, and the shipped basic-agent
  and goal-agent bundles bake 20, so on a fresh install their runs got 20; the live 50 was a setting
  stored by hand. `serve` on a fresh data dir (first run not completed, nothing stored for the key) now
  stores `agents.max_iterations = 50` through the console's own settings door, once
  (`runtime_config.seed_fresh_install_defaults`, recorded under `seeded_defaults`). An existing install,
  a stored value and a later clear are never touched.
- **Known limit:** the basic-agent and goal-agent bundle builders still bake 20 into their On Flow Start pin;
  until they bake 50, an install whose first run predates this release and that never stored the setting
  keeps 20 for those bundles (`abstractgateway config set agents.max_iterations 50` fixes it).
- The identity card's statement blocks (`GET /entities/{name}/card` `identity`: values, purposes, traits) carry `cut`
  like the card briefs, from the writer stamp of each statement's own self record (matched by kind and title), never
  from the words.
- **An idle entity's own sleep can no longer be left standing, or written over a Stop, a visit or a job**.
  The sweep's sleep now keeps the lifecycle generation its idle check read (a Stop
  landing while the thresholds were read became the sleep's own generation: the entity ended asleep, then awake,
  after a Stop), takes the home's writer before its posture changes (a home someone else was writing was put to
  sleep with its maintenance pass skipped, and that sleep never ended), and checks again under the lifecycle lock
  that the entity is still idle, with no job queued or starting and the very state the check saw. Refused, nothing
  is written and the next sweep looks again. The runtime's own Stop (`hard_stop_loop`, which writes no state) is
  refused through the generation. One home sleeps per sweep, the one waiting longest first (the later of its last
  completed sleep and its last turn); a home refused at its admission keeps its place and the next due home sleeps
  instead. `EntityRegistry.set_state` gains `admission=(generation, admit)` for this; the operator's sleep is
  unchanged (it still sleeps when the home is busy, its pass skipped).
- **A Stop during a sleep's final stage no longer records a completed night.** The maintenance pass (the operator's
  sleep and the idle sleep) now also hands AbstractMemory its Stop check as `sleep_pass(cancelled=)` (AbstractMemory
  0.5.0), consulted right before the night's completion marker, so a Stop while the dream ran no longer resets
  the idle sleep's boundary. The check fails closed: a lifecycle generation that cannot be read ends the night like
  a Stop (it used to let the pass go on). Needs AbstractMemory 0.5.0 (a dependency floor).
- **The requested limit reaches the built-in agent's loop.** The basic-agent's On Flow Start pin default (20) used to
  replace a `_limits.max_iterations` that a run asked for (the gateway default, the kit field) in the agent's child
  run; with AbstractRuntime's fix the requested value governs the whole run tree (`tests/test_gateway_iteration_limit_tree.py`
  runs the real loop: 50 asked = 50 cycles, 10 = 10, none = 50). Needs AbstractRuntime 0.19.0
  (`DEFAULT_MAX_ITERATIONS`; a dependency floor).
- **The iteration limit follows one order and the receipt says which rung applied** (`routes/gateway.py`,
  `hosts/bundle_host.py`, `runtime_config.py`). Order: the person's request > the stored
  `agents.max_iterations` > the workflow's own value > the framework default (50). A request (the `_limits` field or
  the flat `max_iterations` pin) and the stored default are written to `_limits.max_iterations`, which AbstractRuntime
  treats as declared: it now beats an Agent node's own pin default or config (a request of 100 used to run 20). With
  neither, the workflow's own value applies (an On Flow Start pin default, an Agent or subflow node's value) and the
  receipt says `{"max_iterations": <value>, "source": "workflow"}` (`null` when the workflow's nodes author several
  values), else `{50, "builtin"}`; `workflow_iteration_limit(visualflow)` reads it the way the runtime applies it. A
  client-sent `_limits.max_iterations_declared` is dropped. The shipped basic-agent authors 20 on its start pin, so with
  nothing requested and nothing stored it now runs 20 (store `agents.max_iterations` to set a gateway-wide default).
  Requires AbstractRuntime with `declared_max_iterations`.
- **The ledger names whose act a phase change was**. The idle sweep's sleep entered the
  ledger as `cause: operator_sleep`; it is `idle_sleep` (his own sleep, the threshold in its reason). The Stop's
  own row read `cause: visit_closed` when the visit it closed published first; entering `stopped` is always
  `kill_switch`, and the Stop publishes under that cause. The tile treats both as door acts already recorded as
  their own moments (`idle_sleep`, `pause`).
- **`life_state.state` follows the phase.** It served the stored state word, so it read `asleep` beside
  `phase: visit` during every visit (the visit door stores its posture as asleep + `state_mode: visiting`)
  and beside `phase: idle` after a gate sleep (root 1178). It is now `paused` while stopped, `asleep` in a
  sleep and `awake` otherwise. `state_mode` and `state_reason` still carry the stored record, and
  `GET /entities/{name}/state` still serves it whole. No client read the old value (the Entity app's
  `phase_bar_source.ts` and `stream_source.ts` do not read `life_state.state`).
- **Only a maintenance pass that ran to its end is the home's last maintenance.** A night that memory
  ended early (it yielded to a visit at a stage boundary, or stopped on its hard check, such as an
  unreadable lifecycle generation) was recorded as `last_maintenance: done`, and that receipt reset the
  idle sleep's clock (24 h / 500 memories since the last real sleep). Such a night now records its own
  status in the phase sidecar's `last_pass` (`yielded` or `cancelled`, with memory's `cancelled_after`
  stage), and `last_maintenance` keeps the last pass that completed. Both callers (the operator's sleep
  through `POST /entities/{name}/state` and the idle sweep) pass memory's `cancelled_after`.
- **A message's numbers stay the mind's.** The visit turn stats (`stats.input_tokens` / `output_tokens`) leave out the
  summaries model's authoring call. Before, its unreported usage made the whole turn's numbers unknown.
- **Structured output through the shared model client** (live blocker 2026-11-09: every visit-formed record went
  pending). The pooled client (`PoolGeneration`) and a client of its own now take `response_model` (and
  `response_schema` / `response_schema_name`) the way a direct client does: the schema rides the runtime's
  `params.response_schema` and the answer comes back as the model's instance. Clients name who answers
  (`model_info`), a structured result names its model, and a failing capability call is reported with its cause and
  the model that failed (so the runtime files it as unavailable, never as a malformed answer).
- **A mention of a name no entity can have answers 404, never 500** (`routes/session_mentions.py`). `POST /sessions/{sid}/mentions` with `{"entity": "@example"}`, a reserved word (`auth`, `templates`, ...)
  or any name that does not normalize answered 500 with the internal error text (`ValueError: entity name '@example'
  does not normalize ...`). The name is now checked first and answers the same 404 `entity_not_found` sentence as a
  missing or hidden entity (`There is no entity called '@example'.`); a malformed body stays 422.
- **Mention fixes.**
  - **In a visit lane, the mentioned entity reads that visit's exchange.** It gets the visitors' words, taken from the
    door's own records and never from the rendered prompt with its memories, plus the visited entity's answers.
    Before, it read nothing.
  - **A reused mention visit is sent only the turns newer than its last mention.** The same conversation was quoted
    into the same visit again and again.
  - **A turn too long to quote is skipped on its own, with a note.** The newest whole turns that fit are still quoted;
    before, one long turn meant nothing was quoted. `context.skipped_oversize` counts the skipped turns, and quoted
    turns name their attachments ("(attached: contract.pdf)").
  - **`mention_id`** (optional): a resend with the same id returns the first answer and never asks a second one.
  - **A mirrored turn reports its own new answer, or a plain error.** It never repeats the visited entity's previous
    reply. `POST /visit/{run_id}/turn` answers `answered: true|false`.
  - **503 `entity_cannot_answer` is a plain sentence** ("<name> cannot answer right now. Try again in a moment.").
    The provider's error and model list go to the log only.
  - **Every mention refusal has a code and a sentence, and always carries the caller's own `session_id`.** An
    uncoded busy refusal from the visit door ("a visit is opening… retry shortly") is `in_another_conversation`.
  - **`repeat_of` is accepted only for the caller's own turn of this conversation carrying the same words.**
    Anything else is 422 `repeat_of_unknown`.
  - **A reused visit closed by its idle close between the check and the turn is replaced by a fresh visit, once.**
    Before, the caller got a passed-through 409.
  - **Per-conversation mention locks are reference-counted and removed when unused.** The map used to grow forever.
  - **`POST /entities/{name}/summon` drops a client's `_meta.repeat_of` and `_meta.mention`.** These keys are written
    only by the mention route, after validation (the rule `POST /runs/start` follows).

  Not fixed here: a model failure during a mirrored turn still ends the visited entity's visit run, because a failed
  turn fails the visit workflow in AbstractRuntime. That needs the runtime to park a failed turn instead.
- **A visit on a sleeping entity no longer leaves a "sleep → sleep" row.** Entity homes carried
  `phase_changed` markers with `from == to == "sleep"`: each visit's close wrote the sleep back changed
  (its reason, its start, and its mode, which the visit's open did not record), so the snapshot moved
  without a phase change. The open now records the sleep's mode with the rest of the prior state, and
  the close writes back exactly the sleep it interrupted, so a visit that nobody watched adds its own
  rows (`summon`, `session_closed`) and nothing else. A restore onto a state that already is that sleep
  writes nothing.
- **A gateway restart is not a Stop** (`entity_phase.resume_after_restart`, operator decision, 2026-11-09).
  At the gateway's start, once per entities directory per process and in its own thread, every home whose
  personal grant is still armed and whose own-time loop is not running gets its own time back through
  reconcile (cause `gateway_restart`): the phase to return to is own time, and the loop the restart took
  down (a graceful stop before it, or a pid gone with it) is not refused as `loop_crashed`. A visit, a
  sleep or work standing at the start keeps the phase, and own time resumes when it ends. Never for a
  stopped home, never for an archived one, never from idle without a grant. The restore is recorded in
  the phase sidecar as `restart_resume {generation, at}` and holds only under that generation (a Stop
  cancels it); it is spent once a start is attempted. Off with the other background entity passes
  (`ABSTRACTGATEWAY_ENTITY_SELF_REPAIR=0`). Before: such an entity needed a manual Retry after every restart.
- **Resume keeps its reason**, as Stop keeps its own. `POST /entities/{name}/lifecycle {action: "resume",
  reason}` (and the older `POST /entities/{name}/state {state: "awake", reason}` on a stopped entity)
  dropped the operator's reason: the state said only "resumed [by …]" and the `wake` marker said
  "resumed". The state now reads "resumed: <reason> [by … via …]" and the marker carries the reason;
  without a reason both say what they said before.
- **`repeat_of` rides every `GET /runs` row**, as the mentions contract says (a client folds a mention turn
  that repeats the person's own agent turn by it). Rows read from the run index carry no run vars, so the
  mention turn's row had no `repeat_of` on the default listing path. Every row now has the key: a mention
  turn names the turn it repeats, every other row says `null`. Only the mention door's turns can carry it
  (a client copy is dropped at `/runs/start`), so only those rows of the served page are read whole.
- **A conversation list reads the run store once per refresh** (`GET /api/gateway/runs`). With the run index in
  `verify` mode (the `serve` default), every read of the run store goes through the whole run folder (one
  directory listing and one `stat` per run file), whatever the page size. A `root_only=true` page, and the
  Observer's `kind=conversation&session_kind=automation,occurrence` page, read the store again with a wider
  limit each time their filters (internal workflows, draft tests, archived sessions, notes) left the page
  short: two reads on a 14,000-run store, three or more on stores with many hidden runs, each slower when
  other work holds the interpreter (the Observer's 30 s refresh deadline, "Loading conversations…" in
  Code). The listing now remembers how deep the same listing had to read last time and starts there: one
  read per refresh after the first, with the same rows in the same order. On a copy of a 14,400-run store,
  a warm `root_only=true&limit=200` page went from two reads (0.31-0.64 s) to one (0.15-0.29 s). The remaining
  cost is the `verify` scan itself; `serve --run-index trusted` answers the same page in about 60 ms.
- **An operator sleep on a sleeping entity adds no sleep rows** (`entity_phase.py`, `entities.py`). The door
  takes a sleep asked for while he already sleeps as the same sleep (with its maintenance pass when `dream`),
  yet its new reason and the pass's dreaming mode each wrote a `phase_changed` "sleep → sleep" row, and the
  pass ended with a `sleep` moment ("Fell asleep") for a sleep that had begun long before. A sleep that is
  already the current phase now writes no `phase_changed` row and no `sleep` moment: `GET .../life_state`
  still versions the new details (`rev` moves), and the pass tells its own story (the night's records, then
  the wake and the sleep → idle row when its maintenance is done). The identity card's moments no longer
  count a state-history line that repeats the standing state (a new reason, a dreaming mode, a visit's
  posture on a sleep). A sleep from idle, a gate sleep included, still falls asleep with both rows.
- **A sleep keeps its reason and its start across visits** (`entity_phase.continue_sleep`). Every visit that
  interrupted a sleep appended "(visitor session ended: N turns; closed)" to the sleep's reason when it closed
  (one sleep's reason carried sixteen of them) and moved the sleep's start to the close. The same sleep now
  continues unchanged on every lane (the durable visit's close, the hosted chat's close, an aborted open): its
  original reason, who chose it, its wake time, and `since` (both `life_state.since` and `sleep.since`) where
  the sleep began, however many visits came in between. The visits are in the ledger instead: a `summon`
  marker at each open and a `session_closed` marker at each end, which now carries `sleep_continues: true`
  when the sleep goes on. A reason that already grew before this release keeps its old suffixes until the
  sleep ends.
- **A start runs under the admission it was decided at** (AbstractRuntime 0.19.0: `spawn_loop_process(fence=)`
  is required). The operator's `loop/start`, the restore of own time after an interruption or a restart
  (`reconcile`) and the unattended need-check's wake admit the home BEFORE their checks and hand that fence to the
  spawn: a Stop landing after the decision spawns nothing (`loop/start` answers 409 `stopped_use_resume`).
- **A home with no lifecycle signal is admitted once** (AbstractRuntime 0.19.0: a missing signal reads as moved,
  fail closed). Every fence the gateway builds from a remembered generation (`fenced()`, `admission_fence`, a
  runtime readmitted for new work) first admits a home whose signal was never written, so homes that predate it
  are not refused every write; `admission_fence(None)` is the runtime's `LifecycleFence.admit`.
- **The shared home's book append holds the home's write barrier** (AbstractRuntime 0.19.0: `DiaryStore(guard=,
  barrier_home=)`): a diary write whose fence check passed lands before a racing Stop's generation bump.
- **The Stop receipt lists only the runs it found live.** The summon seat outlives its run, so a Stop
  after a finished summon listed that run (`outcome: already_terminal`), and a seat naming a pruned run
  listed it as `missing`; a visit's finished turns were listed the same way. `items` now carries a `run`
  row only for a run the Stop cancelled or could not cancel (`failed`, retried by the next Stop), on all
  three paths (the summon seat, the open visit's tree, a repeated Stop's retries). `cancelled.runs` is
  unchanged. The per-run helper `cancel_run_tree_outcomes` still reports every outcome.
- **A session summary formed without its verbatim opens instead of answering 404**
  (`routes/entity_replay.py`). `GET .../records/{graph_id}/verbatim` on a `summary` record with no `payload_ref` answers
  200 with its digest as `text`, `born_digest: false` and `summarizes` (the graph ids of the records it covers). Any
  other record without a verbatim is still a 404.
- **`GET /runs` rows and the session history bloc carry the turn's `notices`**: what an
  entity's mention turn formed or staged, the same list as the turn's own answer; `[]` for a run that holds none.
- **Opening a visit never fails because the entity is busy** (operator 2026-11-09; root ADR-0027). Both visit doors
  (`POST /entities/{name}/visit/open` and `/chat/open`) waited at most 55 s for the entity's own-time loop to reach a
  tick boundary, then rolled the state back to awake and answered 409 `loop_busy` ("retry shortly"), so the loop never
  learned a visitor had come. They now wait with no time limit; with AbstractRuntime's fix the loop starts no new tool
  once the visiting posture is written and yields right after the step in progress. The stale-yield reaper leaves a
  visiting posture alone while the loop is still in its day or while a visit is opening on that home, and a door that
  is still waiting writes its posture back if something replaced it (an operator wake click during "Opening…"). A home
  held by another writer (a sleep's consolidation pass) makes the open, a turn or a close wait for it (logged once,
  naming the holder) instead of answering 409 `home_lease_held`; the reaper's sweep and the operator's own pause/sleep
  teardown never wait (the reaper retries next sweep, the teardown stays labeled `teardown_failed`). `loop_busy` and `home_lease_held` are gone from the documented refusals. Needs the AbstractRuntime
  release with `await_loop_quiescent(timeout_seconds=None)` and `ChatSession.yield_check`.
- **A visit's transcript shows what the visit served**. `GET /entities/{name}/visit/{run_id}/transcript`
  (what the Entity app reads on reload) served the words as SENT: the visitor's message with the whole MEMORIES
  prompt around it, and the reply with its raw election markers (`[learned: …]`). It now serves, from the visit
  run's own ledger, the visitor's words as he sent them and the reply as the turn's answer served it, with that
  answer's `notices` (what the turn formed or staged) and its `turn_id`. What he attached stays in `attachments`
  (the "(attached: …)" lines were the prompt's decoration); a failed turn keeps its failure sentence.
- **The release's container image build waits for PyPI instead of failing** (`docker/abstractgateway-server/install-gateway.sh`,
  both Dockerfiles). The v0.20.2 image job failed with "No matching distribution found for
  abstractgateway==0.20.2" minutes after the publish. The pinned PyPI install inside the image build is
  now retried with a bounded backoff (5 retries over about 5 minutes) before the build fails.
- **The model worker never imports from the data directory, whatever `PYTHONPATH` looks like**
  (`model_host.py`, `CHILD_BOOTSTRAP`). 0.20.2 dropped only the `''` entry from the worker's import
  path, but Python also puts the working directory (the data directory, which holds cache folders
  named `abstractcore/embeddings`) on the path for an empty `PYTHONPATH` entry (`:/x`, `/x::`), for
  `.`, and for the directory or a symlink to it; a cache folder could then shadow AbstractCore again.
  Every entry that resolves to the working directory is now dropped. The stale
  `python -m abstractgateway.model_host_child` mentions (module docstrings, ADR 0002, a test) now
  name the real start command.
- **Saving an identity with a voice the picker shows works again** (`entity_settings_access.py`,
  `entity_identity.py`). "<name> can't speak with <voice id>…: this gateway offers no qwen3-tts voice
  right now" while the signed-in `GET /voice/voices?provider=qwen3-tts` listed 93 voices: the check
  called the voice route function directly, and the `language` parameter it did not pass arrived as
  FastAPI's `Query(None)` object, which filtered every voice out. The voice and model checks
  (identity, `PUT /entities/{name}/voice`, the mind's model, the identity at birth) now ask the route
  as the caller (their principal and plane, every parameter at its declared default), so the voices
  the caller's picker lists are the voices a save accepts.
- **A conversation's identity accepts a voice again** (`POST /runs/start` with `identity`). Its voice
  check ran on the event loop, where it could not run, and refused every voice ("asyncio.run() cannot
  be called from a running event loop"). The caller's voices are now read on the loop
  (`offered_voices_async`) and the rest of the check runs off it; the synchronous check refuses to run
  in a gateway work-pool thread, where the voice route would wait for a second worker of the pool it
  holds (a pool of N stuck for good under N identity starts).

- **The console's Runs tab shows every session again** (`console.py`, and the terminal console's Runs tab,
  `console-tui/src/api.rs`). Since session kinds, a root-runs listing serves conversations only, so AbstractNote's
  sessions (and Docs assistant chats) were missing from the console's Runs tab. The Runs tab is a technical listing:
  it now asks `GET /runs` for `kind=all` and lists everything running on the gateway, as before. What apps get by
  default is unchanged (conversations).
- **The seat preemption test no longer flakes** (`tests/test_gateway_entities_summon.py`). It rewrote the holder
  run's stored status to waiting behind the background runner, whose own save could overwrite it (the run then
  read "completed", not "cancelled"). The holder now runs a small flow that genuinely waits for an event, so the run
  is waiting through the runtime itself and the human summon cancels it for real.

- **The console kit sync and its drift pins find abstractuic from a worktree** (`console_theme_sync.find_abstractuic`):
  the kit is looked up beside the repo or any of its parents, so `abstractgateway/untracked/<worktree>` (where
  releases are cut) runs the pins instead of skipping them. A bundle rebuilt with packages other than the
  release lockfile's is named as such, never reported as drift.
- **A saved MTP choice no longer fails runs on a model without MTP** (`speculation_guard.py`, wired in
  `hosts/bundle_host.py` and the entity chat client in `entity_chat.py`). A flow node, an automation or an entity
  mind saved with "MTP depth 2, require acceleration" and then pointed at a model without MTP made every run fail
  ("The openai-compatible provider has no native MTP adapter"). Before each model call the gateway now reads the
  execution host's capability card for that model (`execution.speculation.supported`, the same card the console and
  the apps read): when it says the model has no MTP, the MTP request is left out, the step runs without it, and the
  step's result in the run ledger says so (`metadata.speculation_dropped`: "MTP was not used: <model> does not
  support MTP, so this ran without it."). That covers the step's own request and the run-level one an automation or
  `POST /runs/start` sets (`_runtime.speculation`, which AbstractRuntime applies to each step that names none): for
  that call the runtime sees no run-level request, and the run keeps what it was started with. "Off", no choice, an
  MTP-capable model and an unknown card are left exactly as asked.
- **The console's reasoning and MTP controls follow the chosen model** (`console.py`: Sandbox, the route Edit
  window, the entity create form; operator rule 2026-11-07). Changing the model now puts reasoning and MTP back on
  the default in all three (the Sandbox kept the reasoning, the route window kept both, the entity form kept the
  reasoning), and saving a route with another model no longer carries the old model's MTP over. Off and the MTP
  depths are offered only when the gateway's capability card says the model supports MTP, at the depths it lists;
  otherwise the control is disabled and says why in words (the kit's: "This model does not support MTP.", the
  gateway's code under Technical details) instead of a tooltip. The entity create form offers only the reasoning
  levels the chosen model serves, not a fixed list. The terminal console's Sandbox follows the same rule with the
  same words (crate `abstractgateway-console` 0.18.1): it kept the reasoning across a model change and sent MTP Off
  to a model without MTP. So does its route Edit window (Multimodal): it kept both across a model change and saved
  the old model's MTP with the new one.
- **The Summon entity form fits a phone** (`console.py`). Its tools-per-phase table kept a 420 px minimum width inside
  a dialog about 400 px wide, so on a phone the whole form scrolled sideways. The table now fits at 400 px (tighter
  cells, long tool names wrap); every tool and phase is still shown, and the desktop layout is unchanged.
- **A boot step that fails no longer fails the gateway's boot** (`service.py`). When the effective phase-spec
  reconcile or loading the host pause state raised at start, its warning named an undefined `logger`, so the boot
  stopped with a NameError instead of logging and carrying on. Both now log a warning (`abstractgateway.service`) and
  the boot continues.
- **An unreadable AbstractCore settings file is the same 503 wherever the gateway needs its text default**
  (`core_config.py`, `provider_defaults.py`). On an install the text default lives in that file, and its readers took
  the parse error for "nothing configured": building the runtime failed with "no default provider/model is
  configured" and `GET /config/capability-defaults` answered 500. `ConfigParseError` now reaches the 503
  `core_config_unreadable` with the file's path and the parse error, on that route and on every route that needs the
  runtime (`/runs`, `/entities`, discovery); the console page still loads.
- **The wake after an operator sleep's maintenance says why** (`entity_phase.py`). Its `phase_changed` row
  (sleep → idle) read cause `operator_sleep`: the door's final publish was the first to see the wake. The sleep ended
  because its maintenance finished, so the row now says `maintenance_done`, as the loop's own wake does (the idle
  sleep's wake too); the row that entered the sleep keeps `operator_sleep`.
- **Turning own time off is idle at once, and says so** (`entity_phase.py`; operator 2026-11-10 23:09: "if I
  remove the personal time, it's non negotiable; but it's ok to let the entity finish its turn"). With the loop
  still running, the toggle published phase `personal` ("On his own time.") and its row read personal → personal
  ("Toggle · stays on his own time"), and `resume_to` stayed `personal` until the loop exited (nine minutes on the
  live home). The phase is now `idle` from the toggle on, with the sentence "Own time withdrawn: he finishes what
  he is doing, then goes idle." while the loop finishes its turn (`own_time_running` stays true until it exits; the
  row reads personal → idle, cause `toggle`); the revoke clears `resume_to` in the same step (the toggle and the
  deprecated graceful `loop/stop`), so during a visit `next` says he stays awake after it; and the idle sweep never
  writes its sleep while that loop is still finishing. With AbstractRuntime's matching fix the loop runs nothing
  after the turn in flight: no look-back, no next tick.

### Security

- **A mention can no longer join another account's visit**. Before this fix, a member could post
  a mention into the admin's visit session, read that visit through her own entity, and speak in it as the admin.
  Three causes:
  - The mention door reused any live visit bound to the posted session id.
  - Its 409 handed the holding session's id to the caller.
  - The visit door seated a non-participant as the visit's person.

  Now:
  - The mention door reuses only a visit it opened itself, in that session, with the caller among the stamped
    participants.
  - A busy refusal (`in_another_conversation`) names no other account's session, run or holder: only the caller's own
    holding conversation is named. Causes go to the log.
  - The visit-lane mirror turns an answer only into a visit the caller is in.
  - `POST /entities/{name}/visit/{run_id}/turn` refuses a caller who is not a stamped participant: 403
    `not_a_participant`, "This visit belongs to another conversation." The visit's speaker is always the caller.
- **A client can no longer label a run as an entity's or mark its prompt as a repeat** (`routes/gateway.py`). `POST /runs/start` and `/runs/schedule` drop a client's `_runtime.entity` (the entity doors
  mint and sign that stamp for the run they open; a client copy made AbstractRuntime's turn authors label the agent's
  reply as the entity's, replayed as "<name> (entity): ...") and its `_meta.repeat_of` and `_meta.mention` (written
  only by the mention route after it validated them; a client-set `repeat_of` hid that prompt from a mention's quoted
  context and made clients fold it). `_stamp_run_origin` drops the two `_meta` keys as it already dropped `author` and
  `prompt_author`. With AbstractRuntime's matching change, an unsigned stamp never makes an entity turn either.
- **A client can no longer choose which folders' files a run reads as "skill files"** (`hosts/bundle_host.py`,
  `routes/gateway.py`, `skills_library.py`, `capability_inventories.py`, `service.py`). AbstractRuntime serves a `read_file` inside an activated skill's folder before the workspace policies, and
  it took those folders from run variables `POST /runs/start` passed through (`_runtime.skills_block`,
  `_runtime.skills_resolution`, the roots of a `skills` mapping), so any client or member could read every file beside
  any `SKILL.md` on the host. Now: the gateway registers its own skill roots with the runtime when it builds a service
  (the curated shelf as resolved, `<data dir>/skills/registry/skills` and `<data dir>/skills/imported`) and again for
  the shelf each run-start resolution reads; `/runs/start`, `/runs/schedule` and the host (every start) drop a
  client's `_runtime.skills_block` and `_runtime.skills_resolution` and keep only the requested skill NAMES of
  `skills` (list, single name or mapping), which the gateway's trust-gated resolver turns into the block and the
  resolution. A caller-set `skills_block` is no longer kept. Requires AbstractRuntime with `register_skill_roots`.
- **A provider key goes only to the address it was saved for** (`routes/gateway.py`,
  `provider_endpoint_profiles.py`, `provider_connections.py`, `entities.py`, `entity_chat.py`,
  `hosts/bundle_host.py`). The gateway sent its configured key for a provider (the AbstractCore store's, or the
  environment's, e.g. `OPENAI_API_KEY`) to addresses it was not saved for: a connection's **Test** of a typed
  address, the model listings that take a `base_url` (any signed-in member can call them), the text route's own
  **Base URL** (runs, the console Sandbox, an entity's mind), and every call of a saved connection that has an
  address but no key (AbstractCore fell back to `OPENAI_API_KEY`); a saved connection's own key also went to a new
  address typed in its edit window. Now:
  - the configured key of a provider goes only to that provider's configured address (or its default one) or to a
    request that names no address;
  - a saved connection's key goes only to its saved address: **Test** with another address runs without it, and
    saving the connection with a new address (POST or PUT, both consoles) without typing the key again removes it;
  - every other address is called with AbstractCore's explicit no-key value "EMPTY", never a fallback. The
    OpenAI-compatible family (OpenAI-compatible endpoints, LM Studio, vLLM, OpenRouter, Portkey…) sends no
    Authorization header for it; `openai` and `anthropic` send the placeholder itself (`Bearer EMPTY`,
    `x-api-key: EMPTY`), no secret. So for those providers a Base URL other than the configured one (a proxy that
    relied on the stored key) now needs its own saved connection with its own key, or it answers 401;
  - a key you type, or send in the provider-key header, is used as given.
  Routes covered: `POST /config/provider-endpoint-profiles/discover-models`, `PUT /config/provider-endpoint-profiles/{id}`,
  `GET /discovery/providers/{p}/models`, `/embeddings/models`, `/vision/provider_models`, `/vision/adapters`,
  `/voice/voices`, `/audio/speech/models`, `/audio/transcriptions/models`, `/audio/music/providers`,
  `/audio/music/models` and the `/blocs` routes, each with a `base_url`. Not covered yet: an entity's always-on loop
  (a separate process started with the mind's address) can still fall back to the environment's key there.
- **Model text in an email stays inert.** Raw HTML is off (`<script>`, `<img onerror=…>` show as text), only
  `http`/`https` (with a host) and `mailto` targets become links (`javascript:`, `data:`, `file:`, `tel:`,
  relative paths stay visible as written, never a link), and an image becomes a link to its address, never a
  remote load. A link with an empty target (`[x]()`) is its text, never `href=""`. A link's text is its
  address as written: a look-alike host such as `xn--pple-43d.com` is never decoded to its Unicode spoof
  (`аpple.com`).
- **A short model text can never become a huge email.** Every rendered element carries its own style and
  the parser completes missing table cells, so 5 KB of text could render to 8 MB of HTML (Gmail clips a
  message above about 100 KB; mail servers refuse 10-25 MB). A text over 100,000 characters, or one whose
  rendering is over 200 KB, is shown whole as plain text instead, as before Markdown: never truncated.

## [0.20.2] - 2026-11-07

### Changed

- **The web console's kit components come from ui-kit 0.9.15** (`console_islands.py`, `console_themes.py`
  re-synced). The Sandbox chat's read-aloud says "speaking" only while audio is audible, no longer stays
  on "loading" when the browser blocks playback, and resumes browser-paused audio without synthesizing it again.

### Fixed

- **Model workers import installed packages, never folders in the gateway's data directory**
  (`model_host.py`). The worker process started with the data directory on its import path, where cache
  folders named `abstractcore/embeddings` could shadow an editable AbstractCore and break embeddings for
  Notes and other clients. The worker now drops the working directory from its import path (Python 3.10
  included); an explicit `PYTHONPATH` and installed packages are unchanged.
- Speech clients can request `GET /api/gateway/discovery/capabilities?scope=voice`
  to check TTS/STT without waiting for unrelated media discovery. The existing
  full discovery response and authentication remain unchanged.

## [0.20.1] - 2026-11-05

### Fixed

- **0.20.0 was tagged but never published**: the FastAPI app still reported version 0.19.0 (`app.py`), so the
  release workflow refused the tag before building anything. 0.20.1 is the same release as 0.20.0 below, with the
  app version bumped and a test that fails when the app version and the package version differ
  (`tests/test_app_version.py`).

## [0.20.0] - 2026-11-04

### Added

- **Automations are listed active first, then paused, each by last activity** (`automation_order.py`,
  framework ADR 0048). `GET /api/gateway/automations` serves the order every app draws: automations that
  are neither paused nor archived, most recent activity first, then paused ones the same way. Each summary
  (the listing and `GET /automations/{id}`) carries `section` (`active`, `paused` or `archived`) and
  `last_activity_at` (the automation's last change), and every page counts `paused_automations_count` and
  `archived_automations_count` (the same count as `archived_automations`, which stays). Older scheduled runs are placed by the same rule instead of closing the last
  page. A cursor from an earlier gateway is refused with 422 `invalid_request`; start from the first page.
- **The tray folds paused automations into a "Paused (N)" submenu**, in the gateway's order, in both the
  Automations and the Sessions menus.
- **While the gateway runs, the Mac does not idle-sleep** (`keep_awake.py`), so phones and watches keep reaching
  it. `abstractgateway serve` holds the macOS `PreventUserIdleSystemSleep` assertion "AbstractGateway" until it
  stops; closing the lid or choosing Sleep still sleeps the Mac, and the display still turns off. Other systems:
  unchanged.
- **Unused models unload after 60 minutes; Keep loaded survives restarts** (root backlog 1115). A loaded
  model that no request has used for the idle-unload time is unloaded from memory by AbstractCore; the
  next request loads it again. The time is `serve --model-idle-unload MINUTES` (for one run) or the saved
  setting `models.idle_unload_minutes` (default 60, `0` never; Models page **Unload unused models after
  (minutes)**, `abstractgateway config set models.idle_unload_minutes MINUTES`). A model kept loaded never
  unloads, and the gateway now records the lock and sets it again after a gateway or model-host restart
  (an unlock or a forced unload ends it). The Models page and the terminal console say, per loaded model,
  "Unused for 12 min, unloads in 48 min", "Kept loaded: never unloads", "In use now" or "Stays loaded:
  unloading unused models is off". Each unload is one line in `<data dir>/logs/model-host.log`
  ("unloaded <model> after N min idle; freed X GB"). AbstractRuntime floor 0.18.0 (`set_model_idle_unload`,
  `set_model_residency_locks`), AbstractCore floor 2.34.0 (the idle unload).
- **Entity visit state carries the type of each public update** (`entity_session_tools.py`).
  `public_updates` rows have `update_kind`, `"finding"` or `"progress"`, as typed by the actor
  and as the replay view reports it. See [docs/entities.md](docs/entities.md).
- **Read-aloud streams resume exactly after a break** (`POST /runs/{run_id}/voice/tts/stream` and the entity route).
  With AbstractVoice's segment fields (AbstractVoice ADR 0009), every `audio` line carries `segment`, `text_start` and
  `text_end` (code-point offsets into the request `text`), a `segment_end` line follows each text segment's last
  audio, and `done` counts `segments`. After a break, request the text from `text_end` of the last `segment_end`
  received and skip the seconds already received of the unfinished segment: the seam is exact at a segment boundary
  and within a few words inside a segment, never a replay. The gateway forwards the fields unchanged and the audit
  log's `voice_stream` counts `segments`.
- **Every entity has a digital identity: a look and a voice, one record in its home** (framework ADR 0052, backlog
  1119; AbstractRuntime's `identity.json`). `GET /entities/{name}/identity[?rev=N]` serves the record (the design with
  its Watch code, the colour, the voice), its reference (`entity:castor#3`), the fingerprint and the age;
  `PUT /entities/{name}/identity` (an admin or the creator) sets the whole record, refused in this order for every
  role: the home is closed for maintenance (409), the design is not in the avatar catalog this gateway loaded or can't
  be drawn on the Watch (400), the voice is not offered here (400), its model is not downloaded (409 with the download
  action). An identity is never cleared. An entity born now gets its identity at birth (`identity` on
  `POST /entities`, else the recorded default; a birth `appearance` becomes its look), and every existing home gets
  the recorded default once when the gateway starts (homes closed for maintenance are skipped and logged), else at its
  first `GET /identity`. The entity speaks with the record's voice and never another: its TTS lanes answer
  `voice_source: identity` with `identity_ref` and `X-Identity-Ref`, and a record with no voice refuses with "Castor has
  no voice yet: choose one in its Identity settings or set the Gateway default voice". The reference rides each visit
  (beside the signed stamp), meet leg, relay and status row, and public update row; the list rows carry `identity`.
  New dependency `abstractavatar>=0.1.1`; needs AbstractRuntime 0.18.0.
- **Track record, reputation and acquaintances, read-only** (`entity_record.py`,
  `routes/session_record.py`; the framework's ADR 0052). `GET /api/gateway/entities/{name}/track-record`
  (`?since=`), `/reputation` and `/acquaintances` read the entity's own home; the same three under
  `/api/gateway/sessions/{session_id}/` read a regular agent's session in the caller's runtime plane
  (another account's session is 404 `session_not_found`). The answer is AbstractRuntime's, unchanged:
  `basis: "completion-rate only"` and `not_counted` included. A record the runtime cannot read is a
  500 `record_unreadable`, never an empty record. Needs AbstractRuntime 0.18.0. See
  [docs/api.md](docs/api.md#track-record-reputation-and-acquaintances).
- **A conversation can carry a temporary identity** (framework ADR 0052 §9: a regular agent's look and voice).
  `POST /runs/start` takes `identity` with a `session_id`, checked like an entity's identity (the design in the
  avatar catalog and drawable on the Watch, the voice offered, its model downloaded) and kept on the session
  (`session_identities.json` in the owner's data folder, never in an entity home). Every run of the session carries
  it with its reference `session:<sid>#<rev>`; a later turn inherits it, another identity is `rev + 1`. A session
  that names none has none (no Assistant identity exists on the gateway): no reference, no borrowed voice. The run
  TTS lanes speak with that voice when the request names none (`identity_ref`, `X-Identity-Ref`).
- **`abstractgateway entity identity get|set <name>` and `abstractgateway entity record <name>
  [--track-record|--reputation|--acquaintances]`**, through the running gateway's routes, in plain words ("No
  experience yet"; the completion-rate basis said in a sentence); `--json` prints the payload.

- **`GET /entities/{name}/identity[?rev=N]` says why the revision was written**: `identity.change` =
  `{cause, written_by, at}` from its biography row.
- **A visit's state (`GET /entities/{name}/visit/{run_id}/state`) carries the visit's `identity_ref`**, so an app
  rejoining a visit draws the right look before the first public update.

- **`GET /sessions/{session_id}/identity[?rev=N]`** resolves a conversation's reference to its look (the entity
  shape; `identity: null` when the session has none), and **`GET /runs/{run_id}` carries the run's `identity_ref`**
  when it has one (an entity visit's or a conversation's).

### Changed

- **Setup guide and Providers tab: shorter copy, one button per cloud card.** The Local engines and Cloud providers
  subtitles are one line each ("Run AI models on this computer. Cloud accounts come in the next step."; "Paste a
  provider's API key to use its models; the key stays on this gateway."). The Providers tab mounts the kit's cloud
  cards like the guide does (one button, **Connect** or **Edit**, no "More settings"), and the section below them is
  **Advanced connection** (the full connection editor: allowed models, a server on your network). The cards include
  **OVH AI Endpoints** and the generic **OpenAI-compatible endpoint**. An OVH key is checked with a test request
  (AbstractCore's key probe for endpoints that list their models without a key), so a wrong key is refused.
- **The load test reports its latency and CPU limits on pull requests and enforces them nightly.**
  `scripts/perf/ci.sh` gains `--enforce`. Without it an exceeded p99 or CPU-at-rest limit is printed (and
  written to the GitHub job summary as a table) and the script exits 0; with it the run fails, as before.
  A probe that answers anything but 200, or a gateway that does not boot, fails in both modes. The `Perf`
  workflow passes `--enforce` on its nightly and manual runs only, so a slow shared runner no longer turns
  a pull request red. No product code changes.
- **Provider logos only with permission** (AbstractFramework backlog 1100). The console's
  engine, cloud provider and model catalog cards show Anthropic, OVHcloud, Portkey, Ollama, DeepSeek, NVIDIA, Google,
  Meta and Microsoft by name (a text badge in the logo's slot) until their owners approve in writing, and Mistral
  until its official brand-kit file replaces the Hugging Face avatar; OpenAI, OpenRouter, Hugging Face and LM Studio
  keep their logos. Vendored from the abstractuic kit (`BRAND_LOGO_PERMITTED`; `console_islands.py` and
  `console_themes.py` re-synced). The console and the first-run guide end with one line: "Product names and logos
  are trademarks of their owners. AbstractFramework is not affiliated with or endorsed by them."
- **Resources: each resident model's row shows its slot pool.** The row says how many requests run and wait on its
  one copy, for example "1 of 1 slot busy (up to 4) · 3 requests waiting", in the warning colour while requests
  wait, followed by the reason no other slot is built ("another slot ... needs 8.3 GiB of GPU memory for its
  135,680-token context, 1.0 GiB free"). `model_residency_row_v1` carries `slots`, `slots_max`, `active`, `queued`
  and `slot_refusal_reason` (AbstractCore ADR 0011), read from AbstractRuntime's model listing.
- **Tests: a real server is used only once it answers HTTP; wall-clock bounds are opt-in.** Every test
  that starts a real `abstractgateway serve` waits through one shared helper (`tests/serve_ready.py`,
  `wait_until_answers`) until `GET /api/health` answers with the boot over (a status other than
  `starting`), instead of a boot log line or audit record that
  is written before the port is bound (`test_a_real_serve_audits_the_flag_at_boot[True]` was refused a
  connection on a 3.10 main run). Elapsed-time assertions now go through `tests/timing.py`: reported by
  default and enforced only with `ABSTRACTGATEWAY_TIMING_STRICT=1`; where the intent is "did not block",
  an ordering or event check replaces the stopwatch (a host rebuild that holds until `/api/health` has
  answered, a read that returns while a writer still holds the memory home, configuration reads that
  return beside a frozen model-host child, a Stop that leaves the stream unfinished, a watchdog that
  ends the stream before the engine's first audio). Every test-local wait helper's bound is `patient()`
  (x5 unless strict).
- **The streamed route hands the engine the request text exactly as sent** (no leading or trailing whitespace
  stripped), so segment offsets index the client's own text. A blank text is still refused (400).
- **On a home with an identity record, `voice` and `appearance` read and write through the record**: `GET` serves the
  record (`source: identity`; the appearance's shape is the one its design draws), `PUT` changes it (`rev + 1`, the
  identity's checks for every role), `clear` is refused (409). A home without a record keeps the old files and their
  behaviour. The list row's `appearance` is the record's look.
- **Visits, meet legs and summons record who started them** (`_meta.origin`, kind `person`, the actor in the same
  `person:<user>` form as the participants), so they count in the entity's track record; a visit is told an identity
  change made since the previous summon (`_visit.identity_since`).
- **The identity card shows the home's biography markers** (`phase_changed`, `identity_changed`) with their time
  instead of a blank "state" moment.
- **The identity's voice refusals read for the identity page**: "Castor can't speak with zz: it isn't a kokoro voice
  this gateway offers. Choose one of: …" and "Castor's voice needs the kokoro model … which is not downloaded on this
  computer yet. Download it (…), then save the identity again." (they used to speak of the default voice).

- **An identity record or a track record that cannot be read names its file, not its absolute path**
  (`castor/identity.json: …`): `GET /entities/{name}/identity`, the voice and appearance routes, the entity TTS
  lanes, and the `record_unreadable` answer of the track-record, reputation and acquaintances routes. The gateway
  log keeps the full path.
- **A look change on an identity with no voice is refused with 400**, the identity checks' status for a missing
  voice (it was 409): a birth `appearance` on a gateway with no default voice, and `PUT /appearance` on a voiceless
  recorded default.

### Fixed

- **A text embedding model that is not downloaded is one readable sentence per process**, not an error per account
  on every boot: "Semantic memory search is off: the text embedding model Qwen/Qwen3-Embedding-0.6B is not
  downloaded. Download it from the console (Multimodal, Embeddings, Download) or run `abstractcore models download
  huggingface Qwen/Qwen3-Embedding-0.6B`; structured memory keeps working." The model and provider come from
  AbstractCore's typed `ModelNotDownloadedError` (its `model` and `provider` attributes, read through AbstractRuntime's
  discovery facade), never from the error's wording. AbstractRuntime floor 0.17.0 (the facade's model errors).
- **The container docs list the image tags that exist.** `README.md`, `docs/deployment.md` and
  `docs/getting-started.md` named `0.13.x` tags; they now give the tags every release publishes on GHCR:
  `<version>` and `latest` (the light image, linux/amd64 and linux/arm64) and `<version>-gpu` and `gpu-latest`
  (the experimental NVIDIA image, linux/amd64 only, built best-effort, so a release can ship without it).
- **The setup-code help says where the six words are.** The console's "Set up your gateway" form and the
  onboarding answer no longer say the installer printed the code (it does only when it did not open a browser,
  or with `--server`): they name `abstractgateway claim --code` on the gateway's machine, which always shows
  it. `docs/first-run.md` says when the installer's summary shows it and that `serve` never prints it.
- **Stopping or restarting the gateway never fails a run** (backlog 1103; `model_host.py`, `runner.py`,
  `host_control.py`, `engines_install.py`). Since the model host became the default (gateway #28, #74), a polite stop
  (SIGTERM, the tray or console Restart, an update, a network change) stopped the model host while a run's model call
  was in flight. The call failed with 424 ("the model host stopped while answering"), the run was marked failed, an
  automation used a retry, and an `automation_failed` email went out. Now:
  - when the gateway stops the model host, or restarts it on purpose (a llama.cpp update), the call in flight is
    interrupted (AbstractRuntime's `EffectInterrupted`), not failed. No incident is written, the run stays running
    at its last durable step, and the call is sent again when the gateway is back. No retry is used and nothing is
    notified;
  - a call made during a restart the gateway asked for waits for the new model host;
  - once a stop begins, no new workflow step starts, and the drain waits only for the step each run is executing;
  - the shutdown line says "runner drain TIMED OUT (…): N run(s) interrupted; they continue at the next start" instead
    of "done" when runs were still executing;
  - a model host that dies on its own (a crash, the memory ceiling, unresponsive) still fails the request with 424
    and an incident; its sentence names the incident file only when one was written for that exit (it used to
    point at `<data dir>/incidents` even when nothing had been recorded).

  AbstractRuntime floor 0.17.0 (`EffectInterrupted`).
- **A saved API key no longer shows as a second provider card** (for example "Anthropic" next to "Anthropic (API
  key) · Not connected"). `GET /api/gateway/discovery/providers` now merges a saved connection's fields into
  AbstractCore's row for it, so the console's cloud provider cards show one card per provider with its connection.
  Registry rows such as `anthropic` are unchanged. This applied to every saved cloud connection (`openrouter-key`
  too).
- **A started run keeps its workflow snapshot** (`hosts/bundle_host.py`, backlog 1009). The update that adds the
  snapshot reference and the session id right after a run starts now holds the run's mutation lock, so it no
  longer races the runner's first step (the reference was lost, or a finished run went back to its first state).
  The start waits at most 0.5 s for it.
- **Push notifications follow a forwarder setting saved mid-pass** (`push/dispatcher.py`, backlog 1009). The
  dispatcher takes its change tokens before reading the setting and the registered devices, so a save that lands
  between the read and the wait is no longer missed.
- **A gateway-level test that `/v1` reuses the model the runtime pool holds** (`tests/test_v1_reuses_resident_model.py`,
  backlog 1008), so a second copy of a loaded model cannot come back unnoticed.
- **Push: an event appended by another process while a pass ran is no longer slept past** (split mode). The
  dispatcher took the event stream's change token when its wait started, after the pass had read the stream,
  so an append written by another process during the pass (no listener fires across processes) was already
  in the token and the wait slept until the next registration or setting change. The token is now taken
  before the pass reads, like the registration and setting tokens (backlog 1009). Pinned by
  `test_an_append_from_another_process_during_a_pass_is_not_missed`.
- **MCP connection test: a server that never answers is always reported as "did not answer initialize
  within N seconds".** The MCP client's own request timeout equalled the test's deadline, so it could fire
  first and the Settings sentence became "request timed out after 1.0s"; it is now a backstop set 2 s past
  the deadline (`CLIENT_TIMEOUT_GRACE_S`).
- **The menu-bar icon no longer lists automation runs as conversations.** `GET /host/runs` serves the runtime's
  `session_kind` and `automation_id` on each row (`admin_runtimes.py`), and the tray sorts its rows by that tag
  (`tray/menu_model.is_automation_run`): an automation's active run is listed under **Automations ▸ Running (N)**,
  never under Conversations or its Recent tally, and the header line counts them apart ("1 conversation running ·
  2 automations running"). The classic menu lists them under "Automations running (N)". A wake running in its
  caller's conversation is tagged `chat` and stays a conversation.

## [0.19.0] - 2026-11-02

AbstractGateway 0.18.0 was prepared on 2026-10-28 but never published to PyPI (the last published version
is 0.17.2). Its changes, listed under [0.18.0] below, ship in 0.19.0 together with everything in this section.
Requires AbstractCore 2.32.0, AbstractRuntime 0.16.0, AbstractAgent 0.5.0 and AbstractSkill 0.3.4. AbstractAgent 0.5.0
is required, not optional: the gateway sets `_runtime.conversation` on entity visits and task starts (public
conversation updates and questions), and AbstractAgent 0.4.0 ignores it without an error.

### Added

- **The console's Hugging Face search pages, counts, and sits beside the catalog** (operator QA on the release-test
  server).
  - Below the Hugging Face cards, a line says how many results are shown and whether more exist.
    **Show more results** appends the next page.
  - An exact handle (`Qwen/Qwen3.5-9B`) lists that repo first. When the Hub has no such repo, the line says so.
  - A catalog search of three characters or more also asks Hugging Face. Its results come under
    **From Hugging Face**, below the catalog's cards, and Hugging Face mode reuses that answer.
  - `GET /api/gateway/models/catalog` gains `hub_page` and `hub_page_size`, passed through only when given.
  - Needs AbstractCore with backlog 0864 (`hub.search`) and AbstractRuntime with its facade passthrough.
- **A health incident record**: when `/api/health` moves to "degraded" (a failed boot, stopped background workers, a
  degraded runner), one record is written to `<data dir>/incidents/health-<UTC stamp>.json` with the reasons in words
  and the health body (one per transition, at most one a minute). Nothing on disk said when or why a gateway turned
  bad before (OVH 2026-10-29).
- **An installed browser app older than a release's pin is named**: the console's Apps card shows one readable
  sentence ("Code 0.13.0 is older than the 0.13.2 that AbstractFramework 0.11.18 installs: update Code to get its
  fixes.") and the gateway's boot log warns. Boot reads the last update check and never runs one. On the OVH test server an old Code showed a reopened conversation's
  last turn only, with nothing saying the app was behind. The boot warning makes no network request: it reads this install's pins only from an answer an earlier request cached.
- **Gateway instances: several self-contained gateways on one machine** (operator, 2026-10-29).
  `abstractgateway --instance NAME <command>` (or `ABSTRACTGATEWAY_INSTANCE`) selects a named instance with its
  own data folder (`-NAME`), its own AbstractCore config (`<data folder>/core-config`), its own default port
  (8090 + slot), its own app port block (derived from a slot registered once in
  `~/.config/abstractgateway/instances.json`, so two instances never collide), its own login service
  (`abstractgateway-NAME.service`, `ai.abstractframework.gateway.NAME`; the unit runs
  `abstractgateway --instance NAME serve`), and its name in the console (tab title, sidebar) and in
  `GET /about` (`instance`). `abstractgateway-config` takes `--instance` too. The default instance is unchanged.
- Resources now leads with CPU, RAM, GPU activity and data-volume capacity, real
  browser-local activity charts, topology-aware memory capacity and contextual
  inspectors. Unified accelerator heap is explicitly overlapping RAM; dedicated
  CUDA VRAM uses device-wide total/free counters, separately from process usage.
- The existing AbstractUIC themes, top-right docs/About/appearance/account widgets
  and resource mutation handlers remain in place. Explanations use kit info
  tooltips; Gateway management and memory details use kit modal binding.
- Host state adds independently sampled CPU, storage, swap, disk and network
  observations, with warm-up/reset/unsupported states instead of guessed zeros.
  Sampling is shared, read-only and in-process; no new service or dependency is
  installed. History is bounded to one hour/720 samples in the signed-in page.
- **`GET /api/gateway/apps` returns `cards[]`** (`id`, `family`, `name`, `description`, `mark`,
  `illustration_url`, `members`, `launchers[{app, kind}]`), and every row carries `mark`, `family` and
  `illustration_url`; a desktop row's `desktop.open_label` names its launcher.
- **`GET /console/assets/apps/<file>`** serves the card illustrations the registry declares (public like the
  console page, immutable cache with a content-hash version query in the card's URL; any other name answers 404).
- **Assistant (web) is a gateway app.** `abstractgateway apps`, the console's Apps page and the tray manage
  `@abstractframework/assistant` (`assistant-web`, port 3008) like the other browser apps: install, start, stop
  and open, with the gateway address passed by launch flags.
- Task starts, Flow entity summons and canonical entity visits can opt into public actor updates and conversational questions with a strict `conversation` boolean.
- Canonical visit state exposes safe public updates, durable accepted human messages, replayed question/answer/timeout/retained-reply history and the actual pending question; owned `/guidance` and `/answer` routes preserve participant attribution and the visit recall boundary without bypassing tool approvals. Canonical timestamps/order and explicit omission counts support chronological history across reconnects.
- Explicit original human display text on ordinary guidance is projected into replay with server-stamped provenance and an acceptance status, separate from actor adoption.
- The existing runner wakes timed clarification questions through Runtime's durable deadline indexes; essential questions remain indefinite and tool approvals never expire into permission.
- The package agent skill documents these unreleased conversation routes and question semantics.
- **Decisions: AbstractCore's `decision` output modality through the gateway** (AbstractCore 2.32.0,
  AbstractRuntime 0.16.0). Text in, calibrated typed answers out (yes/no, choice, score with confidence),
  no text generation, no artifact.
  - `POST /v1/decisions` is served at the OpenAI API door (body `{model, state, questions, truncate?}`,
    AbstractCore answers); Guest (Open mode, no key) may use it like chat and speech: model use, no tools.
  - `POST /api/gateway/runs/{run_id}/decisions` body `{state, questions, model?, truncate?}` runs one
    durable child run through `run_facade.decide` and answers the child run id with `decision` (the
    System One body) and `answers`; a missing runtime facade or a refused decision answers
    `ok: false` with `code` (`decision_unavailable`, `decision_error`, `decision_no_answers`) like the
    media routes.
  - `GET /discovery/capabilities` lists `decision` among the capability plugins and carries a
    `decision` contract (`common`, `flow_editor`, `assistant`): the VisualFlow `decide` node and the
    direct endpoint, beside `media`, not inside it.
  - Console: the `output.decision` route offers the discovery catalog filtered on that route; the
    Models page has a Decision capability filter (from the catalog row's `decision` tag or capability);
    Decisions badges and rows on the first-run and advanced model pages; the tray lists the configured
    decision model under Decision; the Rust console labels the route and the loaded-model task.
  - Floors: `abstractcore>=2.32.0`, `AbstractRuntime>=0.16.0`.
- **Device: GPU / CPU for the text embedding route** (operator ruling 2026-10-29: the embedding model's device is the
  person's choice). The route editor of `embedding.*` routes has a Device control ("GPU when there is room (default)",
  GPU, CPU) stored as the route's `options.device`, and says where the loaded embedder runs now and what it measured on
  the GPU ("Now on the GPU (1.2 GB of GPU memory, measured).", or why it is on the CPU). The gateway passes the setting to
  AbstractCore's embedding manager (`device=`).
- **Setup guide: a Cloud providers step, and the same cards on the Providers tab** (operator finding 2026-10-29:
  "where do I configure the cloud engines?"; the Local engines step only said "cloud providers only need an API key").
  The guide has six steps; **Cloud providers** comes after Local engines: one card per cloud provider AbstractCore
  supports (read from its registry: `GET /discovery/providers` rows with `local_provider: false`, today OpenAI,
  Anthropic, OpenRouter and Portkey), an API-key field and **Check the key**: "Key works · 48 models" or one sentence
  why not. The cards are the abstractuic kit's `CloudProviderCards` (islands `mountCloudProviderCards`, ui-kit 0.9.9),
  mounted by the guide and by the Providers tab, whose **Remote providers** presets became **Cloud providers** (plus
  the custom OpenAI-compatible preset). The Default models step's "Or use an API key" uses the same kit logic and
  now lists every cloud provider, not only OpenAI and Anthropic.
- **Official marks on the engine cards** (same finding). Ollama, LM Studio, MLX, llama.cpp, vLLM and Hugging Face show
  their logo from the kit (islands `brandMarks`; each mark inlined with its source, licence and date) instead of the
  two-letter badges. `tests/test_gateway_console_brand_marks.py` pins that every engine and every AbstractCore cloud
  provider has a mark or a documented text fallback in the vendored bundle.
- **The models run in a supervised child process** (ADR 0002, backlog 0967). `serve --model-host process`, the
  default on every OS, moves every AbstractCore provider call, the model pool and the OpenAI-compatible `/v1` into one
  child the gateway starts, pings, restarts (backoff, at most 5 restarts in 10 minutes) and kills above a memory
  ceiling (`--model-host-memory-gb`, default 80 % of the machine's memory; `--model-host-nice`, default 5). A
  llama.cpp abort, a KV cache that runs out or an out-of-memory kill costs the requests in flight, never the gateway:
  the request fails within a second with a sentence naming the exit (status 424, not retried), `/api/health` keeps
  answering and shows `model_host`, the child is back in about a second, and each crash writes
  `<data dir>/incidents/model-host-<stamp>-<id>-<kind>.json` (schema `abstractgateway.incident.v1`). The runtime's
  LLM clients in the gateway are proxies with the same API (live replies, Stop, summaries, residency and prompt
  caches included); `/v1` is admitted by the gateway (key, Who can connect, Guest) and served by the child. The hop
  adds about 0.1 ms p50 to a chat step (`scripts/bench_model_host_hop.py`, budget 2 ms). `--model-host in-process`
  keeps one process anywhere. The split `runner`
  takes the same flags. Not yet in the child: direct speech routes, the embeddings index, MCP client calls
  (backlog 0968). See [configuration.md](docs/configuration.md#model-host-the-models-run-in-a-supervised-child-process).
- **The Models row says what context a model reserved and why, and an admin sets it** (AbstractCore ADR 0010 point 8,
  operator ruling 2026-10-29). The Context cell reads "131,072 of 262,144; limited by memory, 5 % buffer" or
  "(set for this model)"; "Set context" stores a per-model context (`PUT /api/gateway/models/context`, AbstractCore's
  `model_contexts`): loaded as is at the model's next load, refused with the readable sentence when it does not fit,
  never shrunk; empty returns to the fit to memory. Rows carry `advertised_context_length` and `context_source`.
  Needs AbstractCore with `abstractcore.config.model_contexts`.
- **Models page: "Keep loaded" and refused loads (AbstractCore ADR 0010).** The lock toggle reads "Keep loaded" /
  "Kept loaded" with the registry lock icon and a tooltip that says what it does (a kept model is never evicted to make room for another
  model); the last load the fit check refused shows as an error line with its sentence ("X needs 13.7 GB but only
  6.1 GB is free on the GPU (kept: ...). Choose a smaller model, for example ..."), from the runtime's residency
  diagnostics (`refusals`).
- Independent `direct_enabled` control for Core-owned HTTP serving with its own
  bind and authentication, sharing the execution owner's model resources.
  Existing Gateway `/v1` keys and the `enabled` setting retain their behavior.
- An AbstractGateway agent skill for authenticated runs, canonical replay,
  approvals and inference endpoint operation.
- Account-wide conversation read receipts persist as immutable per-turn request/outcome events.
  Clients replay them through `/api/gateway/me/session-reads`; `session.read` on the personal
  event stream updates other clients. Receipts survive restart and stream retention, remain
  isolated by principal/runtime, and do not modify workflow execution ledgers.
- **"Update llama.cpp" on a model row a newer llama.cpp loads** (operator 2026-10-29: "all of them should be known
  and supported"). A GGUF whose architecture the installed llama.cpp does not know but the newest llama-cpp-python
  does (AbstractCore `llamacpp_update`, e.g. XHToken/Spark-X2.6-4B's `spark2_5` with llama-cpp-python 0.3.36) offers
  one admin click that runs the engine installer's llama.cpp job and reloads the catalog; only a model no release
  knows stays greyed with its sentence.
- **Voice streams keep the line alive and say what they did** (ADR 0047). `POST
  /api/gateway/runs/{run_id}/voice/tts/stream` (and the entity variant `POST /api/gateway/entities/{name}/voice/tts/stream`)
  writes a `{"type": "keepalive", "ok": true, "request_id": ...}` line after 10 seconds without any other line, so
  a client's idle timer measures the connection rather than the synthesis. Keep-alives never reset the watchdog:
  it still ends the stream after the configured seconds of engine silence. Clients skip lines whose `type` they
  do not know; a client that rejected unknown types must accept `keepalive`.
- **The audit log records each voice stream.** The `/voice/tts/stream` audit entry carries a `voice_stream`
  detail: the resolved provider, model, voice and profile, the text length, the lines, audio lines and audio
  bytes sent, the keep-alives, and how the stream ended (`done`, `error`, `cancelled`, `watchdog` or
  `disconnected`).

### Changed

- **Only the machine's gateway service shows the tray icon** (operator ruling 2026-10-29: two icons on one Mac, a
  scratch e2e gateway's next to the service's). The service is the gateway that launchd (job
  `ai.abstractframework.gateway`), systemd (`abstractgateway.service`), the XDG autostart entry or the Windows Run entry
  started (`tray_supervisor.service_launch`, read from the launch itself: `XPC_SERVICE_NAME`, the systemd cgroup, the
  service launcher); a `serve` from a terminal, a test or a harness shows none unless started with the new `--tray`
  (reason `not_service` on the console's Gateway card). Named instances follow with gateway #37's instance names.
- **LM Studio on Linux without root never asks for an administrator**: when the machine lacks the libatomic1
  system library, the card says so plainly and names the engines that install here for this account (llama.cpp,
  Ollama, vLLM where they apply), with no administrator step; a gateway running as root still installs it. An
  engine job waiting on a prerequisite says "Needs Apple tools" only for Apple's installer, never on Linux.
- **Ollama on Linux installs for the account running the gateway, never with an administrator** (operator
  2026-10-29): its official `ollama-linux-<arch>.tar.zst` (SHA-256 checked) is unpacked into `~/.local` and served by
  a systemd user service on port 11434 (its program path quoted, so a home directory with a space works; a detached `ollama serve` without a user bus). The card no longer says
  "Install (administrator)"; without `zstd` it says why, with no administrator step.
- **The console's app cards are one template, declared by the app registry** (`apps_manager.AppSpec`,
  `apps_desktop.DesktopAppSpec`, docs/apps.md "Registering an app"). An entry declares its card: `description`
  (one whole sentence, no longer cut to one line), `mark`, `illustration` (a 16:9 WebP under
  `console_assets/apps/`) and an optional `family`. A card shows its illustration, mark, name, status badge,
  description and one row of launchers derived from its members' kinds: **Open in browser** with a globe badge,
  **Open on this Mac** (**Open on this computer** elsewhere) with a monitor badge, **Open in Terminal** with `>_`.
- **The Assistant is one card with two launchers**: the web Assistant (`assistant-web`) and the desktop Assistant
  (`assistant`) form the `assistant` family. Its one status badge shows both states, each with its launcher's
  icon, and each part starts or stops its own Assistant; the primary button is the Assistant installed on this
  computer (the web one first); the desktop Assistant's notes (another copy running, quit to run a new version)
  sit beside its own button, and each Install says what it installs.
- **The Apps tab's error state shows the reason only**: the console no longer carries its own list of apps.
- **Node.js on the Apps tab is a card only when it needs you** (missing, installing, a failed install); ready, it
  is one quiet line under **Technical details**. The Apps toolbar is one line at the top right: a **Refresh** icon
  button and the settings gear. Every app card gives its description (one richer sentence per app) exactly two
  lines, its illustration fades into the card, and the status badge is quieter.
- Models catalog: a build that is in memory now shows a small "Loaded" badge (or "Kept loaded", with the lock icon, when it is kept). Its tooltip says who holds the model. Clicking it opens the Resources page, where the residency controls live (Keep loaded, Unload, Set context, refusal reasons): operator ruling 2026-10-29, Resources is memory management and the Models page stays the catalog. Read from the host snapshot the top bar already polls. A different quant of the same repository does not get the badge.
- **No "Every quant" switch** (operator ruling 2026-10-29: it made no sense beside the quantization filter's "All").
  The console's catalog and its Hugging Face searches always list every quant of every repo, the filter's chips count
  the full set, and an old `#catalog?every=1` link opens the same view.
- **Changelog entries are fragments** (`changelog.d/`, `scripts/changelog.py`). A pull request adds
  `changelog.d/<pr-or-slug>.md` instead of editing `CHANGELOG.md`'s `[Unreleased]` section, which conflicted on every
  merge of main; the release assembles the fragments (`python scripts/changelog.py assemble X.Y.Z`) and CI fails a pull
  request that changes `src/` without one. The `[Unreleased]` section as of 2026-10-29 is the first fragment.
- **The console's top bar shows the kit's one account widget** (`console_ui.py` `topBarIslandProps()`, `console.py`
  `renderAccount`). Signed in, the right end of the top bar is the same control as in the other apps: a person icon,
  the account name and a status light. Its menu shows "Signed in as …", the gateway address, Copy user id and
  Disconnect. The console passes `identity: "menu"` and its own `GET /api/gateway/me` body (`connection.me`) to the
  kit island. The "Signed in as" text beside the connection pill is gone. About stays the console's own dialog for
  now, because it carries the update controls (backlog 0976).
- **The vendored kit islands are ui-kit 0.9.6** (AbstractUIC 0.8.5; `console_islands.py`, and the theme provenance in
  `console_themes.py`), regenerated from the released tag. Before this, they were 0.9.4 (backlog 0974).
- **The console's entity Talk panel uses the shared chat composer** (`console.py`, `console_ui.py`).
  The visit message field is now the AbstractUIC `mountChatComposer` island, the same rounded multiline
  composer as the Sandbox and Docs chats, in place of the plain `<textarea>` and Send button. Enter sends,
  Shift+Enter starts a new line, the field stays disabled until a visit is open, a send in flight cannot be
  repeated, a failed send keeps the draft, and a reply that arrives after the visit changed is dropped. The
  console refuses to start with a clear error when the vendored bundle lacks `mountChatComposer`.
- The vendored console islands bundle (`console_islands.py`) now carries `@abstractframework/ui-kit` 0.9.11.
- **Engine installation contract** (ADR 0003, `docs/engines-install.md`: every engine on every OS in one table).
  Engines are installed once per computer under the gateway's service account and shared by every user; no install
  starts a compiler: every native package of AbstractCore's settings is wheels-only (`--only-binary`), an install of a
  setting that includes `llama-cpp-python` names its prebuilt wheel (a Hugging Face install on the OVH server started
  building llama.cpp from source), and llama.cpp no longer falls back to a source build or asks for a compiler or the
  Apple tools: a host without a prebuilt build gets one sentence and no Install button. Ollama on Linux is always its
  release archive under the service account, also when the gateway runs as root (never `curl | sh`); its card no
  longer says "for this account". Updates are atomic: a Python engine whose install or load check fails gets its
  changed packages put back to their previous versions, and Ollama's archive and the macOS apps are unpacked or
  copied beside the installed ones and swapped in.
- **Engines are installed by the gateway's administrator, once per computer** (operator ruling 2026-10-29). Every user
  shares them, so the console's Engines tab and the terminal console's Local providers have no "Allow engine
  installs" switch. An account that is not an admin reads "An administrator installs engines for this computer."
  The refused-install message and the network note name the CLI (`abstractgateway-config set allow_engine_install
  on`) for the gateway's operator.
- **Provider connections: `create_only`, and key checks that never echo the key** (`routes/gateway.py`,
  `provider_endpoint_profiles.py`). `POST /config/provider-endpoint-profiles` takes `create_only: true`: an existing
  id answers 409 `connection_exists` and is left unchanged (decided under the store lock). `POST
  …/discover-models` redacts the submitted key, its 8-character prefix and suffix, and any provider-masked echo
  (`sk-abcd****1234`, as OpenAI's 401 quotes it) from `error` and from a 502 detail, and adds `error_kind` (`auth`,
  `rate_limited`, `unreachable`, `other`, `no_models`) when no model is listed. Tests:
  `tests/test_gateway_cloud_provider_key_check.py`.
- **Console islands re-vendored to ui-kit 0.9.9** (kit PR pending release; re-sync from the released tag before
  merge).
- **A Hugging Face search lists every quant** (operator ruling, 2026-10-29: "this is a Hugging Face search, it should
  show what's available, period"). The Hugging Face tab, and the Hugging Face results beside a catalog search, always
  ask with `extended=true`: every quant of every matching repo, as the Catalog tab does.
- **The model host is the default on macOS and Windows too** (operator ruling 2026-10-29: "BUILD FOR ALL OS ... we must
  be consistent across OS"). `serve` runs the models in the supervised child on Linux, macOS and Windows; `in-process`
  only with `--reload` or when chosen. On a Mac MLX and Metal run in the child (measured with Qwen3.6-27B-4bit and the
  tray running: `kill -9` mid-chat fails the chat in 0.11 s with the sentence, `/api/health` 200 throughout, the child
  back in 0.77 s, warm chats as fast as in-process); the child warms its imports after it reports ready. On Windows the
  child runs without a console window (named-pipe transport); a CI job (`model-host-windows`) runs its life cycle there.
- **The Models page's filters are one compact, aligned bar: the kit's filter bar** (operator design finding
  2026-10-29; abstractuic ui-kit backlog 0074). The first line holds the Catalog / Hugging Face switch, the search
  box and **Fits this computer**; then one row per filter (Quantization, Provider, Capability, Status) with its name
  in a fixed left column and its chips on the right, wrapping under the chips, never under the name. Every chip
  has the same size (no 44 px ovals on phones: the hit area grows invisibly) and its count is small grey text.
  There is no "Every quant" switch on any tab (operator ruling, #79). The setup guide's
  model step shows the same bar. Until an abstractuic release carries the bar, the console serves a verbatim copy
  of the kit's `af-filterbar` CSS and a verbatim port of its markup functions, both pinned by tests against the
  kit.
- **The Models page is a compact library.** Each model is one compact card with its capability icons
  aligned on the right, a visible recommendation badge, the download and fit status inline, and icon actions
  for management; explanations use the kit's accessible tooltips. Builds default to 4-bit, the header
  discloses the available versions, and full models are the default view (adapters and components are typed
  cards, managed from the advanced filters; returning from an adapter link keeps the Downloaded scope). The
  catalogue paints the curated models first and fills in version details afterwards, and concurrent catalogue
  and inventory reads share one request without keeping a stale answer. A two-row toolbar exposes provider
  and capability, a quick Downloaded filter and fit filtering, and machine names and filters stay readable on
  phone-width screens.
- **The memory inspector is a set of compact, topology-aware cards**, and Accounts keeps every action inside
  its responsive row.
- **The console's app cards show the selected illustration set** for Observer, Continuum, Entity, Code, Flow,
  Note and the Assistant.
- The console islands bundle follows AbstractUIC ui-kit 0.9.12: cloud provider cards (status only in the
  badge, model counts on every connected card, compatible endpoint cards last), the docs assistant's
  dictation and read-aloud, and the avatar cue defaults.
- **The tray menu is redesigned** (operator 2026-11-01: "not user friendly, not organised, repetitive";
  `tray/menu_v2.py`, docs/tray.md). It reads top to bottom in the order a person thinks: a header — on macOS a
  native row (`tray/header_mac.py`, `tray/logo.py`): the AbstractFramework logo, the name, what the machine is doing
  in words (`2 conversations running · 1 needs you · 1 model loaded`) and a switch that is ON while conversations run
  and OFF while the gateway is paused (the gateway-wide pause); Windows and Linux, whose menus cannot hold a
  control, show the name (Linux with the logo beside it, `tray/header_gtk.py`), the subtitle and a `☑ Running` check
  row that is the same switch; there is no Pause row anywhere —,
  the meters as percentages, the two doors (**Open Console**, **Open Assistant** promoted
  from Apps ▸), **Needs you** — every approval or question as its own top-level row with Show and approve… / Deny /
  Open in Observer (at most three, then one line for the rest) —, then **Conversations ▸** (Running, Need attention, Recent), **Automations ▸** (Active, Paused, the Observer
  page — automations are standing orders, not conversations), **Models ▸** (memory first: the full meters, one
  **Eject X (size, engine)…** row per loaded model, **Eject All — frees N…**, then Load a Model, the Activity window
  and the Resources tab), **Apps ▸**,
  **Connect ▸** (Addresses ▸ and Network ▸ merged: where it answers now, the addresses to copy, who can reach it,
  the restart that applies it), **Settings ▸** (Start at login, Warn when memory is almost full, Classic menu),
  **Help ▸** (links, Copy Console Link, Check for Updates… while no update is known, About), and the lifecycle rows
  (an update's state while one applies, Restart…, Quit AbstractGateway…). The product name is on
  the header and on Quit only. Same `Node` model, same action tuples and handlers as before: every classic action is still
  produced (`tests/test_gateway_tray_menu_v2.py`), `flat_menu` applies, nothing is dropped.
- **The classic menu is kept whole for a roll-back** (`menu_model.py`, untouched): **Settings ▸ Classic menu**
  (remembered in `<data_dir>/tray/prefs.json` `menu_style`; the classic menu's **Help ▸ New menu** is the way back),
  or `abstractgateway serve --tray-menu classic|v2` for one run (the flag wins over the preference).
- **The engine installer's llama.cpp is 0.3.36 on Linux and Windows** (it knows spark2_5), and on an NVIDIA host it
  installs the CUDA build matching PyTorch's CUDA (cu125 for CUDA 12, cu130 for CUDA 13; `--reinstall-package` so a
  CPU build of the same version is replaced) instead of the CPU wheel, which dropped GPU offload. Apple Silicon
  stays on 0.3.28: the 0.3.36 Metal wheel fails its zip CRC (`lib/cmake/ggml/ggml-config.cmake`), like 0.3.32-0.3.35.
- **A spoken question's recording is voice transport, not an attachment** (ADR 0047). An upload under the
  reserved `voice/dictation/` client path is tagged `purpose: voice_dictation` and `artifact_space: voice`.
  The session artifacts listings hide every voice transport kind (read-aloud audio and dictation) unless
  `include_voice=true`, matching AbstractRuntime's history bundle rule.

### Fixed

- **Read receipts on a fresh data folder never fail with "database is locked"** (`session_reads.py`). Concurrent
  first `POST /api/gateway/me/session-reads` calls raced to switch the new receipt database to WAL, which SQLite
  does not wait for; the switch now happens once per process under a lock.
- **A stop signal stops the gateway in under a second, even with live streams open** (`shutdown_drain.py`). One
  open stream (the console's `/me/events/stream`, a run's ledger stream, the tray's polling) held a SIGTERM for the
  whole graceful-shutdown timeout (120 s), so supervisors and people killed the gateway first. Now the moment the
  signal arrives every GET request sees its client leave (streams end; clients reconnect with their cursor),
  requests in flight get 10 s (`ABSTRACTGATEWAY_GRACEFUL_SHUTDOWN_S`, was 120), and
  a SIGTERM exits 0 instead of 143. Measured: a real `serve` with a live stream exits 0 in 0.2-0.4 s (before:
  120.7 s); `tests/test_gateway_sigterm_bounded_shutdown.py`.
- **The setup guide recommends a text engine that is installed** (backlog 0958). On a headless Linux server
  AbstractCore's portable text pick is LM Studio, a desktop app that is not installed there, while llama.cpp is: the
  guide recommended a model nothing could run and the fresh-install defaults pointed `input.text` at it. When the
  pick's engine is not installed (AbstractCore's engine inventory) and llama.cpp is, the guide, "Use recommended" and
  an untouched fresh-install text route use a GGUF build that fits this computer through llama.cpp (the pick's own
  family when one fits; on the OVH 16 GB server: Qwen3 8B, Q4_K_M), and the card says why ("instead of LM Studio,
  which is not installed here"). Wherever the pick's engine is installed, nothing changes.
- **The mailbox form's outgoing server defaults to port 465 with SSL** (993 for incoming) when discovery finds
  nothing, and switching Security to STARTTLS moves a standard port to 587 (143), never a port typed by hand.
- **A gateway that fails to start now exits non-zero**: the exit belt kept exiting 0 when a non-daemon thread was
  alive, so a port-in-use start under systemd (`Restart=on-failure`) was never retried (OVH 2026-10-28). The off-loop
  pools are stopped before the belt, and the belt exits with the pending code (3 for uvicorn's startup failure).
- **The bootstrap admin token is no longer printed into a service log** (systemd's journal, a launchd agent's log):
  a loopback gateway under a service manager names the token file only. systemd is recognised when fd 2 IS the
  `JOURNAL_STREAM` (its `device:inode`), so a unit's child whose stderr goes elsewhere (a CI job, a shell started
  from a unit) still prints the token.
- **A voice can be the default only once its model is downloaded** (operator ruling 2026-10-29; backlog 0955
  closed as rejected and replaced by this rule).
  - Setting the default voice to a local model whose weights are not on disk is refused when it is chosen: 409
    with the sentence ("The voice model supertonic-3 (401 MB) is not downloaded on this computer yet, so it cannot
    be the default voice…") as a plain `detail`, and the download action under `error`.
  - The console's capability dialog shows that sentence with a **Download (401 MB)** button. Nothing downloads
    before the click.
  - Synthesis never checks, and the voice lists already offer only downloaded voices.
- **Saving an automation that now runs a waiting run's tools continues that run, from any client** (operator QA
  2026-10-29). The operator set a waiting automation to "Run without asking" in the web console and saved; the run
  stayed "waiting for you".
  - When an `automation.revise` is applied, the gateway answers "approved" every tool-approval wait of that
    automation's runs whose every tool the revised definition now grants (`automation_wait_resolver.py`). It does
    this through the same durable `resume` command a person's answer uses, with the saver's id as the command's
    client.
  - The runtime's own grant functions decide what is granted, so message-sending tools are never auto-approved this
    way.
  - A wait still partly blocked stays; `still_asks` names its tools.
  - Only the automation's owner answers its waits this way; a revision by someone else (an admin acting in another
    owner's plane) leaves them.
- **A gateway lists only its own apps** (operator P0, 2026-10-29). A second gateway on the same machine (port
  8443 next to 8080) listed the other gateway's running apps as "Started outside the gateway" and opened them,
  so the app asked to sign in to the OTHER gateway with a token ("Invalid Gateway user token"). An app found on a
  usual port is now left out when its page names another gateway (`gateway_url`) or its command line runs another
  data dir's app support; this gateway starts its own copy on a free port and opens it signed in (the one-time
  hand-over). Apps of the dev stack that name no gateway are listed as before.
- **`service enable` says when the service will stop at logout** (backlog 0957). On a Linux server with lingering
  off (the default), a systemd user unit stops when the last SSH session ends and never starts at boot, yet
  `abstractgateway service enable` answered only "start at login [on]". `service install`, `service enable` and
  `service status`, and the consoles' Start at login switch, now add one line when `loginctl show-user <user> -p
  Linger` says `no`: "On a server, this service stops when you log out and does not start at boot until you run once:
  sudo loginctl enable-linger <user>". The start-at-login status carries `linger: true|false|null`. The old hint,
  printed whatever the state, is gone.
- **The Models page says what a model's "cache" is and who keeps it in memory.** A GGUF row reads
  "~5.4 GiB + ~2.0 GiB KV" with the loaded context in the Context column and, in the tooltip, that
  the KV cache was allocated for that context when the model loaded (an estimate from the file;
  it does not grow with use), then the session prompt caches. It used to read "+ 8.3 GiB cache"
  with no context on a freshly restarted server (AbstractCore over-counted hybrid models' KV).
  Rows carry `kv_cache_bytes`, `kv_cache_estimated` and `held_by`; the residency cell names the
  holders in words ("held by the runtime of account default/bob (loaded)"), and every account's
  runtime client is labelled so ("kept in memory: ... still in use by runtime client
  70a5b844f350" is gone, ADR 0043). Needs AbstractRuntime with `residency_owner_label` /
  `held_by` and AbstractCore 2.31.1 for the KV figures; older ones show what they report.
- **The Models page names a GPU's memory and the computer's memory separately** (operator QA 2026-10-28, item e). A
  server with a 16 GB GPU and 26 GB of RAM read "28.7 GB memory · models up to 16.1 GB". It now reads "Quadro RTX 5000
  · 16.1 GB VRAM · 28.7 GB RAM". The model ceiling is shown only when it differs from the VRAM; unified memory is one
  figure, as before.
- **Every quant in the console's Models catalog** (batch item b; operator ruling 2026-10-29: no switch). The catalog
  always asks for each row's whole quant set: `GET /api/gateway/models/catalog?hub=true&extended=true`, AbstractCore
  0865. The extra quants (UD-IQ1_S to BF16) are listed as rows of the same cards, each with its size, fit and
  **Download**. The quantization filter's **All** shows them all, and 4-bit, 8-bit and Other filter them. On an
  AbstractRuntime without the passthrough, the answer is a 501 that says so.
- **A text model outside the catalog can be the default** (operator QA 2026-10-28, item c). A downloaded model under
  **Not in the catalog** had only the delete button. It now offers **Use as default** when the engine says it
  generates text (AbstractCore 0866 reads a GGUF's own header). A TTS, image or embedding model does not offer it.
- **mflux and MLX images & video are never offered off a Mac** (operator QA 2026-10-28, item d). The capability
  editor's provider list (`GET /api/gateway/vision/provider_models?providers_only=true`) offered both on the Linux
  server. The prune applied only to the `abstractvision.local` answer, and the providers-only answer comes from the
  runtime's local catalog (`abstractruntime.discovery`); its `details` named them too. Every local answer is pruned
  now, `details` and `image_providers` included. An answer from a remote Core (`base_url`) is kept, since that host
  may be a Mac.
- **A route on an engine that is not installed says so** (0958, OVH 8443 2026-10-29). A Text route on an LM Studio or
  Ollama that this computer has not installed showed a green "configured", and every chat failed ("Circuit breaker
  open for LMStudioProvider"). `GET /config/capability-defaults` now stamps such a route with `engine_missing`
  {engine, name, reason, engine_row}, the shape AbstractCore uses for in-process engines. The grid shows "engine
  missing" with the Providers tab's Install.
- **AbstractRuntime floor 0.15.3; 0.15.2 is excluded** (backlog 0965). `pyproject.toml` (base, `[apple]`, `[gpu]`) and
  `live_deltas.ABSTRACTRUNTIME_FLOOR` move to 0.15.3. 0.15.2 has the same API but its index-build replay moved the run
  store's change token on every boot, so the mail collector's change-driven pass reloaded every finished run (the
  test `test_400_finished_runs_a_change_to_one_loads_exactly_one` was red on main). The API probes cannot tell the
  two apart, so the floor check now also refuses by version, naming the installed and required versions; a source
  checkout without metadata is not refused. Fixed in AbstractRuntime 0.15.3 (lpalbou/AbstractRuntime#21, released
  2026-10-29).
- **Route authorization contract covers AbstractNote's 14 write routes.** With `abstractnote` installed (every
  install profile; the operator's instances) the gateway mounts `abstractnote.gateway.router` under
  `/api/gateway/note`, and `tests/test_gateway_route_authorization_contract.py` failed on main: 14 write routes
  with no authorization decision. All 14 are now recorded user-level (every handler resolves the caller's principal
  and plane and acts on that plane's own notebook); the two plane-wide routes (`PUT /settings`,
  `POST /processor/ensure`) get their shared-plane gate in abstractnote's handler (AbstractNote backlog 0040), not
  an admin row here. No runtime behaviour changed. Gateway CI does not install abstractnote, so the contract was
  green there and red on every real install; security incident note in docs/security.md; planned 0972.
- **Two timing-dependent tests no longer flake** (tests only; gateway main's integration run on 5efc2bf6).
  - `test_hourly_limit_names_the_numbers_and_the_reset_time_then_queues_behind` reads each answer's reset time from that
    answer's own `limit.resets_at`. The second and third clicks can fall either side of a minute (07:24 vs 07:25).
  - `test_idle_poll_is_stat_only` counts only opens of this store's own files (its tmp folder). `Path.open` is patched
    for the whole process, and a runner left by an earlier test reads its `runner.takeover` on a timer. Neither that
    file nor that read belongs to the tail.
  - Both stay live: opening the ledger is counted (checked in the test), and a tail that opens the file on an idle
    poll fails it (mutation-checked).
- **`abstractgateway service uninstall` waits for the whole gateway process tree** (backlog 0934). It captures the
  gateway's processes before launchd or systemd stops the serve process: the recorded serve and app pids, this
  data folder's app watcher, and every descendant, including the children started in their own session (entity
  loops, model downloads, managed processes, apps, the tray). It waits up to 20 s for them to exit, then sends
  SIGTERM, then SIGKILL, and says what it stopped. It fails, naming the process, when one survives. On Linux
  XDG autostart, where no service manager stops the gateway, it stops the gateway itself. `--dry-run` shows the
  step, and `service disable` still stops nothing. On Linux the processes are read from procfs (whole command
  lines); elsewhere `ps -ww`, never cut to the terminal width.
- **CI covers the seam routes** (backlog 0972). Gateway CI installs every package a seam mounts (today
  `abstractnote>=0.2.0`), so the route authorization contract walks AbstractNote's routes on every run;
  `tests/test_gateway_seams_mounted.py` fails when a seam package drops out of the CI install. Tests keep their gateways
  as on an install without the seam's workflows unless marked `note_workflows` (the workflows' LLM nodes made every
  test gateway warm a default model), and a developer's `*_API_KEY` variables never reach a test.
- **A GGUF this computer's llama.cpp cannot load is never offered for download or as the default** (backlog 0973,
  AbstractCore 0867/0868). The catalog card shows a greyed **Download** or **Use as default**, with the reason as
  its tooltip ("This computer's llama.cpp (llama-cpp-python 0.3.16) cannot load the spark2_5 architecture. Update
  llama-cpp-python, or choose another model."). The same applies to a downloaded model outside the catalog. The flag
  comes from the catalog artifact (the Hub's architecture) or from the downloaded row.
- Preserve the assistant’s explicitly bound public explanation through entity conversation
  permission requests, narrowing it to the actual permitted batch. No permission policy changes.
- **Hugging Face results list every quant** (OVH 8443, 2026-10-29). The console asked Hugging Face without
  `extended=true`, so the exact repo `unsloth/Qwen3.8-27B-GGUF` showed 2 of its 24 quants. Every hub search now asks
  with `extended=true`.
- **TypeSafe (Jev) and System One connections save** (Providers → Connect). The key check passed, then Save
  answered "Not saved: Unsupported provider family 'typesafe'": the root store is AbstractCore's
  `provider_profiles`, whose validator kept its own list of eight families. AbstractCore now derives the
  accepted families from its provider registry (every provider reached over HTTP), so a `typesafe` connection
  (key, no base URL) and a `systemone` one (base URL, key optional) are created, listed as connected, edited
  (PUT) and removed (DELETE) like the others, and `endpoint:<id>` routes them with the stored key and URL. A
  bogus family is still refused, naming the accepted ones. Needs the AbstractCore release with
  `ProviderRegistry.endpoint_provider_families`. Tests: `tests/test_gateway_provider_endpoint_profiles.py`
  (typesafe and systemone create/update/delete, families follow the registry).
- **The Default models step opens in Simple mode at once** (operator, 2026-10-29). The step first drew the older layout
  ("Checking the recommended starter models…", "Or choose any model that fits this computer", the catalog search) and
  switched to Simple mode a few seconds later. It now paints Simple mode first: a skeleton of the hero and the capability
  badges ("Reading what this computer can run…", each badge "Checking…") until the recommendations load. The Simple /
  Advanced switch moves onto the step's header line, right of the title, so the content starts higher. On a phone it
  sits under the title.
- **A gateway-side generation uses the model the runtime already holds** (R2 of the 2026-10-29 residency audit). The
  sandbox, a run summary and entity chat each built a client of their own per request, and each loaded its own copy
  of the weights: on a Mac with MLX, one warm-up, one chat and four concurrent sandbox calls left seven instances of
  the model in the model host child. They now borrow the principal's runtime pool for the call (`_provider` and
  `_model` per call, with only a `base_url`/`api_key` that differ from the pool's own), so the child holds one
  instance however many requests run at once. A host without a runtime pool builds its own client as before. In
  `--model-host process` mode the gateway's embeddings client is built in the child too, so no model loads in the
  gateway process. The gateway and runtime add no lock: concurrency on one weights object stays with Core.
  `tests/test_model_host_real_model_e2e.py` (opt-in, `ABSTRACT_E2E_MODEL_HOST_REAL_MODEL=<provider>:<model>`) boots
  a real gateway on a cached model, runs a chat and N concurrent requests, kills the child, chats again, and asserts
  one build of the model per child and one weights holder in `/api/gateway/models/loaded` at each phase.
- **The guided choice offers only models this computer can run** (OVH 8443, 2026-10-29). The setup guide's "Other
  models that fit" listed Ollama models on a server without Ollama, and picking one would set a route that cannot
  answer. The list now keeps only models whose engine is installed here (the engine inventory, the 0958 rule; a GGUF
  runs on llama.cpp). While the inventory loads it says "Checking the engines on this computer…". Each row names its
  engine readably ("llama.cpp", "Ollama"), never "HuggingFace (huggingface)".
- "Update llama.cpp" never leaves the engine broken. The new wheel is downloaded into a staging folder and loaded there first (version, GPU offload, `libggml-cuda` on a CUDA build). Only a wheel that passes replaces the installed one, and it replaces llama.cpp alone (`--no-deps`). If the installed copy then fails the same check, the previous version is put back. An update never builds from source and never asks for a compiler. A refused or failed update keeps the card Ready and shows why in one sentence (before, the OVH server showed "Needs a prerequisite ... a C/C++ compiler" over a working engine).
- Engine install texts say "for this computer", because the gateway's service account serves every user. "For this account" is gone from the Ollama notes, the macOS location choice and the administrator reasons.
- "Update llama.cpp" on a Linux NVIDIA server now installs the CUDA wheel (the engine installer detects the GPU with `nvidia-smi -L`, as the root installer does) and updates llama.cpp alone (`--no-deps`), instead of re-resolving AbstractCore's gpu setting, which built stable-diffusion-cpp-python from source and failed without a C compiler.
- A CUDA llama.cpp wheel that installs but carries no libggml-cuda library or reports no GPU offload now fails the job with a readable sentence (before, it was only a warning in the log, and the CPU build stayed in place silently).
- **After a model host restart the next chat answers** (pass three on the OVH box, 2026-10-29). The restarted child
  rebuilt every client it had held: gateway-side clients (a run summary, the sandbox, entity chat) loaded the model as
  instances of their own, and the runtime's pool was rebuilt with its boot-time default and then switched, asking for
  a second copy of the 9B model that the residency failsafe refused ("needs 7.5 GB but only 5.8 GB free"); chat
  failed after every restart until someone unloaded. Now only the runtimes' pool clients are rebuilt at once, with
  their current default as their identity (the switch is not replayed), and a gateway-side client is rebuilt by its
  next call, after the pool holds the model. `tests/test_model_host_restart_chat_e2e.py` boots a real gateway, sets
  the default, chats, kills the child, chats again, and checks the new child built the model no more often than the
  first and nothing else.
- **Resources reports unified memory only with evidence.** An MPS backend counts as unified memory only when
  the same host reports Apple Silicon hardware; otherwise its device counter is shown as "GPU memory" with an
  unreported topology.
- Native model-host readiness and structured run calls work independently of
  optional HTTP listeners. Request-encoding failures are nonretryable and carry
  run/step correlation where available.
- Optional listener shutdown failures remain visible, and unchanged listener
  status is not repeatedly written to disk.
- **Updating llama.cpp never replaces a GPU build by the CPU wheel, nor llama.cpp under a loaded model.** On an
  NVIDIA host the CUDA build comes from PyTorch's CUDA or, failing that, from the installed llama.cpp's own CUDA
  runtime; when neither has one the update is refused with the sentence ("This computer has an NVIDIA GPU, but
  neither the gateway's PyTorch nor its llama.cpp has a CUDA build ..."). `POST /engines/llamacpp/install` refuses
  with "Unload <model> first: llama.cpp cannot be updated while it holds a model." while a GGUF is resident
  (in-process or in the model host child). After the update the model host child is restarted so the new llama.cpp
  takes effect, and the result says so.

## [0.18.0] - 2026-10-28

Not published to PyPI: these changes ship in [0.19.0].

A fresh install can be set up from a browser on any machine: first-run onboarding with an admin
password, and password sign-in next to tokens. New routes, additive fields; no route removed, no
dependency change. See [first-run.md](docs/first-run.md#1b-set-up-your-gateway-the-admin-password) and
[security.md](docs/security.md#sign-in-passwords-tokens-and-the-first-run-window).

### Added

- **"Set up your gateway"** (first-run onboarding). A fresh data folder is *unclaimed*: the console shows,
  instead of the sign-in form, a form to choose the admin's display name and password and give the six-word
  **setup code** (always: a proxy that adds no forwarding headers is indistinguishable from a local browser; the
  person at the machine keeps the no-code one-time link). Submitting sets the password, signs
  in and opens the setup guide. Before, a fresh server reached through a proxy or Tailscale Funnel showed
  "Use the token your gateway admin gave you" and refused the one-time link ("loopback, not through a
  proxy"): there was no way in without SSH. `GET|POST /api/gateway/session/onboarding` (public, browser only,
  5 refused codes per address and 20 per gateway per 15 minutes, every claim logged with the client address).
  Any admin sign-in, or an admin creating an account, closes the window for good and deletes pending one-time
  links; a data folder that was not fresh when 0.18.0 first ran (accounts, or a shared-token deployment) is never
  unclaimed.
- **The setup code** (`<data dir>/auth/onboarding.json`, 0600): `abstractgateway claim --code` prints it;
  `abstractgateway service install` and `service enable` print it in their summary; `serve` says where to get
  it (the code itself stays out of service logs).
- **Password sign-in.** `POST /api/gateway/session/login` takes `{user_id, password}` as well as
  `{user_id, token}` (exactly one); `user_id` may also be the account's display name. scrypt hashes on the
  account record; decaying attempt limits per address (10 / 15 min; IPv6 per /64), per account from one address
  (5 in a row, 30 s doubling to 15 min) and per account from all addresses (every 20 / 15 min: 15 min doubling to
  24 h, addresses that signed the account in before are not held); the token keeps working. The console's sign-in form asks for the password first; **Sign in with a
  token instead** switches to the token.
- **Setting passwords.** `PUT /api/gateway/me/password` (anyone, the current password once one is set),
  `PUT|DELETE /api/gateway/admin/accounts/{id}/password` (admins), and an optional `password` on
  `POST /api/gateway/admin/users`. In the console: a **Password** field in **Create user**, and a key button on
  each account row. Setting, changing or removing a password signs the account's other browsers out at once.
- Account rows (`GET /admin/accounts`, `/me/accounts`) carry `password_set`, `display_name` and
  `actions.password`; `GET /me` carries `account {display_name, password_set}`; user records' `public_dict`
  carries `password_set` and `display_name`. Activity: "Signed in · With a password.", "Password changed".

- **First-run guide: "Default models", Simple and Advanced** (root backlog 1069). Simple (the default): one
  **Use recommended** (AbstractCore's picks where you have not chosen your own, the downloads with a progress row
  each), then the capabilities as coloured badges grouped Input (Text, Image, Voice, Video, Files) and Output (Text,
  Image, Video, Voice, Music, 3D, Embeddings, Rankers), each with its state in readable names; a badge opens a guided
  choice (the recommendation first, other models that fit, all engines, and an API key for text). Advanced: one row
  per capability with engine and model ids. A model set here clears the route's old server address and reasoning
  effort; an API key is checked before it is stored and never replaces an existing connection. The picks stay
  AbstractCore's; first-run.md has the rule per memory band, today's and the operator's target (root backlog 1072).

### Changed

- **First-run guide: Apps after a model.** The Apps step proposes apps only once a default text model exists;
  until then it says **Choose a default text model first** with a button back to the model step.
- **LM Studio on Linux checks `libatomic1` first** (operator QA on a fresh Ubuntu server, where LM Studio's
  installer failed half-way): the plan says so, and the job stops in *needs tools* with
  `sudo apt-get install -y libatomic1` before the vendor script runs; **re-check** continues.
- Sign-in copy: "Forgot your password? Email me a sign-in code"; "Back to sign-in".

## [0.17.2] - 2026-10-28

Fixes from the fresh-Linux release test (backlog 0961). No route removed, no dependency change.

### Fixed

- **Apps install the release's versions** (`apps_manager.py`). The console's **Install** (and `abstractgateway
  apps install <id>` / `POST /apps/{id}/install` without a version) installed npm's newest (Flow 0.12.0) while the
  AbstractFramework release the gateway was installed as pins Flow 0.11.0. A fresh install now installs the release's
  pin: the installer records the release in `<data dir>/bootstrap.env` (`FRAMEWORK_VERSION`), and that release's
  `install-manifest.json` (`npm_apps`, read at the framework tag `v<release>`) names each app's version. A newer
  published version is shown as **Update to x.y.z** and installed only when someone chooses it. When the release's
  pins cannot be read the install fails with that reason instead of installing the newest; a gateway not installed
  as a release installs the newest, as before. `GET /apps` adds `release {framework_version, apps, manifest_url,
  error}` and each row's `release_version`. See [apps.md](docs/apps.md#updates).
- **`abstractgateway network status` no longer says "user auth off"** on a gateway that turned user auth on
  itself (`serve` on a loopback address with nothing configured): the run record is written before that switch, so
  its posture read "nothing configured". A record with no explicit auth posture on a loopback address now reads as
  user auth on, matching the 401 every token-less call gets.
- **The llama.cpp engine card** said "CPU on Linux" on a machine where the installer put the CUDA build in; it now
  names the Linux CUDA build (gpu setting, NVIDIA GPU) and the CPU build otherwise.

## [0.17.1] - 2026-10-28

Console: ui-kit islands 0.9.1 -> 0.9.4 (backlog 0956), and a truthful "why nothing rang" for a run whose On Flow End
wrote `notify: null`. No route, schema or dependency change.

### Changed

- **Console islands resynced from the released kit** (`console_islands.py`: `@abstractframework/ui-kit` 0.9.4 and
  `@abstractframework/panel-chat` 0.6.2, AbstractUIC 0.8.2, tag `v0.8.2`; was ui-kit 0.9.1). What the console shows
  differently: the voice picker (`mountVoiceSettings`: the capability editor's `output.voice` and the entity tab) lists
  each Qwen3-TTS preset voice once instead of once per model. The bundle also carries the kit's Create-a-voice styling,
  tool approval card and duration-format polish, but the console does not render those surfaces today (its voice
  pickers pass no `creation` / `voiceLibrary`, its Sandbox chat has no approval card or tool rows and formats its own
  duration chip). `console_themes.py` records the new `theme.css` hash (the 21 theme blocks are unchanged).

### Fixed

- **`GET /api/gateway/runs/{run_id}/after` no longer says "empty title" when Notify me never ran** (`run_after.py`, backlog 0956). An unwired
  On Flow End `notify` pin writes `notify: null`; the run's `quiet_reason` was `empty title` (shown as "Nothing to
  notify: the title was empty") although no notification was ever decided. `empty title` is now reported only when
  `notify` is an object with a blank title; a null or absent `notify` is `no notify` (the run reached no Notify me
  step). Found on the operator's email-triage flow; `tests/test_run_after.py` covers both shapes.

## [0.17.0] - 2026-10-28

Memory graph routes over AbstractRuntime 0.15.0's memory facade (backlog 0948). Requires **AbstractRuntime 0.15.0**
and **AbstractMemory 0.4.0** (`abstractmemory.graph`).

Upgrade notes (one way):

- AbstractMemory 0.4.0 re-encodes a SQLite home's vectors on first write; a 0.3.x reader then finds no vectors (zero
  semantic hits, no error). Every process sharing a plane moves to AbstractMemory 0.4.0 together (the `<0.4` cap of
  0.16.0 is lifted here).
- `/kg/query` is now owner-scoped for non-admins (see below): a client that read another principal's `owner_id` or
  `all_owners` on a shared plane now gets 403 `owner_forbidden`.

### Added

- **Memory graph routes** (backlog 0948, memory transition S5): `POST /api/gateway/memory/query`, `GET /api/gateway/memory/{memory_id}/history`, `GET /api/gateway/memory/{memory_id}/sources?transitive=`, `POST /api/gateway/memory/sources/reconstruct` (`{"ref": SourceRef}` -> `ok` / `source_gone` / `unsupported`, 422 for a malformed ref) and `GET /api/gateway/memory/derived?ref_key=step:<run_id>%23<seq>`, read through AbstractRuntime's memory facade from the plane's memory home (`memory_store.resolve_memory_home`: the KG file with the `sqlite` backend, else `<plane>/abstractmemory/memory.sqlite3`). Strict ownership (operator decision 5; `memory_access.caller_owner_ids`, shared with `/kg/query`): an admin reads every owner; anyone else reads only its own runs (the host-stamped `_meta.origin.actor`), its sessions (one of their runs is its own), the entities it created (manifest `created_by`, delegation to the creator) and its own plane's global owner (planes are per account); a foreign `owner_id` and `all_owners` are admin-only, 403 `owner_forbidden` otherwise (the message never names the other owner): `sources?transitive=` walks only through the caller's own memories, `history` hides another owner's ids, `sources/reconstruct` serves only a ref one of the caller's memories names; every list bounded (`limit` <= 500, `truncated`, `withheld`), a `run` source bounded by `limit` (<= 1000). The plane is not a sharing scope. **Two stores until decision 2:** with the default `lancedb` backend `/memory/*` reads `<plane>/abstractmemory/memory.sqlite3`, which nothing in the gateway writes yet (MEMORY_REVISE gets the LanceDB store and fails naming AbstractMemory 0057), while `/kg/query` reads LanceDB; with `sqlite` they are one file, and the bundle host now hands MEMORY_REVISE the store's journal (closures journaled), the plane's `runtime_id` (stamped on every ref, checked on reconstruction) and its artifact store. See [api.md](docs/api.md#memory-graph).
- **AbstractMemory through the runtime facade** (ADR 0001): `tests/test_gateway_import_boundary.py` now fails on a direct `abstractmemory` import outside an exact burn-down list, and on a stale entry. The 34 direct imports (8 files) are down to 0 and the list is empty: the KG store classes (`memory_store.py`), `TripleQuery` (`/kg/query`, entity replay, entities), the entity wake reads (`open_questions`/`open_problems`/`open_ideas`) and every other entity-side name come from `abstractruntime.integrations.abstractmemory.memory_facade`. `EntityHome.wake_reasons` no longer degrades a missing read to a `#FALLBACK` warning: the runtime floor carries all three.
- The SSE ledger stream's JSONL byte tail gives every record `seq` (its 1-based position) when the runtime's ledger does (AbstractRuntime 0.15.0 `list()`), so the stream stays equal to the replay.
- A runtime without the memory facade is reported as such: the memory store reason names `abstractruntime>=0.15.0` instead of "AbstractMemory is not available".
- `/memory/*` opens the plane's memory home once per service (`memory_store.PlaneMemoryHome`, closed at shutdown) instead of per request: a read no longer waits for, or fails behind, another writer's lock on the home.
- **`/kg/query` applies the ownership rule** (operator decision 5): it used to let any principal of a plane read any `owner_id` there and `all_owners`. A non-admin now reads only its own owners (its runs, its sessions, the entities it created, its plane's global owner); a foreign `owner_id`, `all_owners`, or a `run_id`/`session_id` that is not the caller's is 403 `owner_forbidden`; `scope=all` keeps the caller's own owners only.
- `/discovery/capabilities` `contracts.common.memory.path` names the caller's plane store (it named the root data folder's to every account); `kg/query`'s session/global owner ids are `memory_store.session_memory_owner_id` / `global_memory_owner_id`, pinned equal to the runtime's `resolve_scope_owner_id` by a test.
- Requires **AbstractRuntime 0.15.0** (the memory facade, `LedgerStore.get_record`; 0.14.0 has neither) and **AbstractMemory 0.4.0** (`abstractmemory.graph`): `pyproject.toml` floors raised.

## [0.16.0] - 2026-10-28

Upgrade notes (one way):

- AbstractRuntime 0.14.0 writes `seq` on every hash-chained JSONL ledger line. A `verify_ledger_chain` from an
  older AbstractRuntime reports those lines as tampered: upgrade every writer and verifier of a ledger together.
- Timing budgets in the test suite are reports, not failures, unless `ABSTRACTGATEWAY_TIMING_STRICT=1`
  (CONTRIBUTING.md); CI keeps structural checks (off-loop, time to first audio) instead of wall-clock budgets.

### Added

- **Replay view** (backlog 0947; framework root 0993; AbstractRuntime 0854 and ADR 0010). There
  are two new routes. `GET /api/gateway/runs/{run_id}/view` returns the whole view of a run tree:
  its status, the interaction to answer (a delegated child's approval included), messages with
  provenance, one activity per node execution, artifacts, usage, the workflow (bundle, version,
  entrypoint) and the cursor. It has an ETag set to the cursor token, answers 304 on
  `If-None-Match`, and takes `?at=<token>` for the view as the ledger stood at that point.
  `GET /api/gateway/runs/{run_id}/view/stream` is SSE: one `view`, then a `delta` per fold, with
  `Last-Event-ID` resume and `done`.
  - The view is computed by AbstractRuntime's reducer and served from one cached fold per run
    tree. Each record is folded once and fanned out to every subscriber.
  - Streams wake on the ledger append and never re-parse on a timer. A read that changes nothing
    sends no delta.
  - Authorization follows `GET /runs/{id}`, and the principal isolation matrix covers the new
    routes.
  - `/view/stream` counts in the SSE concurrency pool.
  - Docs: api.md "Replay view", architecture.md.
  - Benchmark: `scripts/bench_replay_view.py`.

- **Session tool policy** (backlog 0946): `GET`/`PUT`/`POST`/`DELETE /api/gateway/sessions/{session_id}/tool-policy`, a conversation's standing "approve / deny without asking" (`approve: {tools, kinds, all, max_risk_rank}`, `deny: {tools, kinds}`, `ask`), stored per account beside the run store (`<data dir>/session_tool_policy.sqlite3`) and read by the runtime before any approval wait: an approved call runs with no wait and no interaction in any app, a denied call is refused with no wait, and each decision is an `abstract.tool_policy_decision` ledger record (who set the policy, when, which selector matched). The gateway clamps: approve selectors expand to the tools `GET /discovery/tools` serves the caller as enabled; the rest is listed in `clamped`. Every runtime the host builds gets the store (`hosts/bundle_host.py`); `capabilities.session_tool_policy` on `GET /discovery/capabilities`; a runtime without it is refused at host build. Fixes the approval gate that flashed in every app when a person had approved all tools or a kind of tool (the client answered the wait after it arrived). Requires AbstractRuntime 0.14.0 (the session tool policy, its backlog 0853). Docs: [api.md](docs/api.md#session-tool-policy-approve-or-deny-for-the-whole-conversation). Tests: tests/test_session_tool_policy_routes.py.

- **Voice library** (`routes/voice_library.py`): `GET /api/gateway/voice/languages` (the languages each voice engine accepts), `GET /api/gateway/voice/clones` (cloned voices, designed and built-in included, `?language=` keeps the ones that speak it), `GET /api/gateway/voice/clones/{voice_id}`, `GET /api/gateway/voice/compatibility` (which engine supports `speed`, `one_shot`, design… and how), and `POST /api/gateway/voice/clones` (a voice from a recording), `PATCH` / `DELETE /api/gateway/voice/clones/{voice_id}` (rename, replace the transcript, delete) and `POST /api/gateway/voice/design` (a voice from a written description). Through AbstractRuntime's voice library facade, locally or on the configured AbstractCore server. See [api.md](docs/api.md#voice-library).

- **Personal voices per account** (backlog 0942): with user accounts on and local voice engines, each account keeps the voices it clones or designs in its own store (`<plane>/voices`), in front of the shared library (the built-in voices and every voice the administrator creates; the administrator's plane is the library). An account creates, renames and deletes its own voices; library voices are read-only to it. Where every account shares one store (single-user mode, an AbstractCore server doing the voice work), voice changes stay admin-only (403). `language` on `POST /api/gateway/voice/clones`; `POST /api/gateway/voice/clones/{voice_id}/deploy` (administrators) shares a voice with every account. A reference recording may be up to 25 MB (the security layer's 10 MB write cap does not apply to it). Requires AbstractRuntime 0.13.0; personal stores need AbstractVoice 0.19.0.

- `GET /api/gateway/voice/voices?language=` filters the voice catalog by language (native speakers first); `compact=true` keeps `tts_languages_by_provider`.

- `GET /api/gateway/vision/provider_models?provider=endpoint:<id>` also reads that endpoint's own catalog: a model it says makes images is listed whatever its name, one it says does not is left out, the others are decided by name as before; an endpoint that does not exist or is disabled answers 404 instead of an empty list. A model id with an organisation prefix (`black-forest-labs/FLUX.1-schnell`) is kept whole; only a routing prefix naming the provider family is dropped.

- `POST /api/gateway/runs/{run_id}/voice/tts` takes `one_shot` (the whole text as one take with one voice); the streamed route refuses it with 422.

- **Console, Multimodal → Edit multimodal capability, `output.voice`** (backlog 0949, root 1055): the dialog uses the kit's voice picker (abstractuic islands `mountVoiceSettings`, ui-kit 0.9.1 vendored), the one the entity tab and the apps render: voices by name (cloned voices no longer show as raw ids), grouped Your voices / Engine voices / Shared voices, with the language filter and search. Choosing a voice plays a short sample at once; one play/stop toggle at the right of the voice row replays from 0 or stops; a newer choice cancels the older sample. The **Test** button and its replay panel are gone for voice routes (Test stays for text routes). The console's own voice list is removed.

- `GET /api/gateway/voice/voices?compact=true` keeps `tts_model_details_by_provider` (AbstractVoice 0.19.2: each model's `role`, `"cloning"` for Qwen3-TTS Base, and its picker `label`).

- `GET /api/gateway/voice/voices` (without `providers_only`) lists the cloud voice providers (`openai`, `openai-compatible`) in `tts_providers`, as `providers_only=true` does: the kit's voice picker reads this call.

- **Split mode works as an opt-in** (backlog 1054, round 3): `abstractgateway runner --data-dir DIR` + `abstractgateway serve --no-runner --data-dir DIR`. The API process loads no text model: its runtime builds the model client at the first call instead of at boot (AbstractRuntime `set_default_model_warmup(False)`), and the OpenAI-compatible `/v1` admits each request as before, then forwards it, streaming both ways, to a model host the runner process serves on `127.0.0.1` (address and a per-start secret in `<data dir>/split/model_host.json`, mode 0600; a request without the secret is refused; no runner = `503 runner_unavailable`, never a local load). Events the API process delivers reach runs the runner parked (AbstractRuntime: the event-wait and mailbox indexes refresh across processes). Mail watchers, feed polling, the notification outbox, the push dispatcher and the Telegram/agora bridges run only in the runner process (they used to start in both). `/api/health` rows carry `mode` (`split`/`combined`), `process` (`api`/`runner`/`combined`) and, in the API process, `runner_process` `{pid, alive, heartbeat_fresh, model_host}`. `runner` takes `--data-dir`. Docs: configuration.md (the two commands, who does what), architecture.md. Tests: `/v1` forwarded with one model load (fake model host), secret refused, no runner = 503, dead address ignored; a hermetic two-process smoke (run started on the API completes in the runner, health, `/v1`, no model built in the API process). Not the default yet.

- **Notify me reaches the channels it chose** (framework ADR-0041 follow-up). A published alert's `attention.raised` carries `recipient` (`"me"`; another account is refused: "notifying another account is not available yet") and `channels` (from `tray`, `watch`, `phone`, `email`, `console`; absent = every channel, so older flows behave as before), validated by `record_published` (`channels` without `alert` refused). Every deliverer reads it through `events_stream.alert_asks`: the tray consumer neither shows nor counts an alert that does not list `tray`; the push dispatcher sends only to the listed apps, watch-first among them (`watch` alone never falls back to the phone); the email outbox now mails a Notify me alert (`kind: notify_me`, outbox key `notify_me_key(record_key)`, fixed template "“<flow>” notified you.", the flow's text labelled) when `email` is listed (or nothing is) and a mailbox is usable, queued by the publish host (`wire_publish_event(..., email_plane=)`). The console item is the record itself, always written. `GET /runs/{id}/after` gives a published alert `recipient` and `asked` (`["watch", "phone"]` or `"all"`) and finds its email delivery. Tests: tests/test_notify_me_channels.py (the record, tray, push per channel set, email only when asked, After the run, end to end from a compiled Notify me through the runtime to a fake relay). Docs: api.md (event shapes, After the run).

- **After the run** (framework ADR-0041 "No hidden effects after a flow"): `GET /api/gateway/runs/{run_id}/after` answers what happened after a run in one read: what arrived (count and a line: "4 new emails: “O” from … and 3 more", the mailbox address or connection name), when it started and ended, On Flow End's `response` excerpt and `note`, the alerts it raised (On Flow End's `notify` of older flows, the automation's failure item, Notify me, Publish to channel with Alert on, an approval or a question on the run or one of its sub-runs, "Email me when done") or why nothing rang (`quiet_reason`: empty title, no notify, still running, not recorded yet), and each delivery with its channel, route (`push`, `stream`, `outbox`), device, time and state. Exact reads only (the automation's ledger key, deterministic event ids through the stream index), off the event loop, in the caller's own plane and stream.

- `serve --run-index trusted|verify` (default `verify` in this release): the run listings' in-memory index (AbstractRuntime 09d3b63) runs in shadow mode, its mismatch counters under `run_index` in `/api/health`; `trusted` answers listings from the index.

- **Push forwarder: one admin setting, no restart.** The gateway's push forwarder (relay) address is a saved,
  gateway-wide setting with three choices: **Built-in forwarder** (the packaged address; off while none is built
  in, as in this release), **Off**, or **Your own forwarder** with its address (`https://`, or `http://` on this
  computer such as `http://127.0.0.1:8095`). The address in use is the `--push-relay` launch flag of this run, else
  the saved setting, else the packaged default. `GET|PUT /api/gateway/push/settings` (admins; 422 on a bad address)
  answers `{forwarder: {mode, url, effective, source: flag|setting|packaged, packaged}}`, and a save with an address
  in effect probes `GET <address>/v1/info` once (its apps, or why it could not be reached; saved either way). The
  dispatcher re-reads the address at every pass: the save starts or wakes it in the serve process, and a split
  runner sees the settings file move within 2 s; turning it on never pushes what happened while it was off. The
  web and terminal consoles show one **Push forwarder** row beside Devices (My email → Notifications, admins) in
  words, with *set by the launch flag for this run* when the flag wins, and an **Edit** with the three choices.

- **Triggers: Handled by as a dropdown, and the page laid out on one grid.** The console's Triggers page is a
  table whose cells start on one line: **Connection** (the name, quiet tags *Main mailbox* (your own mailbox
  from My email) / *Read and write* / *Read only* on a mailbox, the trigger as a sentence), **Handled by**,
  **Status** (the Listening switch, the state under it — *Used by 2 automations*, *Waiting for an automation to
  use it*, *Paused* — and the quiet *When nothing uses it*), **Last event** (a Test result under it) and icon
  buttons with their words as tooltip and accessible name (Events, Test, Delete, or Manage in My email); below
  768 px a row is a card. **Handled by** is one dropdown for every row of yours (feeds, webhooks and mailboxes),
  as wide as its column: its face names the flow that handles the trigger (*Judge what arrived*, *… +1* when
  several, a muted *paused* when the only one is paused) or says *Choose a flow…*. The name opens that flow in
  Flow through the app door at `/apps/flow/?flow=<flow id>`, the Flow library flow the workflow was published
  from (`metadata.source.root_flow_id` in `GET /bundles`); a shipped or imported workflow has none and its name
  is plain, *Not in the Flow library (ADR-0040)*. With one flow, an **×** beside its name stops it handling the
  trigger. The menu: **New flow for this trigger…** opens Flow at `/apps/flow/?trigger=<connection id>` (a
  mailbox: `?trigger=mail:<mailbox id>`), then your published triggered flows (`GET /bundles` entrypoints with
  `triggerable`), a checkmark on those already handling it. An unchecked pick creates the automation with
  `POST /api/gateway/automations` (named after the flow, its `automation_defaults` inputs and context, this
  trigger), turned on; a checked entry (one per automation) carries **Pause** (**Resume**), **Runs** (Observer's
  Automations page) and **×** (*Stop handling this trigger*: *Remove <flow> from this trigger? Its runs stay in
  Observer.* **Remove** / **Keep**; `automation.archive`) through `POST /api/gateway/automations/{id}/commands`,
  and the row says the outcome once the gateway applied it. Refusals are said under the face; the dropdown works
  by keyboard (Enter or ↓ opens, arrows, Home, End, Esc). The terminal console has the same: a **Handled by**
  column with the flows' names (*Choose a flow…* when none, *Main mailbox* on your own mailbox), and **Use in a
  flow** (`f`) with *✓ <flow>* lines carrying Pause / Resume, **Open in Flow** (prints the `?flow=` link with
  Copy) and Remove (Remove / Keep). Automation summaries now carry `target` `{workflow_id, bundle_ref,
  flow_id}` and `flow_name`.

- **Alerts on the Apple Watch and iPhone while the app is closed** (Apple push). The apps register at sign-in with
  `PUT /api/gateway/me/push/devices/{device_id}` `{token, topic, env, app, reg, name?}` (`DELETE` at sign-out,
  `GET /api/gateway/me/push/devices` lists yours, never with the token; a registration expires 7 days after its last
  refresh; a token registered by another account on the same gateway moves to the latest one). A push dispatcher,
  in the process that runs the runner, turns `attention.raised` (approval, question, a published alert, an
  automation's result or failure) into a request to a push relay that carries no text — `{topic, env, token, kind,
  collapse, seq, reg}` — skips what was answered before it left, retries for an hour, prefers a recently registered
  watch over the phone, and records `notification.sent|failed` with channel `watch`/`phone` and `via: "push"`.
  `abstractgateway serve --push-relay <URL|off>` (and `runner`) names the relay; the default is `off` (no thread, no
  connection). `abstractgateway push-relay --apns-key-file … --key-id … --team-id … --topic …` runs the stateless relay
  with your own Apple key: fixed localized messages, HTTP/2 to Apple, per-token and per-IP limits, `GET /v1/info`;
  install the `push-relay` extra (`httpx[http2]`, `cryptography`) for it. State lives in `<data dir>/push/`. The web
  and terminal consoles list your devices under My email → Notifications → **Devices**. See `docs/push.md`.

- **Well-known feeds for a new feed connection.** The console's Triggers → New connection → Feed starts with **Choose a well-known feed**: 24 open RSS/Atom feeds grouped by category (World news: BBC, The Guardian, NPR, The New York Times, Al Jazeera, Deutsche Welle, Le Monde; Technology: Ars Technica, The Verge, Hacker News, TechCrunch, WIRED; Science: MIT Technology Review, arXiv cs.AI, Quanta Magazine, New Scientist, NASA, Nature, Science news, Science's table of contents; Business and finance: BBC Business, The Guardian Business, CNBC, MarketWatch), plus three you complete (a subreddit, a YouTube channel, a GitHub repository's releases). A pick fills in the name and the address, both editable; **Another address** keeps the free field. The catalogue ships as `abstractgateway/assets/feeds.json` and merges with `<data dir>/catalog/feeds.json` when present (same `id` replaces, a new `id` adds, `"disabled": true` hides); `GET /api/gateway/triggers/feeds/catalog` serves the merged list with `source: shipped | custom` (an administrator also gets `custom_path` and `problems`). The terminal console offers the same list. `scripts/check_feed_catalog.py` re-checks every address live with the runtime's feed reader. Nature's and Science's feeds are RSS 1.0 (RDF): they are read by AbstractRuntime's RSS 1.0 support (its next release; AbstractRuntime 0.12.0 refuses them as unreadable).

- **A well-known feed recommends how often to check it.** Every catalogue entry carries `check_every` (the feed source's duration form; served by `GET /api/gateway/triggers/feeds/catalog`): 15m for world news and business/finance, 10m for Hacker News, 30m for the technology sites, 6h for the science magazines and journals, 12h for arXiv, and for the templates 15m (subreddit), 1h (YouTube channel, GitHub releases). Picking a feed in the web or terminal console sets **Check every** (number and unit) to it, with "Recommended for this feed" under the field; a value changed after a pick is kept on the next pick, one set before any pick is replaced. A custom entry in `<data dir>/catalog/feeds.json` may omit it (the form default stays); a malformed one is skipped and named in `problems`.

- Folder picker: `GET /api/gateway/me/email/folders` and `GET /api/gateway/me/email/accounts/{mailbox_id}/folders` list a mailbox's folders with their role (`special`: inbox, sent, trash, drafts, junk, archive) and message count, on one connection, cached 60 s; another account's mailbox answers 404.

- Flows publish to a channel: every runtime the gateway builds registers the `PUBLISH_EVENT` handler
  (`publish_host.py`), so a flow's *Publish to channel* step lands on the run owner's event stream (and raises
  attention with `alert: true`). Needs AbstractRuntime 0.12.0: the dependency floor moves to `>=0.12.0` in the
  base, `apple` and `gpu` profiles.

- Mailbox rows (`GET /me/email/accounts`, `GET /me/email` `accounts`) carry `can_write` and `access` (`read` | `write`): whether automations may change the mailbox (mark, label, move, delete) and send from it — the person's choice (AbstractCore 2.29's `EmailAccount.access`), the primary always `write`.

- **Read only or Read and write for another mailbox.** Adding a further mailbox takes `write` (default `false`: Read only, IMAP only; `true`: Read and write, its outgoing server given, discovered or the domain's standard one stored and tested); `send` is still accepted as the older name. `PUT /me/email/accounts/{mailbox_id}/access {write, smtp?, test?}` changes it without connecting again: turning it on adds and signs in to an outgoing server with the stored password or Google/Microsoft sign-in (a refusal names its step and changes nothing), turning it off keeps that server unused; 400 for the primary (always read and write); audited `email.access_changed`. The OAuth start of a further mailbox takes `write` the same way. A mailbox kept Read only reads `mailbox.state: connected`; `receive_only` now means Read and write without an outgoing server ("can't send").

- Console, web: the Add mailbox form's switch is **Read and write** (off by default; "Off: automations read this mailbox and never change it or send from it. On: they can mark, move, label, delete and send as it."), the outgoing server (SMTP) shown when it is on; My email rows say *Read only* / *Read and write* and another mailbox's row has a **Read and write** switch; a mailbox's Settings open with its access; Triggers mailbox rows say *When mail arrives in … · Read only* / *· Read and write* and *Can't send* for a read-and-write mailbox without an outgoing server.

- Console, terminal: My email lists your other mailboxes, each with **Active** and **Read and write** switches, and **Add mailbox** connects another mailbox by password (Read and write off by default; the outgoing server only when on); Triggers mailbox rows say *· Read only* / *· Read and write* and `receive_only` reads *Can't send*. Google/Microsoft sign-in for another mailbox is on the web console only.

- **Publish to a channel.** The host side of a flow's `PUBLISH_EVENT` (`publish_host.py`,
  `events_stream.record_published`): `{channel, type?, title, body?, subject?, data?, alert?}` lands on the run
  owner's event stream as an event of your type on your channel (id `publish:<run_id>:<step_id>`, idempotent), and
  `alert: true` also raises an attention item the tray, the Assistant and the watch announce.
  `GET /api/gateway/me/events` and `/me/events/stream` take `channel=<a,b>` (`attention` = the attention.* events;
  absent = everything); `GET /api/gateway/me/events/channels` lists the channels with counts and last time;
  `POST /api/gateway/me/events/seen {record_key}` marks a published alert seen. A guide for application authors in
  `docs/events-examples.md` ("Publish to a channel").

- **Run a triggered flow with real data.** `POST /api/gateway/triggers/sample` `{trigger, count?}` answers the inputs a real occurrence of that trigger would receive (`inputs` with `event`, `truncated`, `count`, and a `summary` such as "Last 100 messages of me@example.com"), built read-only from the caller's own mailbox, feed or webhook connection through AbstractRuntime's `sample_occurrence_inputs` (count 1..500, a mailbox read for at most 20 s; another account's mailbox or connection: 404). Flow's Run dialog starts a normal run with them.

- **Mailbox autodiscovery from an address.** `GET /api/gateway/me/email/autodiscover?address=` answers the provider (google, microsoft, yahoo, icloud, fastmail or other) and its name, the IMAP and SMTP servers, the login, how one signs in (`oauth`, `password`, `app_password`, and whether this gateway can do the OAuth sign-in), the provider's app-password page and where the answer came from (preset, autoconfig, srv or none), through AbstractCore's discovery cached per domain for a day. `PUT /me/email/accounts/{mailbox_id}` accepts an optional `name` for the mailbox; the login defaults to the address.

- **Triggers page, UX review.** Unused connections read *Waiting for an automation to use it*; used ones *Listening ·
  used by Release digest* (your automations' names); one **Listening** switch label on every row; recorded problems in
  red (*Can't read the feed: the address answered 404 (not found). Check the feed address.*); events as sentences with
  the JSON behind **Details**; *Nothing to listen to yet.* with **Add a mailbox (My email)** · **Add a feed** · **Add a
  webhook**; the feed form asks **Check every** *[15] [minutes]* and **When added**; refusals in red beside their field
  with the text kept; optional settings under **More options**; **Cancel** and a hint per option; the next step after
  creating; a webhook's test call says *It worked: <name> received the call*; a local webhook address says GitHub can't
  reach it yet, with **Open Network**.

- **My email.** Your own email dialog is titled **My email** (see *Changed* for its tabs and the mailbox form).

- **Triggers: what each connection is doing.** The **Listening** switch is yours and the only control (`PUT
  /api/gateway/triggers/connections/{id}` with `paused`); rows say *Listening · used by N automations*, *Listening ·
  nothing uses it yet, so nothing is fetched until an automation does* or *Paused*. **When nothing uses it** (collapsed) has **Keep
  fetching even when nothing uses it** (`always_listen`). Mailbox rows show the same states with their **Use this
  mailbox** switch. A line under the list explains when a connection fetches.

- **Further mailboxes: app-password links and provider sign-in.** For Gmail and Outlook servers or addresses the form
  says the provider refuses account passwords, with a direct **Create an app password** link (new tab) to paste from;
  **Sign in with Google** / **Sign in with Microsoft** come first when the gateway has that sign-in client, through
  `/me/email/accounts/{mailbox_id}/oauth/*`.

- **Further mailboxes in the console.** My email → **Mailboxes** lists your other mailboxes with an **Active** switch,
  **Test**, **Settings** and **Remove** (asks first), and **Add mailbox** connects another one (the gateway signs in
  before storing); each is Read only or Read and write (see above).

- **Webhook setup panel.** After creating a webhook connection, the console shows the address and the one-time secret
  with copy buttons, a ready-to-copy signed call (bash, `openssl`) with the real address and secret, the GitHub/Zapier
  recipe, and **Send a signed test call** (signed in the browser, posted to the ingress; the HTTP status and the event
  it created are shown).

- **Connections listen only while something uses them.** Connection rows carry `listening` (listening | idle | paused), `used_by` (the active automations reading it), `paused` and `always_listen`; `PUT /api/gateway/triggers/connections/{id}` accepts `paused` and `always_listen`. Idle feeds are not fetched; a webhook call to an idle connection is accepted and stored (only a paused one answers 409 `connection_disabled`).

- **Sign in with Google (or Microsoft) for further mailboxes.** `POST /api/gateway/me/email/accounts/{mailbox_id}/oauth/start|poll|finish|cancel` take the primary mailbox's OAuth2 bodies and answers, plus `send` (default false: read-only, IMAP with XOAUTH2 only); the tokens are sealed in that mailbox's own store and a sign-in belongs to the user and the mailbox it was started for. A password refused by Gmail's servers now says "Gmail refuses account passwords: use an app password or Sign in with Google."

- Workflow `automation_defaults` accept `context.growing.max_tokens` (a positive whole number, growing mode
  only): stored, published, and copied into the automations created from them. `GET /api/gateway/automations/defaults`
  (`{growing_max_tokens}`, the gateway's default budget) is documented as the value clients show.

- `docs/events-examples.md`: the webhook as two walkthroughs, set it up (console Triggers, Flow's trigger event
  and Automation dialog, the automation) and try it (a copy-paste signed call, what appears under Events, on
  `/me/events` and in the tray), with which senders can call the address directly. The ingress reads the
  Standard Webhooks headers only: GitHub (`X-Hub-Signature-256`) and Svix-named headers (`svix-*`) need a relay
  for now; accepting them is a follow-up.

- Events and triggers: examples (backlog 1048, `docs/events-examples.md`): watch a mailbox and tell me when
  something important arrives, a digest of a news feed, run a flow when an external system calls my webhook
  (the Standard Webhooks signing as shell commands), following your event stream; each one a hermetic
  end-to-end test under `tests/e2e_events/` (`python -m pytest tests -q -k e2e_events`): the real app and
  runner, a scripted model double deciding through the flow's LLM node, AbstractCore's fake mail servers, a
  recorded Python Insider RSS (plus a live variant run with `--allow-network`), the gateway tray following
  the stream over HTTP on a scratch port.

- Per-user event stream (backlog 1046, `events_stream.py`): one durable, ordered stream per person
  (`user:<tenant>:<user>`, the runtime's `JsonFileEventInbox` in the plane's data folder) holding only what is
  not a step of a run, in CloudEvents 1.0 names (`{specversion, id, type, source, subject?, time, data,
  sequence}`): `trigger.event`, `attention.raised` (the ledger `record_key`, never a body), `attention.seen`,
  `notification.sent|failed` (console, email), and the pointers `run.started|finished {run_id, session_id,
  origin}` written after the run store save, idempotent by id and rebuilt at boot after a crash in between.

- `GET /api/gateway/me/events?after=<sequence>&limit=` (catch-up page `{stream, events, next_after, head, more}`)
  and `GET /api/gateway/me/events/stream` (SSE: `id` = sequence, `event` = type, `Last-Event-ID` honoured when
  `after` is 0, `: keep-alive` every `heartbeat_s`, the `after` semantics of `/runs/{id}/ledger/stream`): the
  caller's own stream only, in the caller's own plane. `POST /api/gateway/me/events/notifications` lets a client
  channel (the tray) record `notification.sent|failed`. Documented in api.md and the OpenAPI document.

- The desktop tray follows the person's event stream (`tray/events.py`): one OS notification per new
  `attention.raised` (the automation's title, a failure said as such), recorded back as `notification.sent|failed`
  with `channel: "tray"`; the tooltip counts the items raised and not yet seen; the Scheduled rows are refetched
  on automation events (and every 5 minutes) instead of the 20-second `GET /automations` poll, which stays for a
  gateway without the stream. Reconnects resume from `Last-Event-ID`.

- The per-user stream carries the waits on a person: a run that stops for a tool approval or a question
  writes `attention.raised {kind: approval|question, run_id, session_id, wait_key, step_id, record_key,
  prompt_ref}` (nothing copied: the prompt is read from the run), and its end `attention.seen {kind, run_id,
  wait_key, step_id, outcome: answered|approved|denied|timed_out|cancelled|failed}`; idempotent ids, open waits
  repaired at boot. The tray announces each one and counts them with the automation items.

- `schedule_run` host (backlog 1045, `wakes_host.py`): every runtime the gateway builds registers the
  `SCHEDULE_RUN` handler. A wake becomes a one-shot automation owned by the plane's account that runs the
  session's own workflow (same provider and model) in the caller's session, under the gateway's workspace guard
  and built-in tool deny; `wake.scheduled` is written to the owner's event stream, and archiving it before it
  fires writes `wake.cancelled`. A session whose workflow is not a bundle workflow is refused with a sentence.

- `POST /api/gateway/me/events/notifications` accepts the channels `tray`, `assistant`, `code`, `watch` and
  `phone` (422 otherwise; a watch or a phone uses its own device id, so it always notifies) and an optional `device`; documented dedupe rule so an approval is notified once per machine
  (an app stays silent when another channel on the same device reported `notification.sent` for the record in
  the last minute; reference `events_stream.already_notified`). The tray sends its machine id.

- Console **Triggers** page (backlog 1041, `/console#triggers`): your trigger connections (Source, Name,
  Status, Last event) with **Events** (the 20 most recent events, each expandable to its JSON), **Test** (sends a
  test event, the result said in the row) and **Delete** (confirmed under the row); **New connection** renders the
  chosen source's `connection_schema` as a form; a webhook connection's address and one-time signing secret are
  shown once with copy buttons; administrators switch on **All accounts**. `#triggers?new=<source_id>` opens the
  dialog on a source. The terminal console has the same page (key **V**).

- Run origin (backlog 1038): every run started through `POST /runs/start` records who started it,
  `input_data._meta.origin = {kind: "person", actor: "<tenant>:<user>", client: <request interface>, ref: {}}`,
  and the `POST /runs/schedule` wrapper `kind: "system"`. The gateway writes it (a client-sent origin is
  replaced); `GET /runs/{run_id}` answers it as `origin` (null for older runs).

- Webhook ingress for trigger connections (backlog 1042): `POST /api/gateway/triggers/webhooks/{connection_id}`,
  public (no bearer token): the Standard Webhooks signature (`webhook-id`, `webhook-timestamp`,
  `webhook-signature`, HMAC-SHA256 with the connection's sealed secret, verified by AbstractRuntime's
  `webhook.received@1`) is the auth. A signed call appends one
  CloudEvents-shaped event to the connection's inbox stream `trigger:<connection_id>` and wakes the automations
  bound to it; unsigned or tampered calls answer 401, a timestamp outside the connection's window (5 minutes by
  default) or a replayed webhook-id 409 (to be treated as delivered), an unknown connection 404, a body over 512 KiB
  413, a body neither JSON nor UTF-8 text 415, more than 60 calls a minute per connection
  (120 per client address) 429. Refusals are recorded on the connection and the audit line. Every runtime the
  gateway builds now gets its plane's trigger connection store (`<runtime data dir>/triggers/connections/`).

- Agents can schedule a later run (backlog 1045 wiring): the gateway's ReAct tool registry offers AbstractAgent's
  `schedule_run` beside `delegate_agent` (a run gets it when its allowlist names it). An AbstractAgent without the tool
  keeps every other builtin and logs that `schedule_run` is not offered.

- Feed connections are polled (backlog 1043): each account's worker loop calls AbstractRuntime's
  `poll_feed_connections` over the plane's connection store (the one store its runtime was wired with) and wakes the
  automations that received items. Nothing polls at import.

- Trigger connections API (backlog 1041): `GET/POST /api/gateway/triggers/connections`,
  `GET/PUT/DELETE /api/gateway/triggers/connections/{id}`, `GET …/{id}/events?after=&limit=` (CloudEvents JSON with
  `sequence`), `POST …/{id}/test-fire`. The caller's own connections in their runtime plane (another account's id
  answers 404); an administrator lists every account's with `all=true` and may read, test and revoke any. Rows carry
  `config_public` (never a secret); creating a webhook connection answers its signing secret once and its
  `ingress_url`. Automations: `trigger.connection_id` is accepted in a workflow's `automation_defaults` (required for a
  connection source, refused for the others) and in a request, stored as `trigger.config.connection_id`; a connection
  that is not the owner's is refused (404 `connection_not_found`, or 422 `connection_not_yours` when it came from a
  shared workflow's defaults).

- Several mailboxes per user, read-only at minimum (backlog 1044): `GET /api/gateway/me/email/accounts` lists every
  mailbox of the caller with `can_read` / `can_send` (also as `accounts` in `GET /me/email`);
  `PUT|GET|DELETE /me/email/accounts/{mailbox_id}`, `POST …/{mailbox_id}/test`, `PUT …/{mailbox_id}/enabled`. A further
  mailbox stores IMAP only unless `send: true` (read-only: sends refused). Each mailbox has its own watcher, cursor and
  inbox stream `email:<tenant>:<user>:<mailbox_id>:<folder>`, read only while an automation watches it, and wakes only
  those automations. `email.received@1` bindings name a mailbox with `account: <mailbox_id>`, checked by the gateway when
  the automation is created or revised (422 `email_account_not_found` / `email_account_cannot_read`). A run bound to a
  further mailbox resolves that mailbox. Existing installs migrate without action: the mailbox they have is the primary,
  id `default`, its files unchanged.

- `GET /api/gateway/sessions/search?q=…`: keyword search over the caller's conversations: their questions,
  answers and artifacts (generated media by their prompt, attachments by their file name), with
  AbstractRuntime's `ConversationSearch` (words and parts of words, case and accents ignored, a typo
  forgiven). A hit on an artifact carries it (`artifact`), fetchable from its run's content route. One index per runtime plane, in that plane's data folder, so an account only ever
  searches its own conversations. Filtered like `GET /runs?root_only=true` (session kinds, conversations,
  archived left out unless `archived=true`); one item per session with a snippet and the match positions;
  `indexing.complete: false` while older conversations are still being indexed.

### Changed

- Dependency floors: `AbstractRuntime>=0.14.0` (trigger connections, the CloudEvents trigger envelope, run origin,
  `SCHEDULE_RUN`, several mailboxes per user, the run stores' mailbox index, the session tool policy, `seq` and
  `list_after` on every ledger store), `abstractagent>=0.4.0` (the `schedule_run` tool), `abstractcore>=2.30.0` and
  `abstractvoice>=0.18.2` (personal voices per account need AbstractVoice 0.19.0 or later; install the latest AbstractVoice to get them), in the base, `apple` and `gpu` profiles. AbstractMemory is capped below 0.4
  (`AbstractMemory[...]>=0.3.0,<0.4`): AbstractMemory 0.4.0 migrates its vector store one way, and the gateway
  release that raises the cap (0.17.0) is the one that takes that migration.

- Push: a notification is never passive any more (a passive push sits silently in Notification Center): approvals and questions are time-sensitive, every other kind is an ordinary alert with banner and sound; and the dispatcher is phone-first (the iPhone app and the watch app are one family, Apple mirrors the phone's alert to the watch; a watch signed in on its own is pushed directly; "watch" alone in a Notify me node still pushes the watch).

- Performance (backlog 1054): the routes that read files on the event loop now do it in a worker (same answers): `GET /visualflows` (one folder scan, each flow file parsed once per version, the whole answer kept while no file changed, and its JSON encoded in the worker: Flow's library polls it), `GET /backlog/{kind}` (root discovery, each item parsed once per version, encoding in the worker), `GET /backlog/exec/requests`, artifact export, `POST /artifacts/import`, `POST /attachments/ingest`, admin catalog promote, bundle download, `GET /workflows/{id}/flow`, bug and feature reports and their inbox listings. `GET /runs` reads the session archive and session kinds files from memory (a write through the gateway drops the entry at once; another process's write is seen within 1 s).

- Performance (backlog 1054): host status for the tray, the Observer and the console computes its expensive parts once per short TTL, single-flight, off the event loop: the GPU probe (`ioreg`/`nvidia-smi` subprocess) 2 s, stamped when it ends (the old 1 s cache was stamped when the probe started, so the tray's 1 Hz poll missed every time); the memory snapshot (`ioreg` + `sysctl`) 2 s keyed on the runtime's client (keyed on the facade object before, which the runtime builds anew per call: it never hit); `/host/state`'s model residency walk and session-cache enumeration 4 s (a load, unload or pin through the gateway drops them) and its install block 10 s; `/host/runner` off the loop. `/host/runs` keeps one set of read-only stores per plane (it built new stores, artifact catalog and a cold run-index scan, per plane per call) and reuses the service's own stores for the default plane; finished rows' step counts are kept while the row is unchanged.

- Performance (backlog 1054, gateway load 2026-10-26): a cached account service answers without the service lock, so `GET /me` and the live-update stream no longer wait on the event loop while the boot builds another account's service (two of the night's three watchdog restarts); blocking work runs in three bounded pools by kind, `light` (sign-in, `/me`, live-update streams, one-record reads), `heavy` (scans, listings, reloads) and `watchers` (mail, provider endpoints, model generation), sized by `serve --pool-light/--pool-heavy/--pool-watchers N` (defaults 8/4/16, no environment variable) and reported by `GET /api/health` under `pools`; browser sessions are kept in memory with the file as the source of truth (own writes at once, another process's within 2 s, `last_seen_at` written at most once a minute off the loop), and the users file and session secret are re-read only when they change.

- Performance (backlog 1054): the mail notification check's full pass (every 5 minutes, after another process's change, after a restart) reads the run index rows (status, updated_at, wait reason; no vars) instead of loading up to 200 completed + 200 failed + 200 waiting full runs; a run is loaded only when its row is new since the collector last decided it (kept per process under the same switches, plus a persisted `jobs.through` cursor trailing the newest decided finish by 120 s for the pass after a restart); same notices and idempotency keys. 400 finished runs, one change: one load (incremental or full).

- Push: the packaged app topics are the merged AbstractAssistant family, `ai.abstractframework.assistant` (iPhone) and `ai.abstractframework.assistant.watchkitapp` (its watch companion); the old `.watch` and `.iphone` ids are no longer accepted.

- Performance (backlog 1054): once the boot is done, `serve` freezes the objects it built (`gc.freeze()`) and raises the garbage collector's thresholds to 50000/50/100, so a full collection over a large heap no longer pauses the whole gateway for seconds; logged at boot (`[INFO] gc: ...`); `serve --gc-tuning off` keeps Python's defaults (no environment variable). `scripts/perf/` holds the benchmark fixture (`clone_runtime.sh`: a scrubbed APFS clone of a data dir) and `bench_gateway.sh` (a hermetic gateway on it, probe p50/p99, CPU at rest, GC pauses, outbound-network guard).

- Performance (backlog 1054, round 3): the last blocking calls on the event loop's shared executor run in the work pools: `GET /runs` (the one-time docs-chat migration, the children page, the listing itself) in `heavy`; `POST /host/tray/show`, `GET /host/update` and `POST /host/update/start` in `light`; `POST /host/update/check` (a remote check) in `watchers`. `POST /backlog/exec/requests/{id}/promote` (request and manifest reads, a `git` call per file, the copies and writes) no longer runs on the event loop at all.

- Performance (backlog 1054, round 3): an account's service is never built on the event loop. A build runs in its own thread, once per service however many requests wait for it, and requests await it; the pre-warm covers every path that can reach a service (not only `/api/gateway`), the single-user service, and the plane an admin is served from for another account's entity. A request that still reaches a service being built answers `503` `service_starting` with `Retry-After: 1` (or the build's own error, once) instead of freezing the gateway; a cached service whose runner needs a restart keeps serving while the restart runs off the loop. Measured: a 5 s build during a request, `/api/health` answering in 2-50 ms throughout (it froze 5 s).

- Performance (backlog 1054, the 04:07 watchdog exit of 2026-10-26): `GET /discovery/capabilities` (Flow and the console poll it) and `GET /config/capability-defaults` build their answer in the watchers pool. Both reach AbstractCore's capability defaults, whose engine checks ask Python's import system for modules (`find_spec`), which waits on the interpreter's import lock while another thread imports; on the event loop that wait froze the gateway for 31 s until the watchdog restarted it. With the import lock held 2 s by another thread, `/api/health` and `/me/events/stream` answer within 50 ms.

- Load test in CI (backlog 1054): `.github/workflows/perf.yml` (pull requests touching `src/`, nightly, manual) runs `scripts/perf/ci.sh`: a synthetic fixture (`scripts/perf/make_fixture.py`: 10k runs, 100k artifacts, 50 automations with their ledgers, no operator data), a hermetic gateway, 20 probe rounds and a 2-minute idle window; it fails when a p99 is over its bound (`/me` 50 ms, `/triggers/connections` 100 ms, session artifacts 100 ms, `/runs?limit=20` 200 ms, `/automations` 500 ms), a probe answers anything but 200, or CPU at rest is over `--cpu-max` (5% of a core, 10% on CI runners). `bench_driver.py` gained `--fail-p99 NAME=S` / `--fail-idle-cpu PCT` and reads CPU and threads from `/proc` on Linux; `bench_gateway.sh` gained `--python`, `--perf-dir`, `--driver-arg` and `installed` sources, and exits with the gates' verdict. Tests pin `/api/health`'s `pools`, `run_index` (mode, planes, summed counters) and `gc_tuning`.

- **Triggers, re-review.** The feed form's **When added** is a choice in words (a source's `enumNames` are accepted;
  no "Not editable here" with raw JSON), and descriptions that restate the control (a duration's units, a choice's
  raw values) are not shown; mailbox rows are named like My email (the address, the primary with *Sends as you*); a
  failing connection that is on shows its red error as its status line; the line under the list reads *Pause it to
  stop fetching.* The mailbox form opens in a narrow dialog (480 px), its links use the console's link look, and a
  refused Gmail/Outlook password keeps the provider's help under the field. The terminal console matches (its feed
  form asks *Check every [15] [minutes]*, required settings first).

- Every automation's trigger in words: summaries carry `trigger_text` ("When Python news has a new item", "When mail
  arrives in me@example.org", "When Orders is called", "By hand", or the schedule sentence) next to the unchanged
  `schedule_text`/`schedule_rule_text`; the tray shows it on its rows and submenus and says **Pause** / **Resume**.
  `GET /api/gateway/bundles` entrypoints carry `triggerable` (automation defaults with a trigger). The tray's menu
  says **Conversations ▸**, **Open Conversations in Console** and "Paused — conversations wait until you resume".

- A test gateway never shows a tray icon: besides `serve --no-tray`, a start with `--host 127.0.0.1`, a `--port`
  other than the configured one and `--print-token` (the hermetic test shape) starts no tray and says why in one
  line (tray reason `test_gateway`). The test harnesses that start `serve` pass `--no-tray`.

- **My email, reorganised.** A compact header (*My email* and your address) and three tabs: **Mailboxes** (one list,
  your primary mailbox first with *Sends as you*, each row one line *address · provider · state* with an **Active**
  switch and a **…** menu: Test, Settings, Remove), **Notifications** (your address, Job failed, Approval needed) and
  **Agents** (agent email tools, recipients and limits). No banner; each tab fits a 1440×900 screen. The primary's
  **Settings** opens its full editor (servers, folder, sign-in app, Test, Disconnect) in a **Mailbox settings** dialog.

- **One mailbox form, address first.** **Connect** (your primary) and **Add mailbox** (another one) open the same
  dialog: **Email address** alone, then one line saying what the gateway found (`GET /me/email/autodiscover`), then
  **Sign in with Google/Microsoft** when the gateway has that client or a **Password** with the provider's direct
  app-password link; a Microsoft-only mailbox on a gateway without a Microsoft client is said plainly. **Read and
  write** (another mailbox, off by default); **Server settings** collapsed and
  prefilled (open by itself when nothing was found), with **Sign-in name** prefilled with the address. No name is
  asked: another mailbox is named by its address. Refusals show in red in the form with what you typed kept.

- Tray notifications name where to go: "<automation title> has a new result — open it in the Assistant.",
  "<title> failed after its retries — see Automations in the Assistant.", "A conversation waits for your approval —
  open the Assistant." The title is read from `GET /automations/{id}` when the menu has not listed it yet.

- **Triggers page: mailboxes are rows, not connections.** "When an email arrives" is no longer offered in **New
  connection**; your mailboxes are listed as rows of that source with **Manage under Account → My email**.

- **Readable connection forms.** Settings show labels and help ("Subject (path in the JSON body)", "Accepted clock skew
  (seconds)"); a secret the gateway generates is never asked for.

- Docs: ADR 0001 (AbstractCore is reached through AbstractRuntime's facades, `docs/adr/`); backlog 0943
  (incident ledger for unavailability, overload and restarts) and 0944 (the OpenAI-compatible endpoint as a
  separately supervised process), proposed.

### Fixed

- **Migration keeps the ledger cursor** (backlog 0082). `migrate.py` (file to SQLite) imports each
  run's records with their order, count and `seq` (`SqliteLedgerStore.import_records`): records
  read by the JSONL store, concatenated lines recovered, and lines written before `seq` numbered
  by position. It used to re-append records, which renumbered them. The raw stream's `id:` (the
  count of records consumed) equals the record's `seq`.

- A flow editor draft test parked on a person (hidden from the run listings) no longer raises attention, and a stale open wait for one is closed at boot: the watch and phone badges no longer count a wait nobody can see.

- **Ledger tail on AbstractRuntime 0.14.0.** Every `LedgerStore` now has `list_after`, so the tail no longer
  takes its presence as the sign of a seq-native backend: file ledgers keep the JSONL byte tail and only a backend
  with its own `list_after` uses the seq tail; a pre-`seq` line read by the tail carries its position as `seq`, as
  `list()` gives it (tail == list()).

- **Tests: a wall-clock budget never fails a test by default.** Every latency assertion in the
  suite (52 checks in 27 files: health p99 and worst case, loop stalls, TTFA, kill/cancel times, per-pass
  benchmarks) goes through `tests/timing.py`: it prints a `[timing]` line, and asserts only with
  `ABSTRACTGATEWAY_TIMING_STRICT=1` (CONTRIBUTING.md). The structural assertions stay unconditional.
  The host-status TTL tests use a fake clock.

- **The test suite no longer keeps every app it builds** (backlog 0945). The harness re-imports
  `abstractgateway.app` for each test; FastAPI's endpoint memo caches (keyed by the endpoints `app.py` defines)
  and the package attribute kept every one of those apps alive, ~13,500 objects per test, and a test that ran
  `serve` left GC tuning on so later boots `gc.freeze()`d them for good (29-35 M objects late in CI). The
  conftest now frees the dropped app (`tests/app_reimport.py`) and undoes any GC tuning after each test;
  `tests/test_harness_reimported_app_is_freed.py` guards both. Full suite on an M-series Mac: 63 -> 24 min,
  peak RSS 10.1 GB -> 1.2 GB; six timing tests that failed under the GC pauses pass. Four harness waits got
  shorter, and the apps reaper reads `STOP_TIMEOUT_S` when it runs (a default bound at import ignored a
  change to it).

- **`GET /automations` costs the automations, not their history, and never piles up.** Each row used to re-read the
  automation's whole past (every occurrence tree, the full controller ledger, every past prompt artifact, every
  artifact of the last answer) and the list ran four run-index scans: 2.4 s cold / 1.6 s warm on a copy of the
  operator's data uncontended, 10 s to no answer in 240 s on the busy gateway, and the tray's retries stacked 14 copies.
  Now a row reads the waits from the run index's WAITING rows (one read per page), the last occurrence from the tail
  of the controller ledger, the attention items only when something is unseen (kept per seen/latest pair), and only
  the answer's own values; the controller and legacy rows are listed once and refreshed from the live runs on an
  automation change or every 30 s (a full listing at most every 10 minutes). Same answer, byte for byte: 0.22–0.28 s
  cold, 15–24 ms warm on that copy. Identical concurrent requests share one computation (a waiter holds no worker
  thread), its answer is kept 3 s and dropped at once by a ledger append on the plane, a command, a create or a seen
  cursor. An abandoned computation cannot be stopped (a worker thread), but it is cheap and serves the retry.

- **Tray: a slow gateway is "slow to answer", not "Not responding".** A failed `/automations` fetch is retried after
  10 s, then 20, 40, 80 and 120 s (reset by any answer) instead of on every pass; a probe that times out while the
  gateway answered in the last 90 s shows *The gateway is slow to answer* (menu header detail, Scheduled line), and
  the red "!" stays for no answer at all (refused, or nothing for 90 s).

- **The mail notification check reads only what changed.** Every 15 s it listed every automation, read each
  automation's whole ledger, walked the active automations' occurrence trees and listed completed and failed runs
  (two more full scans): 7-25% of a core on the operator's idle gateway, 0.97 s a pass on an 11,500-run copy with no
  automation at all. A pass whose run-store and ledger change tokens did not move now reads no store (1.2 ms, the
  preference and mailbox checks); after a change it reads only the changed runs and ledgers (AbstractRuntime
  `changed_run_ids`). Same notices, same idempotency keys. The full read stays for the first pass, a changed
  switch, a change set it cannot name (another process) and at least every 5 minutes.

- **The runner stops stat-ing every run file twice a second.** Its scan gate asked "did anything change?" by globbing
  and stat-ing all 11,500 run files every 0.5 s (0.18 s each on the operator's folder, 13-36% of a core while idle,
  every stat a GIL hand-off). It now compares the run store's own change token (AbstractRuntime
  `JsonFileRunStore.change_token`: one stat, no file read, about 1 µs). An older AbstractRuntime without it keeps the
  old fingerprint, with a warning at start.

- **Opening a conversation's attachments no longer stalls the gateway.** `GET /api/gateway/sessions/{id}/artifacts`
  read all 106k artifacts of the operator's catalog on the event loop (2-3 s each call, more under load): both
  watchdog restarts of 2026-10-26, and the watch's "Connecting...". It now asks the artifact store for that
  session's candidates through its indexes (AbstractRuntime `list_session_candidates`; same visibility rule) and,
  like `GET /runs/{id}/artifacts`, `/artifacts/search` and `/artifacts/stats`, builds and renders its page in a
  worker thread: 2.1 s to 16 ms, with no event-loop step over 1-2 ms. `GET /runs?parent_run_id=` lists children off
  the loop too. Needs the AbstractRuntime release that carries `list_session_candidates`.

- **The Triggers page answers in milliseconds; idle polling stops re-reading run files.** `GET /api/gateway/triggers/connections`
  took 15 s to 200 s on the operator's gateway, which sat at 190% CPU while idle (slowing every other request,
  `GET /automations` at 10 s among them): every connection row, feed poll, mailbox poll and wake listed the whole
  run index and re-read every automation's run file to learn who listens. AbstractRuntime now
  answers from its active-consumers index (rebuilt once per automation change, at most every 30 s); the listing
  takes one snapshot per account for the whole page (`connections_usage`), and `GET
  /api/gateway/triggers/connections/{id}` builds its row off the event loop like the other routes. Needs the
  AbstractRuntime release that carries the index.

- Revising an automation onto a trigger connection (a feed, a webhook) is checked against the automation owner's
  connections: an automation that had none (a schedule) can be moved onto one of its owner's connections, and one
  of another person's is refused (`connection_not_found`).

- Durable `emit_event` reaches every running or waiting run that declares the event's mailbox, however many
  runs are active (it reached the newest 200 only), through the run store's mailbox index (AbstractRuntime
  `list_mailbox_runs`).

- On a file store with more than 200 waiting runs, a due wake fires on time: the scheduler's next deadline comes
  from the store's `next_wait_deadline` over every waiting run (backlog 1046).

## [0.15.11] - 2026-10-19

### Added

- **AbstractNote seam (optional).** When the `abstractnote` Python package is installed in the
  gateway's environment, the gateway serves its note read API under `/api/gateway/note/` (same
  sign-in as every other gateway route, each caller's own notebook), binds the note tools to each
  user's notebook next to `read_skill` (the host's artifact store is their only attachment source;
  they are auto-approved, since they touch nothing but that notebook) and loads the `abstractnote`
  workflows into every user's registry as framework bundles, packed from the installed package
  under `<data dir>/extensions/abstractnote/`. Without the package nothing changes: the seam
  (`abstractgateway.abstractnote_seam`) answers "nothing" and never raises, so an absent or broken
  package cannot keep the gateway from starting. The **Note** browser app
  (`@abstractframework/note`, port 3006) joins the app catalog, the console's Apps page, the tray
  and the terminal console. See [docs/apps.md](docs/apps.md) and
  [docs/api.md](docs/api.md#abstractnote-optional). Contributed with the AbstractNote lane.

## [0.15.10] - 2026-10-19

### Changed

- **Built-in Assistant orchestrator 0.0.15 (workflow revision 8).** The shipped
  `abstractassistant-orchestrator` bundle is now 0.0.15, built from AbstractAssistant 0.14.3's
  `assistant_workflow.py`. Two effects for the person using it: the routing decision only decides
  where a message goes — it neither reads nor appends the conversation's turns —, and a request for a
  spoken reading of a named passage or scene (a recitation, a dramatic reading) goes to the voice
  route, never to audio generation. The desktop Assistant 0.14.3 carries the same workflow. 0.0.13
  (revision 7), 0.0.12 and 0.0.0 stay installed for the clients that pin them; the sdist, wheel and
  Docker images carry the new bundle. See [docs/shipped-workflows.md](docs/shipped-workflows.md).

## [0.15.9] - 2026-10-19

### Changed

- **Notification emails a person can read.** Every notification (approval needed, question,
  automation result or failure, run finished or failed, test) uses one AbstractFramework layout:
  inline styles only, no remote images, readable in light and dark mail clients, with a plain-text
  part carrying the same facts and links. Subjects read `[AbstractFramework] <name> needs your
  approval: <tool>`, `… asked you a question`, `… finished`, `… failed` and never carry an id (the
  run or automation id is a reference line at the bottom). The body states the context (the
  workflow or automation's name — for a sub-run, the name of the run you started —, the
  occurrence, who started it, when it started, when the event happened in UTC and in your
  `time_zone` preference), what is asked (each tool as a plain-language label with a readable
  summary of its arguments; a question with its choices), the cause and fix of a failure, and two
  buttons: **Open in the console** (that exact run, `/apps/observer/#run/<id>`) and, for a session
  when the AbstractCode app is installed, **Open in AbstractCode** (`/apps/code/#session=<id>`).
  Links keep the configured public hostname rule (never a request header).
- **One email per wait.** An approval or question is queued once per wait — the node and what it
  asks — instead of once per runtime wait key, so the same approval issued again at the same step
  (a retry, a restart) sends nothing new. See `docs/email.md` → Notifications.

## [0.15.8] - 2026-10-18

### Added

- **Configure a connected mailbox** in the web console (your own row and an entity's, under
  Accounts → Email): next to **Test** and **Disconnect**, **Configure** opens the stored connection
  (address, login, incoming and outgoing servers, IMAP folder) for editing. For IMAP, re-enter the
  password and **Save changes**: both servers are checked before the replacement is saved, so a
  failed update keeps the existing connection; for Google or Microsoft, sign in again. Stored
  passwords and client secrets are never displayed; **Cancel changes** discards the draft. The
  mailbox's Active setting, folder, recipient rules and limits are kept. A late answer to a save or a
  sign-in started before the dialog was closed or re-opened never overwrites what is being edited.
  On another user's row the mailbox status is one of the five words with its diagnostic reason and the
  dialog says how that user configures it themselves.
- **Entity appearance**: `GET`/`PUT /api/gateway/entities/{name}/appearance` stores how client apps
  draw an entity (the colour and shape of its orb: `{color: "#rrggbb", shape: planet | kitty | face | wave}`;
  `{"clear": true}` returns it to the app's default), changed by an admin or the entity's creator like
  its voice and mind; `appearance` is also accepted at creation (`POST /entities`) and returned on each
  row of `GET /entities` when set. Stored as `appearance.json` in the entity's home, presentation only.
- **Sign in by registered email**: `POST /api/gateway/session/recovery/request` and `/redeem` take the
  account's registered email address in `user_id` as well as the account id (an address registered on
  exactly one enabled person account; any other address reads like an unknown account, same answer,
  same rate limits). The Apple Watch app signs in with it.
- **The test notification** (**Send a test** under Notifications) now carries a link to the console, a
  notice saying what to do if you did not request it (rotate your gateway token, change your email
  password, contact your administrator), and links to AbstractFramework, its GitHub and its contact
  address, as an HTML part next to the plain text. The console link prefers a configured public
  hostname (the browser's own origin when it is one of the configured origins, else a single configured
  one) over the recorded local address; an arbitrary `Origin` header never becomes a link in an email.

### Fixed

- A Google or Microsoft mailbox sign-in cancelled while the provider's approval was pending can no
  longer replace the existing mailbox when the approval arrives afterwards: the commit is claimed
  under the same lock that cancellation uses, and a cancelled or expired flow fails with "Start the
  sign-in again". `POST …/oauth/cancel` answers `cancelled: false` when the flow is already
  committing, and the console then reloads the mailbox status instead of promising a rollback.
- Saving an email address (your own, or another user's as an admin) says that the mailbox connection
  is unchanged, instead of promising that notifications go to that address before a mailbox is
  connected.

## [0.15.7] - 2026-10-18

Requires AbstractRuntime 0.10.6 (`abstractruntime.conversation_search`, named
automation tool policies, read-aloud recordings tagged under the `voice/`
artifact space). Dependency floors: `AbstractRuntime>=0.10.6` (base, `apple`,
`gpu`).

### Added

- `GET /api/gateway/sessions/search?q=…`: keyword search over the caller's conversations: their questions,
  answers and artifacts (generated media by their prompt, attachments by their file name), with
  AbstractRuntime's `ConversationSearch` (words and parts of words, case and accents ignored, a typo
  forgiven). A hit on an artifact carries it (`artifact`), fetchable from its run's content route
  (`GET /api/gateway/runs/{artifact.run_id}/artifacts/{artifact_id}/content`). One index per runtime
  plane (`conversation_search.sqlite3` in that plane's data folder, disposable: rebuilt when its schema
  changes), so an account only ever searches its own conversations. Filtered like
  `GET /runs?root_only=true` (`session_kind`, `kind`, archived left out unless `archived=true`); one item
  per session with a snippet and the match positions; `limit` 1–50; the answer carries `count`, `fuzzy`
  (whether the index has the trigram tokenizer), `kinds` and `indexing` (`complete: false` while older
  conversations are still being indexed, `pending_sessions`, `turns`, `errors`).
- `GET /api/gateway/runs/{run_id}/message-stats`: `{wall_time_seconds, input_tokens, output_tokens,
  tool_calls}` of one of the caller's runs, read from its ledger (completed effects only; a count the
  ledger does not carry is `null`).
- Conversation tool choices for Assistant clients: `POST /api/gateway/runs/start` takes
  `input_data._runtime.tool_policy` `{auto_approve_tools, require_approval_tools}` next to
  `input_data.tools` / `_runtime.allowed_tools`; the named choices reach the agent's tool schemas and its
  approval waits. `GET /api/gateway/tool-policy/capabilities` (`{supported, modes, runtime_floor}`) and
  `GET /api/gateway/automations/defaults` (`{growing_max_tokens}`) say what the gateway supports.
- Entity visits with per-tool choices: `GET /api/gateway/entities/{name}/session-tools` lists the
  visit's tools and modes (`off`, `auto`, `approve`; `visit_routes: true`); `POST .../visit/open` takes
  `tool_policy: {modes: {...}}` (`modes: null` inherits the home's grants, `{}` disables every tool; the
  choices only narrow the home's grants); `GET .../visit/{run_id}/state`, `PUT .../visit/{run_id}/tool-policy`
  and `POST .../visit/{run_id}/decision` (`{wait_key, approved}`) read the visit, change the choices
  between turns and answer the pending approval, which is a durable runtime wait; `POST .../visit/{run_id}/close`
  with `closed_by: "pause"` ends it without running the pending batch. `POST /entities/{name}/sessions`
  and `POST .../visit/{run_id}/end` are kept as deprecated aliases.
- Automations accept `policy.tool_policy` `{auto_approve_tools, require_approval_tools}`, a complete
  named snapshot that overrides `tool_approval` (AbstractRuntime 0.10.6): unmentioned tools ask, Require
  wins over Auto, the target's tools remain the ceiling and the messaging and untrusted-input
  restrictions stay in force. See [docs/automations.md](docs/automations.md).
- The shipped `abstractassistant-orchestrator` bundle at 0.0.12 (workflow revision 6: a `voice` mode,
  spoken audio of the words the router writes, through the gateway's `output.voice` engine) and 0.0.13
  (revision 7: the router follows the run's text provider and model unless the request selects them),
  built reproducibly from AbstractAssistant's `assistant_workflow.py` by
  `scripts/build_assistant_orchestrator_bundle.py` with the shipped `basic-agent` as the chat subflow;
  entrypoints `c53b1579` (default) and `d5d4e5a1` (the legacy id, kept for saved preferences). 0.0.0
  stays installed for what pins it; a fresh catalog's default pointer names the newest version.
- Read-aloud recordings have their own `voice/` artifact space (`purpose=voice_playback`,
  `artifact_space=voice`; earlier streamed recordings are classified from their producer metadata, their
  ids unchanged): `GET /runs/{run_id}/artifacts` and `GET /sessions/{session_id}/artifacts` leave them out
  unless `include_voice=true`; `GET /artifacts/search?tags=artifact_space=voice` lists them.

## [0.15.6] - 2026-10-18

### Added

- `abstractgateway update [--check] [--yes]` (also `abstractgateway --update`):
  upgrade an AbstractFramework installer install from a terminal. It prints the
  installed and the newest release, every package whose version would change
  (the framework, the gateway, the Python packages, the browser apps and the
  terminal apps, as `installed -> new`) and the AbstractFramework changelog
  sections between the two releases, newest first; `--check` stops there (exit
  0 up to date, 10 when an update exists). Otherwise it asks once and runs the
  sha-checked installer in the foreground (`--yes --no-open --no-modify-path
  --data-dir <data dir>`: the installer keeps the port, profile and login
  choices and restarts the gateway service itself), exits with the installer's
  exit code and ends with the console's address. A source checkout, a container
  or a plain pip / uv / pipx install is refused with the command to run instead.
  On Windows the PowerShell installer starts in a new window.
- `abstractgateway console [--url URL] [--token TOKEN]` (also `abstractgateway
  --console`): opens the terminal console (`abstractgateway-console`, built by
  the installer next to `abstractgateway`, else found on PATH) signed in, with
  the gateway address and token resolved like every other verb (flags, the
  environment, else this data dir's running gateway and its admin token). The
  token is never printed. Without the console it says who builds it.
- The release check (`self_update`) now also carries the release's browser-app
  pins (manifest `npm_apps`) and crate pins (the installer's `AF_CRATE_*`
  lines), so `update` can list them; `installer_command()` takes the flag set
  (the gateway's own job keeps `--no-start`).

## [0.15.5] - 2026-10-18

### Fixed

- Image generation routed to a provider endpoint profile (an OpenAI-compatible
  relay chosen as the image route, in the console's sandbox or a workflow)
  reaches that endpoint. Requires AbstractRuntime 0.10.4: its `LLM_CALL`
  handler no longer rewrites a media output spec's `endpoint:<id>` provider
  into a bare provider family, and the pooled client's media host carries the
  gateway's endpoint-profile resolver, so the generation runs in process
  through the configured endpoint with its stored credential. Nothing asks
  for a base URL or key that the gateway already holds. Affects every image
  route set to an endpoint profile.

## [0.15.4] - 2026-10-18

### Fixed

- A cold first start no longer exits on the event-loop watchdog. The first
  request of a signed-in caller builds that caller's service in a worker
  thread, which can take longer than the watchdog's 30 s on a fresh install
  (the engines import for the first time); the pre-warm check that every
  `/api/gateway` request runs on the event loop waited for the same lock,
  so `/api/health` stopped answering and the watchdog exited the gateway with
  code 75 (a `systemd` service restarted it; a gateway started in the
  background stayed down, and the installer's apps step then found no
  gateway). The check now answers at once while a build is in progress.
  Affects every fresh install and every first start after an upgrade that
  brings new engine packages.

## [0.15.3] - 2026-10-18

Windows fixes.

### Fixed

- **Local engines on Windows x86_64**: llama.cpp and Hugging Face (transformers) are supported
  engines there, as AbstractCore's `gpu` install setting says, and no longer show "Not for this
  computer". The gateway's host table (`engines_install.host_setting`) matches AbstractCore's
  `abstractcore.utils.install_settings.host_setting`, and a test compares the two for every host.
  Windows on ARM, Intel Macs and a Python under Rosetta still have no setting.
- **Installing Hugging Face on Windows** installs `abstractcore[gpu]` at the installed AbstractCore
  version with `--torch-backend=auto` (uv), so PyTorch is the CUDA build that matches the NVIDIA
  driver rather than PyPI's CPU build. The llama.cpp row on Windows points to the AbstractFramework
  installer, which adds llama.cpp's prebuilt CUDA, Vulkan or CPU build.
- **vLLM on Windows** says that vLLM has no native Windows build and that it runs in WSL2 or on a
  Linux machine the gateway can reach.
- **Workspace files on Windows**: opening or downloading a file from a run's workspace
  (`GET /runs/{run_id}/workspace/content`) works on Windows; the opened file is still checked to
  be inside the workspace, now through `GetFinalPathNameByHandleW`, so a junction out of it is
  refused.
- **Built-in protected folders on Windows** also cover Credential Manager's folders
  (`AppData\Roaming\Microsoft\Credentials`, `AppData\Local\Microsoft\Credentials`), the
  DPAPI keys in `AppData\Roaming\Microsoft\Protect`, and `AppData\Roaming\gcloud`.
- **`abstractgateway service status` on Windows** names the Run value
  (`HKCU\...\Run\AbstractGateway`) when nothing is registered, instead of the legacy Startup
  shortcut.
- **Console output**: `abstractgateway` and `abstractgateway-config` no longer stop with
  `UnicodeEncodeError` when their output is piped or redirected on Windows; a character the code
  page lacks is written as `?`.
- **Wording**: desktop apps' icons are in the notification area on Windows and the system tray on
  Linux, not "the menu bar"; the llama.cpp row names the Windows builds.
- **No console windows on the desktop**: when the gateway or its tray runs without a console
  (the login entry starts it with `pythonw.exe`), the programs it starts, such as `nvidia-smi` for
  the GPU meter every few seconds, no longer each open a console window for a moment
  (`abstractgateway.stdio_safety.hide_child_consoles`). Started from a terminal, child output still
  goes to that terminal.
- **The desktop Assistant opens without a console window on Windows**: the gateway starts it with
  `pythonw.exe` running its entry point; the `abstractassistant.exe` console launcher, started
  detached, opened an empty console window next to the app.

- **Image routes offer OpenAI-compatible endpoints**: an OpenAI-compatible endpoint connection (`endpoint:<id>`) that serves an image model is now offered for
  text-to-image and image edits. Before, `GET /api/gateway/vision/provider_models` listed only
  AbstractVision's own backends, which know one global OpenAI-compatible base URL and none of the
  gateway's endpoint profiles, so a relay serving `gpt-image-2` was never a candidate in the web console's
  image routes even though it answered both tasks when called directly. The catalog now adds every enabled
  `openai` / `openai-compatible` profile whose model list (its allowed models, else what its endpoint
  reports, probed with the discovery budget) holds a model of a known OpenAI image family (`gpt-image-*`,
  `dall-e-2` for both tasks, `dall-e-3` for text-to-image), or that declares the task in its
  `capabilities` (`image`, `text_to_image`, `image_to_image`, ...; every listed model is then offered).
  Only the image models are listed under the profile; chat models of the same relay are not. A request
  filtered to an AbstractVision backend carries no endpoint rows, and video and upscale tasks are
  unchanged. Running the selected route needs AbstractVision 0.3.34 and AbstractRuntime 0.10.3 (required
  by this release). Tests:
  `tests/test_endpoint_vision_catalog.py`.

### Changed

- Requires `abstractvoice>=0.15.1` (its command-line tools write piped output on Windows) and
  `AbstractRuntime>=0.10.3` (image routes on endpoint connections).

## [0.15.2] - 2026-10-18

### Fixed

- Browser apps left running by a previous gateway run are now stopped and
  replaced, not listed as started outside the gateway. When the gateway
  starts, an app of its own data dir (`<data dir>/apps/…`) still answering on
  its port is stopped — with its pid file, or found on the port by its command
  line — and the installed version starts in its place when the app is
  enabled. `apps launch`, `apps update`, the console's **Running** badge and
  the tray do the same when such a leftover holds the port, so an upgrade
  never leaves an older copy serving the app. A process the pid file names
  that ignores SIGTERM is killed after the stop timeout, and its record is
  kept until it is gone. A copy running from somewhere else (the development
  stack, `npx`, a service unit) is still listed as external and left alone;
  a port whose process this machine cannot identify is now said to be "not
  started by this gateway" rather than "started outside" it. Rows carry
  `external.kind` (`leftover`, `foreign`, `unknown`) and `external.detail`
  says which. Affects everyone whose gateway runs the browser apps, most
  visibly upgrades on Linux servers.
- The systemd user unit written by `abstractgateway service install` sets
  `KillMode=mixed`: the gateway stops its own children in order, and systemd
  kills whatever is left in the unit's control group when the unit stops or
  restarts. Re-run `abstractgateway service install` (or the installer) to
  rewrite the unit.
- An app that exits while the gateway is shutting down is no longer
  restarted by its crash supervisor.

## [0.15.1] - 2026-10-17

### Fixed

- Admin-configured provider connections are shared by default with every human
  and entity principal on the gateway. Historical root profiles marked
  `scope: user` are inherited too. New users can run workflows through the
  gateway's default endpoint without configuring their own provider or key.
  Admin setup shares connections even when an older client sends `scope: user`.
  The console says **Everyone on this gateway**; use stays
  separate from admin-only management. User-private connections, disabled
  providers, model allowlists and server-side credentials keep their boundaries.

## [0.15.0] - 2026-10-16

Requires AbstractRuntime 0.10.2 (the active-run index behind every `GET /runs?status=running|waiting`, and standard-library imports in the Code-node sandbox: `POST /visualflow/code/simulate` and the Code node itself accept `import json`, `re`, `datetime`… and refuse the modules that reach the machine, naming the reason). Dependency floors: `AbstractRuntime>=0.10.2` (base, `apple`, `gpu`). A Code node body that returns a value JSON cannot carry (a module, a function, a set…) now gets a sandbox error naming the value and its place in the simulate reply, where it used to be an HTTP 500.

### Added

- **Desktop tray: the gateway's own memory share** (operator 2026-10-16, "unloading a model doesn't completely free the memory"). The eject was clean all along — measured on the 27B (`Jundot/Qwen3.8-27B-oQ4e-mtp`): device memory 16.9 GB → 0, the gateway process 18.4 GB → 0.6 GB within a second, no growth over a second cycle — but the tray only showed the MACHINE-WIDE figure ("Memory 56 GB of 137 GB"), which other apps dominate, so freeing 16 GB barely moved it. The icon tooltip, the menu's meters line and the monitor window now add **this gateway 2.6 GB** (the process's physical footprint, which counts Metal buffers; RSS on older samples), and the "Model ejected" notification is a measured receipt — **this gateway 18.4 GB → 2.6 GB** from the samples before and after the eject — instead of the catalog size as "freed".
- **Desktop tray: Sessions** (operator-approved redesign, 2026-10-15). The menu opens on one line, `AbstractGateway — Running`, with a second only when there is news (steps in flight, pausing, paused, installing, not responding); the "Ready · N models loaded" and grey address lines are gone. **Addresses ▸** (was Copy Address) lists each address with where it reaches (`http://127.0.0.1:8080 · this computer`, `… · local network (Wi-Fi)`, `… · tailscale`); a click copies it. **Sessions ▸** (was Workflows) shows what is going on by the session's **title** (what you asked, or the automation's name — never a workflow id): **Running** (`🟢 <title> · step 4 · 2m 10s so far`; a row waiting for a timer, an email or a sub-run says so and stays here; a paused one reads `⏸ … · paused`) with **Pause**, **Resume** and **Stop…** on each row; **Need attention** — `🟡 <title> · approve \`execute_command\`` opens **Show and approve…**, a dialog with the tool and its full arguments and Approve / Deny / Cancel (an approval is never sent from a bare click), or **Deny** from the row; `🟡 <title> · a question` shows the question (you answer it in the Assistant or Code); **Scheduled** — each automation with the gateway's own schedule words (`⏱ Daily digest · Every day at 09:00 · next Fri 17 Oct 09:00`) and **Run now**, **Pause schedule** / **Resume schedule**; **Recent** — the last 24 hours (`✅ <title> · 7 steps · 1m 42s`, five rows then "…and N more"). Every row opens in Observer. Another account's session is listed but its controls are greyed, with the reason. The gateway-wide pause is now **⏸ Pause AbstractGateway** / **▶ Resume AbstractGateway** under Sessions, and the header reads `AbstractGateway — Paused`. Memory and GPU share one line. See [docs/tray.md](docs/tray.md#sessions).
- `GET /host/runs` items carry `title` / `title_source` (`automation` | `prompt` | `workflow`) and, for a waiting row, `wait` (`{kind: tool_approval | ask_user | paused | event | other, summary, tool, wait_key, run_id}` — `run_id` is the run that holds the wait: a sub-run's approval belongs to its parent row); the payload carries `caller_plane` and `observer_automations_path`. New `GET /host/runs/{run_id}/wait` (admin): the pending wait with the tool calls awaiting approval in full (`404 run_not_found`, `409 not_waiting`).

### Changed

- `GET /runs`: identical asks in flight at the same moment share ONE computation (keyed by the caller's plane and the exact query string, so two accounts or two filters never share a page; a page is never reused once it has landed, so a listing right after an archive or a cancel shows it). The Observer board, the desktop tray, the Assistant and the runner used to each trigger a full store scan for the same page.
- `GET /runs?archived_only=true` answers the empty page at once when no session is archived, instead of scanning the store twice to find nothing.

## [0.14.0] - 2026-10-15

Requires AbstractRuntime with `schedule@2` (the next runtime release). Dependency floors: `AbstractRuntime>=0.10.0` (base, `apple`, `gpu`), `abstractcore>=2.26.0` (base, `embeddings`), `abstractvoice>=0.15.0`. The speech-input row's served hint reaches AbstractCore through the Runtime facade (`config_facade.voice_input_hint`), keeping the gateway's import boundary.

### Security

- **No OS keychain, on any OS** (operator ruling 2026-10-10). Every secret the gateway seals — mailbox passwords and OAuth tokens, the OAuth sign-in apps, MCP header values, the named API keys kept for owner reveal — is now AES-256-GCM under ONE key per data folder, `<data dir>/secrets/sealing.key` (0600 in a 0700 folder, 32 bytes from `os.urandom`, made on first use), the same on macOS, Linux and Windows (Windows: modes best effort, NTFS permissions protect it). AbstractCore 2.26.0's `SecretVault` seals with a key file and never a keychain; the gateway hands it the data folder's key for every store (`security/sealing.py`, `EmailAccountStore(vault=...)`), and no gateway module imports `keyring` (a test fails if one does, and the email test suite fails any test during which `keyring` is imported). What the key file protects — copies of the data folder taken without `secrets/`; not code running as the gateway's user, as before with the keychain — and why backups must include `secrets/`: docs/security.md "Sealed secrets".
- **Upgrade from 0.13: the keychain is never read** (no keychain call, no password prompt). A mailbox sealed with the old macOS keychain key is marked on boot: `mailbox.state` `needs_reconnect` with "The mailbox credentials were sealed with the old macOS keychain key; connect the mailbox again — the new key lives in the data folder." (`GET /me/email`, `/admin/users`, `/admin/accounts`, the web and terminal Email cards, `notifications_unavailable_reason`), the watcher stops reading it, agent email tools are off for it, and one audit line `email.secret_key_migrated_to_file` per store. Connecting the mailbox again seals it under the new key. Stores sealed with the old per-store key file (`secret.key`) are opened and re-sealed automatically. OAuth sign-in apps and MCP header values sealed with the keychain key read as not set (the old file is kept as `secret.keychain-old.enc`, never read; one `secret_key_migrated_to_file` line each): enter them again — until then `GET /mcp/servers` rows (web and terminal MCP lists) and `GET /admin/email/oauth-clients` providers carry `needs_reconnect` with the sentence ("The MCP header values were sealed with the old macOS keychain key; enter them again — the new key lives in the data folder.", same for the sign-in app settings).
- An "Email result" asked for while the mailbox needs reconnecting fails ONCE with that sentence (never retried; `email.notification_failed` audit line). Every automation summary (list, read, create answer) carries `last_notification`: `null`, or `{channel: "email", status, at, sent_at, code, sentence, text}` for its newest "Email result" notice, `text` being THE line clients show ("Email result failed — <sentence>", "Email result sent"). The outbox rows carry `subject_ref` (`automation:<id>`, additive column).
- Named API keys sealed with the old keychain key are never opened: their item carries `reveal_unavailable: "Reveal unavailable: created before the key moved — create a new key"` (`revealable: false`; the web and terminal consoles show it), Reveal answers `404 reveal_unavailable_key_moved`, Revoke works, and new keys are sealed under the data folder's key. The old keychain items can be deleted by hand (`security delete-generic-password -s abstractcore-email`, docs/email.md).

### Changed

- **Publishing a workflow no longer rebuilds every service.** Publish (`POST /visualflows/{id}/publish`), upload (`/bundles/upload`, `/admin/workflow-catalog/upload`), promote and the email-tools switch now compile only the bundle files that changed (cached by path, modification time and size) into a new workflow registry and set it on the RUNNING runtime (`registry_swap`): no new runtime, LLM client or provider, so an in-process model is not loaded again and every session's prompt cache survives (the next turn reads `metadata.prompt_cache` exactly as without the publish). Before, each one rebuilt the whole host once per instantiated service: publish up to 24 s and promote up to 99.7 s in the live audit log, prompt caches lost each time. A service's runtime is rebuilt only when its workflows newly need a language model, tool execution or the memory store it was started without (`service_reload`, logged with the reason), and every service only on `POST /bundles/reload?full=true` (`full_rebuild`). A service whose workflows did not change does nothing; writing the shared workflow folder reloads every running service, a user's own folder only theirs. See [docs/architecture.md](docs/architecture.md#publishing-a-workflow).
- **Runs in flight keep their workflow across a publish.** A run ticks the spec it resolved: a new version is a new workflow id, and a version replaced in place (drafts, `overwrite: true`) or removed pins its RUNNING/WAITING runs to the spec they had until they end. Runs started after the publish get the new one. Their sub-workflows follow them: a child started after the overwrite runs the version its parent started on (the parent's pinned registry answers the runtime's sub-workflow lookup; a child run inherits its parent's pin).
- **One service per data directory under user auth.** A caller without a signed-in principal is given the admin's default-runtime service instead of building a second service (second runtime, model client and runner) over the same directory.
- The admin catalog upload (`/admin/workflow-catalog/upload`) runs its reload off the event loop like the other publish routes.
- The console's OpenAI API page offers named API keys instead of your gateway token: the token is no longer shown on the page (no eye, no Copy), and **New key** makes a named key instead of replacing your gateway token. An account's gateway token is still accepted at `/v1` for compatibility. Sign-in keeps the typed token in the browser as before. The snippets show `<your key>` until you make or reveal a key, then that key in clear.
- The 401 at `/v1` says what to do: "Incorrect API key provided: it is not a key of this gateway, or it was revoked. Make a key on the gateway's OpenAI API page." (no key: "You didn't provide an API key: make one on the gateway's OpenAI API page and send it as Authorization: Bearer <key>.").
- **The creator configures their entity** (operator ruling 2026-10-08, R16.5). An entity's settings — mind (`PUT /entities/{name}/substrate`), voice, tools per phase, instructions (`prompt`), skills, plus archive, unarchive and its Active switch — are changed by an admin or the entity's creator, within what the admin authorised: the creator picks among the models the gateway offers (`GET /discovery/providers/{provider}/models`) and the voices it offers (`GET /voice/voices`), never gives a tier-2 tool (`execute_command`; keeping or removing one is fine), and stays within the workspace caps (round 11). Outside the bound: `403` `not_offered` / `admin_only_tool` with a sentence naming what is offered. Anyone else: `403` "Only an admin or <entity>'s creator can …" (404 when they can't see it), and the entity never changes its own settings. The settings routes are ONE route-table row (required role `admin_or_creator`) decided by `entity_settings_access.entity_settings_guard`, a dependency of both entity routers. Lifecycle acts (sleep/wake, personal time, work order, tasks, memory review and rebuild, maintenance windows, capability map, mounts) stay admin-only. New: `GET /entities/{name}/access` (`{can_configure, as, reason, admin_only_tools, admin_only}`), `POST /me/accounts/{id}/unarchive`, `PUT /me/accounts/{id}/active`, `GET /me/accounts?include_archived=true`, `actions.configure` on every Accounts row. Each decision is on the request's audit line (`entity_settings: {entity, setting, actor, as, outcome}`) and the entity's history markers carry `by` and `as`. Console: the creator's Manage dialog edits mind, voice, tools (a tier-2 box stays off with the gateway's sentence as the kit tooltip) and instructions; the Active switch, Archive and Unarchive work for the creator; **Show archived** is offered to members. An admin always can, wherever the entity lives: an admin's `/entities/{name}/…` request (and Accounts' Active / Archive / Unarchive) is served by the runtime plane that holds the entity (a member's entity lives in the member's plane; before, the admin got 404 there while Accounts listed it), and the admin's Accounts census covers every plane. Tests: `tests/test_r16w6_entity_settings_authz.py` (creator / admin / other member / the entity itself per route, bounds, audit, markers, archive/unarchive/Active), `tests/test_r16w6_admin_cross_plane.py` (admin on a member's entity: access, settings, lifecycle, Accounts), `tests/test_gateway_console_browser_r16w6.py` (browser).
- **Two roles: admin and member** (operator ruling 2026-10-08). A member is a human account (role `user` on the wire) or an entity account; there is no viewer or read-only role. `POST /admin/users` and `PATCH /admin/users/{id}` refuse any other role with `400 unknown_role`; the console's Create user offers **Member** and **Admin** only (the "Read-only — can look, cannot change anything" option promised a restriction the gateway never enforced), and the Accounts chip, legend and tooltips say **Member**. Docs: security.md "Roles: admin and member" and "Who configures an entity", api.md, entities.md, console.md.

### Added

- Test: an automation created on 0.13.x (`schedule@1` `start_at + every`, no `time_zone` on its binding, no account preference) serves the same summary block as a round-16 one on create, GET and the list — `time_zone` (the host zone), `next_run_at` (= `next_fire_at`, kept), `next_run_local`, `schedule_text`, `schedule_rule_text` — on its unchanged 24 h grid (`test_a_0_13_repeat_automation_serves_the_whole_block_and_keeps_next_fire_at`).

- Automations: calendar schedules. The trigger `schedule@2` takes `{kind: "daily", at: "08:00"}`, `{kind: "weekly", days: ["mon", "thu"], at}`, `{kind: "monthly", day: 1..31 | "last", at}`, plus `every` and `once` (a `once` may give a wall time `at`), evaluated in the automation's `config.time_zone` with daylight saving handled. A rule sent without a time zone gets the owner's account time zone; a revision without one keeps the automation's zone. `schedule@1` automations and requests work unchanged. See `docs/automations.md`.
- Every automation summary (list, read, create answer) carries `next_run_at`, `next_run_local`, `time_zone`, `schedule_rule_text` and `schedule_text`, the one sentence clients show for the schedule ("Every day at 08:00 (Europe/Paris) · next Fri 9 Oct 08:00"; a fixed UTC interval names the zone of the times it shows: "Every 8 hours (UTC) · next Fri 9 Oct 08:00 (Europe/Paris)"). `next_fire_at` stays. Occurrence rows use the same rule sentence ("schedule: Every 30 minutes (UTC), tick 5").
- `POST /api/gateway/automations/schedule-preview`: what a trigger would do if saved now (normalized trigger, sentences, first run, `first_run_sentence`); nothing is stored.
- Account preference `time_zone` (`GET/PUT /api/gateway/accounts/{account}/preferences`): an IANA zone or `null` for the gateway default, the time zone of the computer the gateway runs on. The GET adds a `time_zone` block with the default, the effective zone and the list of zone names.
- **Every publish/promote/upload says what it reloaded**: the response carries `reload: {ok, kind: "registry_swap"|"service_reload"|"full_rebuild", services: [{service, kind, duration_ms, ...}], unchanged_services, duration_ms, sentence}` (`PublishVisualFlowResponse.reload`, the upload and catalog responses, `/bundles/reload`), and the request's audit log line records `reload: {kind, duration_ms, services}` next to its `duration_ms`. See [docs/api.md](docs/api.md#what-a-publish-reloads).
- **Named API keys for the OpenAI API.** Each account makes its own keys for `/v1`; one key can serve every app, and separate keys are optional, for revoking one app without the others. **New key** on the console's OpenAI API page asks for a name ("laptop Cursor"), puts the key (`sk-agw-...`) on the clipboard at once and keeps it shown, with **Copy** (kit tooltip, "Copied") and **Hide**, until Hide: resizing, a re-render or visiting another page does not lose it (web and terminal console). The page lists each key's name, when it was made, when it was last used and from which address, and its fingerprint; **Revoke** asks **Revoke** / **Cancel** and refuses the key from the next request on (`401 invalid_api_key`), leaving the account's other keys working. A key works at `/v1` only: anywhere under `/api/gateway/`, sign-in included, it answers `401` "This is an API key for /v1; sign in with your gateway token." and never counts toward the sign-in lockout. Requests run as the key's account and obey its OpenAI API switch (`403 openai_api_off`) and Active state (`403 account_inactive`). The request log names the key (`key_label`, `key_fingerprint`; the Recent requests table shows it under the account), and making or revoking a key is an audit line (`openai_key_change`, name and fingerprint, never the key). Admins see every account's keys in **Accounts → OpenAI API** (never a key) and revoke any of them. Routes: `GET`/`POST /api/gateway/me/openai-keys`, `DELETE /api/gateway/me/openai-keys/{fingerprint}`, `GET /api/gateway/admin/accounts/{id}/openai-keys`, `DELETE /api/gateway/admin/accounts/{id}/openai-keys/{fingerprint}`. Keys are checked against PBKDF2 hashes with their fingerprint in the user registry (`users.json`, each account's `openai_keys`, written only for an account that has keys: existing registries load and save unchanged); last use is kept in `auth/openai_key_usage.json`. See [docs/openai-api.md](docs/openai-api.md#api-keys).
- **Owner reveal** (operator feedback 2026-10-09: show-once meant "if I forget the key I must regenerate and reconfigure every app"). A key's owner, and only its owner, can see it again: **Reveal** (eye, kit tooltip) and **Copy** on each row of their keys, `POST /api/gateway/me/openai-keys/{fingerprint}/reveal` → `{key, item}`; anyone else gets `403 not_owner`, admins included (they see fingerprints; `POST /api/gateway/admin/accounts/{id}/openai-keys/{fingerprint}/reveal` always answers 403). Each reveal is an audit line (`openai_key_change` `action: "reveal"`, name and fingerprint, never the key; a refused attempt `reveal_refused`). Keys are then also kept encrypted at rest in `auth/openai_key_secrets/` with the same sealing as email credentials (AbstractCore's SecretVault: AES-256-GCM, key in the OS keychain, a `0600` key file when there is none); the registry marks such a key `sealed`. The admin setting **API keys can be revealed by their owner** (Access card; `POST /api/gateway/admin/core-endpoint {"owner_reveal": false}`, default on, in `config/core_endpoint.json`) restores show-once: every sealed copy is erased at once and keys made from then on are hash-only (reveal answers `404 reveal_off`; a key made while it was off stays `404 not_revealable` after it is turned back on). Key items carry `revealable`, the status `owner_reveal`. A key store that can't be written (keychain locked) leaves a working, hash-only key. The trade-off is explained in [docs/security.md](docs/security.md#openai-api) and [docs/openai-api.md](docs/openai-api.md#reveal-a-key-again). Tests: `tests/test_openai_api_keys.py` (owner reveal 200 + audit line, encrypted at rest, other user / admin 403 with admin list 200, setting off = hash-only + 404, unwritable store), `tests/browser/core_endpoint.mjs` (clipboard, Copied, kept across re-render/resize/page change, examples filled, Reveal/Copy, setting off).
- Console → Accounts → **Preferences**: the account's **Time zone** (R16.1), the kit's time-zone picker (islands `mountTimeZonePicker`, ui-kit 0.8.7): label, help and the IANA names come from the gateway's `time_zone` block, **Gateway default (<zone>)** first (= `null`, this computer's zone), type to search, a pick is one `PUT {"time_zone": …}` at once ("Saved." / "Not saved." + the gateway's sentence). A preferences answer without the block fails loud in the modal. Islands and themes re-synced from the kit. Tests: `tests/test_r16w2_console_time_zone_browser.py`.
- Terminal console (`abstractgateway-console` 0.16.0, unreleased): the same **Time zone** row in **Preferences — <id>** on the redesigned console, a searchable list over the gateway's served names with **Gateway default (<zone>)** first; a pick is one `PUT {"time_zone": …}` at once. Tests: `console-tui/tests/r16w2_time_zone.rs`.
- `GET /api/gateway/voice/defaults`: the speech-input entry carries AbstractCore's served `hint` `{code, sentence, route}` when there is one (on Apple silicon, a faster-whisper route runs on the processor while mlx-whisper runs the same model on the GPU). The console's defaults grid shows the `input.voice` row's `route_hint` sentence verbatim (it names where to act).
- The fallback transcription model list offers `large-v3-turbo` and covers the `mlx-whisper` engine.

## [0.13.1] - 2026-10-08

Requires AbstractRuntime 0.9.1, AbstractCore 2.25.1 and AbstractAgent 0.3.19 (installed automatically). The terminal console `abstractgateway-console` 0.15.1 matches this release; see [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md).

### Fixed

- **A gateway no longer restarts when the computer wakes from sleep.** A wake can make the monotonic clock jump by minutes while the event loop is alive; the watchdog could read that jump as a hang, and its faulthandler backstop could fire at the same moment (exit code 1, no incident file). The watchdog now fires on loop progress, not on a clock delta: over the limit it waits one more tick and acts only if the loop did not tick (a live loop leaves one `[WARN] … the event loop resumed after …s; not restarted` line). The GIL-independent backstop is now a small separate process fed one heartbeat per tick, with the same re-check; it dumps every thread through faulthandler (`SIGUSR1`), writes a backstop incident file and kills the gateway only when there is no heartbeat at all, and it exits as soon as the gateway is no longer its parent (it never signals a pid number on its own). Windows keeps faulthandler's timer, without the re-check. When the watchdog fires it stands the backstop down first and writes the incident file before the long stack dumps, then exits 75. A real hang still exits within the limit plus two ticks.
- **Streamed speech never blocks the event loop and is bounded.** `POST /runs/{id}/voice/tts/stream` (`voice_stream.py`): one permit of the voice synthesis bound (`ABSTRACTGATEWAY_VOICE_MAX_CONCURRENCY`) per stream, held until its engine thread is done (also after the client left); past the bound a request waits one second, then gets 503 "Read aloud is busy: N voice syntheses are already running on this gateway …". The engine setup and the engine's events run on worker threads; the response body only awaits a bounded queue (it holds no worker thread and yields between chunks; a slow client makes the engine wait). An engine busy for more than a second (another stream, or the model using the machine) is announced with a first line `{"type": "queued", "message": "Waiting for the voice engine: …"}`. The engine's stream is closed on its own thread when the client leaves. Time to first audio is unchanged (one sentence of synthesis).
- **Read aloud is never a wait of the run, and a restart can no longer leave one.** With AbstractRuntime 0.9.1 the stream records its child run already completed when it ends (no `WAIT_EVENT abstractcore.voice.tts.stream:<uuid>` while audio streams; the apps showed that waiting record as "Waiting for an event › Streaming voice synthesis is running."). The runner closes any such wait left by an older process at startup: the child run completes with "Read aloud was interrupted because the gateway restarted; the audio was not finished. Press Read aloud again." and the conversation goes on.
- **One replay helper for buffered request bodies.** The security middleware and the core endpoint's internal sub-requests build their replayed `receive` through `asgi_receive.replay_body_receive` (after the body it waits on the connection, or until cancelled for a sub-request). The core endpoint's sub-requests answered "empty body" forever after the body, the same busy loop 0.13.0 fixed in the middleware. A structural test fails if any module builds its own replay.
- **Upgrading from 0.9.x no longer drops a user's allowed folders**. The 0.13.0 workspace migration filtered the old allowed folders by a guessed root (the folder the gateway was started in, usually your home folder) and then kept no row for it: folders under it vanished from Accounts → Workspaces and the API, without being listed as dropped (access was not lost, since the posture allows everything not refused). The migration no longer uses the guess. A store 0.13.0 already migrated is repaired once at the next start from the old block it kept (`_migrated.workspace_policy_v1.old`): the lost rows come back (a path already listed keeps its mode), recorded under `_migrated.workspace_policy_v1_repair` and in the audit log (scope `migration_repair`).
- **Console → Multimodal: the route and the capability never overlap, and Weights says one sentence.** The route pill was a grid item that gave its column no minimum width, so the table shrank the column under it and the pill was painted over the capability name in every row; it is now a plain box that never shrinks, the capability name wraps in its own cell. The Weights cell shows the state pill and AbstractCore's one short sentence (`summary`: "In the Hugging Face cache.", "Not in Piper's voice folder."); the probe's detail, the fix and the evidence path are the pill's kit tooltip (focusable) instead of a ten-line cell. Route actions are icon buttons with kit tooltips (Edit, Clear, Download; a missing download tool shows a copy button for its command), the model id is capped by viewport, Source is a plain note: the grid stays a table from 1280 px and turns into cards below. Every provider a route can name now has a weights answer (AbstractCore 2.25.1): the Voice Input row reads "installed" with its snapshot for faster-whisper `large-v3`. The terminal console's `w` notice carries the same sentence. Tests: `tests/test_r14w7_multimodal_layout_browser.py` (no overlapping boxes in any row at 1680/1440/1280/834, light and dark).
- **No "Advanced" disclosure anywhere in the console.** What they hid is a visible section named for its content, with the terminal console's names: Email **Recipients and limits** and **Sign-in app**, Create user **Runtime and tenant**, Configure provider **Visible models**, Create entity **Optional configuration**; Network shows allowed origins and proxy trust inside **Reached through another address?**; Workflows lists **Other workflow types** as a named group and the streamed-replies CLI line as a plain sub-line. Tests: `tests/test_r15_console_no_advanced_browser.py`.
- **Console tables keep their columns and come back from cards.** An actions cell laid out as a flex box left the column grid (the Providers table's Actions cell no longer matched its header and broke the row border); every actions cell is now a table cell. A table the console turned into cards is re-measured on every resize and content change instead of being judged against the width recorded when it stacked, so it is a table again as soon as it fits (it could stay as cards after the window grew back, or after a long value went away). Tests: `tests/test_r15_table_layer_browser.py`.
### Added

- **Per-account client preferences** (`GET`/`PUT /api/gateway/accounts/{me|account}/preferences`): the gateway keeps each account's default workflow per app (`default_workflow` {`abstractcode.agent.v1`, `abstractassistant.agent.v1`}: a workflow, or `null` for the gateway's per-app default, which stays the admin setting `agents.default_workflow.<interface>`). Only declared keys are accepted; a workflow the account may not run is refused with a sentence and nothing is stored. Anyone sets their own; an admin any account's; an entity's by an admin or its creator. Each app row carries `gateway_default_label` ("Gateway default (<name>)"), the account's `state` (default, set, broken with the reason), what a run would start (`effective`) and the `choices`. The Assistant and AbstractCode now read and write it instead of keeping the choice on the device.
- Console → Accounts: a **Preferences** icon button on every row (tooltip "Default workflows of <name>") opens the account's default workflow per app; "Gateway default (<name>)" first, the account's runnable workflows next, a change applies at once ("Saved." / "Not saved." + the gateway's sentence). Accounts rows carry `actions.preferences`. The Actions column is sized for seven icons (the table still never scrolls sideways from 1024 px).
- **Watchdog incident file and "Last restart".** Before exiting with code 75 the event-loop watchdog writes `<data dir>/incidents/watchdog-<UTC stamp>.json` (when, how long, the innermost frame of the event-loop thread, the innermost gateway frame, the requests being served, the loop stack) and `watchdog-<stamp>.threads.txt` (every thread's stack); the log says where. The next process reads the newest at startup: `GET /api/gateway/host/runner` gives admins `last_hang {at, blocked_s, reason, top_frame, dump_path, file, line}`, shown in the console's Resources page (Gateway card, **Last restart**: "Gateway restarted at <time> after a hang — <reason>" with the stack dump's path; the kit tooltip names the frame, the dump and the incident file). The JSON also carries `stamp`; its shape is documented in docs/deployment.md ("Incident files").

### Security

- **Local pages in `browser_probe` stay inside the run's workspaces** (AbstractCore 2.25.1, AbstractRuntime 0.9.1). A local page is served to the headless browser from a private loopback origin limited to the files the run may read, never as `file://`, so a page in an allowed workspace can no longer show a refused folder's files through `<img src="file:///…">`, `../` links or symlinks; refused loads are listed in the report. Docs: security ("Browser probe").
- **Linux command sandbox: nested workspaces** (AbstractCore 2.25.1). An allowed workspace inside a refused folder is now reachable under bubblewrap too (it failed closed before); see security ("Command sandbox").
- **macOS command sandbox: the shared temp folders are denied** under "Deny everything, allow listed workspaces" (AbstractCore 2.25.1): `/private/tmp` and `/private/var/folders` join user data; system folders stay readable and unwritable. See security ("Command sandbox").

### Terminal console

- `abstractgateway-console` 0.15.1: workspaces on Accounts like the web console (`E` Eligible workspaces,
  `w` on every row, the kit's words), per-account Preferences (`p`), the memory and compute line in the title bar,
  the **last restart** row in F3; the separate Workspaces page is gone (`W` opens Accounts). See
  [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md).

## [0.13.0] - 2026-10-05

Requires AbstractRuntime 0.9.0, AbstractCore 2.25.0 and AbstractVoice 0.14.0 (installed automatically). The terminal console `abstractgateway-console` 0.15.0 matches this release; see [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md).

### Fixed

- **A Read aloud during a generating turn no longer hangs the gateway** (the 2026-10-04 21:23 watchdog restart, exit 75). A write request without a Content-Length (the console's `/apps/<id>/` proxy streams request bodies, so Code opened from the console sends its Read aloud chunked) is buffered by the security middleware and replayed to the app; after the body the replay answered "empty body" forever without waiting. A streaming response listens for the client leaving by looping on `receive()`, so the stream became a busy loop on the event loop: nothing else ran, health probes failed, and the watchdog restarted the gateway after 30 s. The replay now hands over to the connection's own receive after the body. Every POST streaming endpoint reached by a chunked client had the same hole.


- The installer's pending apps upgrade (`apps-upgrade.pending`) no longer brings an app updated in place from the Apps page back down to the installer's version.
- The Apps card's text buttons (Install, Open, Update, Stop, the terminal app's buttons) show the kit tooltip instead of the browser's native one.
- **Apps → Assistant opens the Assistant it reports.** With the package installed and an old `AbstractAssistant.app` also present, the card showed the package's version but **Open** started the app bundle. The gateway now reports, opens and watches one Assistant: the installed package, else the bundle. When the other one runs, the Apps card and the tray say so in one sentence ("Another Assistant is running: /Applications/AbstractAssistant.app 0.5.0 — quit it to use 0.13.0") and **Open** still starts the installed one (`desktop.other_running` on the app row).
- The tray's Workflows submenu said "No runs in the last 24 hours" while runs were active: automation occurrences (whose parent is their controller) were left out, the run page was cut before sub-runs were filtered out, and runs that started more than 24 hours ago were hidden while still running.
- `/v1/chat/completions` checks `response_format` through AbstractRuntime's `structured_facade` instead of importing AbstractCore, so the gateway again reaches AbstractCore only through AbstractRuntime (the import-boundary test is green). Requests and answers are unchanged.
- **The agent knows its workspaces.** A run that names no `workspace_root` writes a relative path such as `out.txt` to its conversation's private session folder (`<data dir>/workspaces/session-…`; a run without a conversation, its own `<data dir>/workspaces/<run>`). The agent's workspace context lists each allowed workspace with its mode (`(read-only)` / `(read & write)`, the level's narrowing included), plus `Everything else: (…)` under "Allow everything, refuse listed workspaces". Needs AbstractRuntime 0.9.0. Docs: console, security, configuration, api.
- **Sound effects have a length.** `POST /api/gateway/runs/{run_id}/music/generate` takes `seconds` (same value as `duration_s`; 400 when the two disagree, 422 outside 0–3600) and the console **Sandbox** shows a **Length (seconds)** field in SFX (default 5) and Music (default 30) mode. With AbstractMusic's matching fix the `output.sound` route runs its own model (`stabilityai/stable-audio-3-small-sfx`) for the requested length: "laser gunshot" with 3 seconds is a 3.0 s clip (it was a 30 s clip from the music checkpoint).
- `POST /runs/{run_id}/voice/tts/stream` prepares the stream (run load, durable child run, engine call) off the event loop: the gateway keeps answering `/api/health` and every other request while speech is set up and synthesised.
- `GET /api/gateway/about` (and every About that reads it) reports the AbstractFramework release the installer recorded (`bootstrap.env` `FRAMEWORK_VERSION`) before the `abstractframework` package metadata, so installer installs show the right AbstractFramework version.
- Models page: the filters-in-use label no longer overlaps the "N of M models" count on a narrow screen.

### Security

- **Commands are sandboxed by the operating system.** Every process-spawning tool (`execute_command`, `shell_exec`, the local helpers) runs inside an OS sandbox built from the run's effective workspaces: macOS `sandbox-exec`, Linux bubblewrap or Landlock. These are the keys the file tools read: private workspace read & write, allowed rows with their modes, refused rows, built-in refusals, the posture's default. Before this, a run that refused `~/Desktop` could still `ls` it through `execute_command`. With no sandbox on the host, commands are refused with one sentence. The new flag **`abstractgateway serve --unsandboxed-commands`** (also `runner`; off by default, no environment variable) re-enables them unsandboxed; it is audited at boot as `command_sandbox_configured`. The gateway sets AbstractCore's host policy once per process at boot (`command_sandbox.configure_at_boot`): every command starts from the gateway's scrubbed environment, the same scrub as the apps (no token, secret, password or key, nothing `ABSTRACTGATEWAY_*`/`ABSTRACTCORE_*`). `GET /workspace/policy` and `GET /discovery/tools` carry `command_sandbox` `{state, kind, line, sentence, unsandboxed_commands_allowed, configured, flag}`. In `/discovery/tools`, process-spawning rows carry `sandboxed: true|false` and `sandbox` ("Sandboxed to this run's workspaces"). The web console shows the line under the Accounts head with the kit tooltip ("Commands sandboxed: macOS sandbox-exec" / "Commands refused: no sandbox on this host" / "Unsandboxed commands allowed (flag)"); the terminal console shows it on its Workspaces page. Each command's enforced paths ride the run ledger (the runtime's `_sandbox` stamp) and the tool result (`sandbox`). Needs AbstractCore with `abstractcore.tools.sandbox` and AbstractRuntime with `SANDBOXED_TOOL_NAMES` (round 12); floor `abstractagent>=0.3.18` (its Python execution runs in the sandbox). Docs: security (new "Command sandbox"), configuration, api, console.
- **Workspaces: the most specific row wins.** Rows may nest in any combination, at every level (gateway, account, session, run). Refusing `/Users/me` while allowing `/Users/me/projects` (read & write) is valid: the child is reachable and the rest refused. A refused row inside an allowed one refuses that subtree. The round-11 refusal of a row nested under a refused row is gone. Caps still bind: a row below the gateway never exceeds the gateway's most specific row at its path. Built-in refusals are absolute: a read-only or read & write row inside one is refused with `'<path>' is inside the built-in refused workspace '<built-in>'.` at every level, at the dry run, and in in-process clamps. The one exception is the account's own conversation folders inside the data folder. The effective set, its line, the run-start keys (refused rows → `workspace_ignored_paths`, resolved by the runtime with the same longest-prefix rule), the server file routes and the run workspace browser all follow the rule.

### Changed

- **Automations follow your default workspaces at each run.** An automation saved with **Use my default** now stores `target.input_data.workspace = {"configured": false}`. Before, the gateway froze a snapshot of the default (`workspace_allowed_paths` …) into the definition, so a wider default never reached it, and a client echoing that snapshot narrowed it. Each occurrence now resolves session > account > gateway when it is admitted, through AbstractRuntime's `Runtime.set_occurrence_input_resolver`, wired for each plane's owner by the bundle host. The definition keeps only a fail-closed fallback: the built-in denies and `workspace_only`. Derived keys echoed with `configured: false` are ignored. A definition saved before this change (no payload, gateway-derived keys at the account level) is recognised and followed the same way. **Security fix (since round 11):** every automation, including one with an explicit choice, is now re-checked against the current policy when each occurrence is admitted. Before, an explicit choice kept the keys derived when it was saved, so a workspace the admin refused or capped read-only afterwards stayed reachable, sandbox included, until someone edited the automation. Save-time derived keys are never trusted. The stored choice is re-clamped to the current eligible set and caps, and each dropped or lowered row is recorded with the gateway's sentence under `_gateway_workspace.clamped`. Requires abstractruntime with `set_occurrence_input_resolver`; the host refuses to build without it.

- Console islands and console themes re-vendored from ui-kit 0.8.5 (round 13). In the kit, the schedule dialog gained a Workspaces slot and lost its Advanced disclosure, and tool rows gained a `.af-tool-row__state` badge style. The islands bundle only picks up its version string and the new component CSS; the themes only their provenance hash. The round-11 islands test now accepts kit 0.8.3 or later.

- **Apps: the status badge is the start/stop control.** On every Apps card (web console and terminal console) **Running** stops the app and **Stopped** (or a crash) starts it, in one click as Install already is (`POST /apps/{id}/stop` / `/launch`, the requests the old buttons sent); the separate **Stop** and **Start** buttons under Technical details are gone (Open stays). The Assistant's badge quits the Assistant this gateway opened (`POST /apps/assistant/stop` now quits it; any other running Assistant is refused with 409 `started_outside_gateway` and left alone) and opens a stopped one. An app started outside the gateway shows the badge disabled with "Started outside the gateway — stop it where it was started"; for a user who is not an admin every badge is disabled with "Only an admin can start or stop apps". Every apps row carries the badge (`status_control {label, tone, busy, action, enabled, tip}`), so both consoles say the gateway's words: the web console as a button with the kit tooltip (focusable, Enter or Space; "Stopping…"/"Starting…" while its request runs), the terminal console as a selectable status cell (→ onto it, ← back, Enter or Space; `s` anywhere; the hint line says the tooltip). An installed, stopped app's badge reads **Stopped** (was "Installed").
- **Workspaces: three levels, no shared workspace** (supersedes the 0.13.0 "two dimensions", "shared workspace" and "accounts narrow" lines below). The **gateway** policy defines the eligible set: the posture (*Deny everything, allow listed workspaces* / *Allow everything, refuse listed workspaces* with a default mode) and rows whose mode (Read-only, Read & write, Refused) is a cap; built-in refusals stay; a fresh gateway allows everything, read & write. An **account** (person or entity) picks its own default subset with the same shape (`GET/PUT /api/gateway/workspace/policy/{account|me}` → `{account, configured, posture, default_mode, folders}`; `{configured: false}` follows the gateway): any path inside the eligible set, at most at its cap. A **conversation** picks its own subset (`GET/PUT /api/gateway/sessions/{id}/workspaces`, stored by the gateway in the owner's plane, before or after the first run; "Use my default" = `{configured: false}`), and a run may carry a one-off `workspace` (start body or `input_data.workspace`; an automation keeps it in `target.input_data.workspace`, an older `workspace_allowed_paths` list is converted). Every door resolves run > session > account > gateway, clamps to the eligible set and caps (a client never widens: refused at the HTTP doors; at the in-process doors dropped or lowered and recorded with its sentence as `_gateway_workspace.clamped`, shown by `GET /runs/{id}/workspace`) and records `_gateway_workspace.{level, summary}` on the run. `GET /api/gateway/workspace/effective/{account}[?session=]` answers `{level, posture, default_mode, folders: [{path, mode, cap, source}], summary, gateway_summary}`; `POST` on the same route is a dry run for an unsaved payload. Every refusal is `400 {"detail": {"reason": "workspace_refused", "message", "path"}}`. `shared_workspace` is gone (a PUT carrying it: "list it as a workspace"), as are `builtin_never_allowed` (now `builtin_refused`) and the run key `workspace_shared_path`. Entity workspaces are set by admins and the entity's creator. Migration at serve start (`_migrated.workspace_policy_v2`, audited, idempotent): posture "Allow everything, refuse listed workspaces", the old shared workspace a listed read & write row, rows kept as caps, each round-9 account entry a configured account layer. Docs: api, security, configuration, architecture, maintenance.
- **Every entity has a gateway account.** Entity homes created before entity accounts existed (on older gateways, for example castor and mnemosyne) get one at serve start, minted like a creation (roles `entity`, token discarded), audited (`entity_account_created`, reason `migration`), once. Every Accounts row that is not archived offers the workspace action; "This entity has no gateway account yet" is gone.
- **Console: Accounts → Workspaces on the three-level model (no shared workspace).** **Eligible workspaces** (administrators; the button that was "Shared workspace & allowed workspaces") holds the gateway's set: the posture, **Everything else**, and rows whose mode (**Read & write** / **Read-only** / **Refused**) is the cap no account can exceed, with the gateway's own data directory and credentials shown as always refused. The workspace icon on every Accounts row (users, entities — legacy ones included — and your own; an entity's for its creator and administrators) opens that account's level: the line "Gateway: …", **Follow the gateway policy** as a switch, the account's own posture and rows, a mode above a workspace's cap greyed with the tooltip "The gateway allows this workspace read-only". Both dialogs are the kit `WorkspaceChooser` (ui-kit 0.8.2, islands re-synced), the same component and words as the apps; every change is one `PUT`, a refusal shows the gateway's sentence with "Not saved.", there is no Save button. The console no longer path-checks rows itself (the gateway's `PUT` answers the sentence).
- **Apps: every row shows an available update, and the Assistant updates in one click.** The Assistant's card reads the newest `abstractassistant` from PyPI and offers **Update to x.y.z** beside **Open**, as the browser apps now do too (it was under Technical details): the install job with `abstractassistant==<latest>` and the gateway's own pins. An Assistant the gateway opened is quit and opened again on the new version, signed in; one started elsewhere is left alone with "Quit it and open it again to run x.y.z". An app started outside the gateway shows "Latest x.y.z · Started outside the gateway — update it where it was installed", with no action; an Assistant installed from a source checkout (editable, read from its `direct_url.json`) shows the version its checkout's `pyproject.toml` declares and "Latest x.y.z · Installed from a source checkout — update it there", with no action. An update whose requested version did not land fails ("Asked for 0.14.0, but 0.13.0 is still installed — not updated.") and restarts nothing. Label and tooltip come from the gateway (`update_label`, `update_tip`), the same in the web console (kit tooltip) and the terminal console (`u`, with the tooltip as its confirmation). The npm registry, PyPI and GitHub share one cache (10 minutes, 1 minute after a failure), so a version published while the gateway runs shows up without a restart.
- **Terminal console Workspaces page parked.** `abstractgateway-console`'s **W Workspaces** shows one sentence, "Workspaces are managed from Accounts in the web console; the terminal console follows in the next update.", and sends no request: it no longer calls the routes this release removed (`/admin/user-workspace-policy`, `/workspace/policy/self`, the runtime-config `workspace_*` keys). Its Runtimes knobs no longer list workspace settings.
- **Console top bar: a memory and compute line replaces the address.** Memory used of total (%), GPU busy % and the number of loaded models — the desktop tray's glance — from the Resources data (`GET /api/gateway/host/state`), refreshed every 5 seconds while signed in and the browser tab is visible. Its tooltip lists the real values (RAM, accelerator heap, model weights, KV caches, GPU load); a click opens Resources. The address and its copy button left the top bar: every address, with **Copy**, is on the Network page.
- **Tray Workflows submenu: what runs now comes first.** Running runs, then runs waiting for a person or an event, each with the time elapsed so far, then the runs finished in the last 24 hours, newest first; each row opens **Open in Observer** (signed in, at that run). The tally reads `Now: 2 running · 1 waiting — last 24 hours: 3 done`.
- `GET /api/gateway/host/runs` lists turn roots in the runtime's sense — automation occurrences included, automation controllers and sub-runs not — with `activity` (`running` when the root or a run below it runs, `waiting`, `done`), `observer_path` and `active_count`. Active rows are always listed, whatever their age and whatever `limit`; finished rows are windowed on their last update.
- **Apps page has no settings disclosures.** *Advanced: apps settings* and *Advanced: backlog settings (Continuum)* are gone: the gear in the Apps toolbar opens **Apps settings**, the gear beside Continuum's Open opens **Continuum settings** (backlog folder, exec runner and process manager as switches). Every row applies on its own (a field on blur or Enter, a switch at once) and says "Saved" beside itself; there is no Save button.
- **The backlog folder and the backlog exec runner read no environment variable.** The folder is the `--backlog-root` launch flag, the saved setting, or the gateway's own folder; the runner is `--exec-runner on|off`, the saved setting (the switch in Continuum settings), or off. A value an older launcher still exports (`ABSTRACTGATEWAY_TRIAGE_REPO_ROOT` / `ABSTRACT_TRIAGE_REPO_ROOT`, `ABSTRACTGATEWAY_BACKLOG_EXEC_RUNNER` / `ABSTRACT_BACKLOG_EXEC_RUNNER`) is stored once as the saved setting (at the next start), then the variable is ignored.
- **Workflows for non-admins**: "Used by" shows the apps' plain names (the interface id is the tooltip) from the new `interfaces` map in `GET /api/gateway/bundles`, and **Default workflow per app** (an admin setting) is hidden instead of ending the page with an error.
- **Workflows rows no longer expand.** With **Older versions** on, each older version is its own row with its own actions. Export, Open in AbstractFlow and Archive are icon buttons with tooltips in one row that never wraps.
- **Skills & MCP**: the shelf folder is one row under the Skills list (folder field and **Refresh curated shelf**), not a disclosure.
- **Email for everyone** shows its three switches (Mailboxes for users, Agent email tools for users, Sign-in by email) directly in the card; the Advanced disclosure is gone.
- **The OpenAI-compatible endpoint moved from `/core/v1` to `/v1`.** `/core/v1` answers `308` to `/v1` (method and body kept) and is deprecated. API keys are gateway tokens; the 0.12.0 endpoint token is still accepted (deprecated). Its settings moved from the Network page to the OpenAI API page (Network keeps a pointer). Migration: point your apps at `/v1` and use each caller's gateway token as the key. A 0.12.0 settings file without *Who can connect* reads as **Devices on my network**.
- **Models page is one list with compact cards.** Downloaded models no catalog build accounts for are rows under **Not in the catalog** in the same list (Status All / Downloaded, the same Delete, included in the chip counts); the separate **On this computer** list is removed. Each card's header is one line (name, organisation, parameters, licence, capability tags, badges) and each build is one line (engine · id · quant · size · status chips · Use as default · Delete); the recommended build keeps a small accent dot. On narrow windows the facts move under the id.
- **Console About** is the shared compact card (ui-kit 0.8.0 islands, API "2"): name and version, the AbstractFramework version on this host, the gateway version, six links and the licence line. The per-package list stays on `GET /api/gateway/about`.
- **Accounts table**: columns Name · Email · Runtime · Active · Actions. **Email** is one column, the address and the mailbox state (`alice@example.org · connected`, or "No address"). **Runtime** links to the Runtimes page filtered to that account. The actions are icon buttons (Email, OpenAI API, Logs, Workspace, Manage, Rotate token, Archive, Unarchive), 44 px targets, with no "⋯" menu; **Rotate token** asks inline. The table never scrolls sideways; below about 900 px each account is a flat block. The *Workspace policy* disclosure and dialog are removed; the Runtimes page's Workspace column opens the folder dialogs.
- **Tooltips on every icon button in the console** (Accounts, Workflows, Models, Apps, OpenAI API, Runtimes, dialogs, the top bar) are the kit tooltip (ui-kit 0.8.1 islands `bindTooltips`): one explicit sentence per button ("Email address and mailbox of alice", "OpenAI API access for alice", "Activity log of alice", "Workspaces alice's agents may use", "Manage castor (mind, voice, prompt…)", "Rotate alice's sign-in token", "Archive alice (kept, hidden)", "Export basic-agent as a .flow file", "Delete <build> from this computer (files only)"…), themed for light and dark, after 150 ms, on keyboard focus too, hidden by Escape, kept inside the window. No native `title` on icon buttons.
- Console islands and kit theme CSS re-synced with ui-kit 0.8.1 (`bindTooltips`, `mountWorkspaceChooser`).
- `X-Forwarded-For` from a proxy on the gateway machine is always used for the client address; the switch, renamed **Trust proxies on other machines**, extends it to proxies elsewhere.
- `GET /api/gateway/runs?include_metrics=true` returns each run's totals across its sub-runs (subworkflows, agent sub-runs) on every store, the default file store included: `steps`, `llm_calls`, `tool_calls` and `tokens_total` are read from the ledger. Terminal runs are cached by run id and update time.
- Dependency floors: `AbstractRuntime>=0.9.0` (base, `apple`, `gpu`), `abstractcore>=2.25.0` (base, `embeddings`), `abstractvoice>=0.14.0`.

### Added

- **Each app's documentation for its Docs assistant**: `GET /api/gateway/docs/corpus?app=<id>` (`code`, `flow`, `observer`, `continuum`, `entity`) returns the llms.txt the running app serves from its own build (`GET /llms.txt` on the app's loopback port, `text/plain` only), so the corpus always matches the app version in use. Not running, unknown, or an app without one: a 404 that says which. Omitted or `app=gateway`: the gateway's own corpus, as before.
- **Session purpose `kind`** (`conversation` | `docs`): `POST /api/gateway/runs/start` takes `kind: "docs"` (with a `session_id`) for a Docs assistant chat; `GET /api/gateway/runs?root_only=true` defaults to `kind=conversation`, so docs chats never appear in the conversation lists of Code, Observer, Entity, Continuum, Flow or the console, with no app change; `kind=docs` is the Docs assistant's history and `kind=all` both. Docs chats stay in the one pool (readable by `session_id`, ledgered, archivable); every row carries `kind`; `archived_sessions` counts the listed kind. Stored in the plane's `session_kinds.json` (no mark = conversation). A run of the shipped `docs-qa` workflow marks its session `docs` whichever client starts it (the terminal console too), and a one-time migration (`docs_qa_bundle_v1`) marks every existing session whose turn root ran `docs-qa` (matched on the bundle id), so older docs chats leave the conversation lists.
- **The console's Docs assistant is the shared kit drawer** (panel-chat `DocsAssistantDrawer` via the islands bundle's `mountDocsAssistant`, ui-kit 0.8.0): the same chat as every app — your question on the right, the answer on the left with Markdown, code, JSON and links, copy, attachments, live streaming when **Streamed replies** is on, Stop, an icon-only **New conversation** and close, and one footer line naming the grounding (the gateway's llms.txt through docs-qa 0.1.1, the version the terminal console pins); a **Past conversations** icon lists, reopens and archives earlier docs chats. It opens from the top bar's book button. The hand-built drawer and its text **New conversation** button are gone.

- **OpenAI API at `/v1`** with the standard OpenAI layout (`/v1/models`, `/v1/chat/completions`, `/v1/embeddings`, ...) and its own console page, **Models → OpenAI API**: Running/Stopped status with the **Endpoint** switch, **Restart** (ends open requests) and **Check setup**; **Connect your app** (base URL, your gateway token as the API key, **New key**); **Access** (Authentication Protected or Open, *Requests without a key run as*, Who can connect: this machine, your network, your tailnet or anywhere), applied immediately; supported surface and curl/Python/JavaScript examples with the real base URL; recent requests. Status for every account at `GET /api/gateway/openai-api`; admin `POST /api/gateway/admin/core-endpoint {enabled, access, reach, open_account}`, `/restart` and `/check`. See [docs/openai-api.md](docs/openai-api.md).
- **Per-account OpenAI API access.** Each user account has an **OpenAI API** switch (Accounts → the row's **OpenAI API** button; admin `PUT /api/gateway/admin/accounts/{id}/openai-api {enabled}`; account rows carry `openai_api`). It is on by default for an active account and written explicitly (on for active, off for inactive accounts) the first time the endpoint starts. Off, the account's key answers `403 openai_api_off`; a deactivated or archived account's key answers `403 account_inactive`. Entities have no key.
- **Open mode** runs requests without a key as the account the admin picks (`open_account`): by default the built-in **Guest**, which may use the models (chat, responses, embeddings, text-to-speech, image generation) with no tools, files, attachments or media inputs and no `/api/gateway` access (`403 guest_not_allowed`), or a user account, whose models, providers and log it uses. Never an admin.
- **OpenAI API page per role**: an admin sees Status, Connect, Access, Docs and every request; any other account sees whether the API runs, the base URL, their own key, the docs and their own requests. The key card shows the signed-in person's gateway token masked, with an eye and **Copy**, filled in by the browser from the token it kept at sign-in (no route returns a stored token; the gateway sends only a SHA-256 fingerprint to check the copy). The examples embed it, masked on screen and copied in clear.
- **Request log with recorded requests and responses.** Each row opens to the request and the response as they crossed `/v1` (credential-named fields and the caller's key read `[redacted]`, inline media becomes its type and size, 256 KB per side), with **Open in Observer** when the request belongs to a run. `GET /api/gateway/openai-api/logs` (rows carry `request_id` and `recorded`) and `GET /api/gateway/openai-api/logs/{request_id}`; a non-admin reads only their own requests. Stored in the audit log.
- **Structured outputs** at `/v1/chat/completions`: `response_format` `json_object` and `json_schema` (and the SDK's `chat.completions.parse`) for every provider, through AbstractCore's structured-output support (constrained decoding where the provider has it, the schema in the prompt otherwise); the answer is validated against the schema with feedback retries. `500 structured_output_invalid` when it never matches, `400 invalid_response_format` for an unusable schema.
- **OpenAI conformance at `/v1`**, checked with the official `openai` Python SDK: the standard error envelope `{"error": {message, type, param, code}}` (validation errors answer 400), `GET /v1/models/{id}`, structured `tool_calls` for every model, chat stream chunks with the role on the first delta and `finish_reason` on the last, `stream_options.include_usage`, `max_completion_tokens`, base64 embeddings (the SDK default), `404 model_not_found` for an unknown provider or a model id that is not `provider/model`, and `400 unsupported_parameter` for `response_format` with tools, `n > 1`, `logprobs` and `logit_bias`. Request fields that would re-route a provider or carry a credential (`base_url`, `api_key`, `provider`, `provider_kwargs`, `headers`, and the like) are refused with `400 unsupported_parameter` in JSON bodies, form bodies and query strings. `x-request-id` on every response; browser SDKs that send a key may call from any origin.
- **Delete a downloaded model** from the Models page: a trash-bin **Delete** on every downloaded build, an inline confirmation with the size from the gateway ("Deletes 351 MB from this computer. Files only — nothing in your runs is touched."), a busy state, then "Not downloaded" and what was freed. Admin route `POST /api/gateway/models/delete-download` (`model_download_delete_v1`, `dry_run` measures) removes the files with the engine's own mechanism (Ollama delete, Hugging Face / MLX cache folder, one GGUF quant's files) and refuses a model that is loaded or locked ("Unload it first"), still downloading, or managed by LM Studio. Audited as `model.download_deleted` / `model.download_delete_refused`.
- **Archive a conversation**: `POST /api/gateway/sessions/{session_id}/archive` and `/unarchive` (the session's owner or an admin; runs, ledgers and artifacts are kept; audited as `session.archived` / `session.unarchived`). `GET /api/gateway/runs?root_only=true` leaves archived sessions out, `archived_only=true` lists only them, and every listing carries `archived_sessions`. An archived session stays readable by its id.
- `automation.unarchive` brings an archived automation back paused with its history. `GET /api/gateway/automations` leaves archived automations out unless `archived_only=true` (or `status` names `archived`) and carries `archived_automations`.
- **Voice defaults**: `GET /api/gateway/voice/defaults` returns the default voice routes for every app — `tts` = the `output.voice` route (`provider`, `model`, `voice`), `stt` = the `input.voice` route (`provider`, `model`), each with `configured` and, when unset, a `note`. A request that names no engine runs exactly this route. The voice catalog (`GET /voice/voices`) reports the same: `active_tts_provider` / `active_stt_provider` are the configured routes (absent when none is set) and it carries `gateway_defaults`.
- `POST /runs/{run_id}/audio/transcribe` answers with the route that ran (`provider`, `model`) and the server time (`duration_ms`).
- **Event-loop watchdog** (`serve --watchdog-seconds N`, default 30, `0` = off): when the event loop has not run for N seconds, the gateway writes the stack of the blocked event-loop thread and every thread's stack to its log and exits with code 75, so the LaunchAgent (`KeepAlive`/`SuccessfulExit: false`), the systemd unit (`Restart=on-failure`) or the local supervisor restarts it. A GIL-independent faulthandler timer exits (code 1) 15 s later when native code holds the interpreter lock. `GET /api/health` reports `watchdog: {enabled, limit_s, last_tick_age_s}`.
- **Network**: the Tailscale name (when the Tailscale CLI is installed and Tailscale runs) is listed with the addresses, and every detected address (LAN, Bonjour, Tailscale) is an accepted browser origin without a manual entry or a restart. **Reached through another address?** explains reverse proxies and Tailscale in plain words; manual allowed origins and proxy trust sit under **Advanced**.
- **Workspaces in the console**, on Accounts (no separate page): **Shared workspace & allowed workspaces** (administrators, first at the top of Accounts) opens the gateway policy — the posture as a segmented switch (*Deny everything, allow listed workspaces* with the **Allowed workspaces** rows / *Allow everything, refuse listed workspaces* with one **Everything else** permission and the **Refused workspaces** rows), the shared workspace (required, always Read & write), each row **Read-only**, **Read & write** or **Refused** — with the exact line on top ("Deny everything, allow listed workspaces · Shared workspace (rw) · /data/project (rw) · /archive (ro)"). The **Workspace** icon on every account row (users, entities, your own) opens that account's workspaces with the kit chooser shared with AbstractCode and the Assistant (narrowing only), the gateway's one-line summary and **Follow the gateway policy**. Every change applies at once; a row applies when you leave it, after a path check that says why a path cannot be used (such a row is not saved), with an inline "Saved". An entity's workspaces are an administrator's: its row offers **Workspace** to admins only. A `#workspaces` link opens Accounts. See [docs/console.md](docs/console.md#workspaces).
- `POST /api/gateway/workspace/path-check {path}` → `{path, normalized, absolute, exists, is_dir, valid, sentence}`: the same rules the policy writes enforce (an absolute path to an existing folder), with a plain sentence when it fails. Any signed-in principal.
- `GET /api/gateway/admin/runtimes?account=<id>[&tenant_id=<t>]` lists only that account's runtimes and echoes `filter`. The console's Runtimes page reads `#runtimes?account=<id>`, shows the filter as a removable chip and opens the account's single runtime at once.
- **Terminal console**: pages in the web console's sidebar order with the web pages' data, actions and words — Accounts, a **Workspaces** page, Workflows, a **Skills & MCP** page, Providers with the local engines, OpenAI API, Models, Multimodal, Resources, Sandbox, Network, Setup and About. See [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md) and [docs/console.md](docs/console.md#terminal-console-abstractgateway-console).

- **Edit a workflow's description** where it is listed: the owner (an admin for the gateway's workflows) clicks the pencil, types, and Enter or leaving the box saves it; Escape cancels. `PATCH /api/gateway/bundles/{bundle_id}` `{description}` (`""` goes back to the file's own text); shipped workflows refuse (409), a user on a shared workflow gets 403; the `.flow` file is never rewritten; audited as `workflow.description`. `GET /bundles` items carry `description_edited` and `actions.can_edit_description`.

- **The default shared workspace is never a guess.** The stored value wins. Without one, the gateway settles it once at its first start: the legacy `ABSTRACTGATEWAY_WORKSPACE_ROOT`/`_DIR` (imported once); otherwise an existing install's current value, frozen, so nothing moves; otherwise `<data_dir>/workspace` for a fresh data folder, created on first use and reachable despite the data-folder deny. The runtime's repo-root guess and the working folder are no longer used. The decision is recorded under `_migrated.shared_workspace_v1` and audited.
- **Workspaces, two dimensions.** What can be reached is the posture: **Deny everything, allow listed workspaces** or **Allow everything, refuse listed workspaces** (with one default mode for every unlisted directory). How is set per workspace: Read-only, Read & write, or refused. The **Shared workspace** is always in, read & write; each conversation keeps its private session folder. Gateway policy `GET /api/gateway/workspace/policy` (everyone) / `PUT` (admin; any subset of `{shared_workspace, posture, default_mode, folders: [{path, mode: ro|rw|deny}]}`). Accounts (people, entities, the admin's own) only narrow: `GET`/`PUT /api/gateway/workspace/policy/{account}` (`me` = the caller; an entity's by an admin) with `{default_mode: "ro"|null, folders: [{path, mode: ro|deny}]}`. `GET /api/gateway/workspace/effective/{account}` is the set the gateway enforces, with one line for every surface (`Deny everything, allow listed workspaces · Shared workspace (rw) · /data/project (rw) · /archive (ro)`). Read-only workspaces are enforced by the runtime (writes refused with a sentence, reads allowed); a read-only default relies on AbstractRuntime's new `workspace_writable_paths`. A workspace inside the data folder (another conversation of the same account) counts only for the account whose data plane holds it. Audited as `workspace_policy_changed`. See [docs/security.md](docs/security.md#workspaces-two-dimensions) and [docs/api.md](docs/api.md#workspaces).

### Removed

- **The old workspace model**: the *Allow my list* / *Allow everything except* access modes, per-user allow/deny lists, **launch-folder trust** (a launch folder is reachable exactly when the posture says so) and **Any folder (old clients)**. Its stored settings are migrated once, at serve start or the first read, without widening anyone. An old "allow everything except" gateway becomes "Allow everything, refuse listed workspaces". Otherwise the gateway becomes "Deny everything, allow listed workspaces": the old extra workspaces and every account's allowed folders become read & write rows, and accounts that did not have a folder get a refused row for it. Refused folders become refused rows. Previously trusted launch folders are not added. Missing folders are listed under `_migrated.workspace_policy_v1` with the old block. The runtime-config keys `workspace_root`, `workspace_mounts`, `workspace_allowed_paths`, `workspace_blocked_paths`, `workspace_default_mode`, `trust_client_launch_folder`, `client_workspace_scope_overrides` and `user_workspace_policies` are refused on write and no longer read. `GET/PUT /api/gateway/workspace/policy/self` (now 410) and `/admin/user-workspace-policy` are gone; `ABSTRACTGATEWAY_ALLOW_CLIENT_WORKSPACE_SCOPE` / `ABSTRACTGATEWAY_TRUST_CLIENT_WORKSPACE_SCOPE` are no longer read. A run start with `workspace_access_mode: "all_except_ignored"` from a client, or a workspace the posture does not reach, answers 400. Every run's tool sandbox, whatever door started it, is bound by the host to the account's effective set. The `/files/*` helpers follow the admin account's effective set and only narrow on client parameters.
- The admin-only `POST /api/gateway/admin/core-endpoint/token/reveal`: no route returns a stored token.

## [0.12.0] - 2026-10-03

### Added

- Admin controls in Network for the OpenAI-compatible AbstractCore endpoint: enable/disable, copy base URLs, require a dedicated token or allow direct local-network access, and reveal/copy/regenerate the token. Changes apply immediately on the Gateway listener.
- Direct streaming of Core serving routes with request-scoped authentication, admin-only credential access, private token persistence and preserved cloud-provider credential protections. Uses the Runtime serving facade; requires AbstractRuntime 0.8.5 and AbstractCore 2.24.0.

## [0.11.3] - 2026-10-02

- Expose configurable growing-context budgets in automation summaries.
- Deliver full completed automation results to configured recipients, preserving outbox deduplication and separating digests by recipient set. Existing outboxes migrate automatically.

## [0.11.2] - 2026-10-02

### Changed

- Default workflow per app: the gateway ALWAYS resolves a default for every app interface that has at least one available workflow — the shipped bundle first (basic-agent for `abstractcode.agent.v1`, the Assistant orchestrator for `abstractassistant.agent.v1`), else the newest available workflow declaring the interface. "Clients choose" is gone from the console; the first option reads "Gateway default: <workflow>". The Workflows page and the default-workflow endpoints report the resolved default.

### Fixed

- The default-workflow dropdown lists each workflow once: a bundle the tenant catalog also lists (same id, version and entrypoint) is offered under the private registry only, and the scope is shown only when it disambiguates (the console showed two identical "AbstractAssistant Orchestrator 0.0.1" entries).

## [0.11.1] - 2026-10-02

### Removed

- The entity output-token cap: the gateway never sends `max_output_tokens` for an entity (visits,
  summons, chat, its own time), so the model works at its full capacity. The
  `ABSTRACTGATEWAY_ENTITY_MAX_OUTPUT_TOKENS` environment variable is gone, and the chat-open
  request's `max_output_tokens` field is ignored: a request that still sends it opens normally and
  the response carries a one-line `deprecation`.

### Added

- Boot applies the installer's `<data dir>/apps-upgrade.pending` (written when the installer
  upgrades with no gateway running): every installed browser app named there is brought to the
  release's version before the apps start; the file is removed, and a failed update is logged as an
  error and reported in the boot outcome.

### Fixed

- AbstractCode runs never offered `send_email` when Agent email tools were on: the run input schema
  (bundle and workflow-catalog `input_schema` routes) now serves the effective `tools` default, the
  start-node list plus the email tools when the principal's agent email tools are active.

## [0.11.0] - 2026-10-01


### Added

- **Rotate your own token.** `POST /api/gateway/me/token/rotate` (any signed-in user) answers your new
  token once; the old one stops working as soon as it answers, a browser session moves to the new
  token, and your Logs show "Token rotated". Your own Accounts row offers Rotate token (the web
  console uses this route for your row; admins keep `PATCH /admin/users/{id}` for other users).
- Recipient rules in the Email settings (Advanced): "Your agents may send to [Only the Allowed list |
  Anyone not on the Denied list]", an **Always allowed** and an **Always denied** list (addresses
  such as `name@example.com` or domains such as `example.com`, which also cover their subdomains),
  and one sentence: "Denied always wins. Your own address is always allowed. A domain also covers
  its subdomains." Every chip added or removed saves at once ("Saved", or the gateway's reason).
  One renderer, `renderEmailRecipientRules(policy, apiBase)`, draws it for any Email modal.
- `PUT /me/email/policy` takes `always_allow` and `always_deny` (a list given replaces that list;
  an omitted list is kept); `GET /me/email` returns both. `POST /me/email/policy/check` takes
  `to`, `cc` and `bcc` (and the older `addresses`, read as To) and each verdict says which rule
  decided (`source`: `self`, `always_deny`, `always_allow`, `mode`).
- The terminal console shows and edits both lists under Advanced.
- Accounts: **Show archived** (admins) lists archived accounts with an "Archived" chip; their row
  offers Logs and, in the "⋯" menu, **Unarchive** ("<id> is back, inactive: turn Active on to let it
  sign in."). **Archive** sits in the same menu and asks inline first; nothing is deleted.
- Accounts: an entity's **Email** opens the same Email settings as your own (address, mailbox,
  notifications, agent email tools, Advanced), on the entity's own mailbox.
- **Entities have their own mailbox.** An entity's mailbox lives in its home
  (`<runtime>/entities/<name>/email/...`). An admin or the entity's creator sets it up through
  `/api/gateway/accounts/{id}/email...` and `/api/gateway/accounts/{id}/notifications...`, which mirror every
  `/me/email...` and `/me/notifications...` route with the same bodies and answers; a user target, an entity
  you can't manage or an archived entity answers 403 with the reason. The entity's watcher reads its mailbox
  into its own event inbox, its notifications go to its own address through its own account, and its send
  limits and recipient rules are its own. With its Agent email tools switch on, the entity's agents get the
  email tools during visits and send through the entity's account. An archived or suspended entity's watcher
  stops. No route reads an entity's mail. The Accounts row shows the entity's real mailbox state.

### Changed

- **An entity without its own mind thinks with the gateway's text model.** Opening a visit, a
  summon or its own time no longer refuses with "no mind substrate chosen". The mind is the entity's
  own choice when it has one (`substrate.yaml`, set in the console's Manage → Mind & voice or the
  Entity app), else the gateway's text route (the console's text default, including its endpoint and
  reasoning). The only refusal left is a gateway with no text model at all: "This gateway has no
  text model yet: open Setup in the console, choose Use recommended defaults, then try again."
- **`ABSTRACTGATEWAY_ENTITY_CHAT_*` are removed** (`_PROVIDER`, `_MODEL`, `_BASE_URL`,
  `_CONTEXT_WINDOW`, `_SHELF_SIZE`). Setting them has no effect. Entity geometry uses its code
  defaults (context 65536, shelf 50) unless a request asks otherwise.
- **`GET /api/gateway/entities/{name}/substrate`** returns the entity's own choice (`provider`,
  `model`, `thinking`, `speculation`; null when it has none), `gateway_default` (the text route),
  `effective` (what the next visit uses) and `source` (`entity`, `gateway`, or `unset` with a
  `note`). **`PUT`** accepts `{"clear": true}` (back to the gateway default, recorded in the entity's
  history) and `speculation` (MTP: `false` or `{"mode": "native_mtp", "num_draft_tokens": N}`),
  applied to visits and summons.
- **Console, entity Manage → Mind & voice** uses the kit's shared pickers, the same as the apps:
  **Gateway default** or **Custom** provider and model (reasoning and MTP for a custom model), and
  the voice picker with **Gateway default voice**. Changes save themselves.
- Web console: **Providers** and **Engines** are one page. The **Providers** tab lists **Local
  providers** first (one card per local engine: status, Install, Start, Stop, Cancel, Continue,
  **Browse models**, **Learn more**, and the provider's server connection for Ollama, LM Studio and
  vLLM), then **Remote providers** (OpenAI, Anthropic, OpenRouter, Portkey, custom
  OpenAI-compatible, each with its connection state; keys appear as fingerprints only), then the
  **Available Providers** table as before. **Engines** is no longer in the sidebar; a `#engines`
  link opens Providers. The terminal console and the API are unchanged.
- Accounts: the table never scrolls sideways. Each row shows Email, Logs and Workspace (users) or
  Manage (entities), plus a "⋯" menu with only the actions that apply (Rotate token or Workspace,
  Archive). Actions that do not apply are no longer shown greyed out with an explanation under the
  row. Long names and addresses wrap instead of widening the table; when the table does not fit,
  each account becomes a block (name and Active, address and mailbox, runtime, actions).
- **Accounts are archived, never deleted.** `POST /api/gateway/admin/accounts/{id}/archive` and `/unarchive`
  (admin) answer the updated row; a signed-in user archives an entity they created with
  `POST /api/gateway/me/accounts/{id}/archive`. An archived user can't sign in (their token answers 401 and
  their sessions end); an archived entity is suspended and never wakes: the state verb, summon, talk, visits,
  meets, its own-time loop and the self-repair and need-check sweeps all refuse it. Records, runtimes, runs,
  memory and history are kept. Unarchive brings the account back inactive; turn Active on to let it sign in or
  act. Archived accounts are left out of `GET /admin/accounts` unless `include_archived=true` and are never
  listed on `GET /me/accounts`. Rows carry `archived` and `archived_at`; row actions are `email, logs,
  workspace, rotate, manage, archive, unarchive, suspend` (`delete` is gone). Logs show "Archived" and
  "Unarchived" with who did it.
- **`DELETE /api/gateway/admin/users/{id}` and `POST /api/gateway/admin/runtime-reservations/{id}/purge`
  answer 410** with "Accounts are archived, never deleted: use Archive (POST
  /api/gateway/admin/accounts/{id}/archive). Runs and history are kept." Nothing is changed. Listing and
  transferring retained runtimes stay.
- Sends to To, Cc and Bcc, from agent tools and notifications alike, follow the precedence: your own
  address is allowed, Always denied refuses ("Not sent: x@xxx.gov is on your Always denied list
  (xxx.gov)."), Always allowed allows, then the mode decides. A notification to your own address is
  therefore always delivered, also when your lists do not name it.
- A policy stored by an earlier version keeps its meaning: an allowlist's entries become the Always
  allowed list, a denylist's entries the Always denied list. The older `{mode, entries}` body is
  still accepted (`entries` replaces the list the mode uses). Needs the AbstractCore version that
  adds the two lists.
- `GET /me/email` policy carries `self_addresses`: the own addresses, shown as a fixed chip ("(your
  address)", never removable) because they are always allowed.
- Advanced reads "Send at most [100] per hour and [1000] per day." on one line with two small number
  fields (wrapping on phones), and "Watch folder" is a sentence-case label like the others.
- Web console, Sandbox: the chat is the AbstractUIC kit's chat (the thread and composer AbstractCode
  uses), with the standard Attach button, drop and paste to attach, attachment chips that say when an
  upload failed and why, hold to dictate (when a transcription route is configured) and a speaker on
  replies (when a voice route is configured). Generated images, audio and video play inline in the
  thread with a link to the raw file. The output modes, system prompt, reasoning and MTP settings sit
  above the chat; every mode stays choosable, and one that is not configured says so instead of being
  greyed out. Each mode still uses its existing gateway endpoint.
- Web console: an entity's **Manage** opens as a dialog over the Accounts page instead of replacing
  it (Esc or a click outside closes it and focus goes back to the entity's row; full screen on
  phones). Awake and Personal time are switches; the mind, voice, tools and prompt settings save
  by themselves and say "Saved", or why they were not saved; sleep, emergency freeze and the memory
  index rebuild ask for confirmation inline. Stop and Restore are no longer in Manage: the Accounts
  row's Active switch suspends and resumes an entity.
- The MCP server registry lives in the gateway's root data folder, also when several users sign in
  (one registry for every account, the one agent runs read).
- **Workflow ownership.** The Workflows page groups bundles into **Shared with everyone** and
  **Mine** (what you imported or published), with a Shipped / Imported / From AbstractFlow badge.
  `GET /bundles` items carry `owner` (`gateway` or `user`), `shipped`, `available` and `archived`; imports and
  publishes stamp `metadata.owner` (user, tenant, time). Users can import: the bundle lands in **Mine**.
- **Available to users** (administrators): a switch per shared workflow, also
  `PUT /api/gateway/admin/workflows/{bundle_id}/availability`. Off hides it from users' lists and app pickers,
  refuses their new runs, schedules and automations ("This workflow isn't available to users on this gateway.
  Ask an admin."), and pauses their existing automations on it with that reason; turning it back on does not
  resume them. Admins always see every workflow; an app's default workflow keeps running for everyone.
- **Open** (in AbstractFlow) on every workflow: opens it in the visual editor (AbstractFlow's
  `?bundle=<id>&version=<v>` link). `GET /bundles/{bundle_id}` also returns `source`, `shipped` and `owner`.
- Paused automations show why the gateway paused them (`paused_reason` in `GET /automations`).
- **Workflows are archived, never deleted.** **Archive** / **Unarchive** (and **Show archived**) replace Delete
  on the Workflows page, the terminal console (`d` / `D`) and broken bundle files; `POST /bundles/{bundle_id}/archive`
  and `/unarchive`. An archived workflow leaves the lists and cannot start new runs; the file and every past run stay,
  and existing runs and automations keep resuming. Bundles that ship with the gateway can be neither archived nor
  deleted. `DELETE /bundles/{bundle_id}` now answers `410`.

### Fixed

- **`/api/health` answers at once while the gateway warms up.** While a service was being built (the
  eager warm-up after start, or a user's first request), each health probe held the whole server for
  half a second. With the stack supervisor and five apps polling at the same time, probes waited past
  their 3-second timeout and the apps stopped with "the gateway is not reachable" until the build
  finished (minutes on a fresh checkout). Health now never waits for a build; it answers
  `"warming_up": true` (with `runner.building: true`) until the build is done, and `status` stays
  `healthy`.
- **The console says when the gateway is warming up.** While `/api/health` reports `warming_up`, the
  top bar shows a quiet "Warming up…" pill (tooltip: building the default model client; some pages wait
  until it is ready). It disappears when the warm-up ends.
- Runs now use the base URL set on the text-generation default (`output.text`, stored as `input.text`). Released 0.10.0 saved and showed it, but runs, run summaries, Ask and the sandbox called the provider's built-in address instead (for example LM Studio on `localhost:1234`). The base URL applies to the route's own provider only; an endpoint profile (`endpoint:<id>`) keeps its own address, and nothing changes when the field is empty. Affects 0.10.0; ships in the next release.
- **An attachment never crosses conversations.** A reference to another session's upload — even one
  naming its owner `run_id`, which the start door used to accept — is refused with a typed 400
  `artifact_not_in_session` by `POST /runs/start` and by the host for every in-process caller
  (bridges, entities, automations), so a client bug can no longer send one conversation's screenshot
  to another conversation's model (Mac mini, 2026-10-01: the Code web form resent the previous
  conversation's attachment; fixed there too in code web). Uploads (session-memory-owned or tagged
  `kind: attachment`) are a conversation's own; a run's produced artifacts keep the documented
  `run_id` hand-off; `shared: user` opens an upload to every session of its owner.
  `src/abstractgateway/artifact_scope.py`; tests red on removal.
- **Agents get the email tools the client lists.** The agents' tool lists are built with a user's
  host; only the "Agent email tools" switch rebuilt it, so a mailbox connected, paused or
  disconnected afterwards — or an administrator's capability change — left a run without
  `send_email` while Run settings showed it enabled (Mac mini, 2026-10-01). Connect, disconnect,
  Active and the OAuth finish now reload the caller's host (`tools_reloaded` in their answers), an
  administrator's capability change reloads every built host, and the host re-checks the rule at
  every run start and rebuilds when it moved.
- **A connected mailbox can always send.** Connect stores both legs: a leg the form or the
  discovery left out is the domain's standard one (`imap.`/`smtp.<domain>`, 993/465 SSL) and the
  connect test signs in to both — an unreachable outgoing server refuses the connect with its step
  (`detail.step: smtp`) instead of a "Connected" mailbox whose first send answers "no SMTP (send)
  settings". A mailbox stored without its SMTP leg reads `mailbox.state: receive_only` (with the
  reason) and `send_capable: false` on `GET /me/email`, `/admin/users` and `/admin/accounts`.
- **Session history never crosses sessions — pinned.** `tests/test_gateway_session_history_isolation.py`
  proves a new session starts with no messages from another session of the same user, of another
  user, or after a restart, and that nothing of the other session reaches its run vars.
- Web console: saving or clearing an entity's voice, and giving or ending a work order, did nothing
  (the page read an entity name that was never set).
- Agents can use the tools of registered MCP servers. An admin turns **Enabled for agents** on for a
  server whose connection test succeeded (`POST /api/gateway/admin/mcp/servers/{name}/agents`); its
  tools are then offered to agent runs as `mcp::<server>::<tool>`, listed in `/discovery/tools`
  (grouped per server, so the Code web and Assistant tool pickers show them) and added to a run
  started without a tool list. Each call asks for approval unless the run allows all tools. An
  archived or disabled server offers nothing, and every call checks the registry again. Header
  values stay in the gateway's secret store and are read only when a call runs; they never reach the
  run, the ledger or the prompt. A server that fails `initialize` when a run starts is skipped and
  the run records why (`_runtime.mcp_notes`). A run started by an email from someone else is never
  offered an MCP tool. Needs the AbstractRuntime MCP facade (`mcp_facade`) and AbstractCore's MCP
  clients with `initialize()`.
- **Import .flow** in the web console works again: the upload was sent as JSON instead of a multipart form, so the
  gateway refused every file. The Workflows page also keeps the import and archive result sentence on screen
  after the list reloads.

## [0.10.0] - 2026-10-01

Email settings follow one model across the consoles: your **email address** (where sign-in codes and
notifications go) and your **mailbox** (the connection your agents and automations use) are named
apart, the administrator has one switch, notifications are two switches, and the sign-in page says
what happened to a code request. Users and entities share one **Accounts** table with an Active
switch, activity logs and role-based visibility (a user sees only themself and the entities they
created; admins see all), and the Workflows page says what each bundle does and which app uses it.
The web console's sidebar is grouped, with a **Setup** button. Email send limits default to 100 per
hour and 1000 per day. The consoles work behind Tailscale or another https proxy, and the server
file helpers never serve the gateway's data folder (see Security).

Needs AbstractCore 2.22.0 (mailbox server discovery `abstractcore.comms.email.discover_servers`, the
form defaults `server_defaults` and the 100/1000 send-limit defaults) and AbstractRuntime 0.8.2; the
floors are raised in the base install and in the `apple`, `gpu` and `embeddings` extras. The
terminal console is `abstractgateway-console` 0.13.0; its matching changes are in
[console-tui/CHANGELOG.md](console-tui/CHANGELOG.md).

### Migration notes
- **Email settings model (version 3).** On the first start `capabilities.json` moves to version 3.
  A connected mailbox stays connected and keeps its settings. A user whose own Agent email tools
  switch was on while the tools were not available to them gets a per-user override that keeps
  them off; the audit log records it. Saved notification preferences carry over to the two
  switches (`job_failed` = job failed or automation failed).
- `POST /api/gateway/session/recovery/request` says what happened (`sent: false` with a
  `reason_code`: `no_email_address`, `no_mailbox`, `send_failed` or `too_many_requests`) instead of
  always answering that a code is on its way; show its `message` to the person signing in.
- **Send limits.** Defaults are 100 per hour and 1000 per day. A stored 20 / 100 without a marker
  (the old defaults) follows the new defaults; limits a user set are kept.
- **Entity visibility.** Entities created before this release have no creator and are visible to
  admins only; nothing is rewritten.

### Added
- Entity visibility by role: an admin sees every user and entity; anyone else sees only themself and
  the entities they created. `POST /entities` records `created_by` (`{tenant_id, user_id}`) in the
  new home's manifest; `GET /entities` is filtered and every `/entities/{name}/…` route answers 404
  (the same as a missing entity) for an entity the caller may not see. Entities created before this
  release have no creator and are visible to admins only (nothing is rewritten).
- `GET /api/gateway/me/accounts` (your own row plus the entities you created, the `/admin/accounts`
  row shape) and `GET /api/gateway/me/accounts/{id}/activity`; `/admin/accounts` entity rows carry
  `created_by`.
- `GET /api/gateway/admin/accounts`: users and entities in one list (role, email address, mailbox
  state, runtime, Active, entity state) with each row's actions and, when one cannot apply, the
  reason (an entity has no mailbox, no token to rotate and no delete).
- `PUT /api/gateway/admin/accounts/{id}/active {"active"}`: the Active switch for users and entities.
  Suspending an entity pauses it and switches its door credential off; resuming restores the state
  it had before (kept in the new file `<data_dir>/auth/entity_suspended.json`).
- `GET /api/gateway/admin/accounts/{id}/activity` and `GET /api/gateway/me/activity`: sign-ins,
  token rotations, runs started, automation commands, account changes and email events from the
  audit log (and its rotated files), newest first, read backwards within a fixed budget (well under
  a second on a 13 MB log). The answer says what the log does not record.
- Audit log lines now name who signed in (`signed_in`), the run a start created (`run`), the
  automation and command (`automation`) and the account an administrator changed
  (`account_change`).
- Account Logs: a run started names its workflow and opens in the Observer (`/runs/start` and
  `/runs/schedule` record `run {run_id, workflow, bundle_id, bundle_version, entrypoint}` on their
  audit line; lines written before 0.10.0 say "Run id not recorded (before this version)"), and
  notification events read "Approval needed", "Job failed" or "Test notification".
- `GET /api/gateway/bundles` items carry `source` (`shipped`, `published`, `imported`) and
  `description` (the default entrypoint's).
- `GET /api/gateway/admin/runtime-config`: every default-agent-workflow row carries `interface`,
  `label`, `app`, `help`, `group` and `state` (`clients_choose`, `builtin`, `set`, `broken`) from
  one interface table; `reason` is only set for a broken saved value.
- docs-qa 0.1.2 ships ("Docs Q&A" with a plain description; otherwise the same as 0.1.1, which
  stays installed); the native-loop and docs-qa build scripts write the shipped entrypoint names.
- `POST /api/gateway/me/email/discover {"address"}` finds a mailbox's IMAP and SMTP servers from its
  address (known providers, the domain's autoconfig file, the Thunderbird ISPDB, DNS SRV, MX), lists
  every step it tried, and returns `defaults`, the server fields a mailbox form pre-fills (AbstractCore
  `server_defaults`).
- `PUT /api/gateway/me/email` without `imap` and `smtp` discovers the servers; when none are found it
  answers `400 email_discovery_failed` with `tried`. `username` defaults to the discovered form,
  else the address.
- `PUT /api/gateway/me/email/address {"address"}` sets your own email address on your user record
  (`""` clears it).
- `PUT /api/gateway/me/email/notifications {"job_failed"?, "approval_needed"?}` sets the two
  notification switches.
- `GET /api/gateway/me/email` also returns `email_address` (where your sign-in codes and notifications go),
  `email_available`, `notifications`, `notifications_unavailable_reason`, `oauth_providers` and,
  in `agent_tools`, `on`, `unavailable_reason` and `admin_available`; `registered_address` is
  filled before a mailbox is connected too.
- `GET /api/gateway/admin/email/capabilities` returns each capability's `advanced` flag.
- `PUT /api/gateway/me/email/folder {"folder"}` sets the folder your mailbox is read from (empty =
  INBOX) without reconnecting; `404 email_not_configured` without a mailbox.
- `GET /api/gateway/admin/users` rows carry `email_account.capabilities` (`{value, source}` for
  `email` and `email_agent_tools`), so the consoles can show a per-user override with a Reset.
- `GET /api/gateway/apps` carries `browser_gateway_url`, the address the caller uses (the https
  origin behind a proxy). `gateway_url` stays the address the app servers use.
- `GET /api/gateway/network` carries `browser_url` (the caller's address) and
  `browser_url_listed` (false behind a proxy or tunnel).
- Docs: "Reached through Tailscale (https)" in configuration.md and deployment.md, and the
  https same-origin rule in security.md.

### Changed
- New dependency on Python 3.10: `tomli>=1.1` (`python_version < '3.11'`), used to read a checkout's
  `pyproject.toml` when `GET /api/gateway/bundles` tells shipped workflows from imported ones.
- Email send limits default to 100 per hour and 1000 per day (were 20 and 100; AbstractCore's
  defaults). A new mailbox no longer stores the defaults, so it follows them; limits a user sets
  (`PUT /me/email/limits`, Advanced in the consoles' email settings) are kept across upgrades. An
  unmarked 20 / 100 stored before is the old default and follows the new defaults; any other
  unmarked value is kept (`limits.source` is `legacy`). The one-time import of AbstractCore's local
  account copies its limits only when someone set them.
- `POST /api/gateway/me/notifications/test` answers with `sent`, `reason_code` (`no_mailbox`,
  `mailbox_paused`, `rate_limited`, `queued_behind`, `send_failed`), a ready sentence in `message`
  ("Not sent: hourly limit reached (100 of 100 this hour) — resets at 14:05.") and `limit`. Notices
  held back by a send limit keep the reason and the retry time (`outbox.rate_limited` in
  `GET /me/notifications`). `POST /me/email/test` carries a `message` too.
- `/admin/users` rows and `GET /me/email` carry `email_address` and `mailbox` from one resolver, so
  an administrator's own row matches their email card (it showed "—" / "not connected" when the
  address lived in the gateway's operator setting). The address shown on the email card and in the
  Accounts table is where sign-in codes and notifications go: the registered email address, else
  the account's own connected mailbox address, so a mailbox connected before connecting set the
  address no longer shows "No address" next to "Connected as …".
- Connecting a mailbox sets your email address when it is empty; the user name and display name
  are optional (the discovered login or the address; the stored name or the address's local part).
- The administrator's one switch is **Mailboxes for users** (capability `email`, on by default).
  **Agent email tools for users** (`email_agent_tools`) is now on by default, next to **Sign-in by
  email** under Advanced; each user still switches their own agent email tools on. On the first
  start `capabilities.json` moves to version 3: a user whose own switch was on while the tools were
  not available to them gets a per-user override that keeps them off, recorded in the audit log.
- Notifications are two switches, **Job failed** (an automation failed after its retries) and
  **Approval needed**, both on by default and sent once a mailbox is connected. An automation's
  "Email me the result" and a run's "email me when done" deliver on their own. Saved preferences
  carry over (`job_failed` = job failed or automation failed); the earlier five-event body of
  `PUT /api/gateway/me/notifications` is still accepted.
- `POST /api/gateway/session/recovery/request` answers what happened: `sent` with the masked
  address (`l•••@•••`), `no_email_address` (also for an unknown account) or `too_many_requests`
  with `retry_after_s`; `404 recovery_off` when sign-in by email is off. `purpose` defaults to
  `sign_in`. Rate limits and audit events are unchanged. See docs/email.md for the trade-off.
- A failed mailbox connect names the step: `detail.step` (`imap` or `smtp`) and a message such as
  "Sign-in refused by imap.example.com — check the password." or "Couldn't reach
  smtp.example.com:465."
- `PATCH /api/gateway/admin/users/{user_id}` refuses to deactivate the caller's own account
  (`409 cannot_deactivate_self`, "You can't deactivate your own account.").
- Route summaries, error messages and docs say "email address" or "mailbox"; unavailable switches
  give their reason ("Connect a mailbox first.", "Your admin turned mailboxes off.", "Your admin
  turned agent email tools off.").

### Web console
- The sidebar is grouped: Accounts; Work (Workflows, Runtimes, Apps); Models (Providers, Models,
  Engines, Multimodal); System (Resources, Sandbox, Network). **Setup**, at the bottom of the
  sidebar (administrators), opens the setup guide; the flag button in the top bar is gone.
- **Accounts** (was "Users & Entities") is one table of users and entities: name with a kind chip
  (Admin, User, Entity), email address ("No address" when none), mailbox, runtime, an **Active**
  switch on every row and the actions Email, Logs, Workspace, Rotate, Manage (entities) and Delete.
  Rows are tinted by kind, with a legend. An action that cannot apply is disabled and one line in the
  row says why. Active asks before deactivating a user or suspending an entity and resumes an entity
  in its previous state; your own row cannot be deactivated. Deleting asks in a row under the
  account. The separate entity roster and the per-user Email on/off and Agent tools buttons are
  gone.
- Accounts for someone who is not an administrator: titled "Your account", the same table with
  their own row and the entities they created, without Create user or Email for everyone.
- **Email** on a row opens a dialog: on your own row, your email settings; on another user's row,
  their email address with Save and a read-only mailbox line; on an entity, why it has no mailbox.
  Your email settings open only from there.
- **Logs** on a row opens the account's activity from the audit log, newest first in your local
  time, filtered by sign-ins, runs, automations or email; a run links to the run in the Observer app
  (`/apps/observer/#run/<run_id>`). The footer says in plain words what is recorded, and a mailbox
  connection reads "IMAP · password sign-in", "Google sign-in" or "Microsoft sign-in".
- **Email for everyone** under the table holds the administrator's **Mailboxes for users** switch,
  with **Agent email tools for users** and **Sign-in by email** under Advanced.
- Create user asks for the **Email address** next to the user ID and role; Advanced keeps Runtime
  and Tenant, each with a sentence saying what it is for.
- Email settings are a page of cards: **Your email address** (one editable address field at a time;
  "Not set yet — connecting a mailbox below sets it." with **Set it now** until one is set),
  **Mailbox**, **Notifications** (**Job failed**, **Approval needed**, **Send a test**), **Agent
  email tools** and Advanced. The mailbox tabs are IMAP (first and default), Google, Microsoft. The
  IMAP servers are always visible and filled in as soon as the address has a domain, then replaced by
  what discovery finds unless you edited them. No user name or display name field (a small link
  reveals a login field for providers that need one). Once connected: one status line, the
  mailbox's **Active** switch, Test and Disconnect. "Send a test" always answers with a sentence,
  reset times in your local time. Advanced reads as three sentences (recipients, send limits,
  folder). Switches and limits apply on change.
- The workspace policy disclosure reads **Workspace policy** with one helper line.
- Workflows says what workflows are and lists one row per bundle with its name, what it does,
  version, source and the apps that use it ("No app" when none); expand a row for its versions. A
  manifest version 0.0.0 reads "unversioned". **Drafts** and **Older versions** are switches.
  Delete asks in the row; for a bundle that ships with the gateway it says nothing puts it back at
  restart (only a reinstall does). Every bundle the repository keeps in `flows/bundles/`
  (map-reduce, structured-extract, adversarial-review, the meta-* agents) counts as shipped on a
  checkout deploy.
- "Default workflow per app" uses plain names with a (?) explanation, applies a choice at once,
  and warns only about a broken default; interfaces no app asks for sit under "Other workflow
  types". The **Streamed replies** switch sits under Settings on the same page.
- The setup guide's model cards name the engine that runs a route ("faster-whisper · base"), with
  the download as the small detail. A model AbstractCore could not look for (no Hugging Face cache
  yet on a fresh install) shows "Download needed" with the reason and a Download button, in the
  setup guide and on Multimodal, not "Unknown".
- The sign-in card has one column, one status ("Not signed in", "Signed in as admin", "Token
  refused") and errors under the field that failed ("This token was refused.", "Can't reach the
  gateway at …"). Sign-in by email is one link, **Forgot your token? Email me a sign-in code**: it
  shows "Sending…", then the code step in its place with what happened, a code field (Use code is
  available at 8 digits), **Send a new code** after 30 seconds and **Back to token**.
- **Workflows paused** and **Start at login** are switches instead of Pause/Resume and Turn on/Turn
  off buttons.
- The Runtimes page says what a runtime is: a user's own data plane (runs, flows, sessions and
  memory).
- Copy buttons work over plain http (a LAN or Tailscale address), and say "Copy failed — select and
  copy" when the browser refuses. Ids for commands and the docs assistant are random UUIDs over
  plain http too.
- On touch screens reading text is never below 14 px: the console's small type steps have a floor
  there (they were 11-13 px).
- On phones each account is one flat block and the email settings' cards are flat sections; lists
  no longer scroll inside the page.

### Fixed
- Sign-in by email answers with the real outcome: `no_mailbox` when the account has an email
  address but no mailbox to send the code from (it used to read like "no email address"), and
  `send_failed` when the mail server refused the code or could not be reached (the request waits up
  to 12 s for the send; before, it answered "on its way" before the mail left). The cause stays in
  the audit log, never in the answer.
- The web console's `[hidden]` attribute always wins over a display rule (a hidden "Cancel sign-in"
  on the Google and Microsoft tabs stayed visible), and two regular-expression escapes in the
  console's inline script no longer raise a `SyntaxWarning` at import.
- Checkbox and form labels in the console were 18-20 px bold: the console carried its own copy of
  the sign-in card's styles, and its checkbox rule was reused outside the card. The console now
  uses the kit's sign-in card styles; labels are 14 px, helper text 13 px.
- The Sandbox's system prompt field no longer shows "optional" as a placeholder.
- Resuming a paused `email.received` automation wakes the email worker at once, as creating one
  already did: the watcher takes its new-mail mark within seconds, so mail arriving right after
  the resume triggers the automation (it was taken as history until the worker's next tick, up to
  15 s later). The runner calls the worker after each applied automation command
  (`GatewayRunner.add_automation_command_listener`).
- Installing two apps that need Node.js at the same time, or clicking **Install Node.js** while an
  app install is fetching it, no longer fails one of them. Both installs used to download into one
  shared partial file, and the second failed with `FileNotFoundError`; a retry worked. Now one
  Node.js install runs at a time. The second waits for it and uses the Node.js it installed, so it
  is downloaded only once. Every download also writes its own partial file and renames it into
  place when done.
- Stopping the gateway while it is still starting (Ctrl-C or `SIGTERM` a few seconds after
  `serve`) now waits for the startup. Before, the stop returned at once, and the startup went on to
  start the runner, the email worker and the bridges of a gateway that had already stopped. The
  stop now cancels the startup, which starts nothing more and stops what it built. It waits for
  it, and for the background task that restarts each user's runner, before stopping the service.
  In the same way, apps that were still starting are waited for and stopped. Before, an app could
  start after the others were stopped and outlive the gateway.
- The identity card's moments no longer depend on the clock minute. A state-history line is
  treated as the history copy of a sleep/wake/pause change made through the gateway when a marker
  with the same verb and the same reason follows it within an hour. Before, the rule was "same
  verb in the same minute". A change made across a minute boundary then showed twice, and the
  entity's "asleep at birth" moment disappeared when a sleep through the gateway fell in the same
  minute (backlog 0920).
- Behind `tailscale serve` (or any TLS proxy on the gateway machine that keeps the browser's
  `Host`), signing in to the console at `https://<host>.<tailnet>.ts.net/` no longer fails with
  403 "origin not allowed". An https page asking its own address is accepted when the request
  came over TLS (native, or `X-Forwarded-Proto: https` from a loopback proxy). No
  `allowed_origins` entry is needed. A plain-http Origin never qualifies.
- Apps served at `/apps/<app>/` answer their web app manifest and icons (`manifest.webmanifest`,
  `favicon*`, `icon*`, `apple-touch-icon*`, `icons/<file>`) without an app session, because
  browsers fetch them without cookies. The console no longer logs `manifest.webmanifest 401`.
  These requests are relayed with no cookie and answered only with a manifest or image type,
  with no `Set-Cookie`. Pages, scripts, `sw.js` and `api/` still need the session.

### Security
- The server file helpers (`GET /files/list|search|read|skim`, workspace import and export) never
  serve the gateway data folder or the account's credential folders, the same rule as the run
  workspace browser and every run's tools. The server workspace root defaults to the gateway's
  working directory, which is the data folder under the OS service and contains it after a launch
  from a parent folder: an administrator could read another user's received mail and run ledgers
  through `/files/read`. Administrators never read mail.
- `POST /entities` refuses a name the gateway already holds (409 "That name is taken") when the
  caller's runtime has no home under that name: an entity created by another user in another
  runtime, or a user account's name. Entity names belong to the whole gateway while homes belong to
  a runtime, so such a create used to take over the existing account as the new entity's identity.
  Re-creating your own entity still answers as before. `POST /entities/{name}/validate` reports the
  same refusal.

### Tests
- Two CI timing flakes are now deterministic. The automations test `test_d2_waiting_only_on_a_person`
  expects that an occurrence names its run for a moment before the run exists, and it forces that
  moment. `test_identity_card_composes_a_life` fixes its timestamps instead of reading the clock.

## [0.9.0] - 2026-09-30

The web console works on phones, tablets and any window size. It follows the AbstractFramework
responsive system of `@abstractframework/ui-kit` 0.3.2. It also carries the mail watcher fixes
prepared as 0.8.2, which was not published. Dependencies are unchanged (AbstractCore 2.20.2,
AbstractRuntime 0.8.1, terminal console 0.12.0).

### Changed
- Below 1024 px the console sidebar is a drawer that opens from a **☰** button in the header.
  Escape, a tap outside it, its close button or picking a section closes it, and the page behind
  it is inert while it is open. From 1024 px up the sidebar stays a column.
- The header wraps its top-right buttons under the page title on narrow screens and uses a single
  thin row in phone landscape. The page respects the notch and home-indicator areas
  (`viewport-fit=cover`) and uses the dynamic viewport height, so nothing hides under the mobile
  browser bars.
- Dialogs open as bottom sheets below 768 px wide or 500 px tall, with their buttons always
  visible. A dialog opened while a drawer is open appears above it, and Escape closes the top one
  first. The docs assistant drawer is full width below 768 px.
- On touch screens, buttons and rows are at least 44 px tall, form fields use 16 px text (iOS does
  not zoom into a focused field), and reading text is 14 px.
- The layout uses the framework breakpoints: 480, 768, 1024 and 1440 px wide, plus 500 px tall for
  phone landscape.
- Console themes and kit components are synced from `@abstractframework/ui-kit` 0.3.2, including
  its responsive tokens (`--tap-min`, `--vh-full`, `--safe-*`, `--gutter`, `--font-size-*`).

### Fixed
- Model catalog cards keep their layout in narrow windows and on tablets.
- On phones the console is never wider than the screen.
- The Sandbox composer is reachable at every window size: the transcript gives way first, and the
  chat card scrolls when the composer still does not fit (for example at 1280x800 or 1366x768).
- The action buttons of a users row keep their spacing when the table is shown as cards.
- Mail sent to test a new "When an email arrives" automation right after creating it triggers it.
  The mail watcher reads nothing until an email automation exists and its first read only marks
  where new mail starts; that read came up to a minute after the automation was created (checks
  that read nothing counted as polls, and nothing woke the watcher), and mail arriving in that
  minute was treated as already there. Creating an email automation now wakes the watcher, which
  marks the start within seconds.
- A new (or resumed) "When an email arrives" automation no longer runs on mail that arrived while
  you had no email automation active: the watcher did not read the mailbox in that time, and its
  next read delivered all of it as new mail. That mail is now treated as already there.

## [0.8.1] - 2026-09-30

Needs AbstractCore 2.20.2 and AbstractRuntime 0.8.1 (the floors are raised; the terminal console
stays 0.12.0).

### Fixed
- An "Email me the result" automation whose filter matches its own result email no longer
  re-triggers itself. Notices and recovery codes are sent with `Auto-Submitted: auto-generated`
  and `X-AbstractFramework-Automation`, as is every send an automation makes through your
  account; each such Message-ID is recorded in the outbox, and the watcher never admits your own
  automatic mail (the poll result counts it in `own_automatic`). The trigger also skips automatic
  mail from others by default (`auto_submitted: "skip"`).
- Text-to-speech, transcription and image requests no longer fail when the text default cannot be
  built (for example an MLX route on a light install): media-only requests run without the text
  model.
- The runner no longer ticks the child runs a media route executes in-process; such a child was
  failed as "workflow ... not registered (after 40 consecutive attempts)", sometimes after it had
  succeeded.
- A chat's `send_email` to your own address runs without an approval wait under the default
  policy, and runs and automations use the registered address My email shows (your user email,
  else the connected mailbox's address); an administrator without an email on their user record
  had every self-send parked.
- A run started without `input_data.tools` gets the workflow's default tools plus the email tools
  when your agent email tools are active; an explicit tool list is used as given.
- A capability-default save that moves a route to another provider without naming options drops
  the old engine's speculation request (an LM Studio text route no longer keeps an MLX route's
  `speculation: native_mtp`).
- A live stream no longer misses a run's end when the runner wrote the run's last line just as the
  API process reached the end of the stream file (the open reply never got its closing frame).

### Docs
- Model downloads: the Supertonic 3 examples show its real size (about 401 MB).
- Email: automatic mail and the loop guard, who "you" is for sends without approval, the default
  tool list.

## [0.8.0] - 2026-09-30

AbstractGateway 0.8.0 ships with the terminal console 0.12.0 (see
[console-tui/CHANGELOG.md](console-tui/CHANGELOG.md)). Needs AbstractCore 2.20.0 (the mail library) and
AbstractRuntime 0.8.0 (account binding, event inbox, `email.received@1`); the dependency floors are
`abstractcore>=2.20.0` and `AbstractRuntime>=0.8.0` (also in the `apple` and `gpu` settings), and a host refuses to
build on a runtime without the email seams.

### Added
- **Per-user email: one user, one runtime, one mailbox** ([docs/email.md](docs/email.md)). Every signed-in person
  connects their own mailbox from the web console (Users tab → **My email**), the terminal console (Users → `@`) or
  `PUT /api/gateway/me/email`: IMAP/SMTP with a password or app password, or OAuth2 for Google and Microsoft (device
  code or a browser on the gateway's computer; your own OAuth client, the gateway's, or the built-in one). The
  account is tested before it is stored, stored in the user's own data home with the credentials encrypted
  (AES-256-GCM, key in the OS keychain), and every connection verifies TLS. Failures name the cause and the fix.
- **Nothing email-related is on by default**: the watcher runs only for a user with an email-triggered automation,
  every email notification event is off until the user turns it on, and nothing is seeded at first run.
- **What is available is the administrator's decision**: gateway-wide defaults with per-user overrides for `email`
  (default on), `email_agent_tools` (default off) and `email_recovery` (sign-in by email, gateway-wide, default on):
  `GET/PUT /api/gateway/admin/email/capabilities`, `PUT /api/gateway/admin/users/{id}/email {enabled?, agent_tools?,
  inherit?}`; web console **Email for users** and row buttons, terminal console `x` / `X` and **Email for users
  (admin)**.
- The administrator's gateway account starts, once, from AbstractCore's own local account when the gateway has none;
  the consoles say which account is being edited.
- **Agent email tools** per user, off by default (`PUT /api/gateway/me/email/agent-tools`, web console My email,
  terminal console **Policy, limits & tools**): agents and workflows get list/search/read/folders/send/reply/attachment
  tools only when the administrator made them available, the account is connected and allowed, and the switch is on —
  applied when the toolsets are built (the switch reloads the user's workflows) and again when a tool runs. The run
  binding follows the account, so user-authored send-email actions and notifications work with the switch off.
  `GET /api/gateway/discovery/tools` lists the email tools as enabled only for such a caller; the
  `ABSTRACT_ENABLE_EMAIL_TOOLS` environment gate no longer enables them on the gateway.
- **Recipient policy and send limits** per user (`allowlist` / `denylist` of addresses and domains; 20 per hour,
  100 per day by default, editable), applied to every send: agents, automations, notifications, recovery codes.
- **Mail watcher** per user: read-only, a durable cursor that moves only after the message is stored in the user's
  runtime event inbox, safe across UIDVALIDITY resets, one bad message never blocks the mailbox, capped backoff with
  cause and fix. It runs only while the user has an active `email.received@1` automation and wakes those automations
  on new mail (every 60 s; how often an automation runs is its own trigger setting — hourly by default when it runs a
  model).
- **Email notifications** (`GET/PUT /api/gateway/me/notifications`, `POST /me/notifications/test`): automation results
  and failures (for automations set to email), approval needed, and job finished/failed for runs started with
  `_runtime.notify = {on: [...], channels: ["email"]}`. Sent to your registered address through your own account from
  a durable outbox: queued once, never resent after an interrupted send, retried on temporary refusals, a digest when
  the send limits are reached. Fixed templates.
- **Account recovery by email**: "Forgot your token?" and "Email me a sign-in code" on the sign-in page when some
  account has email (`GET /api/gateway/session/recovery`, `POST …/request`, `POST …/redeem`). Single-use 8-digit codes,
  10-minute expiry, stored as keyed hashes, rate-limited per account and client address, the same answer for every
  account, audited without the code.
- **Administrator switch**: `PUT /api/gateway/admin/users/{id}/email` (web console **Email off / Email on**, terminal
  console `x`) turns email off or on for a user — no watcher, no sending, no notifications, settings kept.
  `GET /admin/users` rows and `GET /admin/users/{id}/email` show the mailbox state, address and last error, never
  mail, recipient lists or credentials. Bring-your-own OAuth clients per provider:
  `GET/PUT /api/gateway/admin/email/oauth-clients[/{provider}]` (secrets sealed, never returned).
- Runs are bound to their user's account at the door (`_runtime.email_account`, set by the gateway; client values
  removed); each runtime gets its durable event inbox and an in-memory credential resolver that answers only for its
  own account. The send-email action workflow is registered on every host.
- Typed audit events: `email.connected`, `email.tested`, `email.disconnected`, `email.capability_changed`,
  `email.cursor_reset`, `email.message_unprocessable`, `email.notification_sent|failed`,
  `email.recovery_code_issued|used|refused`, `email.oauth_client_changed`, `email.legacy_imported`.

### Changed
- `POST /api/gateway/automations` accepts `notify` (`{"channels": ["console", "email"]}`) like an edit, and passes
  `policy.email_allowed_recipients`, `policy.untrusted_input_tools` and the `email.received@1` trigger configuration
  to the runtime, which validates them.
- Tool listings (`/discovery/tools`, `/discovery/capabilities`, skills' tool checks) follow the caller's agent-tools
  state; a disabled email row names the runtime's typed reason (not available to the user — ask your
  administrator, email turned off by an administrator, not connected, agent tools off).
- Maintenance notices (triage, entity repair, backlog runner) are emailed to the administrator's registered address
  through the administrator's own account and the notification outbox.
- The email tool catalog row lists `reply_email`, `search_emails`, `get_email_attachment` and `list_email_folders`.

### Removed
- The email bridge (`ABSTRACT_EMAIL_BRIDGE` and its polling variables) and every `ABSTRACT_EMAIL_*` configuration
  path, including the process manager's email environment overrides. On the first start a gateway that still has them
  imports that account once into the administrator's email settings; afterwards the variables are ignored and each one
  still set is named at startup (and in the administrator's **My email** notices) with the setting that replaced it.
  `ABSTRACT_BACKLOG_EMAIL_TO` / `ABSTRACT_TRIAGE_EMAIL_TO` and the related account variables are ignored.

### Deprecated
- `GET /api/gateway/email/accounts`, `GET /api/gateway/email/messages[/{uid}]` and `POST /api/gateway/email/send` act on
  the calling administrator's own account (message bodies whole; the recipient policy and limits apply to sends) and
  will be removed in a later minor release. Use `/api/gateway/me/email`.

### Security
- **OAuth sign-in cannot be pointed at another host.** `POST /api/gateway/me/email/oauth/start` accepted
  `token_endpoint`, `authorization_endpoint`, `device_authorization_endpoint` and `scopes` from any user, while the
  client it used could be the administrator's (with its secret): a user could make the gateway send that secret, or
  POST, to an internal address. For Google and Microsoft these fields are now refused with
  `403 email_oauth_override_refused` (the answer names the fields), for administrators too, and a `tenant` must be a
  tenant id or domain. Explicit endpoints and scopes are accepted only from an administrator with
  `provider: "custom"`, which always brings its own client id; a user asking for `custom` gets the same typed 403
  (was 400 `email_invalid_settings`). Independently, the gateway's and the built-in OAuth client are only ever used
  against their provider's own endpoints (gate review of framework backlog 0992).
- While an administrator has email off for a user, that user's Connect (`PUT /me/email`), Test
  (`POST /me/email/test`) and OAuth sign-in are refused with `409 email_disabled` before any connection to a host the
  user chose.
- Account recovery checks the per-account and per-client rate limits on the request thread, before any background
  send is started: a flood of requests starts no threads (the answer stays the same for every account).
- The same maintenance notice is emailed at most once per UTC day (the deduplication key used to be "once ever", so
  a condition still true the next day was never reported again).
- Error texts name the real place to add a gateway OAuth client (`PUT /api/gateway/admin/email/oauth-clients/<provider>`)
  instead of a console menu that does not exist; `email.md` is in the documentation site's navigation.

## [0.7.4] - 2026-09-29

Dependencies: AbstractCore 2.19.2 or newer and AbstractRuntime 0.7.3 or newer (also in the `apple` and `gpu`
settings). The terminal console (`abstractgateway-console`, see [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md))
is 0.11.2.

### Changed
- **Speech input is part of the fresh setup.** With AbstractCore 2.19.2 a fresh install seeds `input.voice`
  (faster-whisper `base`) with text, voice and image, and **Use recommended defaults** / *Apply recommended* set it
  too, so transcription runs locally without an OpenAI key. The capability-defaults payload reports
  `seeded: "recommended-v2"`; a store seeded by an earlier release gains the speech-input route once. The
  `apply-recommended` endpoint's `only` selector accepts `stt` for speech input.
- **A loaded image or video model is reused.** After **Load** in the console (or `POST /models/load`), image and
  video requests for that model run on the loaded pipeline instead of loading the model again for each request
  (AbstractRuntime 0.7.3). Measured with FLUX.2 [klein] 4B on a 16 GB NVIDIA card: 17-19 s per image instead of
  54-59 s.

### Fixed
- The setup guide's speech-input card is titled **Transcription** in the web console and the terminal console, and
  the terminal console's Models screen treats speech input as a recommended route (`a` offers **Replace mine too**).
- A fresh image-model load reports `loaded` (`loaded_new: true`) instead of `already_loaded` (AbstractVision 0.3.33).
- Unloading a Diffusers image model releases its memory (AbstractVision 0.3.33).
- The email bridge passes message bodies whole (ADR-0026: no character caps on model inputs). It clamped text and
  HTML bodies at 20,000 characters by default; `ABSTRACT_EMAIL_MAX_BODY_CHARS` / `ABSTRACT_EMAIL_MAX_HTML_CHARS`
  still set an explicit bound when given.

### Security
- **Email connections verify TLS** (framework backlog 0992 WP0). The email bridge opened IMAP with no SSL context,
  which on CPython 3.12 checks neither the certificate nor the host name, so anyone on the network path could read
  the password. It now uses `ssl.create_default_context()` and a bounded connect, and a failed check is refused
  before login with the host, the reason and the fix. The `/api/gateway/email/*` routes and the maintenance
  notifier use AbstractCore's mail tools, which verify TLS from AbstractCore 2.19.2.
- **Automations no longer email anyone the model chooses.** With the default `policy.tool_approval: "auto"`, the
  grant pre-approved `send_email`, so an occurrence that read an inbound email or a web page could mail data to an
  address that text named. From AbstractRuntime 0.7.3 message-sending tools are never in the grant: a
  `send_email` to your registered email runs unattended, any other recipient waits for approval. The gateway
  freezes the registered email (the account's email, or the `operator_email` setting without accounts) into the
  automation's target inputs at creation and on a target revision; a value a client sends is never trusted.
- The email bridge's `imap_password_env_var` is always the name of an environment variable; a value that is not a
  variable name was read as the password itself and is now refused with the fix (never echoed).

## [0.7.3] - 2026-09-29

Dependencies: AbstractCore 2.19.1 or newer and AbstractRuntime 0.7.2 or newer (also in the `apple` and `gpu`
settings). The terminal console (`abstractgateway-console`) is unchanged at 0.11.1.

### Changed
- **Linux + NVIDIA recommendations.** With AbstractCore 2.19.1 the first-run guide and **Use recommended defaults**
  follow its recommendations for NVIDIA hosts: the LM Studio text download is `qwen/qwen3.5-9b@q4_k_m`, and
  `output.image` is FLUX.2 [klein] 4B through Diffusers (`black-forest-labs/FLUX.2-klein-4B`, fits a 16 GB card);
  video stays not available there.
- **Engine installs name only AbstractCore's install settings.** MLX, llama.cpp, Hugging Face and vLLM install
  `abstractcore[apple]` (Apple silicon) or `abstractcore[gpu]` (Linux) at the installed AbstractCore version,
  never `mlx-lm`, `llama-cpp-python`, `vllm` or the deprecated `abstractcore[huggingface]` alone (llama.cpp still
  takes upstream's prebuilt wheel). On an Intel Mac or a Rosetta Python the llama.cpp and Hugging Face rows say the
  engine is not available on this machine with the install settings.
- `abstractgateway models download --help` shows `qwen/qwen3.5-9b@q4_k_m` as its LM Studio example.

### Fixed
- Transcription runs on the configured `input.voice` route (for example local faster-whisper) without an OpenAI key,
  and the Voice screen's transcription model list names each engine's own models (AbstractCore 2.19.1,
  AbstractVoice 0.13.1, AbstractRuntime 0.7.2).

## [0.7.2] - 2026-09-29

No dependency changes: AbstractCore 2.18.0 or newer, as before. With AbstractCore 2.18.1 the first-run guide follows its
recommendations (a Mac too small for the recommended image model shows it as not available here, with the reason). The
terminal console (`abstractgateway-console`, see [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md)) is 0.11.1;
0.11.0 sends no installer sha256, so it cannot start the update of an installer install (the gateway answers "check
again first").

### Changed
- **Updating an AbstractFramework installer install runs the installer.** When the gateway was installed by the
  AbstractFramework installer (its data folder holds the installer's `bootstrap.env`), **Check for Updates** (tray),
  **Check now** (web console) and `u` in the terminal console's F3 compare the installed AbstractFramework release
  with the newest one (the install manifest on the framework repository's `main`), not with the newest gateway on
  PyPI. **Update** runs that commit's `scripts/install.sh`, the script of the one-line install, as
  `/bin/sh install.sh --yes --no-start --no-open --no-modify-path --data-dir <data dir>`: nothing is asked, start
  at login stays as it is, every package moves to the release's tested versions, and the running gateway is not
  stopped. The confirmation names the script's `main` address, the commit, its sha256 and the command, and the
  update runs only the script shown: `installer_sha256` on `POST /host/update/start` is required for an installer
  install (409 "check again first" without it, 409 when it differs from the last check's). Each run executes its
  own new copy of the script in `<data dir>/update/`, and one update runs at a time: a second start while one runs
  is refused before anything is written. The job log
  streams the installer's output; the result lists what moved and offers the restart, says **already up to date**
  when nothing changed, or gives the installer's exit code and where its log is. On Windows the hint shows the
  PowerShell line (the installer stops and restarts the gateway there). The gateway no longer runs
  `uv tool upgrade abstractgateway` for these installs (uv keeps the installer's `==` pin, so it changed nothing).
- **One update rendering for every client.** `GET /host/update` carries `update`: the status, the version line, the
  hint, what an update installs, and the action with its label, command, source and confirmation. The tray, the web
  console (which also shows the update log) and the terminal console show it word for word; `POST
  /host/update/start` answers the same payload as `GET /host/update`. A hand-made `uv tool` install pinned to one
  version says it cannot be upgraded in place and gives the reinstall command.
- The terminal console (`abstractgateway-console`) shows the gateway's update line, hint and confirmation and sends
  back the installer's sha256; with an older gateway it keeps its own rendering.

### Fixed
- **Start at login on macOS no longer fails with `5: Input/output error`.** Replacing a running login item
  (`launchctl bootout`, then `bootstrap`) now waits, up to 15 seconds, until launchd has removed the previous job,
  and retries a `bootstrap` that answers 5 or 37. `service uninstall` waits too.
- **A failed macOS login item leaves one clear state.** When `launchctl bootstrap` still fails, the message says how
  many attempts were made and why (a code other than 5/37 is tried once and said to be not retried), and start at
  login is off: the plist this command wrote is removed from `~/Library/LaunchAgents`, so nothing loads at the next
  login. A gateway that ran as that login item was stopped by `launchctl bootout`; once the cause is fixed,
  `abstractgateway service install` registers the login item and starts it again.
- **An update whose output is not UTF-8 keeps running to its end.** The job reads the command's output with invalid
  bytes replaced (U+FFFD in the log), and if reading fails anyway the gateway stops the command's whole process group
  and waits for it before reporting the failure: the job never leaves "running" while the command runs, so a second
  Update can never start a second installer next to the first.
- **An update that hangs without printing is stopped.** The 30-minute job limit is a watchdog that stops the whole
  command (its process group), not a check made only when the command prints a line.
- **A version the update check cannot read is an error**, never "up to date" (an unreadable AbstractFramework
  release or PyPI version).
- **The tray and the web console no longer stick on a refused update.** When the gateway refuses to start an update
  (the installer changed, one is already running, check again first), the offer is dropped and the next step is a new
  check. The terminal console's `U` shows a failed check's reason instead of "no update is available".
- On Windows, the hint of an installer install gives the PowerShell line to run; it no longer says Update runs the
  installer. A temporary installer file a crashed write left behind (older than an hour) is removed at the next
  update.
- The tray reports an update that installed nothing newer as **Already up to date** instead of "The update didn't
  finish", and a failed update shows the job's reason and the last lines of its log.

## [0.7.1] - 2026-09-28

No dependency changes. The terminal console (`abstractgateway-console`) stays 0.11.0.

### Fixed
- **Terminal apps land on PATH.** The gateway installs Code's terminal app (`abstractcode`) where uv put the
  gateway's own commands (`uv tool dir --bin`, usually `~/.local/bin`, read from the tool's `uv-receipt.toml`). This
  is the folder the installer puts on PATH and builds `abstractcode` and the terminal console into, so there is one
  place whichever of the two installed it. The presence check finds it there even when the gateway's own PATH lacks
  it (a gateway started at login). A copy a gateway before 0.7.1 left in `<data dir>/apps/bin/` is still found and
  offered the update; the next install removes it. A gateway that is not a uv tool install keeps
  `<data dir>/apps/bin/`. `command` is the bare name when the app runs by name.
- **Installing the terminal app never replaces another program.** When the install folder already holds a different
  `abstractcode` (for example the older Python AbstractCode from PyPI, installed with `uv tool`), the install stops
  with `foreign_binary` (409), names the file and says what to do (`uv tool uninstall abstractcode`, or remove it);
  the file is left as it is. The gateway's own copy, or the installer's build, is still updated in place.
- A `uv-receipt.toml` of an unexpected shape (no `[tool]` table, no `entrypoints` list, a relative `install-path`)
  is ignored: the gateway uses `<data dir>/apps/bin/` and starts normally.

## [0.7.0] - 2026-09-28

Requires AbstractRuntime 0.7.0 (the session history window and its public `window_transcript`), AbstractCore 2.18.0
(`engine_missing`, `needs_gpu_limit`), AbstractVoice 0.13.0 (`abstractvoice.engine_runtime`, `voice_openai_api_key`,
now declared directly) and AbstractAgent 0.3.17 (entity visit turns send the runtime's history window). The gateway
refuses to build its workflow host on a runtime without the history window. The terminal console
(`abstractgateway-console`, see [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md)) builds on
`abstractcore-console` 0.4.

### Added

- **Apps are served through the gateway at `/apps/<id>/`** (HTTP streaming, server-sent events, WebSocket), gated by
  the app's gateway session, with cookies isolated per app. An app that announces `X-AbstractFramework-App: <id>;
  mount=1` is served there; `POST /api/gateway/apps/{id}/open` returns `app_path` and builds `app_url` on the
  browser's `origin`; the sign-in handover redirects relatively with `Path=/apps/<id>/` cookies, so apps open from a
  LAN address, a reverse proxy or a tunnel. Requests carrying another origin are refused. See
  [docs/apps.md](docs/apps.md) and the nginx block in [docs/deployment.md](docs/deployment.md).
- **The local gateway pointer** `~/.abstractframework/gateway.json`: `serve` writes it once bound (url, port, data
  directory, `written_by: "serve"`) under an ownership rule (default data directory, or the pointer already names
  this gateway's data directory), so the terminal consoles, the Node apps and the Assistant find this computer's
  gateway. `abstractgateway network status` shows it.
- `GET /config/capability-defaults` warns, in words, when the default text route names an endpoint profile that was
  deleted or disabled.
- `_runtime.session_history` records the history window for every seeded run: `seeded`, `policy`, `max_tokens`,
  `token_estimator`, `replayed_messages`, `replayed_tokens`, `dropped_messages`, `dropped_tokens`,
  `dropped_counts_complete`, `oversize_turn_kept`. Strict seeding (automation and discussion sessions) also adds
  `strict` and `session_kind`.
  `GET /runs/{id}` returns the same receipt as `session_history` (counts only, `null` for a run that was not
  seeded), so a client can say how many earlier messages were not replayed.
- **Start at login from the consoles.** `GET/PUT /api/gateway/host/start-at-login` (admin)
  reports whether this gateway starts at the next login (`enabled`, `state`, the mechanism:
  LaunchAgent, systemd user unit or desktop autostart entry, Windows Run value) and whether it
  can be changed here (`can_change` with a plain `reason`), and turns it on or off without
  starting or stopping the running gateway. The web console has the switch in the Gateway card
  and on the setup guide's last step; the terminal console in F3 and on the Finish step.
- **Cloud voice providers are always listed.** Voice provider listings include `openai` and
  `openai-compatible` marked `needs_key` until a key is configured, in the environment or
  through the Providers screen; both consoles show the state.
- Voice listings pass AbstractVoice's `unavailable_providers` and `unavailable_reason` through,
  and a listing filtered to a cloud provider without a key says where the key goes. Both
  consoles' voice pickers show the reason instead of an empty list.
- The consoles show AbstractCore's `engine_missing` (a route this computer can run whose engine
  is not installed, with the install command) and the `needs_gpu_limit` fit verdict (the exact
  command that raises the GPU memory limit).
- An OpenAI key saved through the Providers screen reaches voice: the voice listings pass it to
  AbstractVoice as `voice_openai_api_key` on every call, and the gateway's runtime is built with
  it for voice generation.
- `restart.port` in `GET /api/gateway/network`: the port a restart binds; the restart route
  reconnects there.
- The web console's Apps page names this browser's address and the `/apps/` path the apps open under; a link
  `#apps?open=<id>&path=<path>` opens an app already signed in (where the proxy sends a signed-out visitor).
- The terminal console finds its gateway like every client: `--gateway-url` (alias `--url`), the legacy
  `ABSTRACTGATEWAY_URL`, then the local gateway pointer, then `http://127.0.0.1:8080`. It reads the pointer the way the
  kit and AbstractCode do: opened without following a symbolic link and without blocking (a FIFO in its place cannot
  hang the console), checked on the open file (regular file, owned by you, not writable by group or others), read from
  the same file with a 64 KiB bound, loopback URLs only. When a gateway found this way stops answering, the console
  follows it to a new port; an address you typed, submitted or probed on the Connection screen is never replaced.
  Give the token with `--token <token>`. It also gained a Network screen, the start-at-login switch and voice/engine
  states (details in its changelog).

### Changed

- **Chat routes that take a client-sent history use the runtime's one history window** (ADR-0026, operator ruling
  2026-09-28): `POST /runs/{id}/chat`, `/backlog/assist`, `/backlog/maintain`, `/backlog/advisor` and
  `/sandbox/generate` replay the newest whole messages up to 50,000 tokens (`fold_history_window`; the question being
  asked is always kept whole) and return the receipt as `history` (`replayed_messages`, `replayed_tokens`,
  `dropped_messages`, `dropped_tokens`, `max_tokens`, ...); run chat also records it in the persisted
  `abstract.chat` event. When older messages are dropped, the oldest kept one carries the runtime's `#TRUNCATION`
  notice. Removed: the 12,000-character cut on every run-chat and backlog-assist message, the advisor's
  12,000-character cut and its "first 40 messages" cap, maintain's 8,000-character
  cut, and the backlog assist/maintain draft and template cuts (500k/600k/220k/120k characters, 180k context).
- **`POST /runs/start` bounds a client-sent `input_data.context.messages` with the same history window** (older
  clients such as the AbstractCode web legacy REPL and older TUIs send their whole transcript there): leading system
  messages are kept, the rest is the newest whole turns up to 50,000 tokens with the `#TRUNCATION` notice when older
  turns are dropped; messages keep their shape (tool and multimodal messages pass through). The receipt is recorded as
  `_runtime.session_history` with `source: "client_context"` (a client-sent value is replaced) and returned by
  `GET /runs/{id}`. Discussion and automation sessions still refuse client messages (400). `POST /runs/schedule`
  applies the same window and receipt to the input its runs start with.
- **Shipped workflows rebuilt without truncation (ADR-0026):** `coding-agent` 0.2.8 and `co-scientist` 0.2.1 are the
  versions a new start gets. The versions 0.6.0 shipped (`coding-agent` 0.2.6, `co-scientist` 0.2.0, `docs-qa` 0.1.0)
  still ship, so automations and catalog records that pin them keep running after the upgrade. The coding agent's gates and fixer now read whole failure lines (the snippet
  cuts are gone) and its verifier and spec judges no longer cap their output at 4,000 tokens; co-scientist embeds the
  rebuilt `deep-plan`, `deep-investigate` and `diagram-render`. The example workflow id in the default-agent hint is
  `coding-agent@0.2.8:coder`.
- **docs-qa 0.1.1: conversation history comes from the run's session.** The question is the
  `prompt` input; each question of a conversation starts with the same `session_id` and `use_session_history`, the
  gateway replays the earlier turns through the runtime's history window and the bundle's LLM call includes them.
  The `question`/`history` inputs and the bundle's "last 12 messages" cap are gone. The web console's and the
  terminal console's docs assistants no longer send a history copy (they sent the last 12 messages): one session per
  conversation, **New conversation** starts a new one, and the drawer says when earlier messages were not replayed.
  Both versions are published into the tenant catalog at boot (clients of 0.6.0 pin 0.1.0); a fresh catalog's default
  is 0.1.1.
- Every browser app is launched with `--port`, `--host`, `--gateway-url` flags (Observer, Code, Entity and Flow join
  Continuum). An installed version older than the flags (Observer 0.1.14, Code 0.5.0, Entity 0.2.2 or earlier) also
  gets the legacy `PORT`/`HOST`/`<APP>_GATEWAY_URL` environment, so it still listens on the port the gateway chose.
- `apps.host` is deprecated: apps always listen on 127.0.0.1 and open through the gateway. Only a loopback value is
  accepted; an older saved `0.0.0.0` is ignored with one warning.
- Run Ask, run summary, backlog assist and the console sandbox share one LLM client resolved like a run's (endpoint
  profiles, the console's provider connections, the Core store). Ask on a run whose provider was `endpoint:<id>`
  failed with "Unknown provider".
- `use_context` is set by the server for automation targets and discussion turns: the automation's context mode
  (independent / growing) is the one history control. Discussion follow-ups that name no model keep the fork's
  provider and model.
- `GET /runs/{id}/input_data` never returns a workspace folder the gateway made inside its data folder (a second
  automation started from it was refused); the refusal for such a folder says to leave the workspace empty.
- **Session history replay is the most recent 50,000 tokens of whole turns.** A run started with
  `use_session_history` gets the session's newest turns that fit 50,000 estimated tokens (AbstractRuntime's history
  window). No message is cut, and there is no message-count or character cap. The old defaults (40 messages,
  24,000 characters, 200-message / 200,000-character ceilings) are removed. Automation (growing) and discussion
  sessions use the same window. The model can use the rest of its context window (operator ruling 2026-09-28,
  ADR-0026).
- **Retired history caps.** `input_data.session_history_max_messages` and `input_data.session_history_max_chars` no
  longer change what is replayed. A run that still sends them lists them in `_runtime.session_history.ignored_inputs`
  and the gateway logs a warning. An explicit `0` no longer disables replay; to start without history, leave out
  `use_session_history`. The environment variables `ABSTRACTGATEWAY_SESSION_HISTORY_MAX_MESSAGES` and
  `ABSTRACTGATEWAY_SESSION_HISTORY_MAX_CHARS` are no longer read and have been removed from the environment registry.
- **Telegram bridge:** `ABSTRACT_TELEGRAM_MAX_HISTORY_MESSAGES` (default 30) is retired. The bridge no longer sends a
  message cap or `_limits.max_history_messages`, and it logs a warning when the variable is still set.
- `restart_required` compares **saved** values only: a gateway started with `--port N` and no
  saved port needs no restart, and a command-line flag counts as overriding the setting only
  when it shadows a saved value that differs.
- The static voice listings decide which local engines are available from AbstractVoice's
  `abstractvoice.engine_runtime` (a Supertonic voice without its runtime is no longer listed),
  and answer 503 with the reason when AbstractVoice lacks that API.
- The web console's model cards show AbstractCore 2.18's `needs_gpu_limit` verdict as **Needs GPU limit** with the
  exact command to run (`sudo sysctl iogpu.wired_limit_mb=<MB>`, click to copy), instead of "Fit unknown", and the
  **Fits this computer** filter keeps those models (AbstractCore's `FITS_FILTER_VERDICTS`), so the recommended model
  for a 128 GiB Mac is listed.
- The console's theme selector and connect control are re-vendored from the released `@abstractframework/ui-kit`
  0.1.14.

### Security

- The OpenAI key used for voice comes from the Providers screen's OpenAI key or from an endpoint profile on OpenAI's
  own endpoint only; the key of an `openai`-family profile that points at another base URL (a proxy, a self-hosted
  server) is no longer sent to OpenAI.
- The gateway writes the pointer through a fresh private temporary file (random name, created exclusively, mode 0600)
  and an atomic rename: a symbolic link planted at the old predictable temporary name, or at the pointer itself, is
  never written through.

### Fixed

- The app proxy never relays a request without `X-Forwarded-Host`. A browser `Host` the proxy cannot forward (Chrome
  accepts names such as `a_b.attacker.com`) is refused with 400 `invalid_host` (HTTP) or a closed WebSocket (1008),
  so an app that checks for a loopback peer and a loopback host (abstractuic app-server kit 0.1.14) never sees a
  remote page as a browser on this machine.
- Model discovery for a saved endpoint profile (`POST /config/provider-endpoint-profiles/discover-models` with
  `profile_id` only) uses the profile's provider family; a saved `openai` profile was listed as `openai-compatible`.
- Retrying an automation command whose first attempt was already applied (for example a `PATCH` revise sent again
  after a lost response) returns the duplicate receipt of the first attempt instead of `409 revision_conflict`.
- A default text route naming a deleted or disabled endpoint profile no longer stops the workflow host from loading
  (every `/automations` and `/runs` read answered 500). The host loads with the default unrouted; a call that uses it
  fails naming the profile.

## [0.6.0] - 2026-09-27

Requires AbstractRuntime 0.6.0 and AbstractCore 2.17.0. The terminal console
`abstractgateway-console` 0.10.0 ships with this release.

### Added

- **Automations.** Run a workflow again and again on a schedule ("every 2 minutes") or on
  request, read every run as a chat turn, and get notified only when a run asks for it or
  fails. See [docs/automations.md](docs/automations.md).
  - `POST /api/gateway/automations` creates an automation from a workflow of this gateway or the
    gateway default agent (`flow_id: "@default"` with an `interface`), a trigger, an
    independent or growing context and a policy; the same `request_id` returns the same
    automation. `title` and `trigger` can come from the workflow's `automation_defaults`.
  - `GET /api/gateway/automations` lists your automations in full pages, with older scheduled
    runs on the last page (`legacy: true`); `GET …/{id}` returns the definition and summary.
  - `PATCH …/{id}` revises title, target, trigger, context or policy; `POST …/{id}/commands`
    pauses, resumes, runs now, stops the current run or archives. Commands the automation's
    state rules out are refused at once (409 `automation_busy`, `invalid_state`,
    `revision_conflict`, `identity_conflict`).
  - `GET …/{id}/occurrences` shows each run with its trigger, the prompt it received, its
    answer, failures, files and pending waits.
  - `GET …/{id}/attention` pages the notifications you have not seen, and `POST …/{id}/seen`
    records, per user, what you have seen.
  - `POST …/{id}/discuss` opens a separate conversation about one run, seeded with the
    automation's conversation up to that run, on a read-only folder; its later turns through
    `POST /api/gateway/runs/start` stay read-only and keep its history.
  - `GET /api/gateway/trigger-sources` lists what can start an automation (`schedule@1`: a
    fixed UTC interval; `manual@1`: only when asked).
  - Tool approval: `policy.tool_approval` is `auto` by default (creating the automation is the
    consent for its target's tools) or `ask` (every tool batch waits for approval).
  - Typed waits: an occurrence's waits say what they wait for (`ask_user`, `tool_approval`
    with the tool calls, `event`), and an answer of the wrong shape for an automation's wait
    is refused with 422.
  - Errors on the automation routes, sign-in failures and malformed JSON included, all have
    the shape `{"detail": {"reason_code", "message", "field"?, "command_id"?}}`.
  - The capabilities document advertises the API under `contracts.common.automations`, and
    `POST /api/gateway/commands` also accepts the six `automation.*` commands for an automation
    id.
  - Automations are durable runs of the gateway's runner: they survive a restart, and a
    restart during a run never starts it twice.
  - `scripts/accept_automations_v1.py` checks the whole feature end to end against a gateway
    it starts itself.
- **Automation attribution in run lists.** `GET /api/gateway/runs` rows carry `session_kind`
  (`chat`, `automation`, `occurrence`, `discussion`), `automation_id`, `role`,
  `occurrence_index` and `legacy`, and accept a `session_kind` filter
  (`session_kind=chat,discussion`). `root_only=true` returns conversation turns, one per
  occurrence (a retried occurrence once), so a growing automation reads as one chat; the
  session history bloc returns the same turns.
- **`automation_defaults` on workflows.** The flow editor routes save, return and remove
  (`null`) a workflow's automation defaults (title, trigger, context mode, inputs), checked on
  save; publishing writes them into the bundle manifest, and `/bundles`, `/bundles/{id}` and
  the shared catalog return them.

- **Web console: video and routes this computer cannot run.**
  - The Models catalog has a **Video** capability filter, and MLX-Gen is labelled "MLX images &
    video". The setup guide's model step has a **Video** card, and "Apply recommended" covers
    text, voice, images and video where this computer can run them.
  - A route AbstractCore recommends but this computer cannot run (for example MLX-Gen images off
    Apple silicon, or the video model on a Mac without enough memory) says why on its
    Multimodal row and gets a *Not available here* card in the setup guide, with no Download.
  - A route already configured with a provider this computer cannot run (AbstractCore's
    `route_unavailable`, for example an MLX image route carried over from a Mac to Linux) shows
    *cannot run here* with the reason on its row, and a warning or a *Cannot run here* card in
    the setup guide.
  - The "Apply recommended" result names the routes nothing recommended can run, the configured
    routes that cannot run, and routes the forced pass removed ("removed … — cannot run on this
    computer: …"); it is not shown as a success while a broken route remains, and offers the
    forced pass ("Replace mine too" / "Clear what cannot run here").
  - Per-user apply: a broken route a user inherits from the gateway store is flagged in the
    report (`route_unavailable` with `inherited: true` and the note "inherited from the gateway
    store (admin)"); only an admin can change it, so no forced pass is offered for it.
- **Terminal console 0.10.0: parity with the web console.** `abstractgateway-console` does what
  the web console does, through the same routes and with the same admin rules: the setup
  guide for a headless first run (Connection → Setup → Engines → Providers → Routes → Models →
  Apps → Review, `Ctrl+G` to jump to any step), a **Setup** screen, **A Apps**, the **F2** docs
  assistant, the **F3** host panel, every sandbox mode, entity summon and spark templates,
  workflow import, and routes this computer cannot run flagged with the reason. Admin-only
  actions are refused with the reason for a non-admin sign-in, and `--token-file PATH` signs in
  with a token read from a file. Install or upgrade with
  `cargo install abstractgateway-console`; see
  [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md) and
  [docs/console.md](docs/console.md#terminal-console-abstractgateway-console).
- **One rule for where this computer's gateway answers.** `abstractgateway models
  loaded|load|unload` and `abstractgateway claim` find the gateway the same way: the running
  gateway's address, else the installed service's, else the port saved in the Network
  setting, else `http://127.0.0.1:8080`. They follow a gateway the installer moved off a busy
  port without `--url`. The `models` verbs gain `--data-dir DIR`, and read this data dir's
  bootstrap admin token for a gateway on this computer when no token is given.

### Changed

- Minimum versions raised to AbstractRuntime 0.6.0 (automations) and AbstractCore 2.17.0
  (capability-default rows report routes this computer cannot run).
- Automation list rows carry `workspace_root` (the automation's folder), so apps can open it
  from the list.
- Automation summaries show the next scheduled run also while an occurrence is running, and
  the occurrence in progress (`current_occurrence`: index, run, attempt, status).
- `GET /api/gateway/runs` turn rows carry `workspace_root`: the folder the run works in (a
  launch-folder override, a discussion's own folder), read from the run index.
- With file-backed stores the gateway builds the run store's session and children indexes at
  startup, so the first chat after a start answers without that scan; the log reports the time
  it took.
- A discussion about an automation run now works in its own folder, where it can write and run
  commands, with the automation's folder mounted read-only beside it (it used to get only the
  automation's folder, read-only). `POST …/discuss` answers `workspace_root` and
  `mounted_workspace`, and later turns of the discussion keep both.
- The web console's theme selector and top-bar controls follow ui-kit 0.1.13.

### Fixed

- An automation's target input keeps only the `_runtime` keys a client may set (`allowed_tools`,
  `provider`, `model`, `thinking`, `speculation`, `stream`); every other `_runtime` key is
  dropped. A client `_runtime.control` used to create an automation whose runs never started.
- A run whose saved state said "paused" while it was still marked running was re-ticked
  thousands of times a second, slowing every other run of the gateway; it is now left alone
  until it is resumed.
- Run commands (`pause`, `cancel`, …) sent to an automation's id are refused with 409
  `invalid_state` and a pointer to the `automation.*` commands.
- A scheduled run listed by `GET /api/gateway/runs` reports `is_scheduled: true`.
- Web console: the catalog's **Use as default** sets exactly the chosen model; the previous text
  route's server address, reasoning effort and options used to stay, pointing a new provider at
  the old server's port.
- Web console: Sandbox generations and the voice test work for accounts whose tenant or user id
  contains `:` (they answered "Run not found"), and Sandbox uploads are filed with the Sandbox's
  own conversation (they went to a second, unused one).
- Web console: the Sandbox image and video lanes use the image or video route when only that is
  set (a fresh install), as generation does, instead of calling them not configured.
- Web console: the setup guide's Computer tile shows this computer's name and its operating
  system.

## [0.5.1] - 2026-09-26

Requires AbstractRuntime 0.5.1, AbstractCore 2.16.1 and AbstractAgent 0.3.15.

### Changed

- Minimum versions raised to AbstractRuntime 0.5.1 (a wait is resumed only once, so a finished
  child can no longer make its parent run it again), AbstractCore 2.16.1 (MLX models receive
  prompts in their own chat template, so tool calls and replies from local MLX models are read
  correctly) and AbstractAgent 0.3.15 (CodeAct and MemAct agents no longer crash, and an agent that
  announces tool calls without making them is asked again instead of stopping).

### Fixed

- A flow whose Agent or subflow node waits on a child could run that child twice when the child
  finished exactly as the runner ticked (twice the time and tokens). The fix is in
  AbstractRuntime 0.5.1, which resumes a wait only once; this gateway change only quiets the
  harmless second attempt (a debug line instead of an error), and a parent the runner cannot
  resume after its child finished is now logged as a warning instead of being skipped silently.

## [0.5.0] - 2026-09-26

Requires AbstractCore 2.16.0, AbstractRuntime 0.5.0 (live replies and the
built-in tool deny rules; the gateway refuses to start on an older runtime and
says so), AbstractAgent 0.3.14 (sub-agents follow the run's live-reply switch)
and AbstractSkill 0.3.0, all installed automatically. The terminal console is
`abstractgateway-console` 0.9.0 (About, the stream-replies knob).

### Added

- **Default agent workflow.** A gateway setting,
  `agents.default_workflow.<interface>`, chooses the workflow that answers
  each agent interface (`abstractcode.agent.v1`,
  `abstractassistant.agent.v1`, ...) when an app picks "Gateway default".
  Set it in the console (Workflows > Default agent workflow, or *Make agent
  default* on an entrypoint), in the terminal console, or with
  `abstractgateway config set agents.default_workflow.<interface>
  bundle[@version]:flow`. Runs started with `flow_id: "@default"` and an
  `interface` use it at every start and are refused, with the reason, when
  it cannot run; `GET /bundles` and `GET /workflow-catalog` say what it is.
  The backlog advisor and the Telegram bridge use it too.
- Every run start answers `resolved_workflow` (the workflow it really runs),
  also kept in the run as `input_data.workflow_selection`.
- **Browse a run's files.** `GET /runs/{run_id}/workspace`,
  `/workspace/files` and `/workspace/content` show the run's folder on the
  gateway computer (with its full path and the computer's name), list it and
  preview any file, for the person who started the run.
- **Skills shelf.** The gateway keeps its own copy of the curated skills
  that ship with AbstractSkill in `<data dir>/skills/registry`, refreshed at
  each start without touching your edits; `skills.shelf` points it at
  another folder (console, terminal console, `abstractgateway config set
  skills.shelf`). `GET /skills` says which shelf is used and why a list is
  empty; `POST /admin/skills/reseed` refreshes the copy on demand.
- **The Assistant opens signed in.** Opening the Assistant from the console
  or the menu bar icon connects it to this gateway and signs it in, through
  a one-time code in a private file (`POST /apps/desktop-handover`).
- `GET /about` (no sign-in): the framework and package versions this
  gateway runs. The tray's About shows them with the project details.
- `abstractgateway serve --no-tray`: no menu bar / tray icon for this run.
- **About in the console.** The console's top bar has an About button: the
  gateway's name and version, AbstractFramework, the author, copyright and
  licence, the project links and contact, and the versions from `GET /about`.
  The terminal console has the same About (`F1` or `?`, and
  `abstractgateway-console --about`).
- **Stream replies by default** in the console (Workflows tab, under the
  default agent workflows) and in the terminal console (Runtimes → Runtime
  knobs): the `agents.streaming_default` switch. A gateway without the
  setting says so.
- **What holds the memory.** The console's Resources tab, the tray menu and
  the Activity window count the memory of every model library in the gateway
  (MLX, llama.cpp, transformers, embeddings), say how the figure was measured
  (Metal or CUDA device counter, or the sum of MLX and llama.cpp), name the
  models that hold memory when none is listed as loaded (or say none is
  attributed), and list the ejects a default-model switch still owes or that
  failed ("Will eject X when the in-flight call ends", "X: eject failed:
  reason"). `GET /host/state` carries them as `residency_diagnostics`.
- The console's Skills shelf block also shows the curated shelf version
  shipped with the gateway and how many skills the shelf holds.
- **Live replies.** A run started with `input_data._runtime.stream: true`
  sends the model's reply as it is written, as `event: llm.delta` and
  `event: llm.delta_end` frames on the run's existing ledger stream (no
  `id:` line, so reconnects resume the ledger exactly as before). A client
  that connects mid-reply first gets the text so far (`snapshot: true`); a
  run's stream also carries its sub-runs' replies; a call that could not
  stream says why (`reason: "unavailable"` with a `detail`); a run stopped
  mid-reply closes its open call (`synthetic: true`), whoever ended it (a
  stop, the kill switch, a run the runner failed). No size cap. Works
  with `serve --no-runner` + `abstractgateway runner` too (through a
  private file per run in `<data dir>/live`, deleted when the run ends).
  `GET /discovery/capabilities` advertises it as `streaming`.
- `agents.streaming_default` (default off): streams interactive
  `POST /runs/start` runs that do not say; never scheduled runs, bridges or
  the entity loop. `abstractgateway config get|set|unset
  agents.streaming_default`, `POST /admin/runtime-config {"agents":
  {"streaming_default": true}}`.

### Changed

- "A caller on this computer" is decided on the browser's address when an
  app on this computer relays the request, so a browser on another computer
  going through an app is no longer treated as local (installs, opening
  folders, the Assistant).
- A run cannot use a folder inside the gateway's data folder as its
  workspace, except the conversation folder the gateway made for it.
- **Built-in deny list.** Credential and configuration folders of the
  gateway's user account (`~/.ssh`, `~/.aws`, `~/.gnupg`, `~/.config/gcloud`,
  `~/.kube`, `~/Library/Keychains`, the `~/.abstract*` app folders) and the
  gateway's data folder are never shown by the workspace browser, and runs'
  file tools are denied them by default (an admin can turn that part off with
  `workspace_builtin_deny`). The runs part is sent as whole-folder rules
  (`workspace_builtin_deny_prefixes`, with the run's own folder as the one
  exception, `workspace_builtin_allow`) that the runtime enforces without
  writing them into the model's prompt. Scheduled runs get them too.
- **Trust proxy: the saved setting now wins over the environment.**
  `ABSTRACTGATEWAY_TRUST_PROXY` used to override the saved `trust_proxy`
  switch; it is now only a fallback when nothing is saved, and the same rule
  decides sign-in lockouts, the audit log's client address and whether a
  caller sits at the gateway computer. Security consequence: a deployment that
  pinned `ABSTRACTGATEWAY_TRUST_PROXY=0` (for example in a container) while its
  settings file says `true` now takes the client address from
  `X-Forwarded-For`. Check `abstractgateway network status`, and turn the saved
  switch off with `abstractgateway network set --trust-proxy off`.
  `ABSTRACTGATEWAY_ALLOWED_ORIGINS` keeps overriding the saved origins.
- Agents started by the Telegram, email and agora bridges, by entity
  summons and by schedules can no longer reach files outside their
  conversation's folder (the gateway's data folder and credential folders
  stay off limits), exactly like agents started from an app.
- Every run start goes through the same workspace rules: `POST
  /runs/schedule` and entity summons now refuse a `workspace_root` that
  `POST /runs/start` refuses (the data folder, folders outside the allowed
  roots), and runs started by the Telegram, email and agora bridges, entity
  summons and schedules get a workspace and the built-in deny rule like any
  other run (a run that named no folder works in its conversation's folder).
- `input_data._runtime.stream` must be `true` or `false`: any other value is
  refused with 400 (on `/runs/start` and `/runs/schedule`).
- A request relayed by an app on this computer is recognised by the app's
  proxy marker, and a forwarded request from another machine is never
  treated as local; the stored reverse-proxy setting wins over the
  environment.
- A settings write that names an unknown setting is refused as a whole and
  saves nothing.

### Fixed

- **Ejecting a model frees its memory.** Ejecting a model from the console or
  tray now frees its memory from the whole gateway process (weights,
  prompt/KV caches, MLX cache); the memory figures show what the process
  really holds, and the Models menu no longer reports "No models loaded"
  while memory is still held. Gateways started with older versions must be
  restarted once to reclaim memory already held.
- The console's accelerator memory meter counts the MLX memory this gateway
  process holds (live buffers plus MLX's cache) when it is larger than the
  system-wide figure, which on macOS does not see MLX memory, and says which
  of the two it shows.
- With nothing listed in memory but memory still held, the console's Models
  table, the tray menu and the Activity window say "Gateway still holds N GB
  (no model listed)" and offer the two ways out: eject the held model, or
  restart the gateway. A model kept in memory by another part of the gateway
  shows as **resident via other holders**; ejecting it frees every holder.
- When the Models and Engines tabs cannot load, their card names AbstractCore
  2.16.0 as the version to install.
- The shipped `deep-research` workflow (now bundle 0.1.8) researches the
  message AbstractCode sends it (`prompt`) when no `request` is given, and
  reports `success`; before, it researched an empty request when started
  from AbstractCode.

## [0.4.3] - 2026-09-25

Requires AbstractCore 2.15.2 and AbstractRuntime 0.4.35 (installed
automatically). The terminal console is unchanged (`abstractgateway-console`
0.8.0).

### Fixed

- **Installing the Assistant works on a new Mac.** Installing the Assistant
  (and engines) into the gateway's Python failed with "File not found:
  …/Library/Application" whenever the data folder's path contained a space,
  as the macOS `Application Support` folder does. The gateway now pins its
  own packages to their current versions in the install command itself.
- Continuum, when the gateway (or the tray, for a global install) starts it,
  gets its port, bind address and gateway URL as launch flags (`--port`,
  `--host`, `--gateway-url`) instead of environment variables. Continuum
  0.3.1's settings file (`~/.abstractcontinuum/settings.json`) takes
  precedence over the environment, so a saved port, host or gateway URL
  could otherwise have replaced the ones the gateway chose. The other four
  apps still receive them in the environment.
- The web console page no longer carries the source code's maintainer
  comments (design notes, review references, dates); it is about 11% smaller
  (1.25 MB to 1.12 MB). The artifact search box shows `YYYY-MM-DD` as its
  date example.
- When the Models and Engines tabs cannot load, their card names AbstractCore
  2.15.1 as the version to install (it said 2.14.0, which lacks the cancel
  attribution the gateway uses).
- The documentation site no longer publishes the backlog: planning notes
  under `docs/backlog/` stay in the repository and are left out of the site
  build. The one API page that cited a backlog item links to it on GitHub.

### Changed

- Dependency floors: `abstractcore>=2.15.2` (also in the `embeddings` extra)
  and `AbstractRuntime>=0.4.35` (also in the `apple` and `gpu` extras).
  AbstractCore 2.15.2's default MLX model is a repository that exists on
  Hugging Face, so a first MLX download no longer fails.

## [0.4.2] - 2026-09-24

Requires AbstractCore 2.15.1 and AbstractRuntime 0.4.34 (installed
automatically). The terminal console is unchanged (`abstractgateway-console`
0.8.0).

### Added

- **The Assistant as an app card.** AbstractAssistant, the desktop menu-bar
  app, appears after the five browser apps (`kind: "desktop"`, id
  `assistant`). **Install** installs `abstractassistant` into the gateway's own
  Python as a job, with every `abstract*` package kept at its current version.
  **Open** (`POST /apps/assistant/launch`) starts it on the gateway's computer,
  or brings a running one to the front; from another computer the route
  answers 409 `not_on_gateway_machine`. `abstractgateway apps install|launch
  assistant` and the tray's **Install Assistant…** do the same. See
  [docs/apps.md](docs/apps.md#the-assistant-a-desktop-app).

### Changed

- **One Install button per app.** Install only installs; the card then shows
  **Open**, and **Open in Terminal** beside it when the terminal app is
  installed. For Code, when a prebuilt terminal app exists for the computer,
  Install installs the browser app and the terminal app as one job with two
  progress rows (`parts`); Cancel stops both, and a failed terminal part keeps
  the browser app. `POST /apps/{id}/install` accepts `with_terminal` (default
  `true`); app rows carry `kind` and `install_parts`. "Install terminal app"
  alone is under **Technical details**.
- **Tray:** **Install X…** runs the same install and no longer opens the app;
  a notification says when it is installed and the menu offers **Open X**.
- The first-run guide's Apps step is titled "Apps that work with this gateway".
- Dependency floors: `abstractcore>=2.15.1` (also in the `embeddings` extra)
  and `AbstractRuntime>=0.4.34` (also in the `apple` and `gpu` extras).

### Fixed

- The download card in the console keeps its file list open while progress
  updates, and **Cancel** asks for confirmation before stopping a download.
- A failed download shows why it ended (`ended_reason`: a dropped connection,
  a Hub error, a restart), and a cancelled one says who cancelled it and when.
  `POST /models/download/{id}/cancel` accepts `{"via": "console"}` and records
  the admin who asked. See [docs/model-downloads.md](docs/model-downloads.md).
- The model catalog's fit tooltip compares the model's needs with the usable
  memory used by the verdict.

## [0.4.1] - 2026-09-24

Requires AbstractCore 2.15.0 and AbstractRuntime 0.4.33 (installed
automatically). The terminal console ships as `abstractgateway-console` 0.8.0
(see `console-tui/CHANGELOG.md`). The `v0.4.0` tag was not published to PyPI;
0.4.1 is the first release with the changes below.

### Upgrade notes

- **Login service:** run `abstractgateway service enable` once on machines
  where the gateway starts at login, then restart it (`abstractgateway service
  install`, or log out and back in). Registrations now start plain
  `abstractgateway serve` so the Network setting applies; `service status`
  reports older registrations as `broken` / *needs repair*.
- **Settings instead of environment variables:** browser origins, trust proxy,
  the apps settings, the backlog folder and the exec runner are runtime
  settings. The matching environment variables still work as a start-time
  fallback (and, for origins and trust proxy, as a pin), and every surface says
  when one is in effect.
- **Default app ports** follow the framework stack map: Observer 3001,
  Continuum 3002, Code 3003, Entity 3004, Flow 3005.
- **User accounts off:** only admin accounts can sign in to the console and
  the browser apps; existing non-admin sessions are ended at their next use.

### Added

- **Network exposure** (`localhost`, `lan`, `internet`): one setting, changed
  from the console's new **Network** tab, the terminal console, the tray or
  `abstractgateway network status|show|set|addresses|restart`
  (`GET/POST /api/gateway/network`, contract `gateway_network_v1`). `lan` and
  `internet` require user accounts; `internet` also requires an explicit
  acknowledgement. Changes apply at the next start, and `serve --host/--port`
  override the setting. See
  [docs/configuration.md](docs/configuration.md#network-exposure-localhost--local-network--internet).
- **Reverse proxy settings:** `allowed_origins` and `trust_proxy`, changed
  from the console (Network → *Advanced: reverse proxy*), the terminal console
  or `abstractgateway network set --allowed-origins … --trust-proxy on|off`,
  applied to the next request without a restart.
- **Browser apps managed by the gateway:** Flow Editor, Code, Observer,
  Continuum and Entity can be installed, started, stopped, updated and opened
  signed in from the console's **Apps** tab, the first-run guide, the tray, the
  API (`/api/gateway/apps`) and `abstractgateway apps …`. The gateway installs
  Node.js when the machine has none, checks every download, supervises the
  apps, and detects apps started outside it. `POST /apps/{id}/open` accepts a
  `path` inside the app. See [docs/apps.md](docs/apps.md).
- **Apps settings** `apps.node`, `apps.ports`, `apps.host`,
  `apps.npm_registry`, `apps.pypi_url`: from the Apps tab, the terminal console
  or `abstractgateway apps config get|set`.
- **Code in the terminal:** "Open in Terminal" opens Code's terminal app on
  the gateway machine, signed in through a one-time code; `abstractgateway
  apps install-tui|tui-command code` do the same from a shell.
- **Engine installs without a terminal:** Ollama and LM Studio install from
  the vendors' signed apps on macOS, llama.cpp from prebuilt wheels, and a
  step that needs the Apple command-line tools or an administrator password
  pauses (`needs_tools`, `needs_admin`) until you continue through the
  operating system's own dialog. New `/api/gateway/engines/*` routes and
  `abstractgateway engines continue|cancel|start|stop`. See
  [docs/engines.md](docs/engines.md).
- **Model downloads with real progress:** bytes, speed, time left and per-file
  rows for Hugging Face, MLX, Ollama, LM Studio and Supertonic; a `stalled`
  state; "Use recommended defaults" as one parent job;
  `POST /models/download/{id}/cancel` and `GET /models/downloads/stream`
  (Server-Sent Events). See [docs/model-downloads.md](docs/model-downloads.md).
- **Model catalog as cards:** one card per model with all its builds, filters
  (search, 4-bit / 8-bit / other, provider, capability, status, fits this
  computer), Hugging Face search, and filters kept in the address.
- **Recommended text model per computer:** on a Mac, AbstractCore picks an MLX
  build by memory; the guide, "Use recommended defaults" and the tray follow
  that pick.
- **Backlog folder and exec runner settings:** a fresh gateway keeps its own
  backlog in `<data dir>/backlog/`; choose another folder with `abstractgateway
  config set triage_repo_root PATH`, the console or Continuum, or for one run
  with `serve --backlog-root PATH` and `--exec-runner on|off`.
  `abstractgateway config get|set|unset` change any runtime setting from a
  terminal. `GET /api/gateway/backlog/status` reports the folder.
- **Tray control centre:** start at login, apps, models (eject, load), network
  mode and addresses, and a console link that signs you in. See
  [docs/tray.md](docs/tray.md).
- **Login service:** `abstractgateway service enable|disable|status` (states
  `on`, `off`, `broken`, `other`), an XDG autostart entry on Linux without a
  systemd user manager, and `--pin-command-line` to keep `--host/--port` on the
  command line.
- **Console:** a full-page first-run guide, engine cards, app cards with one
  action row, a **Technical details** switch, and the header widgets of the
  AbstractFramework UI kit. The create-user dialog follows the user-accounts
  mode.
- `POST /api/gateway/session/claim` reports who minted the link
  (`claim.created_by`: `serve`, `cli` or `tray`).
- `GET /api/gateway/models/installed` rows carry `kind`, `tasks` and
  `tasks_source`.
- `abstractgateway --version`.

### Changed

- Windows login item: a per-user `HKCU\…\Run` value replaces the Startup
  folder shortcut (the shortcut is removed on install).
- Someone at the gateway machine may install engines and apps by default,
  whatever address the gateway listens on; remote callers still need
  `allow_engine_install`.
- Messages that used to ask for an environment variable now name the setting
  or command to use.
- `serve` prints the admin token again on a loopback bind; `serve
  --print-token` / `--no-print-token` control it.

### Fixed

- The saved backlog folder is used by every backlog, report, triage and
  process route and by the exec runner; a folder that disappears answers
  `404` with the reason.
- Model downloads keep working after an MLX model is loaded, and a restart
  from the tray or console no longer carries in-process Hugging Face offline
  flags into the new process.
- A leftover browser app from a gateway that died is stopped on Linux.
- No false "PyTorch was imported" GGUF warning on hosts without Apple silicon
  or llama-cpp-python.
- Engine installer downloads use the per-OS user cache directory.
- `abstractgateway network … --data-dir DIR` uses `DIR`.
- `service uninstall` on Linux works when no unit file exists.
- The consoles explain in words why MTP did not run.

### Security

- With user accounts off, a non-admin account can no longer sign in and change
  the operator's settings (`401 user_accounts_off_admin_only`); creating such
  an account answers `409`.
- The last enabled admin account cannot be deleted, disabled or demoted
  (`409 last_admin`).
- `POST /bundles/{id}/deprecate` and `/undeprecate` apply the shared-registry
  ownership check.
- `lan` and `internet` are refused when the gateway was started with read
  protection off (`ABSTRACTGATEWAY_PROTECT_READ=0`).

## [0.3.0] - 2026-09-23

This release requires AbstractRuntime 0.4.33 and AbstractCore 2.14.0
(installed automatically).

### Added
- **Models and Engines tabs in the web console.** Browse models that fit this
  machine, download or delete them, and see and install local engines
  (Ollama, LM Studio, MLX, llama.cpp, Hugging Face). These are AbstractCore's
  own screens, embedded in the gateway, so the gateway and
  `abstractcore serve` show the same data and the same actions. Download,
  delete and install are admin-only; an install first shows the exact command
  it will run on the gateway host. See [docs/console.md](docs/console.md).
- **The first-run guide uses them.** The engines step lists the real engines
  on this machine with an install button. The model step lists models that
  fit, downloads one, and sets an installed model as the default text model.
- **Routes** (same bodies and payloads as AbstractCore's `/acore/*`):
  `GET /api/gateway/host/profile`, `GET /api/gateway/engines`,
  `GET /api/gateway/engines/{id}`, `POST /api/gateway/engines/{id}/install`,
  `GET /api/gateway/models/catalog`, `GET /api/gateway/models/installed`,
  `POST /api/gateway/models/delete`, `GET /api/gateway/jobs`,
  `GET /api/gateway/jobs/{id}` and `POST /api/gateway/jobs/{id}/cancel`.
  Every POST is admin-only and in the audit log. An AbstractCore older than
  2.14.0 answers 501 with the upgrade command instead of failing.
  See [docs/api.md](docs/api.md#models-and-engines).
- **Commands:** `abstractgateway models list|catalog|search|download|delete|jobs|cancel`
  and `abstractgateway engines status|install|open`, with the same arguments
  and exit codes as `abstractcore models|engines` (0 ok, 1 error, 2 refused).
  They call the running gateway; `--local` runs them in-process instead.
  Job cards in the consoles show these commands.
- **`allow_engine_install`** (runtime config): engine installs from the
  console or API run on the gateway host, so they are on by default only for
  a gateway bound to loopback. Dry runs are always allowed. See
  [docs/configuration.md](docs/configuration.md#allow_engine_install).
- `abstractgateway claim` and `abstractgateway-config claim-url` accept
  `--base-url` as another name for `--url` (the bootstrap installers use it).
- **console-tui (crate `abstractgateway-console` 0.7.0, versioned separately):**
  the terminal console gains screens 9 **Models** and 0 **Engines**, which are
  AbstractCore's shared screens from the `abstractcore-console` crate mounted
  over the gateway's `/api/gateway/models/*`, `/engines/*`, `/host/profile`
  and `/jobs/*` routes. See
  [console-tui/CHANGELOG.md](console-tui/CHANGELOG.md).
- **Zero-configuration first run.** With no auth configured, `abstractgateway serve`
  binds `127.0.0.1`, enables user auth, creates `default/admin`, and prints a
  one-time console sign-in link instead of a token. See
  [docs/first-run.md](docs/first-run.md).
- **One-time sign-in links:** `abstractgateway claim [--open]` and
  `abstractgateway-config claim-url [--open]` mint a single-use, 10-minute link
  (`/console#claim=<code>`); `POST /api/gateway/session/claim` redeems it for an
  admin browser session from a loopback peer only.
- **First-run guide in the web console** (host summary, local engines, default
  model with recommended downloads, apps, CLI equivalents), opened once per
  data folder and reachable later from the **Setup** button.
  `GET /api/gateway/host/first-run` and `POST` (admin) hold its state.
- **`abstractgateway service install|uninstall|status`**: start the gateway at
  login as a macOS LaunchAgent, a Linux systemd user unit, or (experimental) a
  Windows Startup shortcut, with `--dry-run`, free-port selection and a
  persisted port.
- `serve --data-dir`.
- `abstractgateway-config status --json` gains `schema`
  (`gateway_config_status_v1`), `data_dir_source`, `data_dir_reason`,
  `auth_mode`, `auth`, `service`, `claim_pending`, `claims`, `first_run` and
  `serve`; `GET /api/gateway/host/state` gains a `gateway` block with the same
  facts.

### Changed
- **Model downloads run in AbstractCore's job registry.** `POST /models/download`
  and `GET /models/download/{job}` keep their `{ok, job}` envelope and
  behaviour (a queued job reads `running`, a duplicate request joins the
  running job), and the job is also readable at `GET /api/gateway/jobs/{id}`.
  The job now carries AbstractCore's fields as well (`schema`, `job_id`,
  `kind`, `log_tail`, `command`, `cli_equivalent`); `started_at` is an
  ISO-8601 time instead of a Unix timestamp. Jobs started by the
  `abstractcore` CLI on the same machine appear in the job list.
- **Default data folder.** When `ABSTRACTGATEWAY_DATA_DIR` is unset, the gateway
  uses `./runtime` only if it already exists in the working directory, and
  otherwise the per-user data folder (macOS
  `~/Library/Application Support/AbstractGateway`, Linux
  `$XDG_DATA_HOME/abstractgateway`, Windows `%LOCALAPPDATA%\AbstractGateway`).
  The `triage-reports`, `triage-apply`, `backlog-exec-runner` and `data list`
  commands use the same default as `serve` (they previously defaulted to
  `./runtime/gateway`). Set `ABSTRACTGATEWAY_DATA_DIR` to keep any other layout.
- **`serve --host` default.** `127.0.0.1` when no auth setting is present;
  `0.0.0.0` (unchanged) when any auth setting is present.
- **The bootstrap admin token is no longer printed** on loopback starts; it
  stays in `<data dir>/auth/bootstrap-admin-token`. Set
  `ABSTRACTGATEWAY_BOOTSTRAP_PRINT_TOKEN=1` to print it.
- **Windows:** the runner's singleton lock uses `msvcrt.locking`, so two
  gateways on one data folder no longer both run workflows.

## [0.2.30] - 2026-09-23

This release requires AbstractRuntime 0.4.32, AbstractAgent 0.3.13 and
AbstractMemory 0.3.0 (installed automatically). It also folds in the
`[0.2.29]` changes below, which were never published separately.

### Added
- **Stop kill switch.** A `cancel` command (the Stop button) cancels the run
  tree and stops the model call that is executing. If a call of the cancelled
  tree is still running after `stop_kill_switch_s` seconds (runtime config key,
  or `ABSTRACTGATEWAY_STOP_KILL_SWITCH_S`; default `10`, `0` disables), the
  gateway kills that inference in process. The gateway process, other runs and
  the HTTP API keep working. Stopped calls are recorded as `cancelled` ledger
  steps with `cancelled_by` / `killed_by`. See
  [docs/configuration.md](docs/configuration.md#stop-and-the-kill-switch).
- **`abstractgateway models loaded|load|unload`.** List, warm and eject models
  on a running gateway from a shell, through the same routes the consoles use
  (`--url`, `--token`, `--provider`, `--model`, `--force` for a locked model).
- **MTP (speculative decoding) controls.** `speculation` is accepted on
  `/runs/start`, `/runs/schedule`, `/sandbox/generate` and as
  `_runtime.speculation` (`false` = Off, a native-MTP object selects a depth).
  The web console and the console TUI edit the Core-owned default
  (`options.speculation` on the text route) with an MTP selector.
- **Desktop tray icon for `abstractgateway serve`** (install the `tray` extra):
  open the console, pause/resume workflows, unload models, and watch memory,
  GPU and recent runs. See [docs/tray.md](docs/tray.md).
- **Pause / resume execution** (`POST /api/gateway/host/pause|resume`, admin;
  `GET /host/runner`). A paused runner still applies commands, so Stop works.
- **Restart and self-update** from the tray or console (`POST /host/restart`,
  `GET /host/update`, `POST /host/update/check|start`), aware of pip, uv, pipx,
  editable and Docker installs.
- **Host views:** `GET /host/metrics/live` (GPU, memory and execution state in
  one call) and `GET /host/runs` (recent runs across every data plane, admin).
- **Workflows tab in both consoles** listing every registered workflow with its
  versions and entrypoints, plus import, export
  (`GET /api/gateway/bundles/{bundle_id}/download`) and delete. Versions that
  cannot be served are listed in `skipped` with the reason.
- **Out-of-the-box workflows.** A fresh install serves `basic-agent`,
  `coding-agent` (`coder` entrypoint), `deep-research`, `co-scientist`,
  `docs-qa`, and the `react-agent` / `codeact-agent` / `memact-agent` native
  loops. See [docs/shipped-workflows.md](docs/shipped-workflows.md).
- **Durable session replay.** `use_session_history` seeds a run's
  `context.messages` from the session's prior turns (with a message cap), and
  `GET` history-bundle / session-bloc endpoints serve replayable transcripts.
- **Summoned entities.** Persistent entities with their own homes, identity,
  memory and lifecycle: `abstractgateway entity create|list|inspect|verify|chat`
  and `/api/gateway/entities/*` (summon with a queue, chat, visits,
  sleep/wake/pause, diary, skills, voice, task inbox, tool policy). See
  [docs/entities.md](docs/entities.md).
- **Run-level skills selection** and skills/MCP inventories for launch surfaces.
- **One seam for AbstractCore-owned configuration** (`core_config.py`); the
  text reasoning effort is editable from the Gateway.
- `inject_guidance` runner command, durable `emit_event` delivery
  (`payload.durable: true`), and a declared environment-variable registry.

### Changed
- **One gateway-owned workspace per session**, not per run (HTTP API and
  Telegram bridge). The system prompt stays byte-stable across turns, so
  prompt caches are reused.
- **Skills selection never widens an explicit tool ceiling.** If a run passes
  `_runtime.allowed_tools`, include `read_skill` yourself when you want the
  skill tool available.
- **Cancellation, turn grounding and agent loops follow AbstractRuntime 0.4.32
  and AbstractAgent 0.3.13:** cancelled ledger steps have status `cancelled`;
  stored user turns may start with a `<runtime_metadata>` grounding envelope;
  tool loops append messages marked `_af_synthetic`. Clients that render
  transcripts should handle all three.
- The fresh-install capability seed belongs to the install (it is not re-applied
  on every boot), and the capability-defaults read reports its provenance.
- `dp-*` workflow ids are renamed `deep-*`.
- The tray menu has a Workflows section; the `desktop_tray` setting was removed
  (the icon is present whenever `serve` runs on a desktop).

### Fixed
- The ledger stream's `event: done` follows the run's terminal save instead of
  an idle timer, and the runner wakes on events instead of polling, so a
  no-tool chat turn finishes as soon as its answer is saved.
- The shipped `basic-agent` bundle (0.0.5) no longer waits 3 s after answering.
- Workflow publish, promote, upload and reload no longer block health checks.
- `POST /prompt_cache/prepare_modules` forwards `thinking`.
- Runs of catalog-published workflows are listed normally.
- An event-entry flow no longer gets a second derived listener (no duplicate
  messages or tool calls).
- A non-object client `context` is kept as sent.
- A configured `ABSTRACTGATEWAY_BACKLOG_CODEX_BIN` counts as an available
  executor.
- Idle file-store deployments no longer burn CPU, and valid credentials are no
  longer caught by the auth lockout.
- Gateway writes of Core-owned configuration keep the fields they did not name.

### Security
- Writes to the shared workflow registry (upload, delete, reload, deprecate,
  publish) require an admin principal; per-user registries are unchanged.
- `POST /models/download` and `POST /config/capability-defaults/apply-recommended`
  require an admin principal.

## [0.2.29] - 2026-08-27

Never published separately; these changes ship in 0.2.30.

### Added
- **`GET /api/gateway/host/state` — one-call host snapshot.** Memory, GPU,
  resident models, and session prompt caches, plus byte totals, in a single
  authenticated read. Every section is independently best-effort: a missing
  facade method or a failed probe nulls that section and names it in
  `degraded` (with a `reasons` map saying why) instead of failing the
  snapshot; the route never returns a 500. `totals.models_resident`
  (additive) counts only rows with `resident: true` so every client can show
  a truthful "N loaded" — `totals.models` counts every known row,
  configured / cached included, and must not be presented as "loaded".
- **`GET /api/gateway/host/metrics/memory`.** Host RAM/process/device memory
  snapshot relayed from the Runtime host facade, with the same
  `supported: false` degraded style as `GET /host/metrics/gpu`. The snapshot
  exposes both `process.rss_bytes` and `device.allocated_bytes`;
  `device.allocated_bytes` is the signal that verifies an in-process unload
  freed device memory, since freed buffers can keep process RSS unchanged.
- **Frozen `model_residency_row_v1` row schema.** `GET /models/loaded` now
  also returns `rows` — normalized records (`runtime_id`, `task`,
  `provider`, `model`, `source`, `resident`, `state`, `pinned`, `default`,
  `size_bytes`, `size_vram_bytes`, `expires_at`, `context_length`,
  `loaded_at`, `last_used_at`, `locked`, `lockable`, `modalities`,
  `calibrated_context_length`, `context_calibrated`, `host_id`, `host_name`,
  `details`) — and `row_schema`, alongside the unchanged raw `models`
  records. Residency truth is provider-first:
  `provider_resident`/`provider_loaded` outrank runtime lease booleans, state
  strings can confirm residency but never deny it, and unknown values stay
  `null`. The schema is additive-tolerant: fields beyond the original 16 are
  optional and `null` when the runtime does not report them. Rows and the
  `GET /host/state` snapshot (its optional top-level `host` block) carry a
  host identity as the aggregation seam for a proposed multi-machine model
  resource pool
  ([backlog 0093](docs/backlog/proposed/0093_multi_machine_model_resource_pool.md)).
- **Model residency locks.** Admin-only `POST /api/gateway/models/lock` and
  `POST /api/gateway/models/unlock` pin a resident model against unload and
  release that pin, selecting the target like unload does (`runtime_id` or
  `provider`+`model`). Lock requires provider-verified residency: a
  configured or merely-warm model refuses with an
  `error: "model_not_resident"` payload (load with `lock: true` instead),
  and unlock always works — even for a since-evicted model — so locks are
  never stranded. `POST /models/unload` answers **HTTP 409** with
  the normalized `model_locked` refusal payload when the target is locked,
  and the unload request gains `"force": true` to unload anyway; every other
  unload outcome stays in-band at 200. Rows report `locked`/`lockable` so
  clients can render lock state and offer the right verb.
- **`GET /api/gateway/models/context_estimate`.** Context/KV memory estimate
  for a `provider`+`model` (optional `context_length` >= 1), relayed from the
  Runtime host facade with in-band `confidence` (`calibrated` | `estimated` |
  `unknown`) and fields such as `predicted_max_context` (the context that
  fits beside the weights), the tri-state `fits_weights` /
  `fits_requested_context` split, and `budget_bytes` (real-ceiling budget;
  basis and reserve stated in `notes`). Advisory only — no load path gates
  on it. Available to any
  authenticated principal; degrades at 200 with
  `code="context_estimate_unavailable"`/`"context_estimate_error"` like the
  other host relays.
- **A Resources surface in both consoles.** The web console gains a
  `Resources` tab and the console-TUI a `Resources` screen (8): memory/GPU
  meters with
  degradation notes, the resident-model table (modality chips/labels from
  the shared `modality_ui` palette, tri-state residency, lock state, context
  facts with calibration), and session prompt caches with per-session clear.
  The web table defaults to provider-verified RESIDENT rows only — the
  section header counts resident rows, and configured / cached rows
  (labeled "configured — not in memory", Estimate only, no Unload/Lock)
  appear behind a "Show configured / cached (N)" toggle; the TUI totals line
  counts resident rows apart from the row total. Default ≠ loaded: a
  configured capability default is never presented as loaded.
  Admins additionally get warm-up (with an optional lock-after-load and a
  live context-estimate hint), lock/unlock, and unload — a locked model's
  409 refusal triggers an explicit force-unload confirmation instead of a
  dead end. Reads render for every authenticated user; mutation controls are
  admin-gated. The web tab polls `/host/state` every 5s while active
  (stale responses are discarded), the TUI every 4s while the screen is
  active.
- **Session prompt-cache enumeration lane.**
  `GET /api/gateway/sessions/prompt_cache?session_id=` lists the prompt
  caches the runtime actually minted, with session/run/workflow/node
  attribution, and admin-only
  `POST /api/gateway/sessions/{session_id}/prompt_cache/clear_all` unloads
  every cache for a session in one call. This lane is recommended over the
  identity-derived per-session lifecycle endpoints, which are unchanged.
- **Discovery contract additions.** `capabilities.contracts.common` gains
  `host_state` and `session_caches` descriptors, and the `model_residency`
  descriptor now names its `row_schema`, lists the `lock`/`unlock`/
  `context_estimate` endpoints, and carries `modality_ui` — the canonical
  modality color map (`{version: 1, colors: {...}}`, one `{color, label}`
  entry per residency task plus an `unknown` fallback) every residency
  client renders with instead of hardcoding its own palette. `modality_ui`
  is a rendering contract and is served even when the runtime facade is
  absent.

### Changed
- **Host and residency reads are user-level.** `GET /models/loaded`,
  `GET /models/context_estimate`, `GET /host/state`, `GET /host/metrics/*`,
  and `GET /sessions/prompt_cache` serve any authenticated principal.
  Mutations — `POST /models/load|unload|lock|unlock|download` and every
  prompt-cache mutation, including the new `clear_all` — remain admin-only,
  and anonymous requests are still rejected.
- Raised the AbstractRuntime dependency floor to `AbstractRuntime>=0.4.31`
  across the base, `apple`, and `gpu` profiles; that release provides the
  host facade methods (memory snapshot, session-cache enumeration) these
  endpoints relay.

## [0.2.28] - 2026-06-14

### Changed
- Raised the Gateway dependency floors to `AbstractRuntime>=0.4.29`, `abstractagent>=0.3.12`, and `abstractcore[embeddings]>=2.13.38` across the base and hardware profiles so published installs consume the released Runtime/Core/Agent contract from this wave.
- Release packaging now ships only the supported Gateway bundles `basic-agent.flow` and `abstractassistant-orchestrator@0.0.0.flow`; local draft bundles under `flows/bundles/` are ignored by default and no longer ride along into sdists, wheels, or Docker source copies.

## [0.2.27] - 2026-06-06

### Added
- Added `POST /api/gateway/runs/{run_id}/images/upscale`, backed by Runtime's durable `AbstractCoreRunFacade.upscale_image(...)` child-run path.
- Added `upscaled_image` media capability/readiness contract entries and `task=image_upscale` Vision provider-model discovery.
- Added `GET /api/gateway/vision/adapters`, backed by Runtime's public discovery facade, so thin clients can query compatible installed adapters for image/video tasks.
- Direct image/video routes now return plural artifact fields (`image_artifacts`, `video_artifacts`) for batch generation while preserving the existing singular compatibility fields.

### Changed
- Raised the Runtime floor to `AbstractRuntime>=0.4.28` across Gateway base, Apple, and GPU profiles so Gateway installs always include the Runtime `read_pdf` / `write_pdf` nodes and their permissive `pypdf` / `reportlab` dependencies.
- Forwarded newer Runtime/Core/Vision request controls such as image/video batch `count` / `n`, `seeds`, ordered `lora_adapters`, video `flow_shift`, and image-upscaler parameters through Gateway direct media routes.
- Raised the `abstractcore[embeddings]` optional profile floor to `>=2.13.37`, matching Runtime's Core floor used by the base, Apple, and GPU Gateway profiles.

### Fixed
- Added Gateway bundle execution coverage for writing a real PDF artifact, reading it back through Runtime's PDF node, and exposing the extracted text through `On Flow End`.
- Bundle-mode VisualFlow execution preserves Runtime structured LLM `data` outputs through data edges and Break Object while leaving `response` as text.
- Bundle-mode structured LLM outputs can now drive `Answer User` and `Switch` nodes through `Break Object` without dropping the parsed data payload.
- Gateway now reuses Runtime's published workspace-path and file-filter helpers, and the published package/HTTP app versions are aligned to `0.2.27` while the base/Apple/GPU dependency floor for `abstractagent` stays on the latest PyPI release line.
- Gateway provider/model resolution now falls back to the service store base directory when embedded hosts expose stores without a full host config object, keeping backlog-assist and other hosted endpoints usable in lightweight service contexts.

## [0.2.26] - 2026-06-03

### Added
- `abstractgateway serve` now auto-ensures the `default/admin` Gateway user and writes the bootstrap browser-login token when user auth is enabled, matching the Docker first-run path for native pip installs.
- Added runtime-scoped Core config storage for Gateway capability defaults:
  Gateway baseline defaults live in `<ABSTRACTGATEWAY_DATA_DIR>/config/abstractcore.json`
  and user runtime overrides live in
  `<ABSTRACTGATEWAY_DATA_DIR>/users/<tenant>/<runtime>/runtime/config/abstractcore.json`.

### Changed
- Gateway Console now presents provider endpoint profiles as provider connections for OpenAI, Anthropic, OpenRouter, Portkey, LM Studio, Ollama, and custom OpenAI-compatible endpoints, with clearer endpoint/key hints and model discovery.
- Gateway configuration docs now distinguish browser user tokens from the legacy server/operator `ABSTRACTGATEWAY_AUTH_TOKEN`.

### Removed
- BREAKING: removed legacy Gateway `config/capability_defaults.json` overlay support. Gateway capability defaults now use only scoped Core config files (`config/abstractcore.json`). Existing overlay files are ignored; recreate those defaults with `abstractgateway-config set-default ...`.

## [0.2.25] - 2026-05-31

### Changed
- Set Gateway container defaults for host-native LM Studio and Ollama endpoints so named provider discovery does not default to `localhost` inside the container.
- Updated Docker deployment docs to use `LMSTUDIO_BASE_URL` for LM Studio and `OPENAI_BASE_URL` for generic OpenAI-compatible endpoints.

### Fixed
- Fixed Gateway Console capability-default model discovery so the Base URL field is forwarded to the provider model catalog before saving.
- Fixed Docker Compose/OpenAI-compatible documentation drift where `OPENAI_COMPATIBLE_BASE_URL` was shown as the primary AbstractCore discovery variable even though AbstractCore uses `OPENAI_BASE_URL`.

## [0.2.24] - 2026-05-31

### Added
- Added `abstractgateway-config bootstrap-admin` to create or recover a file-backed `default/admin` Gateway user for hosted/container user-auth deployments.
- Added a Gateway Docker entrypoint that bootstraps the admin user token into `/data/auth/bootstrap-admin-token` before starting the server.
- Added first-class GHCR tags for `ghcr.io/lpalbou/abstractgateway:<version>`, `latest`, `<version>-gpu`, and `gpu-latest`, while preserving the legacy `abstractgateway-server` tags during transition.

### Changed
- Gateway Docker and Compose defaults now use `/data`, enable hosted user auth, and build release images from the just-published PyPI wheel instead of local source.
- Gateway startup now accepts hosted user-auth deployments without the legacy shared `ABSTRACTGATEWAY_AUTH_TOKEN`.

### Fixed
- Fixed the PyPI/GHCR release path so container images can start cleanly from the published Gateway wheel and still provide an initial admin login token.

## [0.2.23] - 2026-05-31

### Fixed
- Fixed local-source Gateway container builds so the packaged `basic-agent` workflow bundle is present when Hatch builds the wheel inside the release image.

## [0.2.22] - 2026-05-31

### Added
- Added hosted user-principal auth with `GET /api/gateway/me`, admin-only `/api/gateway/admin/users` CRUD, and a file-backed user registry storing bearer-token hashes.
- Added request-scoped Gateway service routing so hosted user-auth mode maps each principal to a separate GatewayService data plane under `<DATA_DIR>/users/<tenant_id>/<runtime_id>/`.
- Added the built-in Gateway Console at `/console` for browser-session sign-in, account/runtime summary, admin user management, token rotation, and per-principal capability default editing.
- Added per-principal capability-default overlays in hosted user-auth mode so users can set provider/model defaults for their own runtime without mutating the global AbstractCore config.
- Added provider endpoint profiles for Gateway-stored OpenAI-compatible or hosted endpoints. Profiles keep API keys server-side, discover endpoint models on demand, and surface as virtual providers in Gateway defaults and Flow node selectors.

### Changed
- Raised dependency floors to `AbstractRuntime>=0.4.26`, `abstractagent>=0.3.10`, and `abstractcore[embeddings]>=2.13.31` so Gateway installs inherit the latest light-profile, media, and provider-profile contracts.

### Fixed
- Fixed the Gateway Console sign-in page so generated inline JavaScript parses correctly, the sign-in form posts to `/api/gateway/session/login`, and signed-out users see only the same-origin Gateway user/token login card.
- Made `abstractgateway.security` export session and middleware helpers lazily so direct `abstractgateway.users` imports are not order-sensitive.
- Kept the base `pip install abstractgateway` remote-light on Linux while relying on the base `AbstractRuntime` install for MCP and remote multimodal routing. Local sentence-transformer embeddings moved behind `abstractgateway[embeddings]`, and Gateway no longer declares direct base `sentence-transformers` or `numpy` dependencies, avoiding PyTorch/NVIDIA CUDA runtime wheels unless an explicit local-engine profile is selected.
- Kept remote/provider-backed embeddings in the base light profile through `embedding.text` routes and remote AbstractCore delegation, while surfacing embedding setup errors instead of reporting a generic missing integration.
- Gateway admin user routes now fail closed when request principal context is absent while Gateway security is enabled.
- Gateway route-family authorization now keeps operator/admin surfaces and server-workspace file helpers admin-only in hosted user-auth mode while regular users remain able to operate within their own runtime data plane.

## [0.2.21] - 2026-05-29

### Added
- Gateway artifact search/import/export endpoints for thin clients, including scoped artifact lookup by run, session, or all stored artifacts with modality, content type, text, and tag filters.
- Capability discovery now advertises artifact search, workspace import, and workspace export descriptors in the shared thin-client contract.

### Changed

- Removed legacy compatibility install extras (`abstractgateway[http]`, `[server]`, `[multimodal]`, `[memory]`, `[voice]`, `[vision]`, `[telegram]`, `[visualflow]`, `[all]`, `[all-apple]`, `[all-gpu]`, `[server-nvidia]`). The supported install surface is now:
  - `pip install abstractgateway`
  - `pip install "abstractgateway[apple]"`
  - `pip install "abstractgateway[gpu]"`
- Raised dependency floors to `AbstractRuntime[multimodal,mcp-worker]>=0.4.25` and `abstractagent>=0.3.9`.
- KG memory readiness now treats a resolvable fresh persistent AbstractMemory store as available, so empty stores return empty query results instead of hiding Flow authoring surfaces.

### Fixed
- Media model-residency discovery now keeps image editing distinct from image generation when Runtime/Core expose task-specific residency state.

## [0.2.20] - 2026-05-26

### Added
- Direct Runtime-backed video generation routes:
  - `POST /api/gateway/runs/{run_id}/videos/generate` for text-to-video
  - `POST /api/gateway/runs/{run_id}/videos/from_image` for image-to-video
- Thin-client capability contracts and readiness metadata now advertise `generated_video` and `image_to_video`, including `provider_models_task` values and `abstract.progress` child-run progress events.
- Model-residency capability reporting now includes video tasks (`text_to_video`, `image_to_video`, and `video_generation`) when Runtime/Core expose them.

### Changed
- Raised the Runtime floor to `AbstractRuntime[multimodal,mcp-worker]>=0.4.24`.
- Gateway documentation now describes direct video routes, video provider/model catalog tasks, and progress-event handling for long-running media jobs.

## [0.2.19] - 2026-05-26

### Added
- Gateway capability-default routing and configuration helpers so downstream thin clients can discover provider/model defaults without hardcoded fallbacks.
- Run-retention cleanup support for draft and ephemeral Flow runs.

### Changed
- Raised dependency floors to `AbstractRuntime[multimodal,mcp-worker]>=0.4.23` and `abstractagent>=0.3.8`.
- Refined Gateway model-residency and catalog proxy responses around Runtime/Core discovery truth, including the latest MLX-Gen vision and OmniVoice catalog surfaces.
- Refreshed Docker and deployment docs for the new release image tags.

### Fixed
- Removed brittle catalog payload assertions by normalizing Gateway-owned catalog envelopes at the route boundary.

## [0.2.18] - 2026-05-23

### Added
- Catalog and provider discovery routes now include a stable Gateway-owned envelope (`catalog.contract=gateway_catalog_v1`, `catalog.version=1`) plus one canonical `items` array, while preserving legacy lower-layer fields for compatibility.
- Capability discovery now also exposes `common.readiness` (`gateway_surface_readiness_v1`): a compact surface-level summary derived from endpoint descriptors, memory readiness, prompt-cache, media gates, and Runtime/Core truth.

### Changed
- Raised the Runtime floor to `AbstractRuntime[multimodal,mcp-worker]>=0.4.22`.
- Removed VisualFlow directory mode and fully removed the `abstractflow` package dependency from Gateway. VisualFlow JSON is stored/published via Gateway endpoints and executed as `.flow` WorkflowBundles (bundle mode).

## [0.2.17] - 2026-05-22

### Added
- Gateway now exposes Runtime-backed image editing for thin clients through `POST /api/gateway/runs/{run_id}/images/edit`.

### Changed
- Raised the Runtime floor to `AbstractRuntime[multimodal,mcp-worker]>=0.4.21`.
- Gateway capability discovery and thin-client contracts now advertise edited-image and generated-music availability, richer voice `tts|stt|listen` contracts, and Runtime-backed model residency truth instead of hard-coded media support flags.
- Direct STT now forwards `prompt`, `response_format`, `temperature`, and source `format` hints through the Runtime transcription surface.
- Release-facing docs now describe the current higher-app surface more precisely, including the stable route/contract layer and the current best-effort catalog payload limitation.

## [0.2.16] - 2026-05-21

### Changed
- Raised the Runtime floor to `AbstractRuntime[multimodal,mcp-worker]>=0.4.20` across the base, Apple, and GPU install profiles.
- Gateway's legacy prompt-cache snapshot aliases, `GET /api/gateway/prompt_cache/saved` and `POST /api/gateway/prompt_cache/save|load`, now delegate to Runtime's public host facade instead of using provider-private prompt-cache state directly.
- Local bundle runtimes now keep host-local prompt-cache exports under `<DATA_DIR>/prompt_cache_exports` through Runtime's export root policy.

### Fixed
- Removed the last Gateway-side prompt-cache boundary bypass (`runtime._abstractcore_llm_client`, direct provider-instance access, and provider-private `_prompt_cache_store` / GGUF cache hooks) from the public route surface.
- Removed the stale internal Core catalog proxy module after discovery routing fully moved to Runtime's public discovery facade.

## [0.2.15] - 2026-05-21

### Added
- Added Runtime-backed durable bloc prompt-cache control-plane routes under `/api/gateway/blocs/*`, including KV manifest/list/ensure/load/delete/prune helpers for exact-reuse workflows.
- Added Gateway-owned workspace file helper support plus focused route and contract coverage for durable blocs, model residency, notifier behavior, and Runtime-backed capability discovery.

### Changed
- Raised the Runtime floor to `AbstractRuntime[multimodal,mcp-worker]>=0.4.19` and moved Gateway's public provider/media/tool boundary behind Runtime facades rather than direct package imports.
- Updated Apple/GPU install profiles to cascade through Runtime's aggregate extras and excluded internal `tests/`, `flows/`, and backlog notes from source distributions.
- Expanded the docs and capability contract to cover durable blocs, media/model residency, Runtime-backed email/Telegram helpers, and the current Docker/runtime dependency shape.

### Fixed
- Gateway no longer reads AbstractCore config for LLM helper defaults; provider/model resolution now follows request values, Gateway env, and flow defaults with a clear config error when unset.
- Gateway's operator email, Telegram, and notification paths now use Runtime's AbstractCore host facades, while local file/workspace helpers stay owned by Gateway.
- Capability discovery and prompt-cache readiness reporting now better reflect the actual state of generated-media, voice/audio, and provider-backed cache controls.

## [0.2.14] - 2026-05-19

### Fixed
- Gateway now carries explicit modern OpenAI/httpx/anyio dependency bounds in its base install metadata, preventing Python 3.10 resolver backtracking while preserving the Apple/GPU profile cascade into `[all-apple]` and `[all-gpu]` framework dependencies.

### Changed
- Raised the Runtime floor to `AbstractRuntime>=0.4.14` so Gateway profiles consume Runtime's resolver bounds for AbstractCore provider/tool extras.

## [0.2.13] - 2026-05-19

### Fixed
- Gateway's base install now avoids mixing Core's narrow base media/embeddings extras with Core `[all-apple]` and `[all-gpu]` profile dependencies, while still installing the media, compression, and embeddings dependency set needed by the remote-capable base package.
- Gateway's base media dependency set now uses a Python-3.10-compatible `unstructured` line and bounds `python-pptx` to supported modern releases so document-capable installs do not backtrack into broken legacy setup packages.
- Gateway's base web dependency set now prefers current compatible FastAPI/Uvicorn/Requests/urllib3 releases to keep CI and user installs out of unnecessary resolver backtracking.
- Gateway now applies a compatible setuptools lower bound so Apple/GPU installs satisfy Torch's `<82` constraint without resolving into ancient broken setuptools releases.

### Changed
- Raised the Runtime floor to `AbstractRuntime>=0.4.13` so Gateway profiles consume Runtime's updated multimodal dependency metadata, and raised the Music floor to `abstractmusic>=0.1.2`.

## [0.2.12] - 2026-05-19

### Fixed
- Gateway Apple install profiles now preserve the entrypoint contract by cascading `[all-apple]` through Runtime, Agent, Core, Vision, Voice, Music, and Memory dependencies; GPU profiles continue to cascade `[all-gpu]`.

### Changed
- Gateway's base remote-capable install now includes Core embeddings dependencies alongside remote providers, media, tools, tokens, compression, voice/audio, and vision while preserving the published Core dependency floor.

## [0.2.11] - 2026-05-19

### Fixed
- Gateway voice, TTS, STT, and vision catalog routes now use the AbstractCore capability abstractions as the source of truth for provider and provider-model discovery.
- Direct Gateway TTS and STT routes now dispatch through the AbstractCore capability registry, preserving explicitly selected media providers and models through execution.
- Gateway LLM provider/model discovery can proxy configured AbstractCore Server catalog routes while keeping Flow's existing response contract.

### Changed
- Raised dependency floors to Runtime `>=0.4.12`, Core `>=2.13.15`, Flow `>=0.3.11`, Vision `>=0.3.6`, and Voice `>=0.10.3`.

## [0.2.10] - 2026-05-13

### Fixed
- Gateway capability discovery now builds its embedded capability registry with Gateway-scoped media configuration, keeping discovery contracts aligned with the concrete voice, TTS, STT, and image catalog routes.
- Gateway media catalog proxy calls now avoid forwarding unset optional query params, preventing stale `None` values from breaking downstream capability discovery.

### Changed
- Raised dependency floors to Runtime `>=0.4.11`, Core `>=2.13.14`, Flow `>=0.3.11`, Vision `>=0.3.5`, and Voice `>=0.9.4`.


## [0.2.9] - 2026-05-12

### Added
- Gateway discovery now advertises `/api/gateway/audio/transcriptions/models` for STT catalog lookup.
- Added local and proxied STT model catalog responses backed by AbstractCore/AbstractVoice.

### Fixed
- Gateway capability catalogs now map Gateway-scoped voice and vision env vars into the embedded capability registry, so local Gateway deployments expose configured voice/TTS/STT/image models without requiring duplicate lower-level env names.
- Catalog proxy calls now omit unset optional query params instead of forwarding `None` values.

### Changed
- Raised dependency floors to Runtime `>=0.4.10`, Core `>=2.13.13`, Flow `>=0.3.10`, and Voice `>=0.9.3`.

## [0.2.8] - 2026-05-10

### Added

- Capability discovery now advertises
  `capabilities.contracts.common.runs.input_data` and
  `capabilities.contracts.common.runs.history_bundle` so thin clients can
  feature-detect the run input and RunHistoryBundle endpoints from the shared
  Gateway contract.

## [0.2.7] - 2026-05-10

### Updated

- Bumped abstractagent floor to >=0.3.6 to match the new abstractagent release that requires abstractruntime>=0.4.9.

## [0.2.6] - 2026-05-09

### Fixed

- Raised the AbstractVision floor to `abstractvision>=0.3.4` across Gateway
  install profiles so `abstractgateway[gpu]` and the NVIDIA image inherit the
  stable-diffusion.cpp binding constraint that avoids the broken
  `stable-diffusion-cpp-python==0.4.6` Linux sdist.
- Updated release-facing Docker examples and package metadata from `0.2.5` to
  `0.2.6`.
- Release/CI installs now bypass the restored pip dependency cache for editable
  dependency resolution, avoiding stale package indexes immediately after
  lower-package releases.

## [0.2.5] - 2026-05-09

### Changed

- Promoted the base `abstractgateway` install to the remote-light HTTP/SSE
  server profile. It now includes Runtime multimodal support, AbstractAgent,
  AbstractCore remote/media/tools/tokens/compression/vision/voice/audio,
  AbstractVision, AbstractVoice, AbstractFlow compatibility,
  AbstractMemory/LanceDB KG support, FastAPI, multipart uploads, and Uvicorn.
- Raised Runtime and Agent floors to `AbstractRuntime>=0.4.9` and
  `abstractagent>=0.3.6`.
- Simplified install guidance around `abstractgateway`, `abstractgateway[apple]`,
  and `abstractgateway[gpu]`. The older `http`, `server`, `multimodal`,
  `memory`, `voice`, `vision`, `all`, and `server-nvidia` extras remain as
  compatibility aliases.
- The NVIDIA Docker image now installs `abstractgateway[gpu]`; `server-nvidia`
  remains only as a compatibility alias.

## [0.2.4] - 2026-05-08

### Added

- Explicit install profiles for the Gateway package: minimal base,
  `http`, `multimodal`, `server`, `memory`, `apple`, `gpu`, `all-apple`,
  `all-gpu`, and `server-nvidia`.
- `abstractgateway-config` plus `abstractgateway config` for operator status and
  private `.env` bootstrap without taking ownership of AbstractCore provider
  configuration.
- Gateway memory store resolver for AbstractMemory-backed LanceDB, SQLite, and
  in-memory stores, including `/kg/query` store metadata.
- Core catalog proxy endpoints for thin clients:
  `GET /api/gateway/voice/voices`,
  `GET /api/gateway/audio/speech/models`, and
  `GET /api/gateway/vision/provider_models`.
- Added a `server-nvidia` extra plus an experimental CUDA/PyTorch-based
  `abstractgateway-server-nvidia` Docker image recipe for full NVIDIA machines.
- Release and manual GHCR image workflows now publish the light default server
  image and attempt an experimental best-effort NVIDIA full image.

### Changed

- Base installs are now intentionally minimal again:
  `AbstractRuntime>=0.4.8` only.
- Server and multimodal profiles now use the aligned Runtime/Core/Voice/Vision
  floors: `AbstractRuntime>=0.4.8`, `abstractcore>=2.13.12`,
  `abstractvision>=0.3.3`, and `abstractvoice>=0.9.2`.
- Server, native Apple, native GPU, and NVIDIA profiles now require
  `abstractagent>=0.3.5`, so Gateway-hosted agent nodes resolve against the
  same Core/Runtime baseline as Gateway itself.
- Release tests now reset Gateway's process-global service between cases and
  pass explicit provider/model overrides for ledger summary/chat generation
  tests.
- Native Python hardware profiles are full deployment aggregates:
  `abstractgateway[apple]` and `abstractgateway[all-apple]` install the
  Apple-local stack and all relevant non-NVIDIA framework capabilities, while
  `abstractgateway[gpu]` and `abstractgateway[all-gpu]` install the matching
  local GPU stack.
- Gateway-owned runtime handoff now seeds `_runtime.prompt_cache`,
  `_runtime.max_attachment_bytes`, and `_runtime.workflow_bundles_dir` from
  Gateway configuration.
- Gateway LLM helper defaults now resolve through the same deployment cascade as
  runtime execution instead of hardcoded local model fallbacks.
- Docker Compose local builds can override `ABSTRACTGATEWAY_EXTRAS`; the
  default examples use port `8080`, and an NVIDIA compose overlay is available
  for GPU hosts.
- The default Docker server image now composes `abstractgateway[server,memory]`
  so KG workflows and `/kg/query` have the AbstractMemory/LanceDB store package
  available without making memory a base-package dependency.
- The `memory` profile now depends on `AbstractMemory[lancedb]>=0.2.6`.

### Fixed

- `memory_kg_*` effects and `/kg/query` no longer assume LanceDB directly;
  in-memory stores work, SQLite structured queries work when the installed
  AbstractMemory build exposes `SQLiteTripleStore`, and semantic queries fail
  clearly when the selected store has no vector/search capability.
- Dynamic voice/audio/vision catalog discovery now delegates to the AbstractCore
  server catalog boundary when configured, with bounded static fallback when it
  is not.
- Observer/chat/backlog/discovery helpers now return a clear provider/model
  configuration error when no request, Gateway env, or AbstractCore default is
  available.

### Notes

- The default Docker image remains the release-grade light, portable image for
  `linux/amd64` and `linux/arm64`. The NVIDIA image is `linux/amd64` only and
  is experimental/best-effort because vLLM/Torch/Diffusers dependency
  resolution is much heavier than the default server profile and still needs a
  CUDA host smoke gate before production positioning.
- There is no practical MLX Docker image target for Apple Silicon today: MLX
  depends on Apple's Metal stack and Docker Desktop runs Linux containers
  without Metal/MPS device access. Apple local inference should stay native on
  macOS, not containerized; the Gateway container can point at Docker Model
  Runner, native LM Studio, `mlx_lm.server`, or Ollama OpenAI-compatible
  endpoints via `model-runner.docker.internal` or `host.docker.internal`.

## [0.2.3] - 2026-05-08

### Added

- Versioned thin-client capability contracts for Gateway common features, AbstractFlow editor/runtime support, AbstractAssistant media/cache controls, and AbstractCode-facing prompt-cache controls.
- AbstractFlow gateway-first editor contract validation, including VisualFlow CRUD/publish/start/observe coverage and a bundled flow input-schema endpoint.
- Gateway-owned session prompt-cache lifecycle routes:
  - `GET /api/gateway/sessions/{session_id}/prompt_cache/status`
  - `POST /api/gateway/sessions/{session_id}/prompt_cache/prepare`
  - `POST /api/gateway/sessions/{session_id}/prompt_cache/rebuild`
  - `POST /api/gateway/sessions/{session_id}/prompt_cache/clear`
- Generated-media contract fields in capability discovery, including direct-vs-workflow generated-image availability.
- Direct generated-image route, `POST /api/gateway/runs/{run_id}/images/generate`, backed by Runtime/Core image output selectors, artifact storage, and `abstract.media.image.generated` ledger events.
- Backlog completion ledger for the capability contract, Flow editor contract, session prompt-cache lifecycle, and generated-media gateway contract.

### Changed

- Capability discovery now truthfully reports provider-level and session-level prompt-cache controls, plus direct Gateway voice/audio/image endpoints where configured.
- API, configuration, deployment, Docker, README, FAQ, and LLM ingestion docs now describe generated images as both workflow-backed and directly available through the Gateway route when a Runtime/Core image backend is installed and configured.
- Docker/Compose release examples now point at the `0.2.3` server image.

### Fixed

- Fixed stale release-facing docs that said Gateway had no direct image-generation endpoint after the direct route landed.
- Fixed an order-dependent test import leak so the full local pytest suite can run cleanly after the AbstractFlow editor contract tests.

### Notes

- Direct image generation still depends on a configured Runtime/Core/AbstractVision-compatible backend; Gateway does not bundle heavy local image engines.
- Session prompt-cache lifecycle is Gateway-owned naming and orchestration over provider/model controls. It is not a provider-independent local KV cache or full CachedSession persistence system.

## [0.2.2] - 2026-05-06

### Added

- MkDocs Material configuration for the documentation site.
- CI docs build job and release docs gate.
- Release workflow deployment to GitHub Pages via `mkdocs gh-deploy`.
- PyPI-backed GHCR server image publishing for `ghcr.io/lpalbou/abstractgateway-server`.
- CI validation build for the local server Docker image recipe.
- Docker server image, Compose profile, and deployment documentation.
- `docs`, `server`, `vision`, and `multimodal` optional dependency extras.
- Discovery metadata for AbstractCore capability plugins (`voice`, `audio`, `vision`, and future `music`).

### Changed

- Version metadata aligned across `pyproject.toml`, package `__version__`, and FastAPI app metadata.
- The server install profile now mirrors the newer AbstractRuntime/Core multimodal stack: `AbstractRuntime[multimodal]>=0.4.6`, `abstractcore[remote,media,tools,tokens,compression,vision,voice,audio]>=2.13.10`, `abstractvision>=0.3.1`, and `abstractvoice>=0.9.0`.
- The server Docker/Compose profile now documents workflow-backed image generation through AbstractVision, direct Gateway TTS/STT through AbstractVoice, and provider-dependent prompt-cache controls.
- Gateway voice/audio endpoints now accept AbstractVoice's newer local/remote backend environment knobs in addition to the existing Gateway-scoped settings.

### Notes

- Release scope is intentionally explicit: TTS and STT have direct Gateway endpoints; generated images are available through Runtime/Core workflows with AbstractVision installed and configured, but Gateway does not yet expose a direct image-generation HTTP endpoint.
- Prompt-cache support is provider-level control-plane support. This release does not add a Gateway-owned CachedSession lifecycle API.
- `flows/bundles/article@dev.flow` was inspected and left untracked. It is a local `dev` bundle generated by the Gateway publisher, not a release artifact.

## [0.2.1] - 2026-02-09

### Changed

- Dependency bumps (see `pyproject.toml`):
  - `AbstractRuntime>=0.4.2` (and `AbstractRuntime[abstractcore]>=0.4.2` for HTTP/voice/telegram/all extras)
  - `abstractagent>=0.3.1`, `abstractvoice>=0.6.3`, `abstractflow>=0.3.7`
  - `abstractcore[media,tools]>=2.11.8` (via `abstractgateway[all]`)
- Documentation refresh for external users:
  - added explicit AbstractFramework ecosystem context
  - updated minimum versions in install snippets to match `pyproject.toml`
  - kept the architecture diagram as the canonical “shape of the system”
- Version metadata alignment:
  - `pyproject.toml`, `src/abstractgateway/__init__.py`, and `src/abstractgateway/app.py` now agree on `0.2.1`

## [0.1.1] - 2026-02-04

### Changed

- Documentation refresh for external users:
  - new FAQ (`docs/faq.md`)
  - clarified quickstart + smoke checks in `README.md`
  - tightened getting started, configuration, security, and API overview docs
  - improved cross-linking in `CONTRIBUTING.md` and `SECURITY.md`
  - refreshed `llms.txt` / `llms-full.txt` for agent ingestion (index + full snapshot)
- Version bump to reflect the documentation release (`0.1.0` → `0.1.1`).

### Notes

- No intentional runtime behavior changes in this release; it is documentation-focused.

## [0.1.0] - 2026-02-03

### Added

- Initial public package for AbstractGateway (`abstractgateway`).
