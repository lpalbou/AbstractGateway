### Added

- **`command_path_extra`: folders appended to every run's command `PATH`** (`runtime_config.py`,
  `command_sandbox.py`). A run's command starts from a `PATH` rebuilt without the folders a confined command cannot
  read (user data, the home folder), so a toolchain installed under a home folder (`node` through nvm) was not found
  even on a gateway whose posture lets its commands read there (the office's rooms could not run `node`). An
  administrator appends its folders: `abstractgateway config set command_path_extra "/Users/me/.nvm/versions/node/v22.0.0/bin"`
  or `POST /api/gateway/admin/runtime-config {"command_path_extra": [...]}`: absolute existing folders, at most 32,
  resolved to their real paths, never a gateway data folder, `null` clears. They are added after the rebuild, in the
  administrator's order, once each, read at the gateway's start (restart to apply, as the row says).
  `GET /admin/runtime-config` lists them under `command_path`; `command_sandbox.state()` carries them as `path_extra`
  and its `line` ends with "· tools: <folders>" (the console's Security and Tools surfaces, the TUI); the boot's audit
  record `command_sandbox_configured` names them. Under "Deny everything, allow listed workspaces" a confined command
  cannot read a folder under `/Users` whatever its `PATH` says, so such a folder is refused at the write: "this posture
  cannot run a toolchain under /Users: switch the posture or install it under /opt/homebrew" (a system folder is
  accepted under either posture). The state also carries `allowed_only_note`, what a run confined under that posture
  can do about a toolchain under /Users (install it into its own workspace folder, or the operator provides it outside
  /Users); the `line` says it when this gateway's own posture is that one and nothing is appended, and a seam package
  whose runs carry that posture in their own layer reads it through `GatewayPlane.command_sandbox()` (new) to show it
  before a command fails one at a time. Tests (`tests/test_command_path_extra.py`): a command finds `node` through an
  appended folder holding a stand-in `node` (a real sandboxed command); the folder on `state()`, its line and the
  audit record; a relative, a missing, a data-folder and a 33rd folder refused; the posture refusal and the system
  folder it accepts; red with the append removed.
