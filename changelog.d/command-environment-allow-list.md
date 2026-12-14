### Security

- **A run's command receives an allow-list of the gateway's environment, never the rest of it**
  (`command_sandbox.run_command_environment`, `runtime_config.command_env_allow`). Up to 0.30.0 every command a
  run started (the command tool, the shell session, local helpers, `execute_python`), sandboxed or not, received the
  gateway's whole environment minus names starting `ABSTRACTGATEWAY_` / `ABSTRACTCORE_` or ending `_TOKEN`,
  `_SECRET`, `_API_KEY`, `_PASSWORD` or `_KEY`. So the agora bridge's `AGORA_API_KEY__<ALIAS>` keys (with them a
  command could post to the hub as that alias), `GITHUB_PAT`, a `DATABASE_URL` with its password, `*_CREDENTIALS`,
  `SSH_AUTH_SOCK`, a proxy URL with its password and any other variable of the gateway's process reached every agent's
  commands. A command now receives only what a program needs to run at all: `PATH`, `HOME`, `USER`, `LOGNAME`,
  `SHELL`, `LANG` and `LC_*`, `TERM`, `TZ`, `TMPDIR` and `__CF_USER_TEXT_ENCODING`, plus the Windows essentials
  (`SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `COMSPEC`, `PATHEXT`, `TEMP`, `TMP`, `USERPROFILE`). `PATH` is rebuilt
  without the folders a confined command cannot read. Beyond that list a command receives only the names an
  administrator adds on purpose: `abstractgateway config set command_env_allow "NAME PREFIX_*"`, or
  `POST /api/gateway/admin/runtime-config {"command_env_allow": [...]}`, read at the gateway's next start; listing
  `PATH` keeps the gateway's `PATH` unchanged. The gateway's own secrets are refused by name and never handed on, even
  through a prefix: `ABSTRACT*`, `AGORA_API_KEY*`, `*_API_KEY`, `HF_TOKEN`, `HUGGING_FACE_HUB_TOKEN`. A prefix entry (`AWS*`, `GIT*`)
  never admits a name that contains `PASSWORD`, `PASSWD`, `SECRET`, `TOKEN`, `CREDENTIAL`, `PASSPHRASE` or
  `PRIVATE` anywhere (`PGPASSWORD` too) or ends in `KEY` or `PAT`, in any case, nor a URL value carrying a password: such a variable reaches a command only when listed exactly. **If a workflow's
  commands relied on an inherited variable** (a proxy, `SSL_CERT_FILE`, a registry or GitHub token), they no longer
  see it: an administrator adds it to `command_env_allow`. The gateway's own children keep their own rules: the apps
  it launches (`apps_manager._scrubbed_child_env`, the name-pattern scrub, which now also drops the bridge's
  `AGORA_API_KEY*` keys: no app reads them, and up to 0.30.0 they reached every app and the terminal apps it opens), the model host, MCP servers (exactly the environment
  their registry entry names) and the maintenance runners. `docs/security.md` also states that nothing filters a
  command's network access, sandboxed or not.
