### Added

- **An optional AbstractOffice seam** (`abstractoffice_seam.py`, `seam_api.py`; backlog 1412, 1409 and the gateway
  half of 1418). With the `abstractoffice` package installed, a combined gateway mounts its routes under
  `/api/gateway/office/`, binds its tools to each plane and adds their schemas to the Agent node's tool registry,
  loads its workflows, composes its per-occurrence resolver after the workspace resolver, and runs its `start` and
  `stop` beside each plane's runner, then checks that the runtime stamps every office tool. Without the package
  nothing changes. `ABSTRACTGATEWAY_OFFICE=1` makes a missing package a named 503 (`office_unavailable`) and a boot
  warning; the API process of a split gateway answers `office_split_mode_unsupported`.
- **`seam_api.py`**: the public names a seam package uses: `request_plane(request)` and a plane facade
  (`GatewayPlane`) that creates and commands automations and trigger connections with the routes' own checks,
  appends to a connection's stream (the trust mark comes from the trigger source) and wakes the bound
  automations. It never hands over the host's `start_run`.

### Security

- **An extension of the per-occurrence resolver may set only the seat and its model settings**
  (`automation_workspace_resolver.py`): after the workspace resolver, an extension's answer may differ only in
  `_runtime.agora_agent`, `_runtime.provider`, `_runtime.model` and `_runtime.thinking`; any other change fails that
  occurrence before a run starts (`occurrence_resolver_overreach`). An office tool whose name is already taken on a
  plane (the HTTP `agora_*` tools included) fails the plane's start instead of being merged silently, and nothing
  is added to the static auto-approve set.
