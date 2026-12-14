### Security

- **Git run by the gateway never runs a program a folder names** (`host_git.py`). Up to 0.30.0 the backlog runner ran
  `git -C <candidate> diff --binary`, `git diff --name-status` and `git ls-files` in the folder its executor agent
  had just worked in (`maintenance/backlog_exec_runner.py`), and the promotion route
  (`POST /backlog/exec/requests/{id}/promote`) ran `git rev-parse` there and `git hash-object` in the checkout. A
  worktree's `.git` is a file inside the folder: replaced by a repository of its own with `core.fsmonitor` set (or a
  hook, a filter or textconv chosen by `.gitattributes`, a submodule with its own configuration), git ran that
  command on the host, outside any sandbox, as the gateway's user. Every git the gateway runs now goes through one
  function: the git directory is named (`--git-dir`, `--work-tree`); a folder a run could write must be a worktree
  whose git directory, back-link and repository lie outside it, or git is not run; every program-running setting is
  off on the command line (`core.fsmonitor`, hooks, `core.sshCommand`, pager, editor, askpass, credential helpers,
  every transport protocol, `--no-ext-diff --no-textconv --ignore-submodules=all`, `hash-object --no-filters`); the
  folder's `.gitattributes` are never read (git 2.40 and later); no global or system configuration, a minimal
  environment and a timeout. A test plants each configuration with a marker file that must never appear, and a test
  fails when a module starts git without that function.
- **The programs the gateway runs itself are taken by full path from folders its user cannot write**
  (`host_programs.py`): `git`, `ps`, `sysctl`, `ioreg` and `nvidia-smi` are resolved once, the system's folders first,
  and a copy whose real path lies in a folder the gateway's user can write (`/opt/homebrew/bin`, `/usr/local/bin` on most
  Macs) is refused. Up to 0.30.0 they were started by name through `PATH`, which usually lists those folders first: a
  `ps` laid there ran as the gateway on its next process listing.
