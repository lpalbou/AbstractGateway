"""Sign a terminal app in to this gateway, then become it.

Run by the one-use launcher script the gateway writes when the console (or
the tray) asks for "Open in Terminal" (`apps_manager.launch_tui`):

    <python> -I tui_signin.py --gateway <url> --app <id> -- <terminal app binary>

The launcher puts a ONE-TIME handover code (2 minutes, single use) in this
process's environment. This helper trades it on loopback at
`POST <gateway>/apps/tui-handover` for a bearer token that works from this
machine only and acts as whoever clicked, then replaces itself with the
terminal app, the token in the app's ENVIRONMENT (`ABSTRACTCODE_GATEWAY_TOKEN`
for Code) — never on its command line, never in a file.

Standard library only, on purpose: it runs with `python -I` (no site
packages, no PYTHON* variables) and must never import the gateway.

What it trusts (security review 2026-11-29): its own command line, written by
the gateway into the launcher. It contacts only the `--gateway` address, which
must be `http://<loopback IP literal>:<port>`, with no proxy and no redirect.
From the reply it takes ONLY the token, and only in the shape the gateway
mints (`agtui_` + 43 base64url characters); the variable name, the flag and
the address the app is started with come from APPS below, keyed by `--app`.
"""

from __future__ import annotations

import ipaddress
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import List, Optional

HANDOVER_ENV = "ABSTRACTGATEWAY_TUI_HANDOVER"
# app id -> (token variable, address variable, address flag): FIXED here, never from the reply.
APPS = {
    "code": ("ABSTRACTCODE_GATEWAY_TOKEN", "ABSTRACTCODE_GATEWAY_URL", "--gateway"),
}
_PROXY_ENV = frozenset({"http_proxy", "https_proxy", "all_proxy", "no_proxy"})
TOKEN_PREFIX = "agtui_"
TOKEN_CHARS = 43  # secrets.token_urlsafe(32)
_B64URL = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def loopback_gateway(url: str) -> bool:
    """`http://<loopback IP literal>:<port>` exactly: no name, no path, no credentials."""
    try:
        parts = urllib.parse.urlsplit(url)
        return (parts.scheme == "http" and parts.port is not None and parts.port > 0 and parts.path in ("", "/") and not parts.query
                and not parts.fragment and not parts.username and bool(ipaddress.ip_address(parts.hostname or "").is_loopback))
    except ValueError:
        return False


def token_shape_ok(token: object) -> bool:
    return (isinstance(token, str) and token.startswith(TOKEN_PREFIX) and len(token) == len(TOKEN_PREFIX) + TOKEN_CHARS
            and set(token[len(TOKEN_PREFIX):]) <= _B64URL)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001 - urllib's signature
        return None  # urllib then raises HTTPError: a redirect is never followed


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _pause(message: str) -> int:
    print(message, file=sys.stderr, flush=True)
    try:
        if sys.stdin and sys.stdin.isatty():
            input("Press Enter to close this window. ")
    except (EOFError, KeyboardInterrupt):
        pass
    return 1


def redeem(gateway: str, code: str, *, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(
        gateway.rstrip("/") + "/apps/tui-handover",
        data=json.dumps({"code": code}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "abstractgateway-tui-signin"},
        method="POST",
    )
    with _OPENER.open(req, timeout=timeout) as resp:  # noqa: S310 - the gateway on loopback, no proxy, no redirect
        return json.loads(resp.read(65536).decode("utf-8"))


def _printable(value: object) -> str:
    """Text from the reply, shown in the terminal: printable characters only (no escape sequences)."""
    return "".join(ch for ch in str(value or "")[:300] if ch.isprintable())


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    gateway, app_id, binary = "", "", ""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--gateway" and i + 1 < len(args):
            gateway, i = args[i + 1], i + 2
        elif a == "--app" and i + 1 < len(args):
            app_id, i = args[i + 1], i + 2
        elif a == "--":
            binary = args[i + 1] if i + 1 < len(args) else ""
            break
        else:
            return _pause(f"Unexpected argument {a!r}.")
    code = os.environ.pop(HANDOVER_ENV, "")
    if not (gateway and app_id and binary):
        return _pause("This launcher is incomplete. Open the app again from the gateway console.")
    if app_id not in APPS:
        return _pause(f"This launcher names an app this gateway does not open in a terminal ({app_id!r}).")
    if not loopback_gateway(gateway):
        return _pause("This launcher does not name this computer's gateway (http://127.0.0.1:<port>). Open the app again from the gateway console.")
    gateway = gateway.rstrip("/")
    if not code:
        return _pause("This launcher has no sign-in code. Open the app again from the gateway console.")
    try:
        out = redeem(gateway, code)
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read(65536).decode("utf-8"))
        except Exception:
            body = {}
        if not isinstance(body, dict):
            body = {}
        msg = _printable(body.get("message")) or f"HTTP {exc.code}"
        hint = _printable(body.get("hint")) or "Open the app again from the gateway console."
        return _pause(f"Could not sign in to the gateway at {gateway}: {msg}\n{hint}")
    except Exception as exc:  # noqa: BLE001
        return _pause(f"Could not reach the gateway at {gateway}: {_printable(exc)}\nIs it still running? Open the app again from the gateway console.")
    token = out.get("token") if isinstance(out, dict) else None
    if not token_shape_ok(token):
        return _pause("The gateway did not hand over a sign-in. Open the app again from the gateway console.")
    token_env, url_env, flag = APPS[app_id]
    # No proxy the desktop session happens to set: the sign-in just handed over stays on loopback.
    env = {k: v for k, v in os.environ.items() if k.lower() not in _PROXY_ENV}
    env[token_env] = str(token)
    env[url_env] = gateway
    argv_app = [binary, flag, gateway]
    who = _printable(out.get("user")) or "you"
    print(f"Signed in to {gateway} as {who}. Starting {os.path.basename(binary)}…", flush=True)
    if sys.platform.startswith("win"):
        try:
            return subprocess.call(argv_app, env=env)
        except OSError as exc:
            return _pause(f"Could not start {binary}: {exc}")
    try:
        os.execve(binary, argv_app, env)
    except OSError as exc:
        return _pause(f"Could not start {binary}: {exc}")
    return 0  # not reached


if __name__ == "__main__":
    sys.exit(main())
