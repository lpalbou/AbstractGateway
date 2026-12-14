"""The programs the HOST itself runs, by full path, never from a folder a user (or a run) can write.

The gateway starts system programs by name (`git`, `ps`, `sysctl`, `ioreg`, ...). Resolved through `PATH`, a name
finds the first match, and `PATH` usually lists `/opt/homebrew/bin` or `/usr/local/bin` first: folders the
gateway's own user can write (and, under "Allow everything, read and write", a run). A `ps` laid there would run as
the gateway on its next process listing. So each name is resolved once to a full path, searching the system's own
folders first, and a match whose real path lies in a folder the gateway's user can write is refused
(`HostProgramRefused`).
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Dict, List

_SYSTEM_DIRS_POSIX = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
_lock = threading.Lock()
_cache: Dict[str, str] = {}


class HostProgramRefused(OSError):
    """No copy of the program the host may run (none, or only in folders the gateway's user can write)."""


def _user_writable(path: str) -> bool:
    try:
        return os.access(path, os.W_OK)
    except OSError:
        return True


def _candidates(name: str) -> List[str]:
    dirs: List[str] = list(_SYSTEM_DIRS_POSIX) if os.name != "nt" else []
    for d in str(os.environ.get("PATH", "")).split(os.pathsep):
        if d and os.path.isabs(d) and d not in dirs:
            dirs.append(d)
    exts = [""] if os.name != "nt" else [e.lower() for e in str(os.environ.get("PATHEXT", ".EXE;.CMD;.BAT")).split(";") if e]
    out: List[str] = []
    for d in dirs:
        for ext in exts:
            p = os.path.join(d, name + ext)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                out.append(p)
    return out


def host_program(name: str) -> str:
    """The full path of `name` the host may run (cached), or HostProgramRefused naming why."""
    with _lock:
        hit = _cache.get(name)
    if hit:
        return hit
    refused: List[str] = []
    as_root = os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0
    for path in _candidates(name):
        real = os.path.realpath(path)
        if as_root:
            # root can write every folder: only the system's own folders are trusted then
            if os.path.dirname(path) not in _SYSTEM_DIRS_POSIX:
                refused.append(real)
                continue
        elif os.name != "nt" and (_user_writable(os.path.dirname(real)) or _user_writable(real)
                                  or _user_writable(os.path.dirname(path))):
            refused.append(real)
            continue
        with _lock:
            _cache[name] = path
        return path
    if refused:
        raise HostProgramRefused(f"{name}: only found in folders the gateway's user can write ({', '.join(refused)}); "
                                 "install it where only the system writes (for example /usr/bin)")
    raise HostProgramRefused(f"{name} is not installed")


def writable_program_folders() -> List[str]:
    """The folders of the gateway's PATH its user can write, plus the user site and the user scripts folder
    (whether or not they exist yet): a run never writes there (run_workspace_guard.apply_install_protection)."""
    import site

    home = os.path.realpath(os.path.expanduser("~"))
    out: List[str] = []
    for d in str(os.environ.get("PATH", "")).split(os.pathsep):
        if not d or not os.path.isabs(d) or not os.path.isdir(d):
            continue
        real = os.path.realpath(d)
        # never "/" nor a folder holding the home (that would make every workspace read-only)
        if real == os.sep or real == home or home.startswith(real.rstrip(os.sep) + os.sep):
            continue
        if _user_writable(real) and real not in out:
            out.append(real)
    try:
        user_site = site.getusersitepackages()
        if user_site:
            out.append(os.path.realpath(user_site))
    except AttributeError:
        pass
    user_base = getattr(site, "USER_BASE", None)
    if user_base:
        out.append(os.path.realpath(os.path.join(user_base, "Scripts" if sys.platform == "win32" else "bin")))
    return list(dict.fromkeys(out))


def _reset_for_tests() -> None:
    with _lock:
        _cache.clear()
