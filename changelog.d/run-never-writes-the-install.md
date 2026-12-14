### Security

- **A run never writes the programs that run it** (`run_workspace_guard.apply_install_protection`). Up to 0.30.0 a
  run whose workspace held the gateway's own install (a developer running a gateway from a checkout, its `.venv`
  inside the folder the agent works in), or any run set to "Allow everything" with a read & write default, could
  write under the interpreter's folders and the framework's packages with `write_file` or a command: replacing a
  program the host runs later (the lint program AbstractCore starts after a write, a package the next start
  imports) ran the run's code outside any sandbox. Every folder of the gateway's install a run can reach (the
  interpreter's prefix, base prefix and exec prefix, its scripts and site-packages folders, the user site, and the
  folder of every framework package loaded, for an editable install its source folder in the checkout), the folders of
  the gateway's `PATH` its user can write (`/opt/homebrew/bin`, `/usr/local/bin`, `~/.nvm/.../bin`, ...) and the user
  site and scripts folders (whether or not they exist yet) is now one of
  the run's read-only paths: the file tools refuse to write there and the command sandbox mounts it read-only.
  Reading stays as the workspace policy says. It holds in every case, also with `workspace_builtin_deny` off. A run
  can no longer edit the source of the gateway that runs it: work on the framework from a separate checkout.
