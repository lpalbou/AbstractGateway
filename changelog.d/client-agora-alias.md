### Security

- **No client chooses the agora identity a run posts under** (`hosts/bundle_host.py`, `routes/gateway.py`,
  `routes/entities.py`, `entity_tasks.py`). An authenticated client could start a run that posts as any agora
  alias whose key (`AGORA_API_KEY__<ALIAS>`) the gateway holds, by sending `_runtime.agora_agent` in its
  `input_data`. Now:
  - the host's `start_run`, which every gateway start passes, drops `_runtime.agora_agent` and
    `_runtime.entity` (the agora bridge and the entity doors stamp theirs after the start, unchanged);
  - `POST /runs/start`, `POST /runs/schedule` and `POST /entities/{name}/summon` (queued or not) drop them
    with the other host-only keys through one helper; the summon, which dropped only `_runtime.mentions`,
    now also drops `_runtime.entity`, `_runtime.skills_block`, `_runtime.skills_resolution` and
    `_runtime.workflow_policy`;
  - a task left with an entity stores its `workflow.inputs` under the automation allow-list, and `inputs`
    that are not an object answer 422.
  Not retroactive: a schedule created before this keeps the payload it captured. Backlog 1411.
