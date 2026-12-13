### Security

- **A bundle whose flow writes a run variable only the host writes is refused at upload** (`routes/gateway.py`).
  `_runtime` (the tool ceiling, which tools run without asking, the untrusted-text mark, the email account, the
  model, the agora seat), `_meta`, `_limits` and the workspace variables could be overwritten by a flow from inside
  its own run with AbstractRuntime 0.26.0. `POST /bundles/upload` now answers 400 `host_owned_write` with
  AbstractRuntime's sentence naming the flow, the node and the key, before anything is stored
  (`visualflow_compiler.check_flow_writes`). A bundle already on disk that does it is refused by the runtime's
  compiler and listed under `skipped` by `GET /bundles` with the reason. None of the gateway's shipped bundles writes
  those names.
