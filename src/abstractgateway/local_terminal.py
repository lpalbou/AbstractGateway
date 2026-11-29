"""The local terminal credential: `<data dir>/auth/local-terminal.json`.

A terminal on the gateway's computer runs `abstractcode` with nothing to set up.
AbstractCode finds this gateway through the local gateway pointer
(`~/.abstractframework/gateway.json`, its `data_dir`), reads this file and sends
its token as a Bearer credential:

    {"schema": 1, "token": "aglocal_<random>", "url": "http://127.0.0.1:<port>",
     "acts_as": {"tenant_id": "default", "user_id": "admin"}}

- Who: the gateway's built-in admin account (`default/admin`, the account a
  fresh install creates; `serve` makes sure it exists before this runs). While
  that account is absent, disabled or archived at start, nothing is registered
  and nothing is written. Disabled or archived while the gateway runs, the
  token stops at the next request (gateway_security `_active_account`).
- Where: from this computer only. The token is an entry of the loopback-token
  registry (gateway_security `LOCAL_TERMINAL_LABEL`), accepted only on a
  request that comes straight from a program here: a loopback socket peer, no
  header a relaying proxy adds, a loopback Host. A request relayed by
  `tailscale serve` or any other reverse proxy on this computer is refused.
- Who can read it: POSIX, the gateway's OS user only (the file 0600, the
  `auth` folder 0700). Windows: the file sits in the per-user data folder
  (`%LOCALAPPDATA%\\AbstractGateway\\auth`), which inherits the profile's
  permissions: that user, SYSTEM and the Administrators group.
- Lifetime: created once, then kept across restarts (the same token); each start
  rewrites only what changed (the `url` when the port moved). A token is kept
  only from a regular file owned by this user and readable by nobody else
  (POSIX): otherwise a new token replaces it (the old one may have been read).
  Delete the file and restart: a new token, and the old one is refused (it is
  in no process's memory any more).
- Written atomically (json_store: a fresh 0600 temp file, then a replace that
  never follows a symlink at the target), once the listener is bound, with the
  port it bound. The token is never printed, logged, or put in the pointer.
- Proof before use: the client sends the token only after the gateway proved it
  holds it (`POST /api/gateway/local-terminal/proof`, routes/local_terminal.py:
  `proof()` below), so a program of another OS account listening on the
  pointer's port while the gateway is down never receives it.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import stat
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from .json_store import JsonStore, StoreUnreadable

SCHEMA = 1
TOKEN_PREFIX = "aglocal_"
ACTS_AS: Dict[str, str] = {"tenant_id": "default", "user_id": "admin"}
FILENAME = "auth/local-terminal.json"
_LOOPBACK_URL_HOSTS = ("127.0.0.1", "[::1]")

_STORE = JsonStore(FILENAME, empty=dict, valid=lambda doc: isinstance(doc, dict))
_registered: Optional[str] = None  # the token this process registered (prepare), until stop
_recorded_url: Optional[str] = None  # the `url` written in the file for that token (record), until stop
PROOF_CONTEXT = "abstractgateway.local-terminal.v1"


def local_terminal_path(data_dir: Any) -> Path:
    return _STORE.path(data_dir)


def admin_principal() -> Optional[Any]:
    """`default/admin` from the account registry, or None when it is absent,
    disabled or archived."""
    from .users import GatewayUserRegistry

    rec = GatewayUserRegistry().get_user(ACTS_AS["user_id"], tenant_id=ACTS_AS["tenant_id"])
    if rec is None or not rec.enabled or rec.archived:
        return None
    return rec.to_principal()


def _private_regular_file(path: Path) -> bool:
    """A regular file (never a symlink), owned by this user and readable by
    nobody else (POSIX; on Windows the folder's permissions protect it)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if os.name != "posix":
        return True
    return st.st_uid == os.getuid() and not (st.st_mode & 0o077)


def _kept_token(doc: Dict[str, Any], path: Path) -> Optional[str]:
    token = doc.get("token")
    if doc.get("schema") != SCHEMA or not isinstance(token, str):
        return None
    if not token.startswith(TOKEN_PREFIX) or len(token) < len(TOKEN_PREFIX) + 32:
        return None
    return token if _private_regular_file(path) else None


def prepare(data_dir: Path) -> Tuple[Optional[str], str]:
    """`serve`, before the listener binds: register the token (the one in the
    file when it can be kept, else a new one) as `default/admin`.
    Returns (token or None, one plain sentence for the log)."""
    from .security.gateway_security import LOCAL_TERMINAL_LABEL, register_ephemeral_loopback_token

    path = local_terminal_path(data_dir)
    principal = admin_principal()
    if principal is None:
        return None, (
            "Local terminal sign-in: off (the gateway's admin account default/admin does not exist or is disabled); "
            f"{path} is not written"
        )
    try:
        doc = _STORE.load(data_dir)
    except StoreUnreadable as exc:
        if not exc.damaged:
            return None, f"[WARN] Local terminal sign-in: off ({exc}); move {path} away and restart to get a new one"
        doc = {}  # cut mid-write: set aside and replaced once bound (record)
    global _registered
    token = _kept_token(doc, path) or TOKEN_PREFIX + secrets.token_urlsafe(32)
    register_ephemeral_loopback_token(token, label=LOCAL_TERMINAL_LABEL, principal=principal)
    _registered = token
    return token, f"Local terminal sign-in: on (a terminal on this computer runs `abstractcode` as default/admin; {path})"


def record(data_dir: Path, token: str, *, host: str, port: int) -> str:
    """`serve`, once bound: write the file with the port it bound, only when
    something changed. A gateway that does not listen on this computer's
    loopback revokes the token instead. Returns one plain sentence."""
    from .first_run import browser_base_url

    path = local_terminal_path(data_dir)
    url = browser_base_url(host, int(port))
    if url.split("://", 1)[-1].rsplit(":", 1)[0] not in _LOOPBACK_URL_HOSTS:
        stop(token)
        return f"Local terminal sign-in: off (this gateway listens on {host} only, not on this computer's loopback)"
    want = {"schema": SCHEMA, "token": token, "url": url, "acts_as": dict(ACTS_AS)}

    def change(doc: Dict[str, Any]) -> Tuple[bool, bool]:
        if doc == want and _private_regular_file(path):
            return False, False
        doc.clear()
        doc.update(want)
        return True, True

    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(path.parent, 0o700)  # as the other auth files (first_run's onboarding.json)
    global _recorded_url
    written, _aside = _STORE.update(data_dir, change, heal_damaged=True)
    if _registered == token:
        _recorded_url = url
    return f"Local terminal sign-in: {path} {'written' if written else 'unchanged'} ({url})"


def stop(token: Optional[str]) -> None:
    """`serve` ends: the token leaves this process's memory (the file stays)."""
    global _registered, _recorded_url
    if token:
        from .security.gateway_security import revoke_ephemeral_loopback_token

        revoke_ephemeral_loopback_token(token)
        if _registered == token:
            _registered = None
            _recorded_url = None


def holds() -> bool:
    """This process registered a token and wrote it (memory only)."""
    return bool(_registered and _recorded_url)


def proof(nonce: str) -> Optional[str]:
    """HMAC-SHA256(key = the token, message = PROOF_CONTEXT + "\\n" + url + "\\n" +
    nonce) as hex, `url` exactly as written in the file; None while this process
    holds no written credential. Memory only: no file is read."""
    token, url = _registered, _recorded_url
    if not token or not url:
        return None
    message = f"{PROOF_CONTEXT}\n{url}\n{nonce}".encode("utf-8")
    return hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()


def active() -> bool:
    """A terminal on this computer is signed in by this file right now: this
    process registered a token and the admin account is active."""
    return _registered is not None and admin_principal() is not None
