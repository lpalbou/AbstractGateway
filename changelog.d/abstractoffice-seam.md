### Added

- **An optional AbstractOffice seam** (`abstractoffice_seam.py`, `seam_api.py`; backlog 1412, 1409 and the gateway
  half of 1418). With the `abstractoffice` package installed, a combined gateway mounts its router under
  `/api/gateway/office` (the gateway sets the prefix), binds its tools to each plane and adds their schemas to the
  Agent node's tool registry, loads its workflows first and records them by origin and content hash, composes its
  per-occurrence resolver after the workspace resolver for the office's own automations only, and runs its `start`
  before each plane's runner ticks, then checks that the runtime stamps every office tool. Every call into the
  package is caught and named; a failure fails that plane (it does not start, its office routes answer 503
  `office_unavailable` with the reason). Without the package nothing changes. `ABSTRACTGATEWAY_OFFICE=1` makes a
  missing package a named 503 and a boot warning; the API process of a split gateway never calls the package and
  answers `office_split_mode_unsupported`.
- **`seam_api.py`**: the public names a seam package uses. `GatewayPlane`, for its background workers: reads of its
  connections and automations, the append to the streams of its own trigger sources (active connections, at most
  `MAX_EVENT_DATA_BYTES` of data, the trust mark from the source) and the wake. `RequestPlane`, from
  `request_plane(request)`: the same plus creating, revising, pausing, resuming, stopping (`automation.stop_current`)
  and archiving automations and creating, changing and deleting trigger connections, with the routes' own checks.
  Both read an automation's occurrences (`list_occurrences`), a run's usage (`run_message_stats`), the plane's
  `tick_workers` and the administrator's `office.*` settings (`admin_setting`); `workspace_outside_assigned_root`
  tells whether an occurrence's effective workspace is exactly its automation's assigned folder, read the way the
  runtime's tools read it. Neither hands over the host's `start_run`.
- **AbstractOffice's administrator ceilings in the runtime settings** (`runtime_config.py`): nine `office.*` keys
  (open rooms per account, room creations per hour, a room's largest token and turn budgets, the longest message and
  pasted material, seat turns in flight per account, a delivery snapshot's files and bytes), each with its default
  and bounds, written only through `POST /admin/runtime-config` (a value outside the bounds is refused with a
  sentence) and listed under `office` by `GET /admin/runtime-config`.
- **The office's six write routes have their authorization decision** (user level, each acting on the caller's own
  plane), mounted from the package's `write_router`.

### Changed

- **Pins AbstractRuntime 0.27.0** (`live_deltas.ABSTRACTRUNTIME_FLOOR` too): a seat on a run only from the host
  (an occurrence's seat only from the occurrence resolver's answer; a stored one is removed at admission with a
  `#SEAT:` line in the occurrence's `flow_warnings`, shown by `GET /runs/{id}`), a discussion acts for no seat, the
  host tool stamp registry the office seam checks, the automation's id on the resolver's copy of the definition, and
  `Effect.with_payload`, which the entity wrappers now use so an effect they rebuild keeps every field. For
  automations that exist today: a workflow bundle that contains an `automation` node (the controller's own node
  type) is refused at load, with the reason in the skipped-bundle rows. The agora bridge's resident runs keep the
  route the host seeds at their start.
- **`POST /bundles/upload` refuses a bundle that takes the id of one AbstractOffice ships** (409
  `bundle_id_reserved`).

### Security

- **An extension of the per-occurrence resolver may set only the seat and its model settings**
  (`automation_workspace_resolver.py`): its answer is turned into plain JSON and compared with its input; it may
  differ only in `_runtime.agora_agent`, `_runtime.provider`, `_runtime.model` and `_runtime.thinking`, and a seat it
  writes is exactly `office:<id>`. Anything else fails that occurrence before a run starts
  (`occurrence_resolver_overreach`). An office tool whose name is already taken on a plane (the HTTP `agora_*` tools
  included) fails the plane instead of being merged silently, nothing is added to the static auto-approve set, and
  the agora bridge refuses an alias with the reserved `office:` prefix.
