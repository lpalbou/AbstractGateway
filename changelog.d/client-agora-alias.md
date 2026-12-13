### Security

- **No client chooses the agora identity a run posts under** (`hosts/bundle_host.py`, `routes/gateway.py`,
  `routes/entities.py`, `entity_tasks.py`). An authenticated client could start a run that posts as any agora
  alias whose key (`AGORA_API_KEY__<ALIAS>`) the gateway holds, by sending `_runtime.agora_agent` in its
  `input_data`. Now:
  - the host's `start_run`, which every gateway start passes, drops `_runtime.agora_agent` and
    `_runtime.entity` (the agora bridge and the entity doors stamp theirs after the start, unchanged), and an
    automation controller's `_runtime.automation` and `_meta.automation` (written by AbstractRuntime only; a run
    carrying them could dispatch occurrences from forged state); the three routes drop them too;
  - `POST /runs/start`, `POST /runs/schedule` and `POST /entities/{name}/summon` (queued or not) drop them
    with the other host-only keys through one helper; the summon, which dropped only `_runtime.mentions`,
    now also drops `_runtime.entity`, `_runtime.skills_block`, `_runtime.skills_resolution` and
    `_runtime.workflow_policy`;
  - a task left with an entity stores its `workflow.inputs` under the automation allow-list, and `inputs`
    that are not an object answer 422.
  - no stored automation definition carries `_runtime.agora_agent` (AbstractRuntime 0.27.0 treats a stored one as a
    seat the host put there): the generic `POST /commands` door now gives `automation.*` commands the same checks as
    `POST /automations/{id}/commands` (it used to queue a revise without them, so a revised target kept every client
    `_runtime` key), and a wake a run schedules (`wakes_host`) never stores the key.
  Not retroactive: a schedule created before this keeps the payload it captured. Backlog 1411.
