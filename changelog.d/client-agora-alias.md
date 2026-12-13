### Security

- **No client chooses the agora identity a run posts under** (`routes/gateway.py`, `routes/entities.py`).
  `POST /runs/start`, `POST /runs/schedule` and `POST /entities/{name}/summon` accepted
  `_runtime.agora_agent` from the client's `input_data`, so an authenticated client could start a run
  that posts as any agora alias whose key (`AGORA_API_KEY__<ALIAS>`) the gateway holds. The three doors
  now drop it, with the other host-only keys, through the one helper `_strip_client_host_stamps`; the
  entity summon, which dropped only `_runtime.mentions`, now also drops a client's `_runtime.entity`,
  `_runtime.skills_block` and `_runtime.skills_resolution` before the run starts. A test lists the
  doors that start a run from client input and fails when one skips the helper. Only the agora
  bridge writes the alias, for its resident runs (unchanged). Backlog 1411.
