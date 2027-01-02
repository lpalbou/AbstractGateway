from __future__ import annotations

import argparse
import contextlib
import logging
import os
import signal
import threading
import time
import warnings
import json
import sys
import urllib.parse
import copy
from pathlib import Path
from typing import Any, Optional


def _stderr(line: str) -> None:
    print(str(line), file=sys.stderr)


_FLOWS_FOLDER_HELP = (
    "The workflow folder (.flow bundles) to serve, optional. Default: the folder this data dir remembers from its "
    "last start, else the bundles folder next to the running code. The folder used is remembered for the next start."
)


def _migrate_legacy_core_config_store() -> None:
    """Retire `<data_dir>/config/abstractcore.json` into the AbstractCore store.

    Startup is the only moment at which this can happen before a reader sees
    the divergence, so it runs here rather than lazily on first access. Every
    outcome is reported on stderr, including "nothing to do" being silent.
    """

    try:
        from .core_config_migration import (
            format_migration_report,
            migrate_legacy_gateway_stores,
        )

        report = migrate_legacy_gateway_stores()
        for line in format_migration_report(report):
            _stderr(line)
    except Exception as exc:  # pragma: no cover - a migration must not block boot
        _stderr(f"[WARN] legacy AbstractCore config migration skipped: {exc}")


def _resolve_default_console_level() -> int:
    """Return Gateway's default console log level (ERROR-only by default)."""
    level_map: dict[str, int] = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
        "NONE": logging.CRITICAL + 10,
    }
    for key in ("ABSTRACTGATEWAY_CONSOLE_LOG_LEVEL", "ABSTRACTGATEWAY_LOG_LEVEL", "LOG_LEVEL"):
        lvl = str(os.getenv(key) or "").strip().upper()
        if lvl:
            return level_map.get(lvl, logging.ERROR)
    return logging.ERROR


def _pending_exit_code() -> int:
    """The exit code of the exception propagating through a `finally` (0 when
    none): a SystemExit keeps its code (uvicorn's STARTUP_FAILURE = 3 for a port
    in use), any other exception is 1. The straggler belt exits with it, so a
    supervisor (systemd `Restart=on-failure`) sees a failure as a failure."""
    exc = sys.exc_info()[1]
    if exc is None:
        return 0
    if isinstance(exc, SystemExit):
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 1
    if isinstance(exc, KeyboardInterrupt):
        return 0
    return 1


def _exit_now_if_nondaemon_stragglers(exit_code: int = 0) -> None:
    """Exit the process hard when non-daemon threads survive shutdown.

    Lifespan shutdown has already run by the time this is called, so every
    durable store is closed/flushed; a surviving non-daemon thread only
    proves some subsystem forgot to stop it (or marked it non-daemon by
    accident). Without this belt the interpreter joins those threads at
    exit FOREVER and the operator's TERM becomes a SIGKILL. We log names +
    full stacks (the forensics the root fix needs), then _exit(exit_code):
    the shutdown itself completed, but a gateway that failed (a port in use)
    must not exit 0 — systemd's Restart=on-failure would then never retry
    (OVH 2026-10-28: the unit gave up at 17:52 and an unsupervised gateway
    held the port until the host went down).
    """
    try:
        stragglers = [
            t
            for t in threading.enumerate()
            if t is not threading.main_thread() and t.is_alive() and not t.daemon
        ]
        if not stragglers:
            return
        names = ", ".join(sorted(t.name for t in stragglers))
        print(
            f"[WARN] shutdown complete but {len(stragglers)} non-daemon thread(s) survived: {names} — "
            "dumping stacks and exiting hard (file the named thread as a stop-path bug)",
            file=sys.stderr,
            flush=True,
        )
        try:
            import faulthandler

            faulthandler.dump_traceback(file=sys.stderr)
        except Exception:
            pass
    except Exception:
        pass
    os._exit(int(exit_code))


def _uvicorn_log_level(console_level: int) -> str:
    if console_level <= logging.DEBUG:
        return "debug"
    if console_level <= logging.INFO:
        return "info"
    if console_level <= logging.WARNING:
        return "warning"
    if console_level <= logging.ERROR:
        return "error"
    return "critical"


def _configure_console_logging(level: int) -> None:
    """Best-effort console logging config aligned with Gateway's default format."""
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    datefmt = "%H:%M:%S"
    formatter = logging.Formatter(fmt, datefmt=datefmt)
    root = logging.getLogger()
    if root.handlers:
        for h in list(root.handlers):
            try:
                h.setFormatter(formatter)
            except Exception:
                continue
        try:
            root.setLevel(int(level))
        except Exception:
            pass
        return
    logging.basicConfig(level=int(level), format=fmt, datefmt=datefmt)
    # `basicConfig` created handlers; set our preferred formatter.
    for h in list(logging.getLogger().handlers):
        try:
            h.setFormatter(formatter)
        except Exception:
            continue


def _build_uvicorn_log_config(*, uvicorn, silence_gpu_metrics_access_log: bool) -> dict:
    """Return a uvicorn log_config dict aligned with Gateway-style formatting.

    Note: access logs must use uvicorn's AccessFormatter so fields like client_addr/request_line/status_code
    are derived correctly from the positional args tuple.
    """
    try:
        base = getattr(getattr(uvicorn, "config", None), "LOGGING_CONFIG", None)
        if not isinstance(base, dict):
            return {}
        log_config = copy.deepcopy(base)
    except Exception:
        return {}

    datefmt = "%H:%M:%S"
    default_fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    access_fmt = '%(asctime)s [%(levelname)s] %(name)s: %(client_addr)s - "%(request_line)s" %(status_code)s'

    fmts = log_config.setdefault("formatters", {})

    fmts["default"] = {"()": "uvicorn.logging.DefaultFormatter", "fmt": default_fmt, "datefmt": datefmt}
    fmts["access"] = {"()": "uvicorn.logging.AccessFormatter", "fmt": access_fmt, "datefmt": datefmt}

    if silence_gpu_metrics_access_log:
        log_config.setdefault("filters", {})["suppress_gpu_metrics"] = {
            "()": "abstractgateway.cli._UvicornAccessLogFilter"
        }
        access_handler = log_config.setdefault("handlers", {}).setdefault("access", {})
        filters = access_handler.get("filters")
        if isinstance(filters, list):
            if "suppress_gpu_metrics" not in filters:
                filters.append("suppress_gpu_metrics")
        else:
            access_handler["filters"] = ["suppress_gpu_metrics"]

    return log_config


def _stderr_is_a_service_log() -> bool:
    """stderr is captured by a service manager's log.

    systemd: JOURNAL_STREAM names the journal stream's `device:inode`, and it counts only when
    fd 2 IS that stream. A child of a unit inherits the variable with its stderr piped elsewhere
    (a CI runner's job, a shell started from a unit), and its stderr is a terminal or a pipe.
    INVOCATION_ID is set for every process of a unit, so it is not read. launchd: XPC_SERVICE_NAME
    names an agent (not "0", the value a Terminal session has, nor an `application.` app)."""
    stream = str(os.environ.get("JOURNAL_STREAM") or "").strip()
    if stream:
        try:
            dev, ino = (int(x) for x in stream.split(":", 1))
            st = os.fstat(2)
            if (st.st_dev, st.st_ino) == (dev, ino):
                return True
        except (ValueError, OSError):
            pass
    xpc = str(os.environ.get("XPC_SERVICE_NAME") or "").strip()
    return bool(xpc) and xpc != "0" and not xpc.startswith("application.")


def _is_loopback_host(host: str) -> bool:
    h = str(host or "").strip().lower()
    return h in {"127.0.0.1", "::1", "localhost"}


def _is_public_bind_host(host: str) -> bool:
    h = str(host or "").strip().lower()
    return h in {"0.0.0.0", "::"}


def _env_truthy(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return bool(default)
    return str(raw).strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_falsey(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return bool(default)
    return str(raw).strip().lower() in {"0", "false", "no", "n", "off"}


def _maybe_bootstrap_user_auth_admin(*, host: str, port: int | None = None, print_token: bool | None = None) -> None:
    """Ensure `default/admin` exists and say how to get in.

    The admin token is printed on a loopback bind (the single-machine default),
    so a first launch shows the credential the browser apps ask for. It is
    hidden on a non-loopback bind, where stderr usually lands in shared logs.
    `serve --print-token` / `--no-print-token` override that default;
    `print_token=None` means "not given on the command line". On a loopback
    bind whose first run is not done yet, a one-time claim link (10 min,
    single use) is printed as well."""
    if _env_falsey("ABSTRACTGATEWAY_BOOTSTRAP_ADMIN") or _env_falsey("ABSTRACTGATEWAY_AUTO_BOOTSTRAP_ADMIN"):
        _stderr("Gateway user auth: enabled; admin auto-bootstrap disabled by env.")
        return

    from .config_cli import ensure_bootstrap_admin_user

    token_file = os.getenv("ABSTRACTGATEWAY_BOOTSTRAP_ADMIN_TOKEN_FILE") or None
    payload = ensure_bootstrap_admin_user(token_file=token_file)
    user = payload.get("user") if isinstance(payload.get("user"), dict) else {}
    tenant_id = str(user.get("tenant_id") or "default")
    user_id = str(user.get("user_id") or "admin")
    runtime_id = str(user.get("runtime_id") or user_id)
    token_path = str(payload.get("token_file") or "")
    token = str(payload.get("token") or "").strip()
    if print_token is None:
        # Legacy alias kept for existing service configs; the flag is the documented switch.
        # On a loopback bind the token is printed for the person at the
        # terminal — never into a service log (systemd's journal keeps it:
        # OVH 2026-10-29 found the admin token in `journalctl`).
        print_token = _env_truthy("ABSTRACTGATEWAY_BOOTSTRAP_PRINT_TOKEN") or (
            _is_loopback_host(host) and not _stderr_is_a_service_log()
        )
    can_print_raw_token = bool(token) and bool(print_token)

    _stderr("Gateway user auth: enabled.")
    _stderr(f"Gateway admin user: {tenant_id}/{user_id} (runtime: {runtime_id})")
    if token_path:
        _stderr(f"Gateway admin token file: {token_path}")
    if can_print_raw_token:
        _stderr(f"Gateway admin token: {token}")
    elif token_path:
        _stderr(f"Gateway admin token: in {token_path} (0600; not printed; `serve --print-token` prints it)")
    else:
        _stderr("Gateway admin token: unavailable; run `abstractgateway-config bootstrap-admin --rotate-token --print-token`.")

    if port is None:
        return
    try:
        from .first_run import browser_base_url, claim_url, first_run_state, mint_claim
        from .users import gateway_data_dir_from_env

        data_dir = gateway_data_dir_from_env()
        base = browser_base_url(host, int(port))
        if first_run_state(data_dir).get("completed"):
            _stderr(f"Console: {base}/console  (one-time sign-in link: `abstractgateway claim`)")
            return
        if not (_is_loopback_host(host) or _is_public_bind_host(host)):
            # Bound to one specific non-loopback address: a claim link needs a
            # loopback peer, which that bind cannot serve.
            _stderr(f"Console: {base}/console  (sign in with the admin token file above)")
            return
        from .first_run import onboarding_unclaimed

        if onboarding_unclaimed(data_dir) is not None:
            # A new gateway: its admin password is chosen first, and no sign-in link is minted
            # (one would close onboarding without a password). The setup code stays out of this
            # output, which often lands in a service log.
            _stderr(f"First run: this gateway is new. Run `abstractgateway claim --open` to choose the admin password in the console ({base}/console).")
            _stderr("           From another machine, the console asks for the setup code too: `abstractgateway claim --code`.")
            return
        minted = mint_claim(data_dir=data_dir, tenant_id=tenant_id, user_id=user_id, created_by="serve")
        _stderr(f"First run: open {claim_url(base, minted['code'])}")
        _stderr("           (one-time link, valid 10 minutes, works from this machine only; "
                "a fresh one: `abstractgateway claim --open`)")
    except Exception as exc:  # noqa: BLE001 - the link is a convenience; never block boot
        _stderr(f"[WARN] could not mint a first-run link ({exc}); run `abstractgateway claim`.")


def _is_weak_token(token: str) -> bool:
    t = str(token or "").strip()
    if not t:
        return True
    if t.lower() in {"dev-token", "devtoken", "token", "changeme", "password", "admin", "god", "zeus", "root", "superuser"}:
        return True
    # Heuristic: short shared secrets are easy to brute-force / leak.
    return len(t) < 15


def _looks_like_public_origin_pattern(pattern: str) -> bool:
    p = str(pattern or "").strip().lower()
    if not p:
        return False
    if p == "*":
        return True
    if "ngrok" in p and "*" in p:
        return True
    if "localhost" in p or "127.0.0.1" in p or "::1" in p:
        return False
    # Any wildcard on a non-loopback origin is risky.
    return "*" in p


class _UvicornAccessLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:  # pragma: no cover
        # Silence the extremely high-frequency GPU metrics polling logs (200 OK only).
        # Keep non-200 logs as a security/ops signal.
        try:
            args = record.args
            # Uvicorn access logs pass args as:
            #   (client_addr, method, full_path, http_version, status_code)
            if isinstance(args, tuple) and len(args) >= 5:
                full_path = str(args[2] or "")
                status_code = args[4]
                if "/api/gateway/host/metrics/" in full_path or "/api/gateway/host/runner" in full_path:
                    try:
                        if int(status_code) == 200:
                            return False
                    except Exception:
                        pass
        except Exception:
            pass

        try:
            msg = record.getMessage()
        except Exception:
            return True

        if ("/api/gateway/host/metrics/" in msg or "/api/gateway/host/runner" in msg) and msg.rstrip().endswith(" 200"):
            return False
        return True


def _run_data_command(args: Any) -> None:
    """`abstractgateway data list|purge` — CLI parity with the console's
    Data & Caches view (c1580 1c). Same facade, same verbatim refusals."""
    import json as _json

    from .data_homes import list_homes_with_sizes, purge_home, register_gateway_data_homes

    if args.data_cmd == "list":
        data_dir = Path(args.data_dir).expanduser() if getattr(args, "data_dir", None) else _default_data_dir()
        try:
            register_gateway_data_homes(data_dir)
        except Exception as e:  # noqa: BLE001
            print(f"#FALLBACK registration pass failed: {e}")
        rows, warnings = list_homes_with_sizes()
        for w in warnings:
            print(w)
        if not rows:
            print("no registered data homes")
            return
        for r in rows:
            size = r.get("size_bytes")
            # size_bytes=None ⇔ the path no longer exists (stale row) — say
            # so, never a "?" (operator honesty rule 2026-08-19).
            size_h = f"{size/1e6:,.1f} MB" if isinstance(size, (int, float)) else "missing"
            safe = "purgeable" if r.get("safe_to_purge") else "PROTECTED"
            print(f"{r.get('name')}  [{r.get('kind')}] {size_h}  {safe}  owner={r.get('owner')}  {r.get('path')}")
        return

    if args.data_cmd == "purge":
        if not args.dry_run and not args.yes:
            print("A real purge requires --yes (or use --dry-run to see the accounting first).")
            raise SystemExit(2)
        try:
            accounting = purge_home(str(args.name), dry_run=bool(args.dry_run))
        except Exception as e:  # noqa: BLE001 - registry refusals print verbatim
            print(str(e))
            raise SystemExit(1)
        print(_json.dumps(accounting, indent=2, ensure_ascii=False))
        return


def _default_data_dir() -> Path:
    from .users import gateway_data_dir_from_env

    return gateway_data_dir_from_env()


def _reserve_gguf_metal() -> None:
    """Reserve GPU offload for GGUF models before anything imports torch.

    Measured 2026-08-07: every GGUF model served by this gateway ran entirely on
    CPU — ~31 tokens/sec against ~1900 for the same box on the GPU, a 60x
    slowdown, with GPU utilisation at 0%. Cause: llama.cpp only takes the GPU
    when it is loaded before PyTorch, and the memory store's embedder imports
    PyTorch during boot. By the time a model is requested it is already too late,
    every time. Not a race — it happened on every single run.

    This must stay the FIRST thing `main` does. Anything that imports torch
    above this line silently restores the 60x slowdown.

    Logged, never fatal: a False return means GGUF will be slow, which the
    operator deserves to see, but it is not a reason to refuse to start.
    """
    try:
        import importlib.util
        import platform

        # Metal offload exists only on Apple silicon, and only for an installed
        # llama-cpp-python. Anywhere else AbstractCore's reservation is a no-op
        # that answers False, and the warning below would blame PyTorch on
        # every light install and every Linux host.
        if platform.system().lower() != "darwin" or platform.machine().lower() != "arm64":
            return
        if importlib.util.find_spec("llama_cpp") is None:
            return

        import abstractcore

        reserve = getattr(abstractcore, "enable_gguf_metal", None)
        if reserve is None:
            return  # older abstractcore; nothing to reserve
        if reserve():
            logging.getLogger(__name__).debug("GGUF GPU offload reserved")
        else:
            # `logger.warning` ALONE IS INVISIBLE HERE, twice over: abstractcore
            # sets the root logger to ERROR on import, and `main()` has already
            # called `_configure_console_logging(_resolve_default_console_level())`
            # — default ERROR — on the line above. So the first version of this
            # branch reproduced the exact bug it was written to report: silent
            # CPU-only GGUF, roughly 60x slower, with nothing on the console.
            # `warnings.warn` is on by default and is what actually reaches the
            # operator.
            msg = (
                "GGUF GPU offload could NOT be reserved: GGUF models served by "
                "this gateway will run on CPU (roughly 60x slower — measured "
                "~31 tok/s against ~1900). Cause: PyTorch was imported before "
                "this gateway started. Note `serve --reload` re-imports the app "
                "in a child process that never runs main(), which also loses the "
                "reservation."
            )
            logging.getLogger(__name__).warning(msg)
            warnings.warn(msg, RuntimeWarning, stacklevel=2)
    except Exception as exc:  # noqa: BLE001
        msg = f"GGUF GPU offload reservation failed ({exc}); GGUF models will run on CPU."
        logging.getLogger(__name__).warning(msg)
        warnings.warn(msg, RuntimeWarning, stacklevel=2)


def _tray_base_url(bind_host: str, port: int) -> str:
    """The URL the tray (and its 'Open Console' item) uses to reach THIS
    server: loopback for wildcard/loopback binds, the bound address itself
    otherwise (a 192.168.x.x bind does not answer on 127.0.0.1)."""
    h = str(bind_host or "").strip()
    if h in {"0.0.0.0", "127.0.0.1", "localhost", ""}:
        host = "127.0.0.1"
    elif h in {"::", "::1"}:
        host = "[::1]"
    elif ":" in h and not h.startswith("["):
        host = f"[{h}]"
    else:
        host = h
    return f"http://{host}:{int(port)}"


def _wait_until_bound(server: Any, timeout_s: float = 120.0) -> bool:
    """Block (a helper thread) until uvicorn accepts connections; False when
    it exits or never binds within `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if getattr(server, "should_exit", False):
            return False
        if getattr(server, "started", False):
            return True
        time.sleep(0.1)
    return False


def _bound_port(server: Any, fallback: int) -> int:
    """The port the listener actually bound (uvicorn's first socket)."""
    try:
        for srv in getattr(server, "servers", None) or []:
            for sock in getattr(srv, "sockets", None) or []:
                return int(sock.getsockname()[1])
    except Exception:  # noqa: BLE001
        pass
    return int(fallback)


def _serve_with_host_controls(*, uvicorn: Any, args: Any, run_kwargs: dict, argv: list[str]) -> None:
    """Run uvicorn with the host-control seam (restart/shutdown from the tray
    or console) and the desktop tray helper (2026-09-05).

    `--reload` keeps uvicorn's own supervisor (the app lives in a child that
    never runs main(), so neither restart nor the tray can work there — both
    say so instead of half-working). Otherwise the Server is built explicitly
    so a request handler can ask for a graceful exit through
    `host_control`; the tray child is started right before serving and
    stopped right after, whatever the exit path.
    """
    from . import host_control
    from .self_update import installed_version
    from .tray_supervisor import get_tray_supervisor, record_serve_context, service_launch, tray_decision
    from .users import gateway_data_dir_from_env

    data_dir = gateway_data_dir_from_env()
    base_url = _tray_base_url(str(args.host), int(args.port))
    version = installed_version()
    reload = bool(run_kwargs.get("reload"))
    record_serve_context(
        base_url=base_url, data_dir=data_dir, version=version, reload=reload, runner_only=False,
        no_tray=bool(getattr(args, "no_tray", False)),
        no_tray_reason=getattr(args, "no_tray_reason", None),
        tray=bool(getattr(args, "tray", False)),
        service=service_launch(),
    )

    if reload:
        host_control.register_server(
            None,
            restartable=False,
            block_reason="`serve --reload` runs the app in uvicorn's reloader child; restart from the tray is unavailable",
        )
        _stderr("Desktop tray: not started (dev_reload: `serve --reload` runs the app in a reloader child; start without --reload)")
        _stderr("Local terminal sign-in: off (dev_reload: the app runs in a reloader child; start without --reload)")
        try:
            uvicorn.run("abstractgateway.app:app", **run_kwargs)
        finally:
            host_control.unregister_server()
        return

    if not (callable(getattr(uvicorn, "Config", None)) and callable(getattr(uvicorn, "Server", None))):
        # A uvicorn without the Server API (or a test double exposing only
        # run()): serve the old way and say what is unavailable.
        host_control.register_server(None, restartable=False, block_reason="this uvicorn exposes no Server API; restart from the tray is unavailable")
        try:
            uvicorn.run("abstractgateway.app:app", **run_kwargs)
        finally:
            host_control.unregister_server()
        return

    # Event-loop watchdog (2026-10-04, loop_watchdog.py): the lifespan starts
    # it in THIS process. Not under --reload (the app lives in a reloader
    # child that never runs main(); a dev loop is paused on purpose).
    from . import loop_watchdog

    wd_flag = getattr(args, "watchdog_seconds", None)
    wd_limit = loop_watchdog.DEFAULT_WATCHDOG_SECONDS if wd_flag is None else float(wd_flag)
    loop_watchdog.configure(wd_limit, incident_dir=Path(data_dir) / "incidents")
    from . import health_incidents

    health_incidents.configure(Path(data_dir) / "incidents")
    if loop_watchdog.configured_limit_s() is None:
        _stderr("Event-loop watchdog: off (--watchdog-seconds 0); a hung gateway is not restarted")
    else:
        _stderr(
            f"Event-loop watchdog: exits with code {loop_watchdog.WATCHDOG_EXIT_CODE} when the event loop is blocked "
            f"for {loop_watchdog.configured_limit_s():g}s (--watchdog-seconds)"
        )

    kwargs = {k: v for k, v in dict(run_kwargs).items() if k != "reload"}
    config = uvicorn.Config("abstractgateway.app:app", **kwargs)
    server = uvicorn.Server(config)
    host_control.register_server(server, restartable=True, relaunch_argv=list(argv))
    if str(os.getenv("FORWARDED_ALLOW_IPS") or "").strip():
        _stderr(
            "[WARN] FORWARDED_ALLOW_IPS is set in this gateway's environment and is ignored: the gateway believes "
            "X-Forwarded-For only from a proxy on this machine (127.0.0.1, ::1). A reverse proxy's client address "
            "is used through the network setting `trust_proxy` (`abstractgateway network set --trust-proxy`)."
        )

    # The local terminal credential (local_terminal.py): registered before the
    # listener binds (a kept token is accepted from the first request), its
    # file written once bound, with the port it bound.
    from . import local_terminal

    try:
        local_token, sentence = local_terminal.prepare(Path(data_dir))
    except Exception as exc:  # noqa: BLE001 - a convenience for this computer's terminal, never a reason to stop serving
        local_token, sentence = None, f"[WARN] Local terminal sign-in: off ({type(exc).__name__}: {exc})"
    _stderr(sentence)

    # The local gateway pointer (~/.abstractframework/gateway.json, root
    # backlog 0943): written once the listener is bound, with the port it
    # bound, under the ownership rule (gateway_pointer.py).
    def _write_pointer_when_bound() -> None:
        if not _wait_until_bound(server):
            return
        from .tray_supervisor import record_bound_base_url

        record_bound_base_url(_tray_base_url(str(args.host), _bound_port(server, int(args.port))))
        try:
            from .gateway_pointer import record_serve_pointer

            _written, sentence = record_serve_pointer(host=str(args.host), port=_bound_port(server, int(args.port)), data_dir=data_dir)
            _stderr(sentence)
        except Exception as exc:  # noqa: BLE001 - a pointer is a hint for other clients, never a reason to stop serving
            _stderr(f"[WARN] could not write the gateway pointer: {type(exc).__name__}: {exc}")
        if local_token:
            try:
                _stderr(local_terminal.record(Path(data_dir), local_token, host=str(args.host), port=_bound_port(server, int(args.port))))
            except Exception as exc:  # noqa: BLE001 - as the pointer
                local_terminal.stop(local_token)
                _stderr(f"[WARN] Local terminal sign-in: off (could not write {local_terminal.local_terminal_path(data_dir)}: {type(exc).__name__}: {exc})")

    threading.Thread(target=_write_pointer_when_bound, name="gateway-pointer", daemon=True).start()

    # HTTPS on this computer's Tailscale name while the gateway runs (operator
    # rulings 2026-10-10: on by default; the address exists only while the
    # gateway is up). Started once the listener is bound, like the tray.
    from . import tailscale_https

    ts_https = tailscale_https.get_tailscale_https()
    ts_https_stop = threading.Event()
    if getattr(args, "tailscale_https", "on") == "off":
        ts_https.disable()
        _stderr("Tailscale https: off (--tailscale-https off)")
    else:

        def _serve_tailscale_https_when_bound() -> None:
            if not _wait_until_bound(server):
                return
            ts_https.keep_serving(
                bind_host=str(args.host),
                port=_bound_port(server, int(args.port)),
                log_dir=Path(data_dir) / "logs",
                stop_event=ts_https_stop,
            )

        threading.Thread(target=_serve_tailscale_https_when_bound, name="gateway-tailscale-https", daemon=True).start()

    tray = get_tray_supervisor()
    # NO SETTING TO READ (operator ruling 2026-09-06): while `serve` runs on a
    # desktop that can hold an icon, the icon is there. What is left in
    # `tray_decision` is only what this machine can or cannot do.
    decision = tray_decision(reload=False, runner_only=False, no_tray=bool(getattr(args, "no_tray", False)), no_tray_reason=getattr(args, "no_tray_reason", None), tray=bool(getattr(args, "tray", False)), service=service_launch())
    if decision.start:
        # Spawn AFTER the listener is bound (a second `serve` on a busy port
        # must never point a tray at the FIRST gateway with the wrong token
        # — ten 401s lock every loopback client out). `server.started` flips
        # once uvicorn accepts connections; boot (minutes) is separate and
        # the tray shows "Starting…" meanwhile.
        def _start_tray_when_bound() -> None:
            if not _wait_until_bound(server):
                return
            extra = {"menu_style": str(args.tray_menu)} if getattr(args, "tray_menu", None) else None
            st = tray.start(base_url=base_url, data_dir=data_dir, version=version, decision=decision, extra=extra)
            if st.get("running"):
                _stderr(f"Desktop tray: started (pid {st.get('pid')}); console at {base_url}/console")
            else:
                _stderr(f"[WARN] Desktop tray: failed to start: {st.get('error') or st.get('failure') or 'unknown error'}")

        threading.Thread(target=_start_tray_when_bound, name="gateway-tray-launch", daemon=True).start()
    elif decision.reason != "headless":
        # A headless host does not care; a desktop that could have had the
        # icon deserves the one line that says how to get it.
        hint = f": {decision.hint}" if decision.hint else ""
        _stderr(f"Desktop tray: not started ({decision.reason}{hint})")

    # Bounded stop (2026-10-29, shutdown_drain.py): the moment uvicorn takes a stop signal, live
    # streams are told their client left; and the SIGTERM uvicorn re-raises once it has drained
    # lands on a handler here, so a requested stop exits 0 instead of dying with 143.
    from . import shutdown_drain

    shutdown_drain.reset()
    _uvicorn_handle_exit = getattr(server, "handle_exit", None)  # a test double may have none

    def _handle_exit(sig: int, frame: Any) -> None:
        try:
            name = signal.Signals(sig).name
        except (ValueError, TypeError):
            name = str(sig)
        shutdown_drain.begin(name)
        _uvicorn_handle_exit(sig, frame)

    if callable(_uvicorn_handle_exit):
        server.handle_exit = _handle_exit
    _previous_sigterm = None
    if hasattr(signal, "SIGTERM") and threading.current_thread() is threading.main_thread():
        try:
            _previous_sigterm = signal.signal(signal.SIGTERM, lambda _s, _f: None)
        except (ValueError, OSError):
            _previous_sigterm = None
    # Keep the Mac awake while the gateway runs — the user's setting (backlog 1149:
    # `--keep-awake` for this run > stored `host.keep_awake` > on); the route
    # changes it live, this is the start and the stop.
    from . import keep_awake
    from .runtime_config import resolve_keep_awake
    from .users import gateway_data_dir_from_env

    keep_awake.apply(bool(resolve_keep_awake(gateway_data_dir_from_env())["value"]))
    try:
        server.run()
        # A normal return: uvicorn drained and (when a signal arrived) is
        # about to re-raise it — a restart request may now be honoured.
        host_control.mark_clean_exit()
    except KeyboardInterrupt:
        # uvicorn.run()'s own contract: Ctrl-C is a quiet stop, not a traceback
        # — and never a relaunch.
        host_control.clear_requests()
    except BaseException:
        host_control.clear_requests()
        raise
    finally:
        if _previous_sigterm is not None:
            with contextlib.suppress(ValueError, OSError):
                signal.signal(signal.SIGTERM, _previous_sigterm)
        keep_awake.apply(False)
        local_terminal.stop(local_token)
        tray.stop()
        ts_https_stop.set()
        ts_https.stop()
        host_control.unregister_server()
        loop_watchdog.configure(None)
    # uvicorn.run()'s own contract: a server that never started (port in
    # use, bad bind) exits with STARTUP_FAILURE so launchers see it.
    if not getattr(server, "started", True):
        try:
            from uvicorn.main import STARTUP_FAILURE as _startup_failure
        except Exception:  # noqa: BLE001
            _startup_failure = 3
        raise SystemExit(int(_startup_failure))


def _record_serve_start(args: Any) -> None:
    """`<data>/run/gateway-serve.json`: how to reach THIS gateway (host, port,
    URL, auth mode). `abstractgateway claim` reads it to build its link."""
    try:
        from .first_run import auth_mode_summary, write_serve_record
        from .host_paths import resolve_data_dir
        from .self_update import installed_version

        res = resolve_data_dir()
        write_serve_record(
            data_dir=res.path,
            host=str(args.host),
            port=int(args.port),
            auth=auth_mode_summary(),
            data_dir_source=res.source,
            version=installed_version(),
        )
    except Exception as exc:  # noqa: BLE001 - diagnostics only
        _stderr(f"[WARN] could not write the serve record: {exc}")


def _record_serve_stop() -> None:
    try:
        from .first_run import clear_serve_record
        from .host_paths import resolve_data_dir

        clear_serve_record(resolve_data_dir().path)
    except Exception:
        pass


def _seed_fresh_install(data_dir: Path) -> None:
    """A fresh data dir stores the framework defaults the console would (operator decision D2:
    the iteration limit is 50 everywhere, also for a bundle that bakes its own smaller value)."""
    # The value is read only after a seed landed: on an older AbstractRuntime the seed stores nothing and
    # the host build's RuntimeTooOld names the floor (a bare ImportError here would come first).
    from .runtime_config import builtin_max_iterations, seed_fresh_install_defaults

    if seed_fresh_install_defaults(data_dir):
        _stderr(f"Iteration limit: {builtin_max_iterations()} stored for this new install "
                "(`abstractgateway config set agents.max_iterations N` changes it)")


def _apply_backlog_launch_flags(args: Any, data_dir: Path) -> None:
    """`serve --backlog-root PATH` / `--exec-runner on|off`.

    Validated like every other door (a refusal stops the start with the
    plain sentence), then recorded for this run under <data dir>/run/ so the
    resolver — in this process, `--reload` workers, and `config get` —
    reports them as `source: flag`. Without flags the record is removed, so
    an earlier run's flag never outlives it. No environment variable is set.
    """
    from .runtime_config import (
        RuntimeConfigError,
        migrate_legacy_backlog_root_env,
        migrate_legacy_exec_runner_env,
        record_launch_settings,
        validate_backlog_root,
    )

    # Round 8: no environment variable is read for the backlog folder; a value
    # an older launcher still exports is stored once (then ignored).
    if migrate_legacy_backlog_root_env(data_dir):
        _stderr("Backlog folder: kept from the environment as the saved setting (the variable is no longer read)")
    if migrate_legacy_exec_runner_env(data_dir):
        _stderr("Backlog exec runner: kept from the environment as the saved setting (the variable is no longer read)")
    values: dict[str, object] = {}
    raw_root = getattr(args, "backlog_root", None)
    if raw_root:
        try:
            values["triage_repo_root"] = str(validate_backlog_root(raw_root, data_dir, what="--backlog-root"))
        except RuntimeConfigError as exc:
            raise SystemExit(f"Refusing to start: {exc}")
        _stderr(f"Backlog folder: {values['triage_repo_root']} (from --backlog-root, for this run)")
    raw_runner = getattr(args, "exec_runner", None)
    if raw_runner:
        values["backlog_exec_runner"] = str(raw_runner).strip().lower() == "on"
    raw_idle = getattr(args, "model_idle_unload", None)
    if raw_idle is not None:
        from .runtime_config import MODEL_IDLE_UNLOAD_LAUNCH_KEY, parse_idle_unload_minutes

        try:
            values[MODEL_IDLE_UNLOAD_LAUNCH_KEY] = parse_idle_unload_minutes(raw_idle)
        except RuntimeConfigError as exc:
            raise SystemExit(f"Refusing to start: --model-idle-unload: {exc}")
        minutes = values[MODEL_IDLE_UNLOAD_LAUNCH_KEY]
        _stderr("Idle unload: " + ("off for this run (--model-idle-unload 0)" if not minutes
                                   else f"models unused for {minutes} min are unloaded (--model-idle-unload, for this run)"))
    raw_awake = getattr(args, "keep_awake", None)
    if raw_awake:
        from .runtime_config import KEEP_AWAKE_LAUNCH_KEY

        values[KEEP_AWAKE_LAUNCH_KEY] = str(raw_awake).strip().lower() == "on"
        _stderr("Keep awake: " + ("on" if values[KEEP_AWAKE_LAUNCH_KEY] else "off") + " for this run (--keep-awake)")
    from .runtime_config import (
        MAX_CONCURRENCY_KEY,
        MAX_PER_CREDENTIAL_KEY,
        MAX_STREAMS_KEY,
        _CONCURRENCY_LAUNCH_KEY_BY_KEY,
        parse_slot_count,
    )

    for _flag, _attr, _key in (
        ("--max-concurrency", "max_concurrency", MAX_CONCURRENCY_KEY),
        ("--max-per-credential", "max_per_credential", MAX_PER_CREDENTIAL_KEY),
        ("--max-streams", "max_streams", MAX_STREAMS_KEY),
    ):
        raw_limit = getattr(args, _attr, None)
        if raw_limit is not None:
            try:
                parsed = parse_slot_count(_key, raw_limit, minimum=0 if _key == MAX_PER_CREDENTIAL_KEY else 1)
            except RuntimeConfigError as exc:
                raise SystemExit(f"Refusing to start: {_flag}: {exc}")
            values[_CONCURRENCY_LAUNCH_KEY_BY_KEY[_key]] = parsed
            _stderr(f"Concurrency: {_key} = {parsed} for this run ({_flag})")
    record_launch_settings(data_dir, values)


def _clear_backlog_launch_flags(data_dir: Path) -> None:
    try:
        from .runtime_config import clear_launch_settings

        clear_launch_settings(data_dir)
    except Exception:
        pass


def _backlog_exec_repo_root(args: Any, data_dir: Path) -> Path:
    """`backlog-exec-runner`: `--repo-root` > the backlog-folder resolution."""
    from .runtime_config import RuntimeConfigError, resolve_backlog_root, validate_backlog_root

    if getattr(args, "repo_root", None):
        try:
            return validate_backlog_root(args.repo_root, data_dir, what="--repo-root")
        except RuntimeConfigError as exc:
            raise SystemExit(str(exc))
    res = resolve_backlog_root(data_dir, ensure=True)
    if not res.get("available"):
        raise SystemExit(f"The backlog folder {res.get('value')} is not available: {res.get('reason')}.")
    return Path(str(res["value"]))


def _run_models_command(args: argparse.Namespace) -> int:
    """`abstractgateway models loaded|load|unload` -> the console's routes. Prints
    the gateway's JSON answer; exit 0 only when the gateway says it worked."""
    import json as _json

    from .models_engines_cli import _resolve_connection
    from .tray.client import GatewayClient

    # Same resolution as the other `models` verbs: the installer may have moved the
    # gateway off 8080 (port busy), and the serve/service record knows where it is.
    url, token, _source = _resolve_connection(args)
    client = GatewayClient(url, token)
    if args.models_cmd == "loaded":
        query = {k: v for k, v in (("provider", args.provider), ("model", args.model)) if v}
        path = "/models/loaded" + (("?" + urllib.parse.urlencode(query)) if query else "")
        res = client._request("GET", path, timeout=args.timeout_s)
    else:
        body = {"provider": args.provider, "model": args.model}
        if args.models_cmd == "unload" and getattr(args, "force", False):
            body["force"] = True
        res = client._request("POST", f"/models/{args.models_cmd}", body=body, timeout=args.timeout_s)
    print(_json.dumps(res.data if res.data is not None else {"error": res.error, "status": res.status},
                      indent=2, default=str))
    worked = res.ok  # GatewayClient: 2xx AND not an in-band {"ok": false}
    if not worked:
        print(f"abstractgateway models {args.models_cmd}: {res.detail}", file=sys.stderr)
    return 0 if worked else 1


def _push_relay_arg(value: str) -> str:
    from .push.settings import parse_relay_value

    try:
        parse_relay_value(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


def _push_relay_help() -> str:
    from .push.settings import FLAG_HELP

    return FLAG_HELP.replace("%", "%%")


def _add_model_host_args(p: argparse.ArgumentParser) -> None:
    """`--model-host` and its limits (ADR 0002), on `serve` and on the split `runner`."""
    p.add_argument(
        "--model-host",
        default=None,
        choices=["process", "in-process"],
        dest="model_host",
        help="Where the models run (ADR 0002). `process`: in a child process the gateway starts, watches and restarts, "
        "so a provider crash, a native abort or a memory blow-up costs the requests in flight, never the gateway; "
        "every crash is recorded in <data dir>/incidents. `in-process`: in the gateway process itself. Default: "
        "process on every OS; in-process only with --reload (the app runs in uvicorn's reloader child). "
        "There is no environment variable.",
    )
    p.add_argument(
        "--model-host-memory-gb",
        type=float,
        default=None,
        dest="model_host_memory_gb",
        metavar="GB",
        help="Kill and restart the model host when its resident memory passes GB (recorded as an incident). "
        "Default: 80%% of this machine's memory. 0 turns the ceiling off.",
    )
    p.add_argument(
        "--model-host-nice",
        type=int,
        default=None,
        dest="model_host_nice",
        metavar="N",
        help="Scheduling niceness of the model host (POSIX; default 5): the gateway answers first when inference "
        "uses every CPU. 0 runs it at the gateway's priority.",
    )


def _start_model_host(args: argparse.Namespace, *, data_dir: Any, process_label: str) -> Optional[str]:
    """Resolve `--model-host` and start the child in the `process` mode. Returns the line for the
    boot banner, or None when nothing was started."""
    from pathlib import Path as _Path

    from . import model_host

    data_dir = _Path(data_dir)
    chosen = model_host.set_mode(getattr(args, "model_host", None), source=f"{process_label} --model-host")
    if chosen != model_host.MODE_PROCESS:
        return f"[INFO] model host: in-process (models run in this process; {model_host.mode_source()})"
    gb = getattr(args, "model_host_memory_gb", None)
    if gb is None:
        ceiling = model_host.default_memory_ceiling_bytes()
    else:
        ceiling = int(float(gb) * 1e9) if float(gb) > 0 else None
    nice = getattr(args, "model_host_nice", None)
    limit = f"{ceiling / 1e9:.1f} GB" if ceiling else "none"

    def _banner(sup: Any) -> str:
        snap = sup.snapshot()
        if snap.get("state") == "up":
            return (f"[INFO] model host: models run in child process {snap.get('pid')} (memory ceiling {limit}, "
                    f"nice {sup.nice}); a crash there is restarted and recorded in {data_dir / 'incidents'}")
        return (f"[ERROR] model host: the child process did not start ({snap.get('last_error')}); model requests fail "
                f"until it does (it is retried with backoff). Log: {sup.log_path}")

    # `serve` does not wait for the child's readiness line (0.45 s of idle time before the routes
    # were even imported): it goes on starting; a model request waits for the child; the banner
    # line is printed when the child is ready. The split `runner` waits, as before.
    wait = process_label != "serve"
    sup = model_host.start(data_dir, memory_ceiling_bytes=ceiling,
                           nice=model_host.DEFAULT_NICE if nice is None else int(nice), process_label=process_label,
                           wait_ready=wait, on_ready=None if wait else (lambda s: _stderr(_banner(s))))
    if not wait:
        return None
    return _banner(sup)


def main(argv: list[str] | None = None) -> None:
    from .stdio_safety import hide_child_consoles, safe_stdio

    safe_stdio()
    hide_child_consoles()  # no console (pythonw, detached): no window per child process
    console_level = _resolve_default_console_level()
    _configure_console_logging(console_level)
    argv = list(argv) if argv is not None else sys.argv[1:]
    # `--instance NAME` (instances.py): a self-contained gateway of its own on this machine (data dir,
    # AbstractCore config, app ports, service unit). Exported for every reader and child process.
    from .instances import apply_instance_arg

    argv = apply_instance_arg(argv)
    # `abstractgateway --update` / `--console`: the spellings the operator asked for, the
    # same verbs as `update` / `console` (so --help lists them with the other commands).
    if argv[:1] in (["--update"], ["--console"]):
        argv[0] = argv[0][2:]
    _argv0 = argv[:1]
    if _argv0 not in (
        ["claim"], ["service"], ["shortcut"], ["models"], ["engines"], ["apps"], ["network"], ["config"],
        ["update"], ["console"], ["--version"], ["-h"], ["--help"],
    ):
        # The first-run verbs, the models/engines verbs, `config` and the
        # version/help flags never load a model in this process; the
        # reservation (and its CPU-fallback warning) is noise for them.
        _reserve_gguf_metal()
    from . import __version__ as _gateway_version

    parser = argparse.ArgumentParser(
        prog="abstractgateway",
        description="AbstractGateway (Run Gateway host)",
        epilog="`abstractgateway --update` and `abstractgateway --console` are the same as `update` and `console`.",
    )
    parser.add_argument("--version", action="version", version=f"abstractgateway {_gateway_version}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve = sub.add_parser("serve", help="Run the AbstractGateway HTTP/SSE server")
    serve.add_argument(
        "--host",
        default=None,
        help="Bind host; overrides the network exposure setting (`abstractgateway network`). Default: the "
        "setting (localhost 127.0.0.1, lan/internet 0.0.0.0); with none stored, 127.0.0.1 when no auth is "
        "configured (a bare `serve` starts with user auth on), 0.0.0.0 when an auth token or user auth is configured",
    )
    serve.add_argument(
        "--port",
        type=int,
        default=None,
        help="Bind port; overrides the network setting's port (default: the setting's, else 8080)",
    )
    serve.add_argument(
        "--print-token",
        action=argparse.BooleanOptionalAction,
        default=None,
        dest="print_token",
        help="Print the admin token at startup (default: yes on a loopback bind, no otherwise; "
        "the token always stays in <data dir>/auth/bootstrap-admin-token)",
    )
    serve.add_argument("--reload", action="store_true", help="Enable auto-reload (dev only)")
    serve.add_argument(
        "--keep-awake",
        choices=["on", "off"],
        default=None,
        dest="keep_awake",
        help="Keep the Mac awake while the gateway runs, for this run only (wins over the saved setting "
        "`host.keep_awake`; default: the saved setting, else on). Other systems have no such assertion.",
    )
    serve.add_argument(
        "--no-tray",
        action="store_true",
        dest="no_tray",
        help="Do not show the menu bar / tray icon for this run. Only the machine's gateway service (started by "
        "launchd, systemd or the login entry that `abstractgateway service install` writes) shows it anyway.",
    )
    serve.add_argument(
        "--tray",
        action="store_true",
        dest="tray",
        help="Show the menu bar / tray icon for this run although it was not started as the machine's gateway "
        "service (a `serve` from a terminal, a test or a script shows none).",
    )
    serve.add_argument(
        "--tailscale-https",
        choices=("on", "off"),
        default="on",
        dest="tailscale_https",
        help="Serve https://<this computer's Tailscale name> to this gateway while it runs (`tailscale serve` in the "
        "foreground: the address ends with the gateway), and pick it up later if Tailscale comes up after the start. "
        "Never replaces an existing `tailscale serve` or `tailscale funnel` on port 443. Default: on.",
    )
    serve.add_argument(
        "--tray-menu",
        choices=["v2", "classic"],
        default=None,
        dest="tray_menu",
        help="Which menu the tray icon shows for this run: the redesigned menu (v2, the default) or the previous "
        "layout (classic). Without the flag, <data dir>/tray/prefs.json `menu_style` decides (Settings ▸ Classic "
        "menu / Help ▸ New menu write it).",
    )
    serve.add_argument(
        "--watchdog-seconds",
        type=float,
        default=None,
        dest="watchdog_seconds",
        metavar="N",
        help="Exit (code 75, after dumping every thread's stack to the log) when the event loop has not run for N "
        "seconds, so the service manager or supervisor restarts a hung gateway instead of leaving it unanswering. "
        "0 turns the watchdog off. Default: 30. Not active with --reload.",
    )
    serve.add_argument(
        "--unsandboxed-commands",
        action="store_true",
        dest="unsandboxed_commands",
        help="Allow commands (execute_command, the shell, local helpers) to run WITHOUT an operating-system sandbox "
        "where the host cannot sandbox them: a host that has none (no macOS sandbox-exec, no Linux "
        "bubblewrap/Landlock), or a run whose workspace policy the host's sandbox cannot express (Linux Landlock "
        "expresses one posture). Off by default: there, commands are refused. Where the sandbox "
        "applies, every command is confined to its run's workspaces whatever this flag says. Audited at boot and "
        "shown on the console (Security). There is no environment variable.",
    )
    serve.add_argument(
        "--push-relay",
        default=None,
        dest="push_relay",
        metavar="URL|off",
        type=_push_relay_arg,
        help=_push_relay_help(),
    )
    serve.add_argument(
        "--no-runner",
        action="store_true",
        help="Split mode (opt-in): serve the HTTP API only. Runs, the model, mail, feeds, push and bridges run in "
        "`abstractgateway runner` (same data dir), and /v1 is forwarded to it. See docs/configuration.md.",
    )
    _add_model_host_args(serve)
    serve.add_argument(
        "--data-dir",
        default=None,
        help="Data dir (default: $ABSTRACTGATEWAY_DATA_DIR, else ./runtime if it exists, else the per-OS user data dir)",
    )
    serve.add_argument("--flows-dir", default=None, metavar="FOLDER", help=_FLOWS_FOLDER_HELP)
    serve.add_argument(
        "--city-hub-agent",
        default=None,
        metavar="ALIAS",
        help="Serve the city feed (/api/gateway/city/*) from the agora hub, reading as this agent "
        "alias (backlog 1222). The alias is not a secret; the hub address and the key are runtime's "
        "agora toolset configuration (AGORA_API_KEY__<ALIAS>). A configured feed that cannot read "
        "its hall refuses to boot.",
    )
    serve.add_argument(
        "--city-feed-poll-s",
        type=float,
        default=5.0,
        metavar="SECONDS",
        help="How often the city feed re-reads the hall directory (default: 5.0, floor 0.5). "
        "Only meaningful together with --city-hub-agent.",
    )
    serve.add_argument(
        "--city-feed-presence-heartbeat-s",
        type=float,
        default=60.0,
        metavar="SECONDS",
        help="The city feed's presence heartbeat window (contract v1.5): an agent whose state "
        "is unchanged journals a presence event at most once per window; the snapshot always "
        "carries the fresh updated_at, and serves this value (presence_heartbeat_s) so clients "
        "key staleness off the live number. 0 journals every bump. Default: 60. "
        "Only meaningful together with --city-hub-agent.",
    )
    serve.add_argument(
        "--city-hub-url",
        default=None,
        metavar="URL",
        help="The hall's hub address for the city aliases (default: the agora toolset's "
        "default hub). An address is configuration, so it is a flag — only the "
        "AGORA_API_KEY__<ALIAS> credential stays in the environment. "
        "Only meaningful together with --city-hub-agent or --city-lead-agent.",
    )
    # The city health model's thresholds (contract v1.6) — one flag family,
    # every default documented on the contract page (docs/city-feed.md).
    # All only meaningful together with --city-hub-agent.
    serve.add_argument(
        "--city-health-pool-queue", type=int, default=8, metavar="N",
        help="City weather: a worker-pool queue deeper than N is starving (pools:starved, "
        "storm) once sustained --city-health-pool-starved-s seconds. Default: 8.",
    )
    serve.add_argument(
        "--city-health-pool-starved-s", type=float, default=60.0, metavar="SECONDS",
        help="City weather: how long a pool queue must stay past --city-health-pool-queue "
        "before pools:starved storms. Default: 60.",
    )
    serve.add_argument(
        "--city-health-run-window-s", type=float, default=600.0, metavar="SECONDS",
        help="City weather: the trailing window for runs:failures (>=1 failed run is "
        "cloudy). Default: 600.",
    )
    serve.add_argument(
        "--city-health-run-burst", type=int, default=5, metavar="N",
        help="City weather: N failed runs inside the window escalate runs:failures to "
        "storm. Default: 5.",
    )
    serve.add_argument(
        "--city-health-storm-cloudy-count", type=int, default=3, metavar="N",
        help="City weather: N distinct cloudy inputs live at once storm even without a "
        "hard input. Default: 3.",
    )
    serve.add_argument(
        "--city-health-activity-fresh-s", type=float, default=600.0, metavar="SECONDS",
        help="Rung health: a rung whose mail advanced within this window reads `working` "
        "(activity:fresh, from the v1.5 at clocks). Default: 600.",
    )
    serve.add_argument(
        "--city-health-census-stale-fails", type=int, default=3, metavar="N",
        help="Rung health: N consecutive hall census failures make the census stale — "
        "every hall-derived rung drops to unknown (absence is unknown, never ok) and "
        "feed:census_stale rides the weather. Default: 3.",
    )
    serve.add_argument(
        "--city-lead-agent",
        default=None,
        metavar="ALIAS",
        help="The swarm-lead doors' hall identity (backlog 1223): a PLAIN hub seat "
        "holding the mint delegation (the hub refuses row-borne powers to "
        "operators), whose key lives in AGORA_API_KEY__<ALIAS>. Enables "
        "POST /gateway/city/{rungs,seats,projects}; without it those doors "
        "answer 503. The alias is not a secret.",
    )
    serve.add_argument(
        "--backlog-root",
        default=None,
        metavar="PATH",
        help="Backlog folder for this run: a folder containing docs/backlog (Continuum's Board and Backlog read it). "
        "Wins over the saved setting (`abstractgateway config set triage_repo_root PATH`) until the gateway stops. "
        "Default: the saved setting, else the gateway's own folder <data dir>/backlog, created on first use.",
    )
    serve.add_argument(
        "--model-idle-unload",
        type=int,
        default=None,
        dest="model_idle_unload",
        metavar="MINUTES",
        help="Unload a model no request has used for MINUTES; the next request loads it again. 0 never unloads; "
        "a model kept loaded never unloads. Wins over the saved setting (`abstractgateway config set "
        "models.idle_unload_minutes MINUTES`) until the gateway stops. Default: the saved setting, else 60. "
        "There is no environment variable.",
    )
    serve.add_argument(
        "--max-concurrency",
        type=int,
        default=None,
        dest="max_concurrency",
        metavar="N",
        help="How many API requests the gateway holds open at once, across every client, for this run (wins over "
        "the saved setting `abstractgateway config set limits.max_concurrency N`). A request past the limit is "
        "answered 429 naming the occupancy. Default: the saved setting, else 256.",
    )
    serve.add_argument(
        "--max-per-credential",
        type=int,
        default=None,
        dest="max_per_credential",
        metavar="N",
        help="How many of those one credential (one token, session or app) may hold, so one client cannot occupy "
        "the whole gateway, for this run (wins over the saved setting `abstractgateway config set "
        "limits.max_concurrency_per_credential N`). 0 turns the per-credential cap off. Default: the saved "
        "setting, else 64.",
    )
    serve.add_argument(
        "--max-streams",
        type=int,
        default=None,
        dest="max_streams",
        metavar="N",
        help="How many long-lived streams (event streams, ledger streams, live metrics) the gateway holds open at "
        "once, in their own pool, for this run (wins over the saved setting `abstractgateway config set "
        "limits.max_streams N`). Default: the saved setting, else 32.",
    )
    serve.add_argument(
        "--exec-runner",
        default=None,
        choices=["on", "off"],
        help="Run queued backlog executions on this machine for this run (wins over the saved setting "
        "`abstractgateway config set backlog_exec_runner on|off`). Default: the saved setting, else off.",
    )
    serve.add_argument(
        "--gc-tuning",
        default="on",
        choices=["on", "off"],
        dest="gc_tuning",
        help="Raise the garbage collector's thresholds when the gateway starts and, once the boot is done, freeze "
        "the objects it built (gc.freeze), so a full collection no longer pauses the whole gateway for seconds, "
        "at start or later (default: on). "
        "`off` leaves Python's defaults. Logged at boot. There is no environment variable.",
    )
    serve.add_argument(
        "--run-index",
        default="trusted",
        choices=["trusted", "verify"],
        dest="run_index",
        help="How run listings are answered (AbstractRuntime's run index). `trusted` (the default): the in-memory "
        "index answers, no scan; a run file written without a run store shows its old listing fields until the "
        "background reconciliation (about 60 s when the folder moved, 600 s at most). `verify`: every listing "
        "re-checks the disk (a scan of every run file) and compares, mismatches counted under run_index in "
        "/api/health. There is no environment variable.",
    )
    from .work_pools import DEFAULT_SIZES as _POOL_DEFAULTS

    serve.add_argument(
        "--pool-light",
        type=int,
        default=_POOL_DEFAULTS["light"],
        dest="pool_light",
        metavar="N",
        help="Threads for quick work: sign-in, /me, health, live-update streams, one-record reads "
        f"(default: {_POOL_DEFAULTS['light']}). It never waits behind a scan. There is no environment variable.",
    )
    serve.add_argument(
        "--pool-heavy",
        type=int,
        default=_POOL_DEFAULTS["heavy"],
        dest="pool_heavy",
        metavar="N",
        help="Threads for scans and listings of runs and artifacts, and workflow reloads "
        f"(default: {_POOL_DEFAULTS['heavy']}). More scans than this wait their turn instead of slowing everything.",
    )
    serve.add_argument(
        "--pool-watchers",
        type=int,
        default=_POOL_DEFAULTS["watchers"],
        dest="pool_watchers",
        metavar="N",
        help="Threads for long waits outside the gateway: mail and feeds, provider endpoints, model generation "
        f"(default: {_POOL_DEFAULTS['watchers']}).",
    )
    serve.add_argument(
        "--pool-listings",
        type=int,
        default=_POOL_DEFAULTS["listings"],
        dest="pool_listings",
        metavar="N",
        help="Threads for the run and automation listings a page load asks (default: "
        f"{_POOL_DEFAULTS['listings']}). They wait for each other, never in front of the other reads.",
    )

    runner = sub.add_parser(
        "runner",
        help="Run the runner process of split mode: ticks every run, holds the model, runs mail, feeds, push and "
        "bridges, and serves the OpenAI API's model host on 127.0.0.1 for `serve --no-runner` (see docs/configuration.md)",
    )
    runner.add_argument(
        "--data-dir",
        default=None,
        help="Data dir: the SAME one `serve --no-runner` uses (default: $ABSTRACTGATEWAY_DATA_DIR, else ./runtime if "
        "it exists, else the per-OS user data dir)",
    )
    runner.add_argument("--flows-dir", default=None, metavar="FOLDER", help=_FLOWS_FOLDER_HELP + " Same as `serve --flows-dir`.")
    runner.add_argument(
        "--unsandboxed-commands",
        action="store_true",
        dest="unsandboxed_commands",
        help="Same as `serve --unsandboxed-commands`, for the split runner process (it executes the tools).",
    )
    runner.add_argument(
        "--push-relay",
        default=None,
        dest="push_relay",
        metavar="URL|off",
        type=_push_relay_arg,
        help="Same as `serve --push-relay`, for the split runner process (it sends the pushes).",
    )
    _add_model_host_args(runner)

    push_relay = sub.add_parser(
        "push-relay",
        help="Run the Apple push relay (publisher-hosted; holds the APNs key, builds fixed messages, stores nothing)",
    )
    from .push.settings import add_relay_arguments

    add_relay_arguments(push_relay)

    cfg_cmd = sub.add_parser("config", help="Run the AbstractGateway configuration helper")
    cfg_cmd.add_argument("config_args", nargs=argparse.REMAINDER, help="Arguments forwarded to abstractgateway-config")

    tg = sub.add_parser("telegram-auth", help="One-time TDLib authentication bootstrap for Telegram Secret Chats (E2EE)")
    tg.add_argument("--timeout-s", type=float, default=120.0, help="Max seconds to wait for TDLib authorization (default: 120)")

    mig = sub.add_parser("migrate", help="Migrate durable stores between backends (best-effort)")
    mig.add_argument("--from", dest="src", default="file", choices=["file"], help="Source backend (default: file)")
    mig.add_argument("--to", dest="dst", default="sqlite", choices=["sqlite"], help="Destination backend (default: sqlite)")
    mig.add_argument(
        "--data-dir",
        default=None,
        help="Source data dir (default: the gateway data dir, see `abstractgateway-config status`)",
    )
    mig.add_argument(
        "--db-path",
        default=None,
        help="Destination sqlite file path (defaults to <data-dir>/gateway.sqlite3)",
    )
    mig.add_argument("--overwrite", action="store_true", help="Overwrite destination DB if it exists")

    triage = sub.add_parser("triage-reports", help="Triage /bug and /feature reports (decision queue + optional backlog drafts)")
    triage.add_argument(
        "--data-dir",
        default=None,
        help="Gateway data dir (default: the gateway data dir, see `abstractgateway-config status`)",
    )
    triage.add_argument(
        "--repo-root",
        default=None,
        help="Repo root containing docs/backlog (auto-detected from CWD if omitted)",
    )
    triage.add_argument("--write-drafts", action="store_true", help="Write backlog drafts into docs/backlog/proposed/")
    triage.add_argument("--llm", action="store_true", help="Enable optional LLM assist (env/config required)")
    triage.add_argument("--action-base-url", default=None, help="Base URL for triage action links (e.g., https://<host>)")
    triage.add_argument("--print-actions", action="store_true", help="Print approve/defer/reject action links for pending decisions")
    triage.add_argument("--notify", action="store_true", help="Send a notification (Telegram/email) when pending decisions exist")
    triage.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")

    triage_apply = sub.add_parser("triage-apply", help="Apply a triage decision action (approve/reject/defer)")
    triage_apply.add_argument("decision_id", help="Decision id (stable hash) under <data_dir>/triage_queue/")
    triage_apply.add_argument("action", choices=["approve", "reject", "defer"], help="Action to apply")
    triage_apply.add_argument(
        "--data-dir",
        default=None,
        help="Gateway data dir (default: the gateway data dir, see `abstractgateway-config status`)",
    )
    triage_apply.add_argument(
        "--repo-root",
        default=None,
        help="Repo root containing docs/backlog (auto-detected from CWD if omitted)",
    )

    be = sub.add_parser("backlog-exec-runner", help="Run backlog execution runner (consumes backlog_exec_queue)")
    be.add_argument(
        "--data-dir",
        default=None,
        help="Gateway data dir (default: the gateway data dir, see `abstractgateway-config status`)",
    )
    be.add_argument(
        "--repo-root",
        default=None,
        help="Folder containing docs/backlog (default: the gateway's backlog folder setting, "
        "`abstractgateway config get triage_repo_root`)",
    )

    from .entity_cli import add_entity_subparser

    add_entity_subparser(sub)

    # Data & Caches CLI parity (operator priority 18:19, c1580 1c): the same
    # registry truth the console renders — list with live sizes, purge with
    # the registry's verbatim refusals, dry-run for the cautious.
    data_cmd = sub.add_parser("data", help="Registered data homes: list sizes, purge safe rows")
    data_sub = data_cmd.add_subparsers(dest="data_cmd", required=True)
    data_list = data_sub.add_parser("list", help="All registered data homes with live sizes")
    data_list.add_argument("--data-dir", default=None, help="Gateway data dir (registers its homes before listing)")
    data_purge = data_sub.add_parser("purge", help="Purge one registered home's CONTENTS (owner-declared safe rows only)")
    data_purge.add_argument("name", help="Registered row name (see `data list`)")
    data_purge.add_argument("--dry-run", action="store_true", help="Account without deleting")
    data_purge.add_argument("--yes", action="store_true", help="Confirm the real purge (required without --dry-run)")

    # Network exposure: the tray/console/TUI setting from a shell,
    # through the same functions as GET/POST /api/gateway/network.
    from .network_exposure import add_network_subparser

    add_network_subparser(sub)

    # Model residency from a shell: the SAME routes the web console,
    # the console TUI and the tray drive (GET /models/loaded, POST /models/load,
    # POST /models/unload) — list, warm, eject — against a RUNNING gateway.
    models_cmd = sub.add_parser(
        "models",
        help="Models on the gateway host: installed, catalog, download, delete, jobs; load / eject (console routes)",
    )
    models_sub = models_cmd.add_subparsers(dest="models_cmd", required=True)
    for _name, _help in (
        ("loaded", "What is resident (every local provider the gateway can see)"),
        ("load", "Load (warm) a provider/model"),
        ("unload", "Eject a provider/model: in-flight calls on it are cancelled first"),
    ):
        _p = models_sub.add_parser(_name, help=_help)
        _p.add_argument("--url", default=None,
                        help="Gateway base URL (default: $ABSTRACTGATEWAY_URL, else the gateway running for this data dir, else http://127.0.0.1:8080)")
        _p.add_argument("--data-dir", default=None, help="Gateway data dir used to find the running gateway and its token (default: same resolution as `serve`)")
        _p.add_argument("--token", default=None, help="Bearer token (default: $ABSTRACTGATEWAY_AUTH_TOKEN, else this data dir's bootstrap admin token for a loopback URL)")
        _p.add_argument("--provider", required=_name != "loaded", default=None)
        _p.add_argument("--model", required=_name != "loaded", default=None)
        _p.add_argument("--timeout-s", type=float, default={"loaded": 60.0, "load": 1800.0, "unload": 600.0}[_name],
                        help="HTTP timeout for this call (explicit; a model load can take minutes)")
        if _name == "unload":
            _p.add_argument("--force", action="store_true", help="Unload even a locked model")

    # The Models and Engines tabs from a shell (AbstractCore >= 2.14.0 through
    # the seam): the same verbs and arguments as `abstractcore models|engines`,
    # so a console job card's `cli_equivalent` runs here as printed.
    from .models_engines_cli import add_engines_subparser, add_models_verbs

    add_models_verbs(models_sub)
    add_engines_subparser(sub)

    from .firstrun_cli import add_claim_arguments, add_service_subparser

    claim = sub.add_parser("claim", help="Print a one-time console sign-in link for this machine (first run)")
    add_claim_arguments(claim)
    add_service_subparser(sub)
    from .desktop_shortcut import add_shortcut_subparser

    add_shortcut_subparser(sub)

    # Browser apps (Node.js for the user, npm installs, supervised app
    # servers): the console's Apps page from a shell, through the running
    # gateway's /api/gateway/apps routes.
    from .apps_cli import add_apps_subparser

    add_apps_subparser(sub)

    # Upgrade this AbstractFramework install (the installer, run here) and the
    # terminal console, signed in.
    from .console_cli import add_console_subparser
    from .update_cli import add_update_subparser

    add_update_subparser(sub)
    add_console_subparser(sub)

    args = parser.parse_args(argv)

    if args.cmd == "apps":
        from .apps_cli import run_apps_command

        raise SystemExit(run_apps_command(args))

    if args.cmd == "update":
        from .update_cli import run_update

        raise SystemExit(run_update(args))

    if args.cmd == "console":
        from .console_cli import run_console

        raise SystemExit(run_console(args))

    if args.cmd == "claim":
        from .firstrun_cli import run_claim

        raise SystemExit(run_claim(args))

    if args.cmd == "service":
        from .firstrun_cli import run_service

        raise SystemExit(run_service(args))

    if args.cmd == "shortcut":
        from .desktop_shortcut import run_shortcut

        raise SystemExit(run_shortcut(args))

    if args.cmd in ("serve", "network", "runner") and getattr(args, "data_dir", None):
        from .host_paths import DATA_DIR_SOURCE_ENV

        import pathlib as _pathlib  # `Path` is function-local in main() (later branches import it)

        os.environ["ABSTRACTGATEWAY_DATA_DIR"] = str(_pathlib.Path(args.data_dir).expanduser().resolve())
        os.environ.pop(DATA_DIR_SOURCE_ENV, None)

    if args.cmd not in ("models", "engines"):
        # ONE data dir for this process and every child it spawns: an unset
        # ABSTRACTGATEWAY_DATA_DIR is resolved here (./runtime in a checkout,
        # else the per-OS user data dir) and exported with its provenance.
        from .host_paths import apply_data_dir_default, describe_resolution

        _data_dir_resolution = apply_data_dir_default()
        from .instances import apply_instance_env

        _instance = apply_instance_env(_data_dir_resolution.path)
        if args.cmd == "serve":
            _stderr(describe_resolution(_data_dir_resolution))
            if _instance:
                _stderr(
                    f"Gateway instance: {_instance['name']} (slot {_instance['slot']}; apps on ports "
                    f"{_instance['app_ports'][0]}-{_instance['app_ports'][1]}, then {_instance['app_port_range'][0]}-"
                    f"{_instance['app_port_range'][1]}; AbstractCore config {_instance['core_config_dir']}; unit {_instance['systemd_unit']})"
                )

    if args.cmd == "models":
        from .models_engines_cli import MODELS_VERBS, run_models_verb

        if args.models_cmd in MODELS_VERBS:
            raise SystemExit(run_models_verb(args))
        raise SystemExit(_run_models_command(args))

    if args.cmd == "engines":
        from .models_engines_cli import run_engines_command

        raise SystemExit(run_engines_command(args))

    if args.cmd == "entity":
        from .entity_cli import run_entity_command

        run_entity_command(args)
        return

    if args.cmd == "data":
        _run_data_command(args)
        return

    if args.cmd == "network":
        from .network_exposure import run_network_command

        raise SystemExit(run_network_command(args))

    if args.cmd in ("serve", "runner") and getattr(args, "flows_dir", None):
        # `--flows-dir`: this process's workflow folder (workflow_folder.chosen), remembered at once
        # for the data dir, so a child that resolves the config itself (the `serve --reload` app
        # child, which never runs main()) serves the same folder.
        import pathlib as _pathlib

        from . import workflow_folder
        from .users import gateway_data_dir_from_env as _flows_data_dir

        workflow_folder.chosen = _pathlib.Path(args.flows_dir).expanduser().resolve()
        workflow_folder.chosen.mkdir(parents=True, exist_ok=True)  # a child must find a directory
        workflow_folder.remember(_flows_data_dir(), workflow_folder.chosen)

    if args.cmd == "serve" and getattr(args, "city_hub_agent", None):
        if getattr(args, "reload", False):
            _stderr(
                "[WARN] --city-hub-agent is ignored with --reload: the app runs in "
                "uvicorn's reloader child, which never runs main(), so the city feed "
                "serves the gateway's own projection only"
            )
        else:
            # `--city-hub-agent`: the city feed's hall identity (backlog 1222),
            # module state before the service builds (the --flows-dir precedent).
            from . import city_feed_live

            from .city_health import CityHealthConfig

            city_feed_live.configure(
                args.city_hub_agent,
                poll_s=float(args.city_feed_poll_s),
                hub_url=getattr(args, "city_hub_url", None),
                presence_heartbeat_s=float(getattr(args, "city_feed_presence_heartbeat_s", 60.0)),
                health=CityHealthConfig(
                    pool_queue=int(getattr(args, "city_health_pool_queue", 8)),
                    pool_starved_s=float(getattr(args, "city_health_pool_starved_s", 60.0)),
                    run_window_s=float(getattr(args, "city_health_run_window_s", 600.0)),
                    run_burst=int(getattr(args, "city_health_run_burst", 5)),
                    storm_cloudy_count=int(getattr(args, "city_health_storm_cloudy_count", 3)),
                    activity_fresh_s=float(getattr(args, "city_health_activity_fresh_s", 600.0)),
                    census_stale_fails=int(getattr(args, "city_health_census_stale_fails", 3)),
                ),
            )

    if args.cmd == "serve" and getattr(args, "city_lead_agent", None):
        if getattr(args, "reload", False):
            _stderr(
                "[WARN] --city-lead-agent is ignored with --reload: the app runs in "
                "uvicorn's reloader child, which never runs main(), so the swarm-lead "
                "doors answer 503 (lead not configured)"
            )
        else:
            # `--city-lead-agent`: the swarm-lead doors' hall identity (1223),
            # same module-state-before-build lane as the feed's alias.
            from . import city_lead

            city_lead.configure_lead(args.city_lead_agent)

    if args.cmd == "serve" and not getattr(args, "reload", False):
        # THE one composed hub-routing call (single owner: REPLACE semantics
        # on configure_agora_hub means a second caller wipes the first's
        # route — the feed and lead aliases must ride together).
        from .city_feed_live import route_city_aliases

        route_city_aliases(
            getattr(args, "city_hub_url", None),
            getattr(args, "city_hub_agent", None),
            getattr(args, "city_lead_agent", None),
        )

    if args.cmd == "serve" and getattr(args, "tray", False) and getattr(args, "no_tray", False):
        parser.error("--tray and --no-tray contradict each other")
    if args.cmd == "serve":
        # ------------------------------------------------------------------
        # ONE STORE (operator ruling 2026-08-01). A legacy Gateway-scoped
        # AbstractCore store under the data dir is merged into THE Core store
        # and renamed, before anything reads a capability default. Loud on
        # stderr, idempotent, and never fatal: a Gateway must still start.
        # ------------------------------------------------------------------
        _migrate_legacy_core_config_store()

        # Round 12 (R12.1): `--unsandboxed-commands` is a flag of THIS process only (never an
        # environment variable); the boot applies it with the scrubbed environment and audits it.
        from .command_sandbox import set_unsandboxed_commands

        set_unsandboxed_commands(bool(getattr(args, "unsandboxed_commands", False)), source="serve")
        from .service import set_gc_tuning

        set_gc_tuning(str(getattr(args, "gc_tuning", "on") or "on") == "on", source="serve")
        from .stores import set_run_index_mode

        set_run_index_mode(str(getattr(args, "run_index", "trusted") or "trusted"), source="serve")
        from .work_pools import configure_pools

        try:
            configure_pools(
                light=getattr(args, "pool_light", None),
                heavy=getattr(args, "pool_heavy", None),
                watchers=getattr(args, "pool_watchers", None),
                listings=getattr(args, "pool_listings", None),
            )
        except ValueError as e:
            parser.error(str(e))
        from .push.settings import set_push_relay

        _relay = set_push_relay(getattr(args, "push_relay", None), source="serve")
        if _relay is not None:
            if getattr(args, "reload", False):
                _stderr("[WARN] --push-relay is ignored with --reload: the app runs in uvicorn's reloader child, which sends no pushes")
            else:
                _stderr(f"[INFO] push: alerts for registered watches and iPhones go through {_relay}")
        if getattr(args, "unsandboxed_commands", False):
            if getattr(args, "reload", False):
                _stderr("[WARN] --unsandboxed-commands is ignored with --reload: the app runs in uvicorn's reloader child, where commands stay sandboxed or refused")
            else:
                _stderr("[WARN] --unsandboxed-commands: on a host with no command sandbox, commands run WITHOUT one (audited; shown on the console)")

        # ------------------------------------------------------------------
        # First run: an unconfigured `serve` binds loopback and
        # turns user auth on, so it STARTS; explicit configuration always wins
        # and a non-loopback bind without auth still refuses below.
        # ------------------------------------------------------------------
        from .first_run import apply_loopback_auth_default

        # Network exposure: host/port = `--host/--port` > the
        # stored setting (localhost / lan / internet, runtime-config key
        # `network`) > the historical default. Every override, auth export
        # and refusal is printed here and reported by GET /api/gateway/network.
        from .host_paths import resolve_data_dir
        from .network_exposure import prepare_serve_bind, record_serve_bind

        _serve_data_dir = resolve_data_dir().path
        # A hermetic test gateway never puts an icon on the person's desktop: the
        # explicit `--no-tray`, or the test start shape (tray_supervisor.hermetic_start_reason).
        _cli_host, _cli_port = getattr(args, "host", None) or None, getattr(args, "port", None)
        _bind = prepare_serve_bind(
            cli_host=getattr(args, "host", None) or None,
            cli_port=getattr(args, "port", None),
            data_dir=_serve_data_dir,
        )
        args.host, args.port = _bind.host, _bind.port
        for _msg in _bind.messages:
            _stderr(_msg)
        if not getattr(args, "no_tray", False):
            from .network_exposure import DEFAULT_PORT
            from .runtime_config import resolve_network_setting
            from .tray_supervisor import hermetic_start_reason

            try:
                _setting = resolve_network_setting(_serve_data_dir)
                _configured_port = int(_setting["port"]) if _setting.get("port_source") == "stored" else DEFAULT_PORT
            except Exception:
                _configured_port = DEFAULT_PORT
            _why = hermetic_start_reason(cli_host=_cli_host, cli_port=_cli_port, print_token=getattr(args, "print_token", None), configured_port=_configured_port)
            if _why:
                args.no_tray = True
                args.no_tray_reason = _why
                _stderr(f"Desktop tray: not started ({_why}; pass --no-tray to say so explicitly)")
        record_serve_bind(_serve_data_dir, _bind)
        _seed_fresh_install(_serve_data_dir)
        _apply_backlog_launch_flags(args, _serve_data_dir)
        # The bind host decides host-safety defaults inside the app (engine
        # installs are allowed by default on a loopback bind, and otherwise
        # only for a caller on this machine).
        from .runtime_config import BIND_HOST_ENV

        os.environ[BIND_HOST_ENV] = str(args.host)
        if apply_loopback_auth_default(str(args.host)):
            _stderr(
                f"Gateway auth: user auth enabled automatically (bound to loopback {args.host}, no auth posture in "
                "this gateway's environment): every person signs in with an account."
            )

        # Round 11: migrate an older workspace model once, before this boot writes anything.
        try:
            from .workspace_policy import ensure_migrated

            ensure_migrated(_serve_data_dir)
        except Exception as _exc:  # noqa: BLE001 - never a boot blocker; the boot and the first read retry
            _stderr(f"[WARN] workspaces: the workspace settings could not be migrated yet ({_exc}).")

        # ------------------------------------------------------------------
        # Startup security self-checks (fail-fast on missing auth token).
        # ------------------------------------------------------------------
        try:
            from .security import load_gateway_auth_policy_from_env
        except Exception:
            load_gateway_auth_policy_from_env = None  # type: ignore[assignment]

        if load_gateway_auth_policy_from_env is not None:
            policy = load_gateway_auth_policy_from_env()
            host = str(getattr(args, "host", "") or "")

            if (
                bool(policy.enabled)
                and bool(policy.protect_write_endpoints)
                and not tuple(policy.tokens or ())
                and not bool(getattr(policy, "user_auth_enabled", False))
            ):
                raise SystemExit(
                    "Refusing to start: no sign-in would protect this gateway.\n\n"
                    f"--host {host or '0.0.0.0'} listens beyond this computer, and this gateway was started with "
                    "neither accounts (user auth) nor a token.\n\n"
                    "Choose who can reach it with the network setting instead of --host (accounts are turned on "
                    "for you):\n"
                    "  abstractgateway network set lan      # or: internet --acknowledge-internet\n"
                    "  abstractgateway serve\n"
                    "\n"
                    "Or keep it on this computer only: `abstractgateway serve --host 127.0.0.1`."
                )

            if bool(getattr(policy, "user_auth_enabled", False)):
                _maybe_bootstrap_user_auth_admin(
                    host=host, port=int(args.port), print_token=getattr(args, "print_token", None)
                )

            if _is_public_bind_host(host):
                _stderr(
                    "[WARN] Gateway is binding to 0.0.0.0/:: (non-loopback). "
                    "If you expose this service (ngrok/LAN), ensure you use strong Gateway auth and restrict origins."
                )
                # hardening steps are settings and commands, never
                # environment variables (operator rule).
                _stderr("       Hardening:")
                if bool(getattr(policy, "user_auth_enabled", False)):
                    _stderr("         every person signs in with their own account (console: Users); create the")
                    _stderr("         admin if there is none: abstractgateway-config bootstrap-admin --print-token")
                else:
                    _stderr("         this gateway was started with a shared token and no accounts: whoever holds")
                    _stderr("         the token is its admin, so it must be long and random")
                _stderr("         browser origins behind a proxy or tunnel: console Network -> Reverse proxy, or")
                _stderr("           abstractgateway network set --allowed-origins https://<your public origin>")
                _stderr("         keep the backlog exec runner off unless needed (runtime setting backlog_exec_runner)")
                if any(_is_weak_token(t) for t in tuple(policy.tokens or ())):
                    raise SystemExit(
                        "Refusing to start: weak auth token detected while binding to a non-loopback host.\n"
                        "The shared token this gateway was started with is weak (fewer than 15 characters, or guessable); "
                        "it needs a long random one."
                    )

            origins = tuple(getattr(policy, "allowed_origins", ()) or ())
            public_wildcard_origins = any(_looks_like_public_origin_pattern(o) for o in origins)
            if public_wildcard_origins:
                _stderr(
                    "[WARN] The browser origins this gateway was started with (its environment) contain public "
                    "wildcard patterns. This weakens browser-origin protections."
                )
                if not _is_loopback_host(host) and any(_is_weak_token(t) for t in tuple(policy.tokens or ())):
                    raise SystemExit(
                        "Refusing to start: weak auth token detected while using public wildcard origins.\n"
                        "The shared token this gateway was started with is weak (fewer than 15 characters, or guessable); "
                        "it needs a long random one."
                    )

            # Backlog exec runner can run code/tools; warn loudly when enabled
            # (THE resolution: --exec-runner > saved setting > legacy env > off).
            from .runtime_config import resolve_exec_runner

            _runner = resolve_exec_runner(_serve_data_dir)
            if _runner.get("value"):
                _why = {"flag": "from --exec-runner", "stored": "the saved setting", "env": "set by the environment"}
                _stderr(
                    f"[WARN] Backlog exec runner is enabled ({_why.get(str(_runner.get('source')), _runner.get('source'))}). "
                    "It can execute queued backlog tasks on this machine. Only enable this in trusted environments."
                )

        if str(os.getenv("ABSTRACTGATEWAY_SILENCE_GPU_METRICS_ACCESS_LOG", "1")).strip().lower() in {"1", "true", "yes", "on"}:
            silence_gpu_metrics_access_log = True
        else:
            silence_gpu_metrics_access_log = False

        prev_runner_env = os.environ.get("ABSTRACTGATEWAY_RUNNER")
        from .live_deltas import process_role as _live_role, set_process_role as _set_live_role

        prev_live_role = _live_role()
        if bool(getattr(args, "no_runner", False)):
            # Override env for this process: do not start the background runner loop in the HTTP API process.
            os.environ["ABSTRACTGATEWAY_RUNNER"] = "0"
            # Split deployment: runs execute in `abstractgateway runner`, so live
            # token deltas arrive through <data dir>/live files this process tails.
            from .live_deltas import ROLE_API, set_process_role

            set_process_role(ROLE_API)
            # The runner process holds the model: this process builds its runtimes (reads, commands)
            # without loading the default model (one model at a time), and /v1 forwards to the runner.
            from abstractruntime.integrations.abstractcore.llm_client import set_default_model_warmup

            set_default_model_warmup(False)

        try:
            import uvicorn
        except Exception as e:
            raise SystemExit(
                "AbstractGateway HTTP server dependencies are missing.\n"
                "Install with: `pip install abstractgateway` (or from source: `pip install .`).\n"
                f"(import failed: {e})"
            )

        try:
            from .security.same_machine import TRUSTED_PROXY_PEERS

            run_kwargs: dict[str, object] = {
                "host": str(args.host),
                "port": int(args.port),
                "reload": bool(args.reload),
                # X-Forwarded-For is believed only from a proxy on THIS
                # machine (the app servers), whatever FORWARDED_ALLOW_IPS
                # says: request.client is then the browser's address, which
                # is what "a caller on this machine" is decided on
                # (security/same_machine.py).
                "proxy_headers": True,
                "forwarded_allow_ips": ",".join(TRUSTED_PROXY_PEERS),
            }
            run_kwargs["log_level"] = _uvicorn_log_level(int(console_level))

            # Bounded graceful shutdown (resilience wave 2026-07-21, adversary
            # P1-4; 2026-10-29 shutdown_drain.py): how long requests in flight
            # may finish after a stop signal before uvicorn cancels them. Live
            # streams end at once (EndStreamsOnShutdown); the lifespan steps
            # after it (runner drain, entity homes) carry their own bounds, so
            # this budget is for requests only: 10 s.
            from .shutdown_drain import REQUEST_DRAIN_S

            try:
                shutdown_s = int(str(os.getenv("ABSTRACTGATEWAY_GRACEFUL_SHUTDOWN_S") or REQUEST_DRAIN_S).strip())
            except ValueError:
                shutdown_s = REQUEST_DRAIN_S
            if shutdown_s > 0:
                run_kwargs["timeout_graceful_shutdown"] = shutdown_s

            log_config = _build_uvicorn_log_config(
                uvicorn=uvicorn,
                silence_gpu_metrics_access_log=bool(silence_gpu_metrics_access_log),
            )
            if log_config:
                run_kwargs["log_config"] = log_config

            _record_serve_start(args)
            # ADR 0002: the model host child (not in the split API process, which holds no model,
            # nor under --reload, whose app runs in uvicorn's reloader child).
            if bool(getattr(args, "no_runner", False)):
                pass
            elif bool(getattr(args, "reload", False)):
                if getattr(args, "model_host", None) == "process":
                    _stderr("[WARN] --model-host process is ignored with --reload: the models run in the reloader's child")
            else:
                _line = _start_model_host(args, data_dir=_serve_data_dir, process_label="serve")
                if _line:
                    _stderr(_line)
            _serve_with_host_controls(uvicorn=uvicorn, args=args, run_kwargs=run_kwargs, argv=list(argv if argv is not None else sys.argv[1:]))
        finally:
            from . import model_host as _model_host

            _model_host.stop()
            _record_serve_stop()
            _clear_backlog_launch_flags(_serve_data_dir)
            if prev_runner_env is None:
                os.environ.pop("ABSTRACTGATEWAY_RUNNER", None)
            else:
                os.environ["ABSTRACTGATEWAY_RUNNER"] = prev_runner_env
            # Like the env above: the live-delta role belongs to this serve only.
            _set_live_role(prev_live_role)
            # Restart requested from the tray/console (host_control,
            # 2026-09-05): ONLY after uvicorn returned cleanly (a Ctrl-C or
            # an exception during the drain means "stop", never "bounce"),
            # the tray child is gone — replace this process with a fresh
            # gateway BEFORE the straggler belt below can _exit() us.
            try:
                from . import host_control as _host_control

                if _host_control.should_relaunch():
                    _host_control.relaunch_process()  # never returns
            except Exception as exc:  # noqa: BLE001 - a failed relaunch must be loud, then exit normally
                _stderr(f"[ERROR] gateway restart failed: {exc}")
            # Deterministic-exit belt (shutdown-forensics, 2026-07-24): after
            # uvicorn returns, ANY surviving non-daemon thread makes the
            # interpreter wait forever at exit — the true "TERM hangs, operator
            # SIGKILLs" class (stage logging in _stop_gateway_service_instance
            # covers the bounded-but-silent class). Lifespan shutdown already
            # ran, so nothing durable is at risk: name the stragglers, dump
            # every stack for the root fix, then exit hard — with the code of
            # whatever is propagating (a failed start is not a clean stop).
            exit_code = _pending_exit_code()
            try:
                from . import work_pools as _work_pools

                # The off-loop pools' idle workers are not stragglers: stop them first.
                _work_pools.shutdown_all(timeout_s=2.0)
            except Exception:  # noqa: BLE001 - the belt below still runs
                pass
            _exit_now_if_nondaemon_stragglers(exit_code)
        return

    if args.cmd == "push-relay":
        from .push.relay import run_relay_command

        raise SystemExit(run_relay_command(args))

    if args.cmd == "runner":
        # Force runner enabled for this process.
        prev_runner_env = os.environ.get("ABSTRACTGATEWAY_RUNNER")
        os.environ["ABSTRACTGATEWAY_RUNNER"] = "1"

        # Runner-only process: live token deltas go to <data dir>/live files
        # that the API process (serve --no-runner) tails.
        from .live_deltas import ROLE_RUNNER, process_role, set_process_role

        prev_live_role = process_role()
        set_process_role(ROLE_RUNNER)

        from .command_sandbox import set_unsandboxed_commands
        from .service import start_gateway_runner, stop_gateway_runner

        set_unsandboxed_commands(bool(getattr(args, "unsandboxed_commands", False)), source="runner")
        from .push.settings import set_push_relay

        set_push_relay(getattr(args, "push_relay", None), source="runner")
        stop = threading.Event()

        def _handle(_signum, _frame) -> None:  # pragma: no cover
            stop.set()

        try:
            signal.signal(signal.SIGINT, _handle)
            signal.signal(signal.SIGTERM, _handle)
        except Exception:
            # Some platforms (or embedded interpreters) may not support signals.
            pass

        # Split mode's model host: the API process forwards /v1 here (loopback, address recorded in
        # <data dir>/split/model_host.json), so the text model is loaded in this process only, or,
        # with --model-host process (ADR 0002), in this process's child. Started before the runner
        # builds its runtimes, so they send their model work there.
        from .model_host_http import OptionalHTTP
        from .users import gateway_data_dir_from_env

        model_host = None
        from . import model_host as _model_host

        _line = _start_model_host(args, data_dir=gateway_data_dir_from_env(), process_label="runner")
        if _line:
            _stderr(_line)
        start_gateway_runner()
        if _model_host.active():
            # The child serves Core's app and records its address; the API process forwards there.
            _sup = _model_host.supervisor()
            _stderr(f"[INFO] split mode: runner process {os.getpid()}; the OpenAI API's model host is the child "
                    f"process {_sup.pid if _sup else '?'}")
        else:
            model_host = OptionalHTTP(gateway_data_dir_from_env())
            model_host.start()
            _stderr(f"[INFO] split mode: runner process {os.getpid()}; optional Core HTTP listeners follow endpoint settings")
        try:
            while not stop.is_set():
                stop.wait(0.5)
        finally:
            if model_host is not None:
                model_host.stop()
            stop_gateway_runner()
            _model_host.stop()
            if prev_runner_env is None:
                os.environ.pop("ABSTRACTGATEWAY_RUNNER", None)
            else:
                os.environ["ABSTRACTGATEWAY_RUNNER"] = prev_runner_env
            set_process_role(prev_live_role)
        return

    if args.cmd == "config":
        from .config_cli import main as config_main

        config_main(list(getattr(args, "config_args", []) or []))
        return

    if args.cmd == "telegram-auth":
        # This command is intentionally interactive. It is meant to be run once to
        # create the TDLib session under ABSTRACT_TELEGRAM_DB_DIR.
        import getpass

        try:
            from abstractruntime.integrations.abstractcore import bootstrap_telegram_auth_from_env
        except Exception as e:
            raise SystemExit(
                "TDLib bootstrap requires Gateway's Runtime Telegram integration. "
                "Install/repair with: `pip install abstractgateway` "
                f"(import failed: {e})"
            )

        code = input("Telegram login code (leave blank if not needed): ").strip() or None
        pw = getpass.getpass("Telegram 2FA password (leave blank if none): ").strip() or None

        try:
            payload = bootstrap_telegram_auth_from_env(
                login_code=code,
                two_factor_password=pw,
                timeout_s=float(args.timeout_s),
            )
        except Exception as e:
            raise SystemExit(str(e)) from e

        if not bool(payload.get("success")) or not bool(payload.get("ready")):
            raise SystemExit(str(payload.get("error") or "Timed out waiting for TDLib authorization"))

        print("TDLib authorization: OK (session stored in TDLib database directory).")
        return

    if args.cmd == "migrate":
        from pathlib import Path

        from .migrate import migrate_file_to_sqlite

        data_dir = Path(str(args.data_dir or "")).expanduser().resolve() if args.data_dir else None
        if data_dir is None:
            data_dir = _default_data_dir()
        db_path = Path(str(args.db_path or "")).expanduser().resolve() if args.db_path else (data_dir / "gateway.sqlite3")

        if str(args.src).strip().lower() != "file" or str(args.dst).strip().lower() != "sqlite":
            raise SystemExit("Only --from=file --to=sqlite is supported in v0")

        migrate_file_to_sqlite(base_dir=data_dir, db_path=db_path, overwrite=bool(args.overwrite))
        print(f"Migrated file stores from {data_dir} to sqlite DB {db_path}")
        return

    if args.cmd == "triage-reports":
        from pathlib import Path

        from .maintenance.action_tokens import build_action_links
        from .maintenance.notifier import send_email_notification, send_telegram_notification
        from .maintenance.triage import triage_reports
        from .maintenance.triage_queue import decisions_dir, iter_decisions

        data_dir = Path(str(args.data_dir or "")).expanduser().resolve() if args.data_dir else None
        if data_dir is None:
            data_dir = _default_data_dir()

        repo_root = Path(str(args.repo_root)).expanduser().resolve() if args.repo_root else None

        out = triage_reports(
            gateway_data_dir=data_dir,
            repo_root=repo_root,
            write_drafts=bool(args.write_drafts),
            enable_llm=bool(args.llm),
        )
        pending = []
        qdir = decisions_dir(gateway_data_dir=data_dir)
        pending = [d for d in iter_decisions(qdir) if d.status == "pending"]

        if (bool(args.print_actions) or bool(args.notify)) and args.action_base_url:
            secret = os.getenv("ABSTRACTGATEWAY_TRIAGE_ACTION_SECRET") or os.getenv("ABSTRACT_TRIAGE_ACTION_SECRET") or ""
            secret = str(secret).strip()
            if secret:
                out["pending_decisions"] = len(pending)
                out["action_links"] = {}
                for d in pending[:25]:
                    out["action_links"][d.decision_id] = build_action_links(
                        decision_id=d.decision_id,
                        base_url=str(args.action_base_url),
                        secret=secret,
                    )
            else:
                out["action_links_error"] = "Missing TRIAGE_ACTION_SECRET (links disabled)"

        if bool(args.notify) and pending:
            # Compose a compact, actionable digest.
            lines = [f"Triage: {len(pending)} pending report decisions"]
            for d in pending[:10]:
                lines.append(f"- {d.decision_id}: {d.report_relpath}")
                if d.missing_fields:
                    lines.append(f"  missing: {', '.join(d.missing_fields[:3])}")
                links = (out.get("action_links") or {}).get(d.decision_id) if isinstance(out.get("action_links"), dict) else None
                if isinstance(links, dict) and links:
                    lines.append(f"  approve: {links.get('approve')}")
                    lines.append(f"  defer 1d: {links.get('defer_1d')}")
                    lines.append(f"  defer 7d: {links.get('defer_7d')}")
                    lines.append(f"  reject: {links.get('reject')}")
                else:
                    lines.append(f"  approve: abstractgateway triage-apply {d.decision_id} approve")
                    lines.append(f"  reject: abstractgateway triage-apply {d.decision_id} reject")
                    lines.append(f"  defer:  ABSTRACT_TRIAGE_DEFER_DAYS=7 abstractgateway triage-apply {d.decision_id} defer")
            body = "\n".join(lines).strip() + "\n"
            # Telegram first (short), then email (full). The short channel is
            # bounded by Telegram's own 4096-char protocol limit — but a
            # silent cut would hide pending triage items from the operator
            # entirely (ADR-0026 §1), so it names the cut and the full channel.
            if len(body) > 3500:
                #[WARNING:TRUNCATION] telegram triage digest bounded; email is full
                tg_text = (
                    body[:3500]
                    + f"\n… [#TRUNCATION: 3500 of {len(body)} chars for "
                      "Telegram; the email lists every pending decision]"
                )
            else:
                tg_text = body
            ok_tg, err_tg = send_telegram_notification(text=tg_text)
            ok_em, err_em = send_email_notification(subject=f"[AbstractFramework] Triage pending ({len(pending)})", body_text=body)
            out["notify"] = {
                "telegram": {"ok": ok_tg, "error": err_tg},
                "email": {"ok": ok_em, "error": err_em},
            }
        if bool(args.json):
            print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(f"Reports scanned: {out.get('reports')}")
            print(f"Decision queue: {out.get('decisions_dir')}")
            if out.get("drafts_written"):
                print("Drafts written:")
                for p in out["drafts_written"]:
                    print(f"  - {p}")
            if out.get("action_links"):
                print("Action links (pending):")
                for did, links in list(out["action_links"].items())[:10]:
                    print(f"  - {did}:")
                    for k, v in links.items():
                        print(f"      {k}: {v}")
        return

    if args.cmd == "backlog-exec-runner":
        from pathlib import Path

        from .maintenance.backlog_exec_runner import BacklogExecRunner, BacklogExecRunnerConfig

        data_dir = Path(str(args.data_dir or "")).expanduser().resolve() if args.data_dir else None
        if data_dir is None:
            data_dir = _default_data_dir()

        # The folder flows as an ARGUMENT: `--repo-root` > THE
        # backlog-folder resolution (saved setting > legacy env > the
        # gateway's own folder). Nothing is written to os.environ.
        repo_root = _backlog_exec_repo_root(args, data_dir)

        cfg = BacklogExecRunnerConfig.from_env()
        cfg = BacklogExecRunnerConfig(
            enabled=True,
            poll_interval_s=cfg.poll_interval_s,
            workers=getattr(cfg, "workers", 1),
            executor=cfg.executor,
            notify=cfg.notify,
            codex_bin=cfg.codex_bin,
            codex_model=cfg.codex_model,
            codex_reasoning_effort=getattr(cfg, "codex_reasoning_effort", ""),
            codex_sandbox=cfg.codex_sandbox,
            codex_approvals=cfg.codex_approvals,
            exec_mode_default=getattr(cfg, "exec_mode_default", "uat"),
        )

        stop = threading.Event()

        def _handle(_signum, _frame) -> None:  # pragma: no cover
            stop.set()

        try:
            signal.signal(signal.SIGINT, _handle)
            signal.signal(signal.SIGTERM, _handle)
        except Exception:
            pass

        runner = BacklogExecRunner(gateway_data_dir=data_dir, cfg=cfg, repo_root=repo_root)
        runner.start()
        try:
            while not stop.is_set():
                stop.wait(0.5)
        finally:
            runner.stop()
        return

    if args.cmd == "triage-apply":
        from pathlib import Path

        from .maintenance.triage import apply_decision_action

        data_dir = Path(str(args.data_dir or "")).expanduser().resolve() if args.data_dir else None
        if data_dir is None:
            data_dir = _default_data_dir()
        repo_root = Path(str(args.repo_root)).expanduser().resolve() if args.repo_root else None

        decision, err = apply_decision_action(
            gateway_data_dir=data_dir,
            decision_id=str(args.decision_id),
            action=str(args.action),
            repo_root=repo_root,
        )
        if err:
            raise SystemExit(err)
        if decision is None:
            raise SystemExit("No decision updated")
        print(f"Updated decision {decision.decision_id}: status={decision.status} draft={decision.draft_relpath or '(none)'}")
        return

    raise SystemExit(2)

if __name__ == "__main__":
    main()
