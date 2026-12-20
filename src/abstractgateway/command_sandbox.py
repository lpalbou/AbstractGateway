"""abstractgateway.command_sandbox -- the host side of the command sandbox (round 12, R12.1).

Every process-spawning tool (execute_command, the shell session, script runners) runs inside an
OS-level sandbox built by AbstractCore's ``abstractcore.tools.sandbox`` from the run's effective
workspace set (the gateway reaches it, like all of AbstractCore, through an AbstractRuntime facade:
``abstractruntime.integrations.abstractcore.command_sandbox_host``) —
the same flattened keys the file tools read (``run_workspace_guard.apply_workspace_policy``). The
gateway owns two HOST-level facts, set ONCE per process at boot, never per run and never from an
environment variable (DESIGN R12.1, "R12 SANDBOX SPEC — FINAL"):

- the base environment of every command: an ALLOW-LIST (``run_command_environment``): only the
  names a program needs to run at all (``COMMAND_ENV_BASE``) and those an administrator added on purpose
  (the ``command_env_allow`` runtime setting), never one of the gateway's own secrets; PATH rebuilt without
  the folders a confined command cannot read. The apps the gateway starts are the gateway's own children
  and keep their own rule (``apps_manager._scrubbed_child_env``);
- ``unsandboxed_commands_allowed``: off unless ``abstractgateway serve --unsandboxed-commands`` (or
  the split ``runner`` started with the same flag). It only matters where the host cannot sandbox a
  command (no sandbox at all, or a run whose workspace policy the host's sandbox cannot express); it
  is audited at boot (``command_sandbox_configured``) and shown on the console as a state.

``configure_at_boot`` runs at the top of ``service.start_gateway_runner`` (the serve boot thread and
the split ``abstractgateway runner`` process). ``state`` is what the console and the TUI show.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional

FLAG = "--unsandboxed-commands"
# The two workspace postures, as every surface names them.
POSTURES = {
    "allowed_only": "Deny everything, allow listed workspaces",
    "any_except_denied": "Allow everything, refuse listed workspaces",
}
# A sandbox that expresses one posture only: what it leaves out, in one sentence.
_PARTIAL_SENTENCES = {
    "linux-landlock": "Landlock cannot express \"Allow everything, refuse listed workspaces\"; install bubblewrap to sandbox those runs too.",
    "windows-restricted-token": (
        "The Windows sandbox confines the commands of runs set to \"Allow everything, refuse listed workspaces\" with read & "
        "write by default; it cannot express \"Deny everything, allow listed workspaces\" or a read-only default."
    ),
}

_LOCK = threading.Lock()
_flag: bool = False
_flag_source: Optional[str] = None
_configured: Optional[Dict[str, Any]] = None
#: The folders appended to every command's PATH, read ONCE at the boot (`command_path_extra`; empty before it).
_path_extra: "tuple[str, ...]" = ()
#: What a run confined under "Deny everything, allow listed workspaces" can do about a toolchain under /Users (HOME,
#: the user-data roots): nothing through PATH, whatever PATH says. Said by `state()` as `allowed_only_note` always,
#: and on its `line` when this gateway's own posture is that one and no folder is appended, so a surface that shows
#: the line, or a seam package whose runs carry that posture, can say it before a command fails one at a time.
ALLOWED_ONLY_TOOLCHAIN_NOTE = (
    "toolchains under /Users are not reachable by a run under \"Deny everything, allow listed workspaces\", whatever "
    "its PATH says: the run installs them into its own workspace folder (a venv made by /usr/bin/python3, `pip "
    "install` with the network allowed), or the operator provides them outside /Users (/opt/homebrew)"
)


def set_unsandboxed_commands(allowed: bool, *, source: str) -> None:
    """Record the CLI flag for this process (``serve`` / ``runner`` main, before the boot)."""
    global _flag, _flag_source
    with _LOCK:
        _flag = bool(allowed)
        _flag_source = str(source)


def _reset_for_tests() -> None:
    global _flag, _flag_source, _configured, _path_extra
    from abstractruntime.integrations.abstractcore.command_sandbox_host import reset_host_for_tests

    with _LOCK:
        _flag, _flag_source, _configured, _path_extra = False, None, None, ()
    reset_host_for_tests()


#: What a program needs to run at all, the only names a run's command inherits from the gateway (exact names, or a
#: prefix ending with `*`). Each one, and what breaks without it: PATH (no program found by name; rebuilt, see
#: `_rebuilt_path`), HOME (git, pip, npm and shells look for their files there), USER / LOGNAME (tools that name the
#: user: git, ssh, getpass), SHELL (programs that start a sub-shell), LANG and LC_* (text is read as ASCII; non-ASCII
#: names and output break), TERM (terminal programs refuse or print control codes), TZ (times in the wrong zone),
#: TMPDIR (temporary files; the sandbox sets its own private one), __CF_USER_TEXT_ENCODING (macOS: the text encoding
#: CoreFoundation programs use). On Windows: SYSTEMROOT, SYSTEMDRIVE and WINDIR (the system's own libraries; Python
#: and most programs fail at start without SYSTEMROOT), COMSPEC (the shell), PATHEXT (`git` finds git.exe), TEMP /
#: TMP (temporary files), USERPROFILE (the Windows HOME).
COMMAND_ENV_BASE = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_*", "TERM", "TZ", "TMPDIR", "__CF_USER_TEXT_ENCODING",
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE",
)
#: The gateway's own secrets, never given to a run's command even when an administrator lists them: the framework's
#: own variables (ABSTRACTGATEWAY_*, ABSTRACTCORE_*, ABSTRACT_TELEGRAM_*, ...), the agora bridge's keys, and the model
#: providers' credentials the gateway calls models with.
_SECRET_PREFIXES = ("ABSTRACT", "AGORA_API_KEY")
_SECRET_SUFFIXES = ("_API_KEY",)
_SECRET_NAMES = frozenset({"HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"})
# The folders a sandboxed command cannot read under "Deny everything, allow listed workspaces" (plus HOME): a PATH
# entry there names a program the command could never start.
_UNREADABLE_ROOTS = {
    "darwin": ("/Users", "/Volumes", "/private/var/root", "/private/tmp", "/private/var/folders"),
    "linux": ("/home", "/root", "/mnt", "/media", "/srv", "/run/user"),
}


def _windows() -> bool:
    return os.name == "nt"


def _norm(name: str) -> str:
    return name.upper() if _windows() else name


def is_gateway_secret_name(name: str) -> bool:
    """True for a variable that is one of the gateway's own secrets (never handed to a run's command)."""
    up = str(name).upper()
    return up.startswith(_SECRET_PREFIXES) or up.endswith(_SECRET_SUFFIXES) or up in _SECRET_NAMES


def check_command_env_entry(entry: Any) -> str:
    """One administrator entry of `command_env_allow`: an exact variable name, or a prefix ending with `*`; refused
    (ValueError with a sentence) when it is malformed or would admit one of the gateway's own secrets."""
    import re

    text = str(entry or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\*?", text):
        raise ValueError(f"{entry!r} is not a variable name (letters, digits and _, optionally ending with * for a prefix)")
    if text.endswith("*"):
        prefix = text[:-1].upper()
        if any(p.startswith(prefix) or prefix.startswith(p) for p in _SECRET_PREFIXES):
            raise ValueError(f"{text!r} would admit the gateway's own secrets ({', '.join(p + '*' for p in _SECRET_PREFIXES)})")
    elif is_gateway_secret_name(text):
        raise ValueError(f"{text!r} is one of the gateway's own secrets (the framework's variables, the agora keys, the "
                         "model providers' *_API_KEY and Hugging Face tokens): a command never receives it")
    return text


def _matches(name: str, entries: Any) -> bool:
    n = _norm(name)
    for e in entries:
        e = _norm(str(e))
        if (e.endswith("*") and n.startswith(e[:-1])) or n == e:
            return True
    return False


def _matches_exactly(name: str, entries: Any) -> bool:
    n = _norm(name)
    return any(_norm(str(e)) == n for e in entries if not str(e).endswith("*"))


_SECRET_WORDS = ("PASSWORD", "PASSWD", "SECRET", "TOKEN", "CREDENTIAL", "PASSPHRASE", "PRIVATE")


def looks_like_a_secret(name: str, value: str = "") -> bool:
    """A name a PREFIX entry never admits (only an exact entry does): one CONTAINING `PASSWORD`, `PASSWD`, `SECRET`,
    `TOKEN`, `CREDENTIAL`, `PASSPHRASE` or `PRIVATE` anywhere (`PGPASSWORD` too), or ending in `KEY` or `PAT`, in any
    case; or a value that is a URL carrying a password (`scheme://user:pass@host`)."""
    import re

    up = str(name).upper()
    if any(word in up for word in _SECRET_WORDS) or up.endswith(("KEY", "PAT")):
        return True
    return bool(re.search(r"[A-Za-z][A-Za-z0-9+.-]*://[^/@\s:]*:[^/@\s]+@", str(value or "")))


def confined_unreadable(entry: str, *, home: Optional[str]) -> bool:
    """True for a folder a confined command cannot read under "Deny everything, allow listed workspaces": one under
    `_UNREADABLE_ROOTS` of this platform (user data, mounted volumes, shared temp) or under `home` (the gateway's HOME,
    USERPROFILE on Windows). Compared by real path."""
    import sys

    roots = list(_UNREADABLE_ROOTS.get("darwin" if sys.platform == "darwin" else "linux" if sys.platform.startswith("linux") else "", ()))
    if home:
        roots.append(home)
    real_roots = [os.path.realpath(r) for r in roots if r]
    real = os.path.realpath(entry)
    return any(real == r or real.startswith(r.rstrip(os.sep) + os.sep) for r in real_roots)


def _rebuilt_path(path: str, source: Dict[str, str]) -> str:
    """PATH without the folders a confined command cannot read (user data, mounted volumes, shared temp, HOME)."""
    home = source.get("USERPROFILE" if _windows() else "HOME")
    return os.pathsep.join(e for e in path.split(os.pathsep) if e and not confined_unreadable(e, home=home))


def _appended_path(path: str, path_extra: Any) -> str:
    """`path` with each folder of `path_extra` appended, in the administrator's order, once (a folder already on the
    PATH, by text or by real path, is not repeated)."""
    entries = [e for e in str(path).split(os.pathsep) if e]
    for folder in path_extra:
        text = str(folder)
        if not text or text in entries or os.path.realpath(text) in {os.path.realpath(e) for e in entries}:
            continue
        entries.append(text)
    return os.pathsep.join(entries)


def run_command_environment(source: Optional[Dict[str, str]] = None, *, extra: Any = (), path_extra: Any = ()) -> Dict[str, str]:
    """THE environment a run's command starts from (every process-spawning tool of a run: the command tool, the shell
    session, local helpers, execute_python): only `COMMAND_ENV_BASE` and the names an administrator added
    (`extra`, the `command_env_allow` setting), never one of the gateway's own secrets. PATH is rebuilt without the
    folders a confined command cannot read, unless the administrator listed `PATH` itself (then it is kept as is);
    then the folders the administrator appended (`path_extra`, the `command_path_extra` setting: a toolchain
    installed under a home folder, as node through nvm) are added at its end, in that order, once each."""
    env = dict(os.environ if source is None else source)
    extra = tuple(str(e) for e in (extra or ()))
    appended = [str(p) for p in (path_extra or ()) if str(p)]
    out: Dict[str, str] = {}
    for name, value in env.items():
        if is_gateway_secret_name(name):
            continue
        if _matches(name, COMMAND_ENV_BASE):
            out[name] = value
        elif _matches_exactly(name, extra):
            out[name] = value  # named exactly by the administrator: an explicit grant
        elif _matches(name, extra) and not looks_like_a_secret(name, value):
            out[name] = value  # through a prefix: never a name or value that looks like a secret
    for name in list(out):
        if _norm(name) == "PATH":
            if not any(_norm(e) == "PATH" for e in extra):
                out[name] = _rebuilt_path(out[name], env)
            if appended:
                out[name] = _appended_path(out[name], appended)
    if appended and not any(_norm(n) == "PATH" for n in out):
        out["PATH"] = _appended_path("", appended)  # a gateway started with no PATH at all: the toolchain alone
    return out


def path_extra_at_boot() -> "tuple[str, ...]":
    """The `command_path_extra` folders as read at this process's boot (`configure_at_boot`; real paths, the
    administrator's order): the ones on every command's PATH, and the only folders an office occurrence may mount
    read-only (`seam_api.workspace_outside_assigned_root`). Empty before the boot, and frozen after it, like the
    environment itself: a setting written since applies from the next start."""
    with _LOCK:
        return tuple(_path_extra)


def _configured_environment() -> "tuple[Dict[str, str], list[str]]":
    """The base environment of every run's command as configured now, and the folders appended to its PATH
    (`run_command_environment` with the administrator's `command_env_allow` and `command_path_extra`)."""
    from .runtime_config import resolve_command_env_allow, resolve_command_path_extra
    from .users import gateway_data_dir_from_env

    data_dir = gateway_data_dir_from_env()
    path_extra = resolve_command_path_extra(data_dir)
    return run_command_environment(extra=resolve_command_env_allow(data_dir), path_extra=path_extra), path_extra


def scrubbed_environment() -> Dict[str, str]:
    """The base environment of every run's command, as configured now (`run_command_environment` with the
    administrator's `command_env_allow` and `command_path_extra`)."""
    return _configured_environment()[0]


def _audit(entry: Dict[str, Any]) -> None:
    try:
        from .security.gateway_security import _AUDIT_LOCK, _audit_data_dir_from_env, _audit_log_enabled

        if not _audit_log_enabled(default=True):
            return
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        with _AUDIT_LOCK:
            path = (_audit_data_dir_from_env() / "audit_log.jsonl").resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "ab") as fh:
                fh.write(line.encode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001 - auditing never breaks the boot
        return


def configure_at_boot() -> Dict[str, Any]:
    """Configure the core's host policy once for this process and audit it. A second call is a
    no-op that returns the first record with ``first: false`` (the env is frozen at the first boot
    of the process)."""
    global _configured, _path_extra
    from abstractruntime.integrations.abstractcore.command_sandbox_host import configure_host

    with _LOCK:
        if _configured is not None:
            return {**_configured, "first": False}
        env, path_extra = _configured_environment()
        configure_host(env=env, unsandboxed_commands_allowed=_flag)
        _path_extra = tuple(path_extra)  # read once, here: the setting applies from the next start
        st = _state_locked()
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": "command_sandbox_configured",
            "actor": "system:" + (_flag_source or "serve"),
            "source": _flag_source or "default",
            "kind": st["kind"],
            "state": st["state"],
            "line": st["line"],
            "unsandboxed_commands_allowed": _flag,
            "env_keys": len(env),
            "path_extra": list(path_extra),
        }
        _configured = record
    _audit(record)
    return {**record, "first": True}


def _kinds() -> Dict[str, str]:
    from abstractruntime.integrations.abstractcore.command_sandbox_host import host_sandbox_kind

    return {"allowed_only": host_sandbox_kind("allowed_only"), "any_except_denied": host_sandbox_kind("any_except_denied")}


def network_gate() -> Dict[str, str]:
    """For each posture, the kind that can deny a run's commands the network on this host (a run whose
    `_runtime.command_network` is "none", or "loopback": this host's loopback addresses only, AbstractCore's third
    mode), else "none": such a run's commands are then refused."""
    from abstractruntime.integrations.abstractcore.command_sandbox_host import host_network_gate

    return {"allowed_only": host_network_gate("allowed_only"), "any_except_denied": host_network_gate("any_except_denied")}


def _state_locked() -> Dict[str, Any]:
    from abstractruntime.integrations.abstractcore.command_sandbox_host import KIND_LABELS, KIND_NONE, host_policy

    kinds = _kinds()
    policy = host_policy()
    allowed = bool(policy.get("configured") and policy.get("unsandboxed_commands_allowed")) if policy.get("configured") else _flag
    k_allow, k_any = kinds["allowed_only"], kinds["any_except_denied"]
    if k_allow != KIND_NONE and k_any != KIND_NONE:
        state, kind = "sandboxed", k_any
        line = f"Commands sandboxed: {KIND_LABELS[kind]}"
        sentence = "Every command a run starts is confined by the operating system to that run's workspaces."
    elif k_allow != KIND_NONE or k_any != KIND_NONE:
        # One posture only: Landlock without bubblewrap expresses the allow-list, the Windows
        # sandbox the refuse-list.
        state, kind = "partial", (k_allow if k_allow != KIND_NONE else k_any)
        line = f"Commands sandboxed: {KIND_LABELS[kind]} {_one_posture(k_allow != KIND_NONE, allowed)}"
        sentence = _PARTIAL_SENTENCES.get(kind) or f"{KIND_LABELS[kind]} sandboxes the runs of one workspace posture only."
    elif allowed:
        state, kind = "unsandboxed", KIND_NONE
        line = "Unsandboxed commands allowed (flag)"
        sentence = (
            "This host has no command sandbox and the gateway was started with --unsandboxed-commands: commands run "
            "with the gateway's own file access (their environment is still scrubbed)."
        )
    else:
        state, kind = "refused", KIND_NONE
        line = "Commands refused: no sandbox on this host"
        sentence = (
            "Commands are refused because this host has no command sandbox (macOS sandbox-exec, Linux bubblewrap or "
            "Landlock, a Windows restricted token); restart the gateway with --unsandboxed-commands to allow them unsandboxed."
        )
    if kind == "windows-restricted-token":
        sentence += _unprotected_clause()
    if _path_extra:  # the folders appended to every command's PATH at this boot (`command_path_extra`)
        line += " · tools: " + ", ".join(_path_extra)
    elif _gateway_posture() == "allowed_only":
        line += " · " + ALLOWED_ONLY_TOOLCHAIN_NOTE
    return {
        "state": state,
        "kind": kind,
        "kinds": kinds,
        "line": line,
        "sentence": sentence,
        "unsandboxed_commands_allowed": allowed,
        "configured": bool(policy.get("configured")),
        "flag": FLAG,
        # A run whose commands get no network (`_runtime.command_network: "none"`): who can deny it here.
        "network_gate": network_gate(),
        # The folders appended to a command's PATH after the rebuild, as read at this boot (`command_path_extra`).
        "path_extra": list(_path_extra),
        # What a run under "Deny everything, allow listed workspaces" can do about a toolchain under /Users.
        "allowed_only_note": ALLOWED_ONLY_TOOLCHAIN_NOTE,
    }


def _gateway_posture() -> str:
    """This gateway's own stored workspace posture (`allowed_only` | `any_except_denied`; the default when nothing
    is stored). A run may carry another posture in its own layer (an account's, a seam package's)."""
    from .runtime_config import _read_store
    from .users import gateway_data_dir_from_env
    from .workspace_policy import _stored_gateway

    return str(_stored_gateway(_read_store(gateway_data_dir_from_env()))["posture"])


def _unprotected_clause() -> str:
    """" Not protected: <each drive's sentence>." for the drives the Windows sandbox cannot protect
    (no permissions, as exFAT, or a network share), from AbstractCore through the runtime facade;
    "" when there are none or the runtime/Core in use does not report them."""
    try:
        from abstractruntime.integrations.abstractcore.command_sandbox_host import host_unprotected_volumes
    except ImportError:
        return ""
    try:
        drives = host_unprotected_volumes()
    except Exception:  # noqa: BLE001 - a probe failure never breaks the state surfaces
        return ""
    if not drives:
        return ""
    return " Not protected: " + "; ".join(why for _drive, why in sorted(drives.items())) + "."


def _one_posture(allow_list: bool, allowed: bool) -> str:
    """"(<the posture this host sandboxes>); otherwise <what happens to the other runs>"."""
    otherwise = "unsandboxed commands allowed (flag)" if allowed else "commands refused"
    return f"({POSTURES['allowed_only' if allow_list else 'any_except_denied']}); otherwise {otherwise}"


def state() -> Dict[str, Any]:
    """The host's command-sandbox state for the console Security/Tools surfaces and the TUI:
    ``{state: sandboxed|partial|unsandboxed|refused, kind, line, sentence, unsandboxed_commands_allowed,
    configured, flag, network_gate: {posture: kind | "none"}, path_extra: [folder, ...]}`` — ``line`` is shown
    verbatim (with " · tools: <folders>" when `command_path_extra` is set), ``sentence`` is its tooltip."""
    with _LOCK:
        return _state_locked()


SANDBOXED_SENTENCE = "Sandboxed to this run's workspaces"


def process_tools() -> frozenset:
    """The process-spawning tools: the runtime's own list (the tools it stamps with the run's
    sandbox), never a second list kept here."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import SANDBOXED_TOOL_NAMES

    return frozenset(SANDBOXED_TOOL_NAMES)


def tool_sandbox_fields(tool_name: str) -> Optional[Dict[str, Any]]:
    """``{sandboxed, sandbox}`` for a process-spawning tool (the Tools inventory marks them so the
    tool cards can show the state), None for any other tool."""
    if tool_name not in process_tools():
        return None
    st = state()
    if st["state"] == "sandboxed":
        return {"sandboxed": True, "sandbox": SANDBOXED_SENTENCE}
    if st["state"] == "partial":
        allow_list = st["kinds"]["allowed_only"] == st["kind"]
        return {"sandboxed": True, "sandbox": f"{SANDBOXED_SENTENCE} {_one_posture(allow_list, st['unsandboxed_commands_allowed'])}"}
    if st["state"] == "unsandboxed":
        return {"sandboxed": False, "sandbox": "Not sandboxed: unsandboxed commands allowed (flag)"}
    return {"sandboxed": False, "sandbox": "Refused: no command sandbox on this host"}
