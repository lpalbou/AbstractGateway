### Added

- **A terminal on the gateway's computer runs `abstractcode` with nothing to set up** (`local_terminal.py`). Each
  start keeps one sign-in for this computer in `<data folder>/auth/local-terminal.json` (readable by the gateway's
  own account only; the same token from one start to the next, the address updated when the port changes), and
  AbstractCode finds it through `~/.abstractframework/gateway.json`. It signs in as the gateway's admin account
  (`default/admin`, the account a new gateway creates), and only from this computer: a request relayed by
  `tailscale serve` or any other proxy is refused, and so is one from another computer, even with the token. While the
  admin account is missing or disabled there is no such sign-in. The Code card says so once its terminal app is
  installed. Delete the file and restart the gateway for a new token (rotating the admin's token or password does
  not renew it). "Open in Terminal" still opens AbstractCode signed in as the person who clicked.
- **The gateway proves it holds that sign-in before AbstractCode sends it** (`POST /api/gateway/local-terminal/proof`,
  `routes/local_terminal.py`): a program of another account listening on the gateway's port while it is down never
  receives the token. No sign-in needed; it answers only on this computer.
- **The audit log says where a credential came from** (`principal_source`): an action made with this computer's
  terminal sign-in is told apart from the admin's own token.

### Changed

- **The gateway writes the local gateway pointer when there is none** (`gateway_pointer.py`), whatever its data
  folder: a gateway run as a service from a source checkout with its own data folder is found by the apps on this
  computer too. A pointer that names another data folder is still never taken over while that folder exists; one
  whose folder is gone is taken back.
- **The sign-in line for a terminal on another computer says both ways in**: your token, or your account name and
  password (`--account` instead of `--token`).

### Removed

- **`abstractgateway apps tui-command`** (and `POST /api/gateway/apps/{id}/tui-command`): a terminal on the gateway's
  computer now runs `abstractcode` directly.
