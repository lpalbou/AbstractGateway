"""The home and temporary folder of a run's sandboxed commands (`workspace_command_home`, `workspace_command_tmpdir`).

AbstractCore gives a sandboxed command the home and TMPDIR its stamp names (AbstractRuntime builds the stamp from these
two host-owned run values) and falls back to `<workspace>/.home` and `.tmp` when they are absent. A home inside the
workspace is configuration anyone can ship: a project, an archive or a copy that carries `.home/.gitconfig` supplies
the command's git aliases, pip index and shell files, and a snapshot of the workspace carries a tool's caches and
credentials. So the gateway assigns both OUTSIDE every workspace, in the plane's data folder beside `workspaces/`:

- `<plane>/sandbox/home/<key>`: the key is the workspace's own folder name for a gateway-owned workspace
  (`session-automation-<id>` for an automation, `session-<…>` for a conversation, a run's own folder), else the
  session, else the run. Derived at every start, never stored in a definition a client can revise. A seat's home
  persists with its automation and goes when the automation is archived; a conversation's goes when its workspace is
  deleted.
- `<plane>/sandbox/tmp/<id>`: one per run started by the host or admitted as an automation's occurrence (a child
  takes its parent's), removed when that run ends, and by a sweep at each start of the plane of every folder no
  running or waiting run names.

The data folder is on every run's built-in deny list and the browser's, so no file tool, route or listing reaches
`sandbox/`; the command reaches its two folders only through the stamp. AbstractRuntime refuses a value inside or
holding one of the run's workspaces, or a home folder (or a folder holding one): when the run's workspaces make the
assigned folders unusable (a workspace holding the data folder), the two values are left out, the core's fallback
applies, and `_gateway_workspace.command_folders` says why.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

HOME_KEY = "workspace_command_home"
TMPDIR_KEY = "workspace_command_tmpdir"
KEYS = (HOME_KEY, TMPDIR_KEY)
SANDBOX_DIR = "sandbox"
_FRESH_S = 600.0


def strip_client_command_folders(vars0: Dict[str, Any]) -> None:
    """A client never names a command's home or temporary folder (top level or under `_runtime`)."""
    for key in KEYS:
        vars0.pop(key, None)
    rt = vars0.get("_runtime")
    if isinstance(rt, dict) and any(k in rt for k in KEYS):
        vars0["_runtime"] = {k: v for k, v in rt.items() if k not in KEYS}


def _sandbox_root(data_dir: Any) -> Path:
    return Path(os.path.realpath(str(Path(str(data_dir)).expanduser()))) / SANDBOX_DIR


def _home_key(root: Optional[Path], *, plane: Path, session_id: Optional[str]) -> str:
    if root is not None and root.parent == plane / "workspaces":
        return root.name
    sid = str(session_id or "").strip()
    if sid:
        return "session-" + hashlib.sha256(sid.encode("utf-8")).hexdigest()[:32]
    return "run-" + uuid.uuid4().hex


def _make(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def sandbox_parent(data_dir: Any) -> Path:
    """`<plane>/sandbox`, created (0700): the parent this plane's runtime declares for command folders."""
    path = _sandbox_root(data_dir)
    _make(path)
    return path


def declare_command_folder_parent(runtime: Any, data_dir: Any) -> None:
    """Declare `<plane>/sandbox` as the runtime's one command folder parent (a run naming a folder elsewhere, another
    plane's included, is refused by the runtime)."""
    runtime.declare_command_folder_parents([str(sandbox_parent(data_dir))])


def parent_refusal(vars0: Dict[str, Any], *, data_dir: Any) -> Optional[str]:
    """The runtime's own parent rule for the two values against this plane's `<plane>/sandbox`, or None."""
    from abstractruntime.utils.workspace_paths import command_folder_parent_refusal

    parents = (str(_sandbox_root(data_dir)),)
    for key in KEYS:
        value = vars0.get(key)
        if isinstance(value, str) and value:
            why = command_folder_parent_refusal(value, key=key, parents=parents)
            if why:
                return why
    return None


def assign_command_folders(vars0: Dict[str, Any], *, data_dir: Any, session_id: Optional[str]) -> None:
    """Name the run's command home and temporary folder (see the module). Call after the run's workspace policy."""
    strip_client_command_folders(vars0)
    raw_root = vars0.get("workspace_root")
    if not (isinstance(raw_root, str) and raw_root.strip()):
        return
    plane = Path(os.path.realpath(str(Path(str(data_dir)).expanduser())))
    root = Path(os.path.realpath(str(Path(raw_root).expanduser())))
    sandbox = sandbox_parent(plane)
    home = sandbox / "home" / _home_key(root, plane=plane, session_id=session_id)
    tmp = sandbox / "tmp" / uuid.uuid4().hex
    _make(home)
    _make(tmp)
    vars0[HOME_KEY] = str(home)
    vars0[TMPDIR_KEY] = str(tmp)
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope

    try:
        WorkspaceScope.from_input_data(vars0)  # the runtime's own rules for the two values
        why = parent_refusal(vars0, data_dir=data_dir)  # and its parent rule, applied when the stamp is built
        if why:
            raise ValueError(why)
    except ValueError as exc:
        try:
            WorkspaceScope.from_input_data({k: v for k, v in vars0.items() if k not in KEYS})
        except ValueError:
            return  # the run's workspace itself is refused: its start fails on that, not on these folders
        vars0.pop(HOME_KEY, None)
        vars0.pop(TMPDIR_KEY, None)
        shutil.rmtree(tmp, ignore_errors=True)
        record = vars0.get("_gateway_workspace") if isinstance(vars0.get("_gateway_workspace"), dict) else {}
        vars0["_gateway_workspace"] = {**record, "command_folders": f"left to the sandbox's fallback: {exc}"}


def _is_ours(path: Path, kind: str) -> bool:
    return path.parent.name == kind and path.parent.parent.name == SANDBOX_DIR


def remove_run_tmp(state: Any, run_store: Any = None) -> None:
    """A run ended: the temporary folder assigned to it goes. A child that carries its parent's folder (the runtime
    hands it down) leaves it to the parent; an automation's occurrence, whose controller carries none, removes its own."""
    vars0 = getattr(state, "vars", None)
    tmp = vars0.get(TMPDIR_KEY) if isinstance(vars0, dict) else None
    if not (isinstance(tmp, str) and tmp):
        return
    parent_id = str(getattr(state, "parent_run_id", "") or "").strip()
    if parent_id and run_store is not None:
        try:
            parent = run_store.load(parent_id)
        except Exception:  # noqa: BLE001 - an unreadable parent: keep the folder for the sweep
            return
        parent_vars = getattr(parent, "vars", None) if parent is not None else None
        if isinstance(parent_vars, dict) and parent_vars.get(TMPDIR_KEY) == tmp:
            return
    path = Path(tmp)
    if _is_ours(path, "tmp") and path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)


def sweep_command_tmp(data_dir: Any, run_store: Any) -> int:
    """At a plane's start: remove every temporary folder no running or waiting run names (a fresh one, under ten
    minutes old, is kept: a run may be starting). Returns how many were removed."""
    base = _sandbox_root(data_dir) / "tmp"
    if not base.is_dir():
        return 0
    from abstractruntime.core.models import RunStatus

    in_use = set()
    for status in (RunStatus.RUNNING, RunStatus.WAITING):
        try:
            runs = run_store.list_runs(status=status, limit=1_000_000)
        except Exception:  # noqa: BLE001 - a store that cannot list: remove nothing
            return 0
        for run in runs or []:
            v = getattr(run, "vars", None)
            if isinstance(v, dict) and isinstance(v.get(TMPDIR_KEY), str):
                in_use.add(os.path.realpath(v[TMPDIR_KEY]))
    removed = 0
    for entry in base.iterdir():
        if not entry.is_dir() or entry.is_symlink() or os.path.realpath(entry) in in_use:
            continue
        try:
            if time.time() - entry.stat().st_mtime < _FRESH_S:
                continue
        except OSError:
            continue
        shutil.rmtree(entry, ignore_errors=True)
        removed += 1
    return removed


def home_of_workspace(workspace_root: Any) -> Optional[Path]:
    """The command home a gateway-owned workspace `<plane>/workspaces/<name>` has (`<plane>/sandbox/home/<name>`)."""
    if not (isinstance(workspace_root, str) and workspace_root.strip()):
        return None
    root = Path(os.path.realpath(str(Path(workspace_root).expanduser())))
    if root.parent.name != "workspaces":
        return None
    return root.parent.parent / SANDBOX_DIR / "home" / root.name


def remove_home_of_workspace(workspace_root: Any) -> bool:
    """The workspace is retired (an automation archived, a run's folder deleted): its command home goes."""
    home = home_of_workspace(workspace_root)
    if home is None or not home.is_dir() or home.is_symlink():
        return False
    shutil.rmtree(home, ignore_errors=True)
    return True
