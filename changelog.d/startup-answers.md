### Changed

- **After a restart, the apps get the workflows, tools and settings they need to start a turn in 5.4 s instead of
  9.3 s** (`hosts/compile_verdicts.py`, `hosts/bundle_host.py`, `stores.py`, `memory_store.py`, `service.py`,
  `model_host.py`, `cli.py`; with AbstractRuntime 0.24.1 and AbstractCore 2.43.2, which this release pins).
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
- **This release pins AbstractRuntime 0.24.1**: a copied, restored or moved run folder is parsed again once
  instead of at every start (with 0.24.0 every start after such a copy took 3.1 s instead of 1.1 s for 15,600 runs).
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

### Added

- **`GET /api/gateway/me` says whether your runtime is ready** (`runtime`): `{"ready": true, "state": "ready"}`, or
  `ready: false` with `state` `gateway_starting`, `building`, `not_built` or `failed` (with `error`: the gateway's
  start or this runtime's last build failed). `ready` means no request waits for the runtime any more; each answer
  still takes its own time (the first capability read 0.2 to 0.3 s). It answers at once, also while the gateway
  starts. Right after a start, the routes that need the runtime (workflows, tools,
  capabilities, settings, runs) wait for it and then answer in full, never an empty or partial list: a client
  that shows "getting ready" reads `runtime.ready`, and an empty workflow list with `ready: true` means there is
  no workflow.
