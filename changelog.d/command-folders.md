### Security

- **A run's commands get a home and a temporary folder of their own, outside every workspace** (`command_folders.py`;
  AbstractRuntime's `workspace_command_home` / `workspace_command_tmpdir`, AbstractCore's stamp `home` / `tmpdir`). Up
  to 0.30.0 a sandboxed command's `HOME` was the gateway's own (unreadable inside the sandbox: `git` failed even in the
  workspace once `~/.gitconfig` existed, pip's cache was off); AbstractCore's newer fallback, `<workspace>/.home`, would
  have let a project, an archive or a copy that carries `.home/.gitconfig` supply the command's git aliases, pip index
  and shell files. The gateway now assigns `<plane>/sandbox/home/<key>` (the workspace's own folder name for a
  gateway-owned workspace, such as an automation's `session-automation-<id>`; else the session; else the run) and
  `<plane>/sandbox/tmp/<id>` (one per run started or admitted as an occurrence; a child run takes its parent's) at every
  start, beside `workspaces/` and never inside one, mode 0700. They are derived, never stored in an automation's
  definition, dropped from every client's input, refused by the seat workspace check unless they are the gateway's own
  folders, and reached by no route (the data folder is denied to the browser and the file routes). A temporary folder
  goes when its run ends, and at each plane's start every one no running or waiting run names; an automation's home goes
  when it is archived; a run's own workspace and its home go together. When a run's workspaces make them unusable (a
  workspace holding the data folder) they are left out, the sandbox's fallback applies, and
  `_gateway_workspace.command_folders` says why.
