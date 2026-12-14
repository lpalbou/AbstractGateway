### Changed

- **A model call is limited in length only when someone asked for a limit** (AbstractRuntime 0.27.0, pinned). Up to
  0.30.0 a workflow's plain LLM Call node (docs-qa, map-reduce, structured-extract, an automation's occurrence of
  such a flow) was capped at the default model's output capability from AbstractCore's table: 16384 tokens for
  gpt-4o, 4096 for a model the table does not know, and that cap came from the gateway's default model even when the
  run named another one (a run naming gpt-4o under an unknown default was cut at 4096). Agent nodes and the ReAct
  agent were not capped. Now no call carries `max_tokens` unless a host, a client (`_limits.max_output_tokens` in
  `POST /runs/start`) or a node set one, and the provider's own default applies; answers that used to stop at the
  cap can now be longer. A client's `_limits.max_output_tokens` is sent and holds for every child run, agent calls
  included (on 0.30.0 it did not reach an agent's calls). The context window is still read from the model's
  capabilities for tracking and trimming and is never sent as a cap. Entity visit turns are unchanged (never
  capped). `tests/test_token_limit_only_when_set.py` records the request a real provider client sends.
