from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import secrets
import threading
from dataclasses import dataclass
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any, Optional

from ..users import (
    GatewayUserRegistry,
    gateway_data_dir_from_env,
    gateway_user_auth_enabled,
    registry_credential_fingerprint,
    token_fingerprint,
)
from .principal import GatewayPrincipal

_SESSION_VERSION = 1
_LOCKS: dict[Path, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_EPHEMERAL_SESSION_SECRET = secrets.token_bytes(48)

# Sessions in memory (gateway load 2026-10-26): every authenticated browser request used to
# read the whole sessions file (294 sessions on the operator's gateway), rewrite it to bump
# `last_seen_at`, and read the user registry and the session secret, ON the event loop
# (16 ms per request under load). The file stays the source of truth; this process keeps
# what it last read or wrote:
# - its own writes replace the memory at once (create, delete, expiry, refusals, touches);
# - another process's write is seen within SESSION_CACHE_TTL_S: past it, one stat, and a
#   read only when the file changed (inode/size/mtime);
# - every write starts from a fresh stat, so it never overwrites a newer file;
# - `last_seen_at` is written at most once per SESSION_TOUCH_INTERVAL_S per session, in a
#   light worker thread, never on the loop.
SESSION_CACHE_TTL_S = 2.0
SESSION_TOUCH_INTERVAL_S = 60.0
# path -> (file identity, records, monotonic time of the last check)
_SESSION_CACHE: dict[Path, tuple[tuple, dict[str, "GatewaySessionRecord"], float]] = {}
# users file path -> (file identity, records): the account check on each session request
_REGISTRY_CACHE: dict[Path, tuple[tuple, dict[str, Any]]] = {}
# secret file path -> (file identity, secret)
_SECRET_CACHE: dict[Path, tuple[tuple, bytes]] = {}
_RESOLVED: dict[str, Path] = {}
_monotonic = __import__("time").monotonic


def _file_identity(path: Path) -> tuple:
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return ("absent",)
    except OSError:
        return ("unreadable",)
    return (st.st_ino, st.st_size, st.st_mtime_ns)


def _resolved(path: Path) -> Path:
    key = str(path)
    hit = _RESOLVED.get(key)
    if hit is None:
        hit = path.expanduser().resolve()
        if len(_RESOLVED) > 64:
            _RESOLVED.clear()
        _RESOLVED[key] = hit
    return hit


def _read_session_file(path: Path) -> str:
    """The one place the sessions file is read (counted by the tests)."""
    return path.read_text(encoding="utf-8")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _now_utc_iso() -> str:
    return _now().isoformat()


def _parse_dt(value: Any) -> Optional[datetime.datetime]:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception:
        return None


def _as_int(raw: Any, default: int) -> int:
    try:
        return int(str(raw).strip())
    except Exception:
        return int(default)


def gateway_session_cookie_name() -> str:
    name = str(os.getenv("ABSTRACTGATEWAY_SESSION_COOKIE") or "abstractgateway_session").strip()
    return name or "abstractgateway_session"


def gateway_csrf_cookie_name() -> str:
    name = str(os.getenv("ABSTRACTGATEWAY_CSRF_COOKIE") or "abstractgateway_csrf").strip()
    return name or "abstractgateway_csrf"


def gateway_session_header_name() -> str:
    name = str(os.getenv("ABSTRACTGATEWAY_SESSION_HEADER") or "x-abstractgateway-session").strip().lower()
    return name or "x-abstractgateway-session"


def gateway_csrf_header_name() -> str:
    name = str(os.getenv("ABSTRACTGATEWAY_CSRF_HEADER") or "x-abstractgateway-csrf").strip().lower()
    return name or "x-abstractgateway-csrf"


def gateway_session_ttl_s() -> int:
    ttl = _as_int(os.getenv("ABSTRACTGATEWAY_SESSION_TTL_S"), 8 * 60 * 60)
    return max(60, min(7 * 24 * 60 * 60, ttl))


def gateway_session_store_path_from_env() -> Path:
    raw = os.getenv("ABSTRACTGATEWAY_SESSIONS_FILE")
    if raw and str(raw).strip():
        return Path(str(raw)).expanduser().resolve()
    return gateway_data_dir_from_env() / "auth" / "sessions.json"


def _session_secret_path_from_env() -> Path:
    raw = os.getenv("ABSTRACTGATEWAY_SESSION_SECRET_FILE")
    if raw and str(raw).strip():
        return Path(str(raw)).expanduser().resolve()
    return gateway_data_dir_from_env() / "auth" / "session_secret"


def _session_secret() -> bytes:
    env_secret = str(os.getenv("ABSTRACTGATEWAY_SESSION_SECRET") or "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    path = _session_secret_path_from_env()
    ident = _file_identity(path)
    hit = _SECRET_CACHE.get(path)
    if hit is not None and hit[0] == ident and ident[0] not in ("absent", "unreadable"):
        return hit[1]
    try:
        if path.exists():
            secret = path.read_text(encoding="utf-8").strip()
            if secret:
                _SECRET_CACHE[path] = (ident, secret.encode("utf-8"))
                return secret.encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        secret = secrets.token_urlsafe(48)
        path.write_text(secret + "\n", encoding="utf-8")
        try:
            path.chmod(0o600)
        except Exception:
            pass
        return secret.encode("utf-8")
    except Exception:
        return _EPHEMERAL_SESSION_SECRET


def _sign(session_id: str) -> str:
    digest = hmac.new(_session_secret(), str(session_id).encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:48]


def _encode_cookie(session_id: str) -> str:
    return f"agws_{session_id}.{_sign(session_id)}"


def _decode_cookie(value: str) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw.startswith("agws_") or "." not in raw:
        return None
    sid, sig = raw[5:].rsplit(".", 1)
    if not sid or not sig:
        return None
    if not hmac.compare_digest(_sign(sid), sig):
        return None
    return sid


def gateway_session_id_from_value(value: Optional[str]) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    decoded = _decode_cookie(raw)
    if decoded:
        return decoded
    # Accept raw ids for same-process tests and internal server-to-server clients.
    if "." not in raw and len(raw) >= 16:
        return raw
    return None


def gateway_session_id_from_cookie_header(cookie_header: Optional[str]) -> Optional[str]:
    if not cookie_header:
        return None
    try:
        cookie = SimpleCookie()
        cookie.load(str(cookie_header))
        morsel = cookie.get(gateway_session_cookie_name())
        if morsel is None:
            return None
        return gateway_session_id_from_value(str(morsel.value or ""))
    except Exception:
        return None


def csrf_token_hash(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8", errors="ignore")).hexdigest()


def legacy_principal_still_valid(principal: GatewayPrincipal, *, legacy_token_fingerprints: tuple[str, ...]) -> bool:
    if principal.source != "legacy-token":
        return True
    fp = str(principal.token_fingerprint or "").strip()
    return bool(fp and fp in set(legacy_token_fingerprints or ()))


def user_accounts_off_sign_in_refusal(user_id: str) -> str:
    """The plain words a non-admin account hears when it cannot sign in
    because this gateway runs with user accounts off. States the situation
    and the two ways out; never tells anyone to set an environment variable."""
    who = f"'{user_id}'" if str(user_id or "").strip() else "this account"
    return (
        f"This gateway runs with user accounts off, so only admin accounts can sign in: "
        f"{who} is not an admin, and without user accounts every signed-in person shares the "
        "operator's own runtime and settings. Two ways out: the gateway operator turns user "
        "accounts on (each user then gets their own runtime), or you sign in with an admin account."
    )


def principal_barred_from_shared_runtime(
    principal: GatewayPrincipal, *, user_auth_enabled: Optional[bool] = None
) -> bool:
    """True when `principal` may NOT hold a gateway session in the current mode.

    THE ISOLATION RULE. Per-principal service
    resolution (`service.get_gateway_service`) keys on
    `gateway_user_auth_enabled()`: with user accounts ON every principal gets
    its OWN runtime, so a registry user acting on "its" capability defaults,
    endpoint profiles, bundles and runs acts on its own copy. With user
    accounts OFF there is ONE service, the operator's — a session for a
    NON-admin registry identity would hand it the operator's gateway-wide
    config (that was the hole: `/session/login` authenticated any registry
    token regardless of mode). So when user accounts are off, only admin
    registry identities may hold a session. Non-registry sources (the
    operator's own token, the loopback tray helper) are the operator and are
    not affected.

    The mode is read from the SAME function the service routing reads, so
    the check and the routing can never disagree.
    """
    if principal.source != "user-registry":
        return False
    enabled = gateway_user_auth_enabled() if user_auth_enabled is None else bool(user_auth_enabled)
    if enabled:
        return False
    return not principal.is_admin()


class SessionRefusedError(ValueError):
    """A session cannot be minted for this principal in the current mode."""


@dataclass(frozen=True)
class GatewaySessionRecord:
    session_id: str
    user_id: str
    tenant_id: str
    roles: tuple[str, ...]
    scopes: tuple[str, ...]
    runtime_id: str
    source: str
    token_fingerprint: str
    credential_fingerprint: str
    csrf_hash: str
    created_at: str
    expires_at: str
    last_seen_at: str

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "tenant_id": self.tenant_id,
            "roles": list(self.roles),
            "scopes": list(self.scopes),
            "runtime_id": self.runtime_id,
            "source": self.source,
            "token_fingerprint": self.token_fingerprint,
            "credential_fingerprint": self.credential_fingerprint,
            "csrf_hash": self.csrf_hash,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "last_seen_at": self.last_seen_at,
        }

    def to_principal(self) -> GatewayPrincipal:
        return GatewayPrincipal(
            user_id=self.user_id,
            tenant_id=self.tenant_id,
            roles=self.roles,
            scopes=self.scopes,
            token_fingerprint=self.token_fingerprint,
            runtime_id=self.runtime_id,
            source=self.source,
        )


def _normalize_record(raw: dict[str, Any]) -> Optional[GatewaySessionRecord]:
    sid = str(raw.get("session_id") or "").strip()
    user_id = str(raw.get("user_id") or "").strip()
    if not sid or not user_id:
        return None

    def _tuple(value: Any) -> tuple[str, ...]:
        if isinstance(value, list):
            return tuple(str(item).strip() for item in value if str(item or "").strip())
        return tuple(str(value or "").split(",")) if str(value or "").strip() else ()

    return GatewaySessionRecord(
        session_id=sid,
        user_id=user_id,
        tenant_id=str(raw.get("tenant_id") or "default"),
        roles=_tuple(raw.get("roles")),
        scopes=_tuple(raw.get("scopes")),
        runtime_id=str(raw.get("runtime_id") or user_id),
        source=str(raw.get("source") or "local"),
        token_fingerprint=str(raw.get("token_fingerprint") or ""),
        credential_fingerprint=str(raw.get("credential_fingerprint") or ""),
        csrf_hash=str(raw.get("csrf_hash") or ""),
        created_at=str(raw.get("created_at") or _now_utc_iso()),
        expires_at=str(raw.get("expires_at") or _now_utc_iso()),
        last_seen_at=str(raw.get("last_seen_at") or _now_utc_iso()),
    )


def _lock_for(path: Path) -> threading.RLock:
    resolved = path.expanduser().resolve()
    with _LOCKS_GUARD:
        lock = _LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[resolved] = lock
        return lock


def _registry_user(user_id: str, tenant_id: str) -> Any:
    """`GatewayUserRegistry().get_user` without re-reading the users file on every request:
    the records are kept per file identity (one stat per call; a changed file, e.g. an
    account disabled or a password changed, is read again at once)."""
    registry = GatewayUserRegistry()
    path = registry.path
    ident = _file_identity(path)
    hit = _REGISTRY_CACHE.get(path)
    if hit is None or hit[0] != ident:
        with registry._lock:
            records = registry._load_unlocked()
        hit = (ident, records)
        _REGISTRY_CACHE[path] = hit
    from ..users import safe_principal_component

    key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
    return hit[1].get(key)


class GatewaySessionStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = _resolved(path or gateway_session_store_path_from_env())
        self._lock = _lock_for(self.path)

    def _parse(self, text: str) -> dict[str, GatewaySessionRecord]:
        try:
            data = json.loads(text)
        except Exception:
            return {}
        rows = data.get("sessions") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return {}
        out: dict[str, GatewaySessionRecord] = {}
        for item in rows:
            if not isinstance(item, dict):
                continue
            rec = _normalize_record(item)
            if rec is not None:
                out[rec.session_id] = rec
        return out

    def _load_unlocked(self, *, fresh: bool = False) -> dict[str, GatewaySessionRecord]:
        """A copy of the sessions (callers mutate it before a save). From memory within
        SESSION_CACHE_TTL_S of the last check; past it (or `fresh`, before every write) one
        stat, and a read only when the file changed."""
        now = _monotonic()
        hit = _SESSION_CACHE.get(self.path)
        if hit is not None and not fresh and now - hit[2] < SESSION_CACHE_TTL_S:
            return dict(hit[1])
        ident = _file_identity(self.path)
        if hit is not None and hit[0] == ident:
            _SESSION_CACHE[self.path] = (ident, hit[1], now)
            return dict(hit[1])
        if ident[0] == "absent":
            records: dict[str, GatewaySessionRecord] = {}
        else:
            try:
                records = self._parse(_read_session_file(self.path))
            except Exception:
                records = {}
        _SESSION_CACHE[self.path] = (ident, records, now)
        return dict(records)

    def _save_unlocked(self, records: dict[str, GatewaySessionRecord]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        now = _now()
        live = [
            rec
            for rec in records.values()
            if (_parse_dt(rec.expires_at) is None or (_parse_dt(rec.expires_at) or now) > now)
        ]
        live.sort(key=lambda rec: rec.last_seen_at, reverse=True)
        max_sessions = max(10, min(10000, _as_int(os.getenv("ABSTRACTGATEWAY_MAX_SESSIONS"), 1000)))
        payload = {
            "version": _SESSION_VERSION,
            "updated_at": _now_utc_iso(),
            "sessions": [rec.to_storage_dict() for rec in live[:max_sessions]],
        }
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        tmp.replace(self.path)
        try:
            os.chmod(self.path, 0o600)
        except Exception:
            pass
        # Invalidated on write: memory is exactly what was written.
        _SESSION_CACHE[self.path] = (_file_identity(self.path), {rec.session_id: rec for rec in live[:max_sessions]}, _monotonic())

    def create_session(
        self,
        principal: GatewayPrincipal,
        *,
        ttl_s: Optional[int] = None,
    ) -> tuple[str, str, GatewaySessionRecord]:
        now = _now()
        ttl = gateway_session_ttl_s() if ttl_s is None else max(60, min(90 * 24 * 60 * 60, int(ttl_s)))
        credential_fp = ""
        if principal.source == "user-registry":
            rec = GatewayUserRegistry().get_user(principal.user_id, tenant_id=principal.tenant_id)
            if rec is None or not rec.enabled or rec.archived:
                raise ValueError("Gateway user is disabled or unavailable")
            credential_fp = registry_credential_fingerprint(rec)
            if principal_barred_from_shared_runtime(rec.to_principal()):
                raise SessionRefusedError(user_accounts_off_sign_in_refusal(principal.user_id))
        sid = secrets.token_urlsafe(32)
        csrf_token = "agcsrf_" + secrets.token_urlsafe(32)
        record = GatewaySessionRecord(
            session_id=sid,
            user_id=principal.user_id,
            tenant_id=principal.tenant_id,
            roles=tuple(principal.roles or ()),
            scopes=tuple(principal.scopes or ()),
            runtime_id=principal.runtime_id or principal.user_id,
            source=principal.source,
            token_fingerprint=principal.token_fingerprint,
            credential_fingerprint=credential_fp,
            csrf_hash=csrf_token_hash(csrf_token),
            created_at=now.isoformat(),
            expires_at=(now + datetime.timedelta(seconds=ttl)).isoformat(),
            last_seen_at=now.isoformat(),
        )
        with self._lock:
            records = self._load_unlocked(fresh=True)
            records[sid] = record
            self._save_unlocked(records)
        return _encode_cookie(sid), csrf_token, record

    def authenticate_session(
        self,
        session_id: str,
        *,
        legacy_token_fingerprints: tuple[str, ...] = (),
    ) -> Optional[GatewayPrincipal]:
        """The principal of a live session, or None (and the session is dropped) when it
        expired, its account is disabled/archived/changed credentials, or its legacy token
        is gone. Served from memory (see SESSION_CACHE_TTL_S); a refusal is written at once,
        a `last_seen_at` bump at most once per SESSION_TOUCH_INTERVAL_S, off the caller."""
        sid = str(session_id or "").strip()
        if not sid:
            return None
        now = _now()
        with self._lock:
            records = self._load_unlocked()
            rec = records.get(sid)
            if rec is None:
                return None
            expires = _parse_dt(rec.expires_at)
            if expires is not None and expires <= now:
                self._drop_unlocked(sid)
                return None
            principal = rec.to_principal()
            if principal.source == "user-registry":
                user = _registry_user(principal.user_id, principal.tenant_id)
                if user is None or not user.enabled or user.archived:
                    self._drop_unlocked(sid)
                    return None
                if rec.credential_fingerprint and rec.credential_fingerprint != registry_credential_fingerprint(user):
                    self._drop_unlocked(sid)
                    return None
                principal = user.to_principal(token_fingerprint_value=rec.token_fingerprint)
                if principal_barred_from_shared_runtime(principal):
                    # Minted before this rule existed, or while user accounts
                    # were on and the mode has since changed: the session
                    # would now land on the operator's shared runtime.
                    self._drop_unlocked(sid)
                    return None
            elif not legacy_principal_still_valid(principal, legacy_token_fingerprints=legacy_token_fingerprints):
                self._drop_unlocked(sid)
                return None
            seen = _parse_dt(rec.last_seen_at)
            stale = seen is None or (now - seen).total_seconds() >= SESSION_TOUCH_INTERVAL_S
            updated = GatewaySessionRecord(
                session_id=rec.session_id,
                user_id=principal.user_id,
                tenant_id=principal.tenant_id,
                roles=tuple(principal.roles or ()),
                scopes=tuple(principal.scopes or ()),
                runtime_id=principal.runtime_id or principal.user_id,
                source=principal.source,
                token_fingerprint=rec.token_fingerprint,
                credential_fingerprint=rec.credential_fingerprint,
                csrf_hash=rec.csrf_hash,
                created_at=rec.created_at,
                expires_at=rec.expires_at,
                last_seen_at=now.isoformat() if stale else rec.last_seen_at,
            )
            if updated != rec:
                # Memory first (the next requests see it, no second touch), the file in a
                # light worker thread.
                hit = _SESSION_CACHE.get(self.path)
                if hit is not None:
                    mem = dict(hit[1])
                    mem[sid] = updated
                    _SESSION_CACHE[self.path] = (hit[0], mem, hit[2])
                _submit_session_write(self._persist_record, updated)
            return principal

    def _drop_unlocked(self, sid: str) -> None:
        records = self._load_unlocked(fresh=True)
        if records.pop(sid, None) is not None:
            self._save_unlocked(records)

    def _persist_record(self, record: GatewaySessionRecord) -> None:
        """Write one session's refreshed row onto the file's current content (never
        resurrects a session deleted meanwhile)."""
        try:
            with self._lock:
                records = self._load_unlocked(fresh=True)
                if record.session_id not in records:
                    return
                records[record.session_id] = record
                self._save_unlocked(records)
        except Exception:  # noqa: BLE001 - a missed last_seen bump is not a failure
            import logging

            logging.getLogger("abstractgateway.security").warning("session touch write failed", exc_info=True)

    def verify_csrf_token(self, session_id: str, csrf_token: str) -> bool:
        sid = gateway_session_id_from_value(session_id)
        token = str(csrf_token or "").strip()
        if not sid or not token:
            return False
        with self._lock:
            rec = self._load_unlocked().get(sid)
        if rec is None or not rec.csrf_hash:
            return False
        return hmac.compare_digest(rec.csrf_hash, csrf_token_hash(token))

    def last_seen_by_account(self) -> dict[tuple[str, str], str]:
        """{(tenant_id, user_id): newest `last_seen_at` (ISO text)} over the live sessions: who used a
        browser app most recently (the boot warms their runtimes first). Reads the file; no secret
        leaves this store (session ids and CSRF hashes are not returned)."""
        now = _now()
        out: dict[tuple[str, str], str] = {}
        with self._lock:
            records = self._load_unlocked()
        for rec in records.values():
            expires = _parse_dt(rec.expires_at)
            if expires is not None and expires <= now:
                continue
            key = (str(rec.tenant_id or "default"), str(rec.user_id or ""))
            seen = str(rec.last_seen_at or rec.created_at or "")
            if seen > out.get(key, ""):
                out[key] = seen
        return out

    def delete_sessions_for(self, *, user_id: str, tenant_id: str = "default", keep_session_id: str = "") -> int:
        """End every browser session of one account (a credential changed), except `keep_session_id`.
        Eager on purpose: a session bound to an OLD credential fingerprint could otherwise come back
        to life when the credential returns to an earlier value (a password set, then removed)."""
        keep = gateway_session_id_from_value(keep_session_id) or str(keep_session_id or "")
        with self._lock:
            records = self._load_unlocked(fresh=True)
            gone = [sid for sid, rec in records.items()
                    if rec.user_id == user_id and (rec.tenant_id or "default") == (tenant_id or "default") and sid != keep]
            for sid in gone:
                records.pop(sid, None)
            if gone:
                self._save_unlocked(records)
            return len(gone)

    def delete_session(self, session_id: str) -> bool:
        sid = gateway_session_id_from_value(session_id)
        if not sid:
            return False
        with self._lock:
            records = self._load_unlocked(fresh=True)
            existed = sid in records
            records.pop(sid, None)
            self._save_unlocked(records)
            return existed


def _submit_session_write(fn: Any, *args: Any) -> None:
    """Run a session write in the light pool (tests replace this to run it inline)."""
    from ..work_pools import get_pool

    get_pool("light").submit(fn, *args)


def legacy_token_fingerprints(tokens: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(token_fingerprint(token) for token in tokens if str(token or "").strip())
