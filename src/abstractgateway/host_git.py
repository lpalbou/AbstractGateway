"""Git run by the HOST on a folder a run, a seat or a client could have written: one function for every call.

A repository's own configuration can name programs git runs on its own: `core.fsmonitor` (run by `status`, `diff`
and others), hooks, `core.sshCommand`, a pager, an external diff, textconv and clean filters, submodules with
their own configuration. When the folder's `.git` is the run's to write (a worktree's `.git` is a file inside the
folder: replaced by a folder, its configuration is the run's), `git -C <folder> diff` runs the run's program on the
host, outside any sandbox (abstractoffice review of AbstractCore's sandbox, finding 2: `diff --binary` and
`status --porcelain` ran a folder's `core.fsmonitor`).

So the host never lets git find a repository by itself in such a folder:
- `untrusted_git_dir(work_tree, untrusted_root)`: the folder must be a worktree whose `.git` is a FILE naming a git
  directory OUTSIDE `untrusted_root` (the whole area the run could write), with git's own back-link and common
  directory outside it too; anything else is refused (`HostGitRefused`), and git is not run;
- `host_repo_git_dir(repo)`: the git directory of a repository the host owns (its own checkout);
- `run_host_git(args, git_dir=..., work_tree=...)`: git with that directory named explicitly (`--git-dir`,
  `--work-tree`), every program-running setting switched off on the command line (`core.fsmonitor`, hooks, ssh,
  pager, editor, askpass, credential helpers, every transport protocol), the folder's `.gitattributes` never read
  (`GIT_ATTR_SOURCE` = the empty tree, git 2.40 and later: no filter, textconv or diff driver is chosen by the
  folder; older git ignores it and only drivers the host's own configuration defines can be chosen), `--no-ext-diff --no-textconv
  --ignore-submodules=all` on `diff`, `--ignore-submodules=all` on `status`, `--no-filters` on `hash-object`, no
  global or system configuration (`GIT_CONFIG_GLOBAL` empty, `GIT_CONFIG_NOSYSTEM`), a minimal environment, a
  timeout, and git itself by full path from a folder the gateway's user cannot write (`host_programs`).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, List, Optional, Sequence

_DEVNULL = "NUL" if os.name == "nt" else "/dev/null"

#: Settings that make git run a program, switched off on every host call (the command line wins over every file).
SAFE_CONFIG = (
    "core.fsmonitor=false",
    "core.useBuiltinFSMonitor=false",
    f"core.hooksPath={_DEVNULL}",
    "core.sshCommand=false",
    "core.pager=cat",
    "core.editor=false",
    "core.askPass=false",
    "credential.helper=",
    "protocol.allow=never",
    "submodule.recurse=false",
    "diff.ignoreSubmodules=all",
    "status.submoduleSummary=false",
    "gpg.program=false",
)


class HostGitRefused(RuntimeError):
    """The folder's git directory is not one the host may use."""


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def host_repo_git_dir(repo: Path) -> Path:
    """The git directory of a repository the HOST owns (its own checkout): `.git` itself, or the directory its
    `.git` file names."""
    dotgit = Path(repo) / ".git"
    if dotgit.is_dir():
        return dotgit.resolve()
    if dotgit.is_file():
        return _named_git_dir(dotgit)
    raise HostGitRefused(f"{repo} is not a git repository")


def _named_git_dir(dotgit: Path) -> Path:
    text = dotgit.read_text(encoding="utf-8", errors="replace")[:4096].strip()
    if not text.startswith("gitdir:"):
        raise HostGitRefused(f"{dotgit} does not name a git directory")
    raw = text[len("gitdir:"):].strip()
    target = Path(raw)
    if not target.is_absolute():
        target = dotgit.parent / target
    return target.resolve()


def untrusted_git_dir(work_tree: Path, untrusted_root: Path) -> Path:
    """The git directory of a worktree a run could write, or `HostGitRefused`: `.git` must be a plain file (no link,
    no folder) naming a directory outside `untrusted_root`, whose back-link names this `.git` and whose common
    directory is outside `untrusted_root` too."""
    wt = Path(work_tree)
    root = Path(untrusted_root).resolve()
    dotgit = wt / ".git"
    if dotgit.is_symlink() or not dotgit.is_file():
        raise HostGitRefused(f"{wt}: .git is not a worktree's link file (a folder or a link there is the run's own configuration)")
    git_dir = _named_git_dir(dotgit)
    if _inside(git_dir, root) or not git_dir.is_dir():
        raise HostGitRefused(f"{wt}: its git directory {git_dir} is inside the folder a run could write, or missing")
    try:
        back = Path((git_dir / "gitdir").read_text(encoding="utf-8", errors="replace").strip()).resolve()
    except OSError:
        raise HostGitRefused(f"{wt}: its git directory has no back-link") from None
    if back != dotgit.resolve():
        raise HostGitRefused(f"{wt}: its git directory belongs to another worktree")
    try:
        common_raw = (git_dir / "commondir").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        raise HostGitRefused(f"{wt}: its git directory names no common directory") from None
    common = Path(common_raw)
    common = (common if common.is_absolute() else git_dir / common).resolve()
    if _inside(common, root) or not (common / "HEAD").is_file():
        raise HostGitRefused(f"{wt}: its repository {common} is inside the folder a run could write, or missing")
    return git_dir


_EMPTY_TREE = {"sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
               "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321"}


def _empty_tree(git_dir: Path) -> str:
    """The empty tree of the repository's object format: attributes are read from it (none), never from the folder."""
    common = Path(git_dir)
    try:
        raw = (common / "commondir").read_text(encoding="utf-8").strip()
        common = (Path(raw) if Path(raw).is_absolute() else common / raw).resolve()
    except OSError:
        pass
    try:
        text = (common / "config").read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        text = ""
    import re

    return _EMPTY_TREE["sha256" if re.search(r"objectformat\s*=\s*sha256", text) else "sha1"]


def _env() -> dict:
    keep = ("PATH", "HOME", "LANG", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "USERPROFILE", "TEMP", "TMP", "TMPDIR")
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": _DEVNULL,
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PAGER": "cat",
        "GIT_OPTIONAL_LOCKS": "0",
        "LC_ALL": "C",
    })
    return env


def host_git_argv(args: Sequence[str], *, git_dir: Path, work_tree: Optional[Path] = None) -> List[str]:
    from .host_programs import host_program

    argv: List[str] = [host_program("git"), "--no-pager", f"--git-dir={git_dir}"]
    if work_tree is not None:
        argv.append(f"--work-tree={work_tree}")
    for setting in SAFE_CONFIG:
        argv += ["-c", setting]
    args = [str(a) for a in args]
    if args and args[0] == "diff":
        args = ["diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", *args[1:]]
    elif args and args[0] == "status":
        args = ["status", "--ignore-submodules=all", *args[1:]]
    elif args and args[0] == "hash-object":
        args = ["hash-object", "--no-filters", *args[1:]]
    return argv + args


def run_host_git(args: Sequence[str], *, git_dir: Path, work_tree: Optional[Path] = None, timeout_s: float = 30.0,
                 stdout: Any = subprocess.PIPE, text: bool = True) -> "subprocess.CompletedProcess":
    """Run git with the git directory named and nothing in a repository able to start a program (see the module)."""
    return subprocess.run(
        host_git_argv(args, git_dir=git_dir, work_tree=work_tree),
        cwd=str(work_tree if work_tree is not None else git_dir),
        env={**_env(), "GIT_ATTR_SOURCE": _empty_tree(git_dir)},
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=subprocess.DEVNULL,
        text=text,
        timeout=float(timeout_s),
        check=False,
    )
