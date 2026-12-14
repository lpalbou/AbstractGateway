# AbstractGateway — Architecture

AbstractGateway is a **durable run gateway** for AbstractRuntime, and the
control plane of an AbstractFramework installation:

- clients **start runs**, and create **automations** that run a workflow on
  a trigger;
- clients act through **durable commands** (`pause`, `resume`, `cancel`,
  `emit_event`, …);
- clients **replay** the durable ledger and optionally **stream** it (SSE);
- operators manage users, providers, capability defaults, local engines,
  models, browser apps and network exposure from one place (the web console,
  the terminal console, the CLI, or the desktop tray).

This page describes the components in this repository and how they connect.
For the endpoints, see [api.md](./api.md); for settings, see
[configuration.md](./configuration.md).

## Ecosystem placement (AbstractFramework)

AbstractGateway sits between **clients** (browser apps, terminal apps, the
desktop Assistant, scripts) and **AbstractRuntime**:

- **AbstractGateway** (this package): HTTP/SSE API, durability glue, security,
  and the operator control plane.
- **AbstractRuntime** (required, pinned to 0.24.0): run model, tick loop, workflow registry, stores,
  live token deltas, the workspace-scoped tools, the automation controller and the session history window.
  The gateway checks the installed runtime when it builds its workflow host and
  refuses to start on an older one, naming the version to install.
- **AbstractCore** (required, reached through Runtime facades): providers,
  tools, media capabilities, capability-route defaults, the model catalog,
  engine detection and host jobs (downloads, deletes).
- **AbstractAgent** and **AbstractMemory** (required by the default install):
  agent nodes and KG memory for bundle execution. AbstractMemory is reached through
  the Runtime memory facade (`abstractruntime.integrations.abstractmemory.memory_facade`,
  runtime ADR 0011), like AbstractCore through its facades (ADR 0001): the store classes,
  `TripleQuery`, the graph (`MemoryGraph`, `SourceRef`) and the entity-side names are its
  re-exports. `tests/test_gateway_import_boundary.py` fails on any direct `abstractmemory`
  import (the burn-down list that admitted the 34 historical ones is empty and only
  shrinks). The plane's memory graph is served under
  `/api/gateway/memory/*` ([api.md](./api.md#memory-graph)) from the plane's memory home
  (`memory_store.resolve_memory_home`).
- Higher-level apps (optional): AbstractFlow (authoring), AbstractCode,
  AbstractObserver, AbstractContinuum, AbstractEntity and AbstractAssistant.

## System overview

```mermaid
flowchart LR
  subgraph Clients["Clients"]
    Browser["Browser: /console"]
    AppSrv["Browser app servers on 127.0.0.1<br/>(Flow, Code, Observer, Continuum, Entity, Note)"]
    TUI["Terminal apps: abstractgateway-console, Code"]
    Asst["Desktop Assistant"]
    Tray["Desktop tray helper (separate process)"]
    CLI["abstractgateway CLI"]
    OAI["OpenAI-compatible apps and SDKs"]
  end

  subgraph GW["AbstractGateway process (abstractgateway serve)"]
    Sec["GatewaySecurityMiddleware: auth, origins, limits, audit log"]
    Same["Same-machine rule: is the caller at this computer?"]
    Routes["FastAPI routes /api/gateway/*"]
    Console["/console (web console)"]
    Handover["Sign-in hand-overs: apps, terminal, desktop"]
    Principals["Principal routing: one data plane per user"]
    Defaults["Default agent workflow resolver (@default)"]
    Browse["Workspace browser: /runs/{id}/workspace/*"]
    Autom["Automations API: /automations*, /trigger-sources"]
    Host["Workflow host: .flow bundles + workflow catalog"]
    Guard["Run workspace guard: a folder and the built-in deny rules for every run"]
    Hub["Live-delta hub: llm.delta frames per root run"]
    Runner["GatewayRunner: command inbox + ticks"]
    Settings["Runtime settings: network, apps.*, agents.*, skills.shelf, workspace, backlog"]
    Skills["Skills shelf (seeded from AbstractSkill)"]
    AppsMgr["Apps manager: Node.js, npm installs, app processes"]
    Jobs["Engine installs and model download jobs"]
    HostCtl["Host control: pause, restart, update"]
    V1["OpenAI API /v1: named API keys, Who can connect, request log"]
    Watchdog["Event-loop watchdog: exits 75 when the loop is blocked"]
  end

  subgraph Lower["Framework packages"]
    RT["AbstractRuntime: Runtime.tick, stores, workspace-scoped tools"]
    Core["AbstractCore: providers, catalog, host jobs"]
  end

  Data[("Data dir: runs, ledgers, commands, artifacts, auth, settings")]
  WS[("Workspaces: private session folders, allowed workspaces (gateway, account, session levels)")]
  SvcMgr["Service manager: LaunchAgent, systemd unit, local supervisor (restarts serve)"]

  Browser -->|HTTP| Sec
  Browser -->|app pages| AppSrv
  AppSrv -->|"same-origin proxy: X-Forwarded-For + X-AbstractFramework-App-Proxy"| Sec
  TUI -->|HTTP| Sec
  Asst -->|HTTP, gateway session| Sec
  CLI -->|HTTP or data dir| Sec
  Tray -->|loopback HTTP, ephemeral token| Sec
  OAI -->|"HTTP /v1, named API key"| Sec
  Sec --> V1
  V1 -->|serving facade| Core
  V1 -->|request log| Data
  Sec --> Routes
  Sec --> Console
  Routes -.->|installs, open folder, workspace host| Same
  Routes --> Principals --> Host
  Routes --> Defaults --> Host
  Routes --> Browse --> WS
  Routes --> Autom --> RT
  Routes --> Settings
  Routes --> Skills
  Routes --> AppsMgr
  Routes --> Jobs
  Routes --> HostCtl
  Host --> Guard --> RT
  Runner --> Host
  Runner --> RT
  RT -->|file tools confined to| WS
  RT -->|live text of LLM calls| Hub
  Hub -->|"SSE on /runs/{id}/ledger/stream"| Routes
  RT --> Data
  Routes --> Data
  Jobs --> Core
  Host --> Core
  AppsMgr -->|starts and supervises| AppSrv
  AppsMgr -->|launches with a hand-over file| Asst
  Handover --> AppSrv
  Handover --> Asst
  Watchdog -.->|"exit code 75"| SvcMgr
```

Browser apps reach the gateway through their own app server on this computer,
which relays every call with the browser's address (`X-Forwarded-For`) and its
marker header (`X-AbstractFramework-App-Proxy`), so the gateway can tell a
browser on this computer from one elsewhere on the network
([security.md](./security.md#callers-on-this-computer)).

## Core components (code-mapped)

- **HTTP app** (`src/abstractgateway/app.py`): mounts the routers under `/api`
  (`/api/gateway/*` is the main surface), `/api/health`, `/console`,
  `/docs` (Swagger UI) and the app handover routes.
- **Security layer** (`src/abstractgateway/security/`): the
  `GatewaySecurityMiddleware` protects `/api/gateway/*` with user or token
  auth, an origin allowlist, request limits, auth lockouts and an audit log.
  Browser sessions, principals and the route-family authorization table live
  in the same package. See [security.md](./security.md).
- **Composition root** (`src/abstractgateway/service.py`): builds the stores,
  the workflow host and the runner. With user auth on, each principal is
  routed to its own service and data plane under
  `<data dir>/users/<tenant>/<runtime>/`.
- **Durable stores** (`src/abstractgateway/stores.py`): file-backed (default)
  or SQLite, using AbstractRuntime's RunStore, LedgerStore, CommandStore and
  ArtifactStore.
- **Workflow host** (`src/abstractgateway/hosts/bundle_host.py`): loads `.flow`
  WorkflowBundles and compiles their VisualFlow JSON with
  `abstractruntime.visualflow_compiler`. Bundle mode is the only workflow
  source; store VisualFlows through `/api/gateway/visualflows/*` and publish
  them as bundles. A publish swaps the compiled workflows onto the running
  runtime (see [Publishing a workflow](#publishing-a-workflow)).
- **Workflow catalog** (`src/abstractgateway/workflow_catalog.py`): shared,
  immutable workflow versions with admin-managed default pointers and ACLs.
  Catalog runs execute in the caller's runtime; the gateway signs the
  catalog's workflow policy before Runtime receives it.
- **Runner** (`src/abstractgateway/runner.py`): polls the durable command
  inbox, applies commands and ticks RUNNING runs. A filesystem lock
  (`gateway_runner.lock`) prevents double-ticking when API and runner run as
  separate processes; lock state is reported on `GET /api/health`. On a file
  store the scheduling pass sleeps until the earliest wait deadline, which it
  asks the run store for (`next_wait_deadline`, every waiting run), so a wake
  parked behind hundreds of automations still fires on time.
- **Endpoint prober** (`src/abstractgateway/endpoint_prober.py`, one per runner, its own thread): a model call whose
  endpoint did not answer (off, asleep, a network gone) parks its run on the event wait
  `endpoint_unreachable:<base_url>` (AbstractRuntime). Every 5 s the prober lists those runs and, for each endpoint with
  an `http(s)://host[:port]` address, opens one TCP connection to that host and port and closes it: nothing is sent (no
  request, header, key or token), and it is the address the parked call itself was connecting to. An endpoint that
  still does not answer is tried again after 5 s, 10 s, 20 s ... at most every 5 minutes; at most 32 endpoints per
  pass. When it answers, each run parked on that key gets a `resume` command (empty payload: the runtime re-issues the
  call), once per park. An endpoint named by a provider only has no address to try: its runs stay parked until resumed
  by hand. `runner.endpoint_prober.state()` and `seam_api.GatewayPlane.model_services()` (an office's view of its own
  runs) report it. `seam_api.GatewayPlane.model_service_load(window_s=...)` counts, per provider and model, what an office's
  model calls met over a recent window (completed, failed by kind, parked, the latest `Retry-After`), from the run
  ledgers; it names no threshold.
- **Per-user event stream** (`src/abstractgateway/events_stream.py`, backlog
  1046): one ordered, durable stream per person, `user:<tenant>:<user>`, in
  the plane's data folder (`<data dir>/events/users/<sha256>/`, the runtime's
  `JsonFileEventInbox`). It holds only what is not a step of a run:
  `trigger.event`, `wake.scheduled|cancelled`, `attention.raised|seen`,
  `notification.sent|failed` and the pointers `run.started|finished
  {run_id, session_id, origin}`, in CloudEvents 1.0 attribute names. The
  runner writes the pointers after the run store save (ids like
  `run.started:<run_id>`, so a repeat appends nothing) and the attention
  events from the `automation.completed` records it observes (the ledger
  `record_key`, never a body); a boot pass rebuilds what a crash between a
  save and its append lost. The seen-cursor store writes `attention.seen`,
  the email outbox `notification.sent|failed`.
- **Runtime settings** (`src/abstractgateway/runtime_config.py`): one store,
  `<data dir>/config/runtime_config.json`, for the settings the consoles, the
  tray and the CLI change: network exposure, `apps.*`, `allow_engine_install`,
  `agents.default_workflow.<interface>`, `agents.streaming_default`,
  `skills.shelf`, `workspace_builtin_deny`, the backlog folder, the backlog
  exec runner, the process manager and the stop kill switch. A write that
  names an unknown setting is refused whole; writers take a file lock. See
  [configuration.md](./configuration.md).
- **Default agent workflows** (`src/abstractgateway/agent_defaults.py`):
  resolves `flow_id: "@default"` plus an agent `interface` to the workflow
  saved under `agents.default_workflow.<interface>` (or the built-in default)
  at every run start, for the HTTP routes, the Telegram bridge and the backlog
  advisor alike, and records the choice as `resolved_workflow`. See
  [configuration.md](./configuration.md#default-agent-workflow).
- **Account preferences** (`src/abstractgateway/account_preferences.py`,
  `routes/account_preferences.py`): each account's default workflow per app,
  stored in the same settings store under `account_preferences`
  (`GET`/`PUT /api/gateway/accounts/{me|account}/preferences`). The admin
  setting above stays the gateway default; an account overrides it for itself,
  and the Assistant, AbstractCode and the consoles read and write it instead of
  keeping the choice on the device. See [api.md](./api.md#account-preferences).
- **Run workspace guard** (`src/abstractgateway/run_workspace_guard.py`):
  called from the workflow host's `start_run` for every run, whatever started
  it. It gives a run that named no folder its conversation's gateway-made
  folder, and adds the built-in deny rules (see
  [Workspace guard](#workspace-guard-every-run-start)).
- **Workspace browser** (`src/abstractgateway/workspace_browse.py`): lists
  and serves the files of a run's workspace folder to the person who started
  the run, confined to that folder, with the built-in deny list applied at
  every call. See [api.md](./api.md#a-runs-workspace-folder-browse-and-preview).
- **Live replies** (`src/abstractgateway/live_deltas.py`): the sink the
  gateway registers on every runtime it builds, the in-memory hub keyed by
  root run, and the file sink and tailer used when API and runner are separate
  processes (see [Live replies](#live-replies-token-deltas)).
- **Skills shelf** (`src/abstractgateway/skills_shelf.py`): resolves the
  folder skills are read from (`skills.shelf`, else the gateway's own copy in
  `<data dir>/skills/registry`, refreshed from AbstractSkill's curated shelf
  at each start). See [configuration.md](./configuration.md#skills-shelf).
- **Same-machine rule** (`src/abstractgateway/security/same_machine.py`):
  one answer to "is this caller sitting at the gateway computer?", used for
  installs, opening folders and the workspace routes' host facts. See
  [security.md](./security.md#callers-on-this-computer).
- **Network exposure** (`src/abstractgateway/network_exposure.py`): resolves the
  bind (`localhost`, `lan`, `internet`) at `serve` time, checks that the auth
  posture allows it, discovers the addresses, and serves the reverse-proxy
  settings the security middleware reads per request.
- **OpenAI API** (`src/abstractgateway/core_endpoint.py`,
  `routes/core_endpoint.py`): serves the OpenAI-compatible API at `/v1` on the
  gateway listener. The security middleware resolves the caller's API key
  (a named key from `openai_keys.py`, found by its fingerprint, or the
  account's gateway token) to an account and refuses a named key anywhere
  outside `/v1`; this layer applies the account's **OpenAI API** switch,
  Open mode (Guest or the chosen account), *Who can connect* and the request
  log in the audit log, then hands the request to AbstractCore's serving
  routes through AbstractRuntime's serving facade. See
  [openai-api.md](./openai-api.md).
- **Event-loop watchdog** (`src/abstractgateway/loop_watchdog.py`): under
  `serve`, a tick on the event loop and a checker thread; when the loop has
  not run for `--watchdog-seconds` (default 30) the gateway writes the blocked
  stacks to its log and to an incident file (`<data dir>/incidents/watchdog-<UTC
  stamp>.json` + `.threads.txt`) and exits with code 75, so the LaunchAgent,
  systemd unit or local supervisor restarts it. The next process reads the
  newest incident; the console's Resources page (Gateway card, "Last restart")
  shows "Gateway restarted at <time> after a hang —
  <reason>". `GET /api/health` reports its state. See
  [deployment.md](./deployment.md).
- **Worker pools by kind of work** (`src/abstractgateway/work_pools.py`): blocking work leaves the
  event loop through `off_loop(kind, fn, ...)` into one of three bounded pools: `light` (auth, `/me`,
  live-update streams, one-record reads), `heavy` (run and artifact scans, listings, workflow reloads)
  and `watchers` (mail, feeds, provider endpoints, model generation), sized by `serve --pool-light`,
  `--pool-heavy` and `--pool-watchers`. A cached account service is found without the service lock, so
  a build of another account's service never holds up `/me`. Browser sessions are kept in memory: the
  sessions file stays the source of truth, this process's own writes apply at once, another
  process's within 2 s, and `last_seen_at` is written at most once a minute, off the event loop.
- **Account services built off the event loop** (`src/abstractgateway/service.py`): an account's
  service (its runtime, stores and runner) is built once in its own thread, however many requests
  wait for it; requests await the build, and a request that reaches a service still being built
  answers `503 service_starting` with `Retry-After: 1`. A bundle file is compiled once per process:
  the first runtime that reads it compiles it, every other runtime compiles a workflow's node
  handlers the first time it is used (`hosts/bundle_host.py`). Whether each file compiled is kept
  for the next process (`<data dir>/cache/workflow_compile_verdicts.json`, `hosts/compile_verdicts.py`,
  keyed by the file's path and content (SHA-256) and by the compiler: the Python version and the versions of
  the packages the compile path imports, see troubleshooting), so after a restart the first runtime compiles only
  what changed; a recorded workflow that fails at its first use drops its record. The run store's indexes are warmed on
  their own thread once a service is built (`stores.warm_json_run_store_in_background`), not inside
  the build. The boot's warm-up of every account's runtime lets a person's own build go first (and the requests waiting for the gateway to start), visits the accounts with the most recent browser activity first, and while it runs, every runtime gets each bundle file's flows from the first one's copy (`share_flow_json`). `serve` does not wait for the model host child to say it is ready before importing its routes; a model request waits for it. A bearer token is checked as before, on its caller's own request (the loopback rule with that caller's address, the cache, the shared operator token), except the registry scan (one PBKDF2 per account), which runs in its own pool of two threads (`gw-auth-scan`), never on the event loop or in `light`; requests share a scan only for the same token and the same registry file.
  `GET /me` says whether the caller's runtime is ready (`runtime`). `serve --gc-tuning on` raises the
  garbage collector's thresholds when the boot starts and freezes the objects the boot built once
  it is done.
- **Reading only what changed**: run listings come from AbstractRuntime's run index
  (`serve --run-index trusted|verify`, `trusted` by default: the in-memory index answers); the runner's scan gate and the mail notification check
  compare the run store's and the ledger's change tokens instead of re-reading the folders; the
  Triggers page asks AbstractRuntime's active-consumers index who listens to a connection; host
  status (GPU, memory, model residency) is computed once per short TTL
  (`src/abstractgateway/host_status_cache.py`). `GET /api/health` reports `pools`, `run_index`
  and `gc_tuning`.
- **Push dispatcher** (`src/abstractgateway/push/`): in the process that runs the runner, it turns
  `attention.raised` into content-free requests to the push relay for registered watches and
  iPhones ([push.md](./push.md)).
- **Nothing blocks the event loop**: a request body that arrived
  without a Content-Length (the console's `/apps/<id>/` proxy streams bodies)
  is buffered by the security middleware and replayed through
  `asgi_receive.replay_body_receive`, which suspends after the body (a replay
  that kept answering "empty body" would make every streaming response's
  disconnect listener a busy loop; the core endpoint's internal sub-requests use
  the same helper). Streamed speech
  (`voice_stream.py`) holds one permit of the voice synthesis bound
  (`ABSTRACTGATEWAY_VOICE_MAX_CONCURRENCY`) from engine setup until its engine
  thread ends, sets up and pulls the engine on worker threads, and hands
  events to the loop through a bounded queue; a busy engine is announced to
  the client with a `queued` line. Reading a reply aloud is never a wait of
  the run: the durable child run is recorded completed when the stream ends,
  and the runner closes any streamed-speech wait an older process left
  behind.
- **Session and model-file housekeeping** (`src/abstractgateway/session_archive.py`,
  `session_titles.py`, `model_download_delete.py`): archive and unarchive a
  conversation (history kept), rename it (a stored title served on `GET /runs`
  rows as `session_title`); these per-plane JSON files and `session_kinds.json`
  are written through `json_store.py` (one temp file, bounded retries, a cross-process lock), and delete a downloaded model's files with the engine's own
  mechanism, refused while the model is loaded, locked or downloading.
- **Engines and model downloads** (`src/abstractgateway/engines_install.py`,
  `src/abstractgateway/model_downloads.py`, `routes/engines.py`): engine
  installs are gateway jobs; model downloads, deletes and the catalog come from
  AbstractCore's host job registry and model catalog, which the gateway serves
  unchanged and extends with parent jobs, cancel and an event stream. See
  [engines.md](./engines.md) and [model-downloads.md](./model-downloads.md).
- **Apps manager** (`src/abstractgateway/apps_manager.py`, `apps_desktop.py`,
  `routes/apps.py`): installs Node.js when needed, installs the browser apps
  from npm, runs them as child processes of the gateway, detects apps started
  elsewhere, installs Code's terminal app, and opens apps signed in through
  one-time handover codes; it starts the desktop Assistant signed in through a
  private hand-over file (see [Desktop hand-over](#desktop-assistant-hand-over)).
  See [apps.md](./apps.md).
- **Host control** (`src/abstractgateway/host_control.py`,
  `self_update.py`): process-wide pause, graceful restart, and in-place
  update checks.
- **Desktop tray** (`src/abstractgateway/tray_supervisor.py`, `tray/`): a
  helper process started by `serve` on a desktop session. It talks to the
  gateway over loopback with a per-process token handed over on stdin. See
  [tray.md](./tray.md).
- **Login service** (`src/abstractgateway/os_service.py`, `autostart.py`):
  the per-user LaunchAgent, systemd user unit, XDG autostart entry or Windows
  Run entry that starts plain `abstractgateway serve` at login. See
  [first-run.md](./first-run.md#4-start-the-gateway-at-login-optional).
- **Summoned entities** (`src/abstractgateway/entities.py`,
  `routes/entities.py`): persistent entity homes and their lifecycle. See
  [entities.md](./entities.md).
- **Seam packages** (`src/abstractgateway/abstractnote_seam.py`,
  `abstractoffice_seam.py`, `seam_api.py`): the gateway has no plugin loader;
  each optional package it knows is imported once by its own seam module, and
  a missing or broken package never fails the boot. AbstractNote adds its read
  API under `/api/gateway/note/`, note tools bound to each account's notebook
  (auto-approved), and its workflows. AbstractOffice (`abstractoffice.gateway`)
  adds routes under `/api/gateway/office/` (combined gateway only), tools bound
  to each plane whose schemas join the Agent node's tool registry (never
  auto-approved: a seat's automation grants them per run), its workflows, a
  per-occurrence resolver composed after the workspace resolver that may set
  only the seat and its model settings, and a start and stop per plane beside
  the runner, after which the gateway checks that the runtime stamps every
  office tool. A seam package imports only the public names of `seam_api.py`
  (a plane facade: connections, trigger events, wakes, automation commands;
  never the host's `start_run`).
- **Automations API** (`src/abstractgateway/routes/automations.py`,
  `automation_errors.py`, `automation_attention.py`, `automation_defaults.py`,
  `automation_command_types.py`): the HTTP projection of AbstractRuntime's
  automations, the error envelope on those paths, the per-user seen store,
  `automation_defaults` on flows and bundles, and the one list of command
  types the command route, the runner and the capabilities document share.
  See [Automations](#automations) and [automations.md](./automations.md).
- **Operator tooling** (`src/abstractgateway/maintenance/`): reports, triage,
  backlog browsing, the backlog exec runner and the process manager. See
  [maintenance.md](./maintenance.md).

## Publishing a workflow

A service is one data plane: its stores, its runner and one AbstractRuntime
`Runtime`, which owns the LLM client and its providers (for an in-process
engine such as MLX: the loaded weights and the session prompt caches), the
tool executor, the effect handlers and the memory store. Workflows are only
the compiled registry the runtime reads. So publishing, promoting or
uploading a workflow changes the registry and nothing else.

```mermaid
flowchart LR
  P["publish / promote / upload"] --> C["compile the changed .flow files<br/>(cached by path, mtime, size)"]
  C --> Q{"does the runtime serve<br/>everything they need?"}
  Q -->|yes| S["registry_swap<br/>new registry set on the running runtime"]
  Q -->|no| R["service_reload<br/>rebuild this service's runtime"]
  S --> K["models, prompt caches, runs<br/>untouched"]
```

What a reload does (`WorkflowBundleGatewayHost.reload_bundles_from_disk`):

- **`registry_swap`** (publish, promote, upload, the agent email tools
  switched): the bundle files are compiled into a new
  `WorkflowRegistry` — only the files whose path, modification time or size
  changed; every other workflow keeps its compiled object — and
  `runtime.set_workflow_registry(...)` puts it on the running runtime. No
  runtime, LLM client, provider, model weights, prompt cache, tool executor
  or memory store is created or dropped. A service whose files did not move
  does nothing. Compilation happens off the event loop and outside the host
  lock; only the swap itself takes the lock.
- **`service_reload`**: the new workflows need something this service's
  runtime was started without — the first LLM, Agent or model-residency
  workflow on a runtime built without a language model, the first tool
  workflow on a plain one, or the first `memory_kg_*` workflow (it opens the
  memory store). Only this service's runtime is rebuilt; its in-process models
  and prompt caches start empty, and the reload says so.
- **`full_rebuild`**: only on request, `POST /api/gateway/bundles/reload?full=true`
  (for example after changing the memory store's configuration on disk).

Archiving a workflow is not a reload either: the file keeps loading and the
archive record refuses new runs. Changing the default model is not a reload: the console's default routes
re-point the running client in place (`refresh_capability_defaults`).

**Runs in flight keep their workflow.** A run ticks the spec it resolved. A new
version is a new workflow id (`bundle@0.0.2:flow`), so runs on `0.0.1` simply
continue on it while new runs start on `0.0.2`. When a version is replaced in
place (drafts, `overwrite: true`) or removed, every RUNNING or WAITING run of
it is pinned to the spec it already had and to the whole registry it resolved
from (`_pin_in_flight_runs`). Its sub-workflows follow it: a child it starts
after the overwrite is looked up in that pinned registry (the start-subworkflow
guard and `_PinnableWorkflowRegistry`), and a child run inherits its parent's
pin, so the whole run tree finishes on the version it started on. The pin is
released when the run ends. Automations store their concrete
`bundle@version:flow`, so a republish never changes them; the automation
controller's spec never changes, so its later occurrences start on what is
published then. A pinned run resumed by the runtime itself (an event delivered
to its listener) resumes on its pinned spec too.

**Where it is reported.** Every publish/promote/upload response carries
`reload: {kind, services, duration_ms, sentence}` (see
[api.md](./api.md#what-a-publish-reloads)), the audit log line of the request
carries the same `reload` object next to its `duration_ms`, and a
`service_reload`/`full_rebuild` writes one warning to the gateway log.

**One service per data directory.** Under user auth the admin's requests own
the default runtime's service; a caller without a signed-in principal (a
background thread, a boot step) is given that same service instead of a second
one built over the same directory.

## Durable contract (replay-first)

The gateway is **replay-first**:

- the **durable ledger** is the source of truth;
- SSE (`/ledger/stream`) is an optimization; clients reconnect by replaying
  from their last cursor.

```mermaid
sequenceDiagram
  participant C as Client
  participant G as Gateway API
  participant S as Durable stores
  participant R as Runner
  participant RT as AbstractRuntime

  C->>G: POST /api/gateway/runs/start
  G->>S: create run (RUNNING)
  G-->>C: run_id
  C->>G: POST /api/gateway/commands (pause, resume, cancel, emit_event)
  G->>S: append command to the inbox
  loop every poll
    R->>S: read new commands, apply them
    R->>RT: Runtime.tick(run)
    RT->>S: append StepRecords to the ledger
  end
  C->>G: GET /runs/{run_id}/ledger?after=N (replay)
  G-->>C: items + next_after
  C->>G: GET /runs/{run_id}/ledger/stream?after=N (SSE, optional)
```

Evidence: `src/abstractgateway/routes/gateway.py` (ledger endpoints, SSE,
commands) and `src/abstractgateway/runner.py` (command application, ticks).

### The durable cursor

Every ledger store numbers a run's records 1, 2, 3, … (`seq`). JSONL persists the number on each
line, allocated under an advisory file lock, and SQLite allocates it in the same transaction as
the insert. The raw stream's cursor is that number. `migrate.py` (file to SQLite) keeps it, so a
cursor a client holds stays valid across a reconnect and a migration (AbstractRuntime ADR 0009,
backlog 0082).

### The replay view: one reconstruction, every client

What a client shows for a run comes from one reducer, AbstractRuntime's `abstractruntime.replay`:

- the tree of runs, through delegation waits;
- the status;
- the person-facing interaction (a child's approval included);
- messages with provenance;
- one activity per node execution;
- artifacts and usage.

The gateway serves that view (`GET /runs/{id}/view`, `/view/stream`, see
[api.md](./api.md#replay-view-runsrun_idview)) and adds no rule of its own:

```mermaid
flowchart LR
  RT[Runner: Runtime.tick] -->|append| L[(Ledger store: seq per run)]
  L -->|subscribe: a coalescing wake-up| E[ViewEntry per run tree]
  E -->|list_after: new records only| L
  E -->|ReplayView.apply: one fold| V[(cached view + JSON per cursor token)]
  V -->|delta, same bytes| S1[client 1]
  V -->|delta| S2[client 2]
  V -->|delta| SN[client N]
  C[Client] -->|POST /commands: interaction.command| G[Gateway]
```

- **One fold per record.** `ViewHub` (`src/abstractgateway/replay_view.py`) keeps one
  `ViewEntry` per (plane, root run), in an LRU of 64. An entry with live subscribers is never
  evicted. A refresh reads only the records after each run's folded seq: an indexed read on
  SQLite, a seek to the remembered byte offset on JSONL. It folds them once and hands the same
  delta to every subscriber. N clients cost one fold, not N.
- **Cache.** The view's JSON is cached per cursor token, so a GET with nothing new costs one
  `list_after` check per run, and a 304 sends no body. A read that changes nothing (an unchanged
  snapshot) produces no delta.
- **Wake-ups, not timers.** In-process appends wake the streams through
  `ObservableLedgerStore.subscribe`. In split mode, where the runner is another process, a
  `list_after` check runs every 0.25 s and reads no bytes while nothing was appended. A 5 s
  safety check re-reads open runs' snapshots, for legacy ledgers without terminal records. An
  idle stream parses nothing.
- **Reconnect.** The SSE id is the cursor token. An older token gets one delta, computed as the
  difference between a rebuild at that token and now. `?at=<token>` serves the view as the
  ledger stood at that point, which is how a push opens at its event.
- **Authorization.** The entry is keyed by the caller's own plane (its service's stores), with
  the same rule as `GET /runs/{id}`.

Evidence: `src/abstractgateway/replay_view.py`, `src/abstractgateway/routes/replay_view.py`,
`tests/test_gateway_replay_view.py`, `scripts/bench_replay_view.py` (numbers in backlog 0947).

## Automations

An automation is a durable AbstractRuntime root run, the **controller**, whose
id is the automation id. Every workflow host registers the controller workflow
that ships with AbstractRuntime
(`abstractframework.automation-controller@1.0.0:controller`), so the runner
ticks controllers like any run, also after a restart. When the trigger fires,
the controller starts an **occurrence**, an ordinary child run of the target
workflow; a **discussion** is a separate root run in its own session, seeded
with the automation's conversation, on a read-only folder. The gateway routes
create, read and command automations; they never schedule or run anything.

```mermaid
flowchart LR
  subgraph Apps["Apps"]
    Asst["Assistant"]
    Obs["Observer"]
    Flow["Flow editor: automation_defaults"]
    Code["Code and other chat lists"]
  end

  subgraph GW["AbstractGateway"]
    Env["Error envelope (automation paths)"]
    ARoutes["/api/gateway/automations*<br/>/trigger-sources"]
    Cmd["/api/gateway/commands<br/>(automation.* and wait answers)"]
    Runs["/api/gateway/runs<br/>session_kind, role, turn roots"]
    Start["/api/gateway/runs/start<br/>(discussion turns re-stamped)"]
    Defs["/visualflows, /bundles<br/>automation_defaults"]
    Seen[("Seen store<br/>automations/attention/")]
    Inbox[("Durable command inbox")]
    Runner["GatewayRunner"]
  end

  subgraph RT["AbstractRuntime"]
    Ctl["Controller run<br/>(automation id)"]
    Occ["Occurrence runs<br/>(child runs of the target)"]
    Disc["Discussion runs<br/>(own session, read-only folder)"]
    Ledger[("Automation ledger:<br/>definition, commands, attention")]
  end

  Asst --> Env
  Obs --> Env
  Flow -->|save, publish| Defs
  Code --> Runs
  Env --> ARoutes
  ARoutes -->|create| Ctl
  ARoutes -->|discuss| Disc
  ARoutes -->|defaults at creation| Defs
  ARoutes -->|commands, revise| Inbox
  ARoutes --> Seen
  ARoutes -->|summaries, occurrences, attention| Ledger
  Cmd --> Inbox
  Start --> Disc
  Runner -->|apply commands| Ctl
  Runner -->|tick| Ctl
  Runner -->|tick| Occ
  Runner -->|tick| Disc
  Inbox --> Runner
  Ctl -->|trigger fires| Occ
  Ctl --> Ledger
  Occ -->|notify, failure| Ledger
```

- **Door and applier.** The automation routes check what they can at once
  (unknown automation, stale revision, a state that rules the command out)
  and queue commands in the durable inbox; the runner hands each one to
  AbstractRuntime, which records it as applied or rejected in the
  automation's ledger.
- **One writer.** v1 supports one process that ticks, resumes and commands
  runs on a data folder (the runner); in the split shape the API process only
  creates runs and queues commands.
- **Turn roots.** Run lists and the session history bloc read turns through
  AbstractRuntime's one selector: parent-less runs and occurrences, never
  controllers, so a growing automation reads as one chat.
- **Strict history.** A turn in an automation or discussion session is seeded
  from its durable history strictly: when the history cannot be read the start
  is refused instead of running without its context.
- **Boot warm-up.** File-backed stores build the run store's session and
  children indexes at startup (`stores.py`).

See [automations.md](./automations.md) for the HTTP contract and operations.

## Triggers, events and attention

Things that happen outside a run start work, and what needs a person reaches
them through one stream per account:

- **Trigger connections** are one account's instances of a trigger source (a
  feed URL, a webhook address with its signing secret; mailboxes are the email
  accounts). Each has an inbox stream, `trigger:<connection_id>`, that the
  feed poller and the public webhook ingress append to and the bound
  automations read.
- **Run origin**: every run records who or what started it,
  `_meta.origin {kind: person | trigger | agent | system, actor, client, ref}`.
- **Wakes**: a run's `schedule_run` call becomes a one-shot automation that runs
  later as a new turn of the caller's session (`wakes_host.py`).
- **The per-user event stream** (`events_stream.py`) holds what is not a step
  of a run: run pointers, trigger events, wakes, attention raised and seen
  (automation items and waits on a person) and notification outcomes. Clients
  read it with `GET /api/gateway/me/events` and follow it over SSE
  (`/me/events/stream`); the desktop tray turns attention into OS
  notifications.

```mermaid
flowchart LR
  subgraph Outside["Outside the gateway"]
    Sender["External system<br/>(signed webhook call)"]
    Feed["RSS / Atom feed"]
    Mail["Your mailboxes (IMAP)"]
  end

  subgraph GW["AbstractGateway (one plane per account)"]
    Ingress["POST /triggers/webhooks/{id}<br/>signature = auth"]
    Poller["Plane worker:<br/>feed poller, mail watcher"]
    TInbox[("Event inbox<br/>trigger:&lt;id&gt;, email:…")]
    Runner["GatewayRunner<br/>ticks, ledger observer"]
    Wakes["schedule_run host<br/>(one-shot automation)"]
    Outbox[("Email outbox")]
    Publish["Publish host<br/>(PUBLISH_EVENT: Notify me,<br/>Publish to channel)"]
    UStream[("User stream<br/>user:&lt;tenant&gt;:&lt;user&gt;")]
    Me["GET /me/events<br/>GET /me/events/stream (SSE)<br/>POST /me/events/notifications"]
    PushD["Push dispatcher<br/>(runner process)"]
    After["GET /runs/{id}/after<br/>(what happened after a run)"]
  end

  Relay["Push relay<br/>(abstractgateway push-relay)"]
  APNs["Apple push service"]

  subgraph RT["AbstractRuntime"]
    Ctl["Automation controller"]
    Occ["Occurrence = new run<br/>(origin: trigger / agent)"]
    Run["Any run<br/>(asks a person, schedules a wake)"]
  end

  subgraph Clients["Clients"]
    Tray["Desktop tray<br/>(default notifier)"]
    Apps["Assistant, Code, watch, console"]
  end

  Sender --> Ingress --> TInbox
  Feed --> Poller
  Mail --> Poller
  Poller --> TInbox
  TInbox -->|wake| Ctl
  Ctl -->|admit| Occ
  Run -->|SCHEDULE_RUN| Wakes --> Ctl
  Run -->|PUBLISH_EVENT| Publish -->|"event + attention.raised<br/>(recipient, channels)"| UStream
  Publish -->|"email listed"| Outbox
  Runner -->|run.started / finished, trigger.event,<br/>attention.raised / seen| UStream
  Wakes -->|wake.scheduled| UStream
  Outbox -->|notification.sent / failed| UStream
  UStream --> Me
  Me --> Tray
  Me --> Apps
  Tray -->|notification.sent (tray)| Me
  UStream -->|attention.raised| PushD -->|"no text: topic, token, kind, seq"| Relay --> APNs --> Apps
  PushD -->|notification.sent / failed| UStream
  UStream --> After
```

- **Pointers, not copies.** The stream never holds a step of a run, a prompt
  or a result body: `attention.raised` carries the ledger `record_key` or the
  run id, and a client reads the content from the run or the automation.
- **Ordered and resumable.** Each account's stream has its own gapless
  `sequence`; the SSE `id` is that sequence, so a client reconnecting with
  `Last-Event-ID` misses nothing. Event ids are stable, so a repeated write is
  stored once, and the runner repairs at start what a crash between a save and
  its stream write left out.
- **One notification per machine.** The tray announces each attention item;
  an app on the same computer stays silent when the tray reported it in the
  last minute.
- **Alerts choose their channels.** A flow's *Notify me* (a `PUBLISH_EVENT`
  with an alert) carries `recipient` and `channels` (`tray`, `watch`,
  `phone`, `email`, `console`; none = all) on its `attention.raised`; every
  deliverer reads them before delivering (`events_stream.alert_asks`).
- **Push carries no content.** The push dispatcher sends the relay only the
  app topic, the device token, the kind of alert and the event's sequence;
  the app reads the event from the gateway ([push.md](./push.md)).
- **After the run** (`GET /api/gateway/runs/{run_id}/after`) reads back, for
  one run and its sub-runs, what arrived, how it ended, the alerts it raised
  and each delivery, from exact reads of the ledger and the stream.

See [api.md](./api.md#your-event-stream-apigatewaymeevents) for the event
vocabulary and the routes, [api.md](./api.md#triggers) for trigger
connections and the webhook ingress, and
[events-examples.md](./events-examples.md) for end-to-end examples.

## Live replies (token deltas)

A run started with `input_data._runtime.stream: true` (or, for an interactive
`POST /runs/start` that does not say, with the `agents.streaming_default`
setting on) also delivers the model's text while it is written. The text is a
live preview, never a ledger record: the durable `llm_call` record still
carries the answer, and it is written before the call's `llm.delta_end`.

```mermaid
sequenceDiagram
  participant C as Client
  participant G as Gateway API (ledger stream)
  participant H as Live-delta hub
  participant RT as AbstractRuntime (LLM call)
  participant S as Durable stores

  C->>G: POST /runs/start (input_data._runtime.stream: true)
  C->>G: GET /runs/{run_id}/ledger/stream?after=N
  G->>H: subscribe to the run and every run below it
  H-->>G: one snapshot per open call (snapshot: true)
  G-->>C: event: llm.delta (snapshot)
  loop while the model writes
    RT->>H: llm.delta {call_id, seq, text, channel}
    H-->>G: frames since the subscriber's cursor
    G-->>C: event: llm.delta (no id: line)
  end
  RT->>S: llm_call record with the final answer
  G-->>C: event: step (id: N+1)
  RT->>H: llm.delta_end {reason}
  G-->>C: event: llm.delta_end
  Note over H: when the run ends with a call still open,<br/>the hub closes it (synthetic: true)
  G-->>C: event: done
```

- The hub is keyed by the root run, so a subscription to a root sees the
  replies of its sub-runs, and a subscription to a child sees that child's
  subtree. Another user's run answers 404.
- Each subscriber holds at most one pending entry per call (a cursor into
  that call's text), so a slow client catches up instead of overflowing a
  queue; nothing is capped.
- A run that ends while a call is open (stopped, failed, killed by the stop
  kill switch, or failed by the runner) gets a synthetic `llm.delta_end` for
  that call, and its state is freed.

With API and runner in separate processes, the runner's model calls write
their events to a private file and the API process reads them from there:

```mermaid
flowchart LR
  subgraph RunnerP["abstractgateway runner"]
    Call["LLM call in AbstractRuntime"] --> Sink["file sink"]
  end
  Sink --> File[("data dir/live/ROOT_RUN_ID.deltas.jsonl<br/>(0600, deleted when the root run ends)")]
  subgraph ApiP["abstractgateway serve --no-runner"]
    Tail["file tailer"] --> Hub2["Live-delta hub"] --> Stream["GET /runs/{run_id}/ledger/stream"]
  end
  File --> Tail
```

The frames, fields and end reasons are in
[api.md](./api.md#4b-live-replies-token-deltas-on-the-same-stream).

## Workspace guard (every run start)

Every run the gateway starts works in a folder, follows its effective
workspaces (one-off > session > account > gateway, clamped to the gateway's
eligible set), and its file tools are kept out of the gateway's data folder
and the account's credential folders:

```mermaid
flowchart TB
  Http["Client doors: POST /runs/start, POST /runs/schedule, entity summons, automation definitions"] --> Policy["Workspace check: a one-off workspace outside the eligible set or above a cap, a workspace_root the run does not reach, or one inside the data folder (except the caller's own conversation folder), is refused with 400 workspace_refused"]
  Policy --> Start["Workflow host start_run"]
  Internal["Gateway-made starts: Telegram, email and agora bridges, sandbox routes, automation occurrences"] --> Start
  Start --> Ensure["No folder named: the conversation's private session folder (or a per-run folder)"]
  Ensure --> Level["Level: one-off workspace (input_data.workspace) > the session's choice (session_workspaces.json) > the account default > the gateway policy"]
  Level --> Apply["Effective workspaces: min(gateway cap, the level's rule) per path; posture (Deny everything, allow listed workspaces / Allow everything, refuse listed workspaces), workspaces ro or rw, refused workspaces; recorded as _gateway_workspace.level"]
  Apply --> Deny["Built-in deny rules: workspace_builtin_deny_prefixes (data folder + credential folders), workspace_builtin_allow (the run's own folder); client-sent values dropped"]
  Deny --> Tools["AbstractRuntime file tools enforce the rules; the agent's context lists its working directory and the allowed workspaces with their modes, never the built-in rules"]
  Tools --> Sandbox["Commands run inside the OS sandbox built from the same set (macOS sandbox-exec, Linux bubblewrap or Landlock, a Windows restricted token); the most specific workspace wins on every platform"]
```

The rules are whole-folder prefixes, never a listing of a folder's contents,
so the model's prompt stays the same from turn to turn. An admin can turn the
run-side rules off (`workspace_builtin_deny`); the workspace browser keeps
hiding those folders. Shell commands a run may execute are not confined by
these rules. Details: [configuration.md](./configuration.md#workspace-policy-filesystem-scope).

## Desktop Assistant hand-over

Opening the Assistant from the console or the tray starts it on the gateway
computer already signed in as the person who clicked, without a code or token
on its command line or in its environment:

```mermaid
sequenceDiagram
  participant U as Admin (console Open, tray Launch Assistant)
  participant G as Gateway
  participant F as Hand-over file (0600)
  participant A as Desktop Assistant

  U->>G: POST /api/gateway/apps/assistant/launch
  G->>F: write {schema, code, base_url, expires_at, user_id}<br/>in the data dir handover folder
  G->>A: start with --gateway-url URL --gateway-handover-file FILE
  A->>F: read, then delete
  A->>G: POST /api/gateway/apps/desktop-handover {code}<br/>(direct loopback call)
  G-->>A: {base_url, session_id, csrf_token, user_id, expires_at}
  Note over G,A: single use, two minutes. A relayed call gets 403,<br/>a used or expired code 410
```

An Assistant that is already running is brought to the front and receives no
code. See [apps.md](./apps.md).

## Thin-client control plane

Higher-level apps use the gateway instead of importing Runtime or Core:

- `GET /api/gateway/discovery/capabilities` exposes a versioned shared
  contract: run input/history access, media endpoints, voice contracts,
  prompt-cache surfaces, host state, session caches, model residency, and
  `common.readiness` (a compact summary of Gateway-owned surface readiness).
- Provider, model and voice catalogs are routed through the gateway and carry
  a `gateway_catalog_v1` envelope (`catalog` plus canonical `items`) next to
  the lower-layer fields.
- Direct run-scoped media routes cover TTS, STT, image generation, edit and
  upscale, text-to-video, image-to-video, and music.
- The voice library (`routes/voice_library.py`: languages, cloned voices,
  cloning, voice design, the capability catalog) goes through AbstractRuntime's
  voice library facade, in process or on the configured AbstractCore server;
  cloned voices live in one AbstractVoice store per machine user, so its
  changes are admin-only.
- Voice listen is a host-capture contract: clients capture audio and then
  upload it or emit an event.
- Model residency is Runtime/provider-owned and Gateway-normalized:
  `GET /models/loaded` and `GET /host/state` relay Runtime's host records and
  add `model_residency_row_v1` rows. The gateway never fabricates residency,
  memory or GPU facts; unavailable sections degrade in-band.
- Reads (`/models/loaded`, `/host/state`, `/host/metrics/*`,
  `GET /sessions/prompt_cache`) serve any authenticated principal; mutations
  (model load/unload/lock/download, prompt-cache clearing, installs) require an
  admin.

## Deployment shapes

```mermaid
flowchart TB
  subgraph Desktop["Your own computer"]
    LS["Login service (optional)"] --> Serve1["abstractgateway serve<br/>API + runner + tray"]
    Serve1 --> AppsLocal["Browser apps on 127.0.0.1"]
  end
  subgraph Server["Server or container"]
    API["abstractgateway serve --no-runner<br/>HTTP API, console, streams"] --- DD[("shared data dir")]
    Worker["abstractgateway runner<br/>runs, mail, feeds, push"] --- DD
    Proxy["TLS reverse proxy or tunnel"] --> API
    API -->|"optional Gateway /v1<br/>(private loopback + per-start secret)"| ModelHost["Supervised model-host child<br/>Core resources and optional HTTP"]
    Worker -->|"native execution RPC"| ModelHost
  end
```

```mermaid
flowchart LR
  Native["Native framework clients"] -->|"run APIs / commands"| GW["Gateway + Runtime<br/>runs, ledger, auth, supervision"]
  GW -->|"native RPC: original schema data<br/>Unix socket or Windows named pipe"| Exec["Execution owner<br/>Core clients and validators"]
  GW -->|"replay views / SSE"| Native
  Compat["Gateway /v1 clients<br/>Gateway API keys"] --> Legacy["Optional Gateway /v1 admission"]
  Legacy -->|"private loopback + per-start secret"| PrivateHTTP["Optional private Core listener"]
  Direct["Direct inference clients<br/>Core server token"] --> DirectHTTP["Optional direct Core listener<br/>Core bind and auth"]
  subgraph MH["One supervised model-host child"]
    Exec --> Resources["Core local model resources<br/>compatible sharing / conflict refusal"]
    PrivateHTTP --> Resources
    DirectHTTP --> Resources
  end
  GW -.->|"ping / bounded restart / incidents"| MH
```

- **Combined API and runner**: `abstractgateway serve` starts the HTTP API and the
  runner, with model execution in a supervised child by default. On a desktop
  session it also starts the tray helper and the browser apps you enabled.
- **Model host** (ADR 0002,
  `--model-host process`, the default on every OS): managed model loads and
  Runtime-backed provider calls run in one child process the gateway supervises;
  the runtime's LLM clients in the gateway are proxies with the same API, and
  optional Gateway `/v1` is admitted by the gateway and served by the child.
  Optional direct Core HTTP reaches Core's app with Core authentication, without
  a Gateway run or Runtime orchestration. Both listeners share the execution
  owner's resources; their startup and shutdown do not define native readiness.
  A listener can fail or restart while native RPC remains available. A fatal
  execution-owner crash costs
  the requests in flight, is recorded in `<data dir>/incidents/`, and the child
  is restarted; the gateway keeps answering, on Linux, macOS and Windows alike. Details: [configuration.md](./configuration.md#model-host-the-models-run-in-a-supervised-child-process).
- **Split API and runner** (opt-in): `abstractgateway runner --data-dir DIR`
  (worker) and `abstractgateway serve --no-runner --data-dir DIR` (API) share
  one data dir, so you can restart the API without pausing durable execution.
  The runner process ticks every run, supervises the model-host child, and runs the
  mail watchers, feed polling, push dispatcher and bridges; the API process
  only serves HTTP, creates runs and queues commands. Its OpenAI-compatible
  `/v1` admits each request, then forwards it to the optional private Core
  listener in that owner on `127.0.0.1` (address and per-start secret in
  `<data dir>/split/model_host.json`). An explicit `--model-host in-process`
  keeps execution in the runner instead. Admin listener status comes from
  `<data dir>/split/model_host_http.json`, an atomic, owner-only file containing
  service states and URLs without credentials; readers check owner liveness.
  Live replies pass through `<data dir>/live/`; events the API delivers reach
  runs the runner parked (the run store's indexes refresh across processes).
  The full table of who does what: [configuration.md](./configuration.md#split-mode-api-and-runner-in-two-processes-opt-in).
- **Container**: the GHCR image runs `serve` with user auth; see
  [deployment.md](./deployment.md).

Evidence: `src/abstractgateway/cli.py` (flags), `src/abstractgateway/runner.py`
(lock file), `src/abstractgateway/split_mode.py` (model host, placement),
`src/abstractgateway/model_host.py` (supervisor, proxy), `src/abstractgateway/model_host_child.py`.

## Security model (summary)

`GatewaySecurityMiddleware` applies to paths starting with `/api/gateway`:

- **Authentication**: Gateway user accounts (browser sessions or user bearer
  tokens), or a shared server/operator token.
- **Origin allowlist**: the loopback origins, the gateway's own LAN origins in
  a network mode, and the `allowed_origins` setting.
- **Abuse resistance**: body size caps, concurrency caps, auth lockouts, audit
  log.
- **Callers on this computer**: one rule decides who counts as sitting at the
  gateway computer (installs, opening folders); a browser that reaches the
  gateway through an app server counts only when the browser itself is on this
  computer.
- **Workspace guard**: every run works in a folder, and its file tools never
  reach the gateway's data folder or the account's credential folders.

`session_id`, `run_id`, `artifact_id` and memory owner ids are references,
not authorization proofs. With user auth on, each principal runs on its own
data plane; browser apps exchange a user token for an HTTP-only session cookie
plus CSRF token. See [security.md](./security.md).

## Evidence (jump-to-code)

- Composition root: `src/abstractgateway/service.py`
- Publishing without a rebuild: `src/abstractgateway/hosts/bundle_host.py`
  (`_compile_workflows`, `_build_runtime`, `reload_bundles_from_disk`,
  `_pin_in_flight_runs`), `src/abstractgateway/workflow_reload.py`,
  `src/abstractgateway/service.py` (`reload_gateway_workflow_bundles`)
- API surface: `src/abstractgateway/routes/` (`gateway.py`, `apps.py`,
  `engines.py`, `network.py`, `entities.py`)
- Runner: `src/abstractgateway/runner.py`
- Stores: `src/abstractgateway/stores.py`
- Automations: `src/abstractgateway/routes/automations.py`,
  `src/abstractgateway/automation_errors.py`,
  `src/abstractgateway/automation_attention.py`,
  `src/abstractgateway/automation_defaults.py`,
  `src/abstractgateway/automation_command_types.py`,
  `src/abstractgateway/session_history_bloc.py`
- Security: `src/abstractgateway/security/`
- Settings: `src/abstractgateway/runtime_config.py`
- Default agent workflows: `src/abstractgateway/agent_defaults.py`
- Live replies: `src/abstractgateway/live_deltas.py`
- Workspace guard and browser: `src/abstractgateway/run_workspace_guard.py`,
  `src/abstractgateway/workspace_browse.py`
- Same-machine rule: `src/abstractgateway/security/same_machine.py`
- Desktop hand-over: `src/abstractgateway/apps_desktop.py`,
  `src/abstractgateway/apps_manager.py`, `src/abstractgateway/routes/apps.py`
- CLI: `src/abstractgateway/cli.py`

## Related docs

- [getting-started.md](./getting-started.md): run the gateway and choose stores
- [configuration.md](./configuration.md): every setting and environment variable
- [api.md](./api.md): the client contract
- [automations.md](./automations.md): automations, their routes and operations
- [security.md](./security.md): auth, origins, network exposure
- [deployment.md](./deployment.md): containers and Compose
- [faq.md](./faq.md) and [troubleshooting.md](./troubleshooting.md)
