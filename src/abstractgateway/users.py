from __future__ import annotations

import dataclasses
import datetime
import hashlib
import hmac
import json
import os
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from .security.principal import GatewayPrincipal, safe_principal_component

_REGISTRY_VERSION = 2
_PBKDF2_ITERATIONS = 260_000
_LOCKS: dict[Path, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _now_utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _as_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    value = str(raw).strip().lower()
    if not value:
        return default
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return default


def _split_csv(raw: Optional[str]) -> list[str]:
    if raw is None:
        return []
    out: list[str] = []
    for part in str(raw).split(","):
        value = part.strip()
        if value:
            out.append(value)
    return out


def _normalize_email(value: Any) -> str:
    """ONE plain address, normalized lowercase (dm#246 + email-adversary P2:
    the account record is the refiner's "self" source of truth, so it must
    be at least as STRICT as the config-knob validator — the looser shape
    ("Laurent <l@x.com>", multi-@) would become an auto-send comparison
    value; two validators drifting is how that happens). Empty = unset."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    if len(raw) > 254 or raw.count("@") != 1:
        raise ValueError("email must be empty or ONE plain email address")
    if any(c in raw for c in (",", ";", " ", "<", ">")):
        raise ValueError("email must be empty or ONE plain email address (no lists or display names)")
    local, _, domain = raw.partition("@")
    if not local.strip() or "." not in domain.strip():
        raise ValueError("email must be empty or a valid email address")
    return raw.lower()


def gateway_data_dir_from_env() -> Path:
    raw = (
        os.getenv("ABSTRACTGATEWAY_DATA_DIR")
        or os.getenv("ABSTRACTFLOW_RUNTIME_DIR")
        or os.getenv("ABSTRACTFLOW_GATEWAY_DATA_DIR")
    )
    if not raw or not str(raw).strip():
        from .host_paths import default_data_dir

        return default_data_dir()
    return Path(str(raw)).expanduser().resolve()


def gateway_user_registry_path_from_env() -> Path:
    raw = os.getenv("ABSTRACTGATEWAY_USERS_FILE")
    if raw and str(raw).strip():
        return Path(str(raw)).expanduser().resolve()
    return gateway_data_dir_from_env() / "auth" / "users.json"


def gateway_user_auth_enabled() -> bool:
    raw = (
        os.getenv("ABSTRACTGATEWAY_USER_AUTH")
        or os.getenv("ABSTRACTGATEWAY_MULTI_USER")
        or os.getenv("ABSTRACTFLOW_GATEWAY_USER_AUTH")
    )
    if raw is not None:
        return _as_bool(raw, False)
    mode = str(os.getenv("ABSTRACTGATEWAY_AUTH_MODE") or "").strip().lower()
    if mode in {"user", "users", "multi-user", "multi_user", "hosted"}:
        return True
    if mode in {"legacy", "single", "single-user", "single_user", "local"}:
        return False
    # The registry file being present means user auth is configured and ready,
    # not that the Gateway should silently switch into hosted/multi-user mode.
    return _as_bool(os.getenv("ABSTRACTGATEWAY_USER_AUTH_AUTO"), False) and gateway_user_registry_path_from_env().exists()


def token_fingerprint(token: str) -> str:
    digest = hashlib.sha256(str(token or "").encode("utf-8", errors="ignore")).hexdigest()
    return digest[:12]


def registry_credential_fingerprint(record: "GatewayUserRecord") -> str:
    """What a browser session is bound to (security/sessions.py): the account's credentials.
    Changing the token OR the password ends the account's sessions. An account without a
    password keeps the token-only formula, so sessions minted before passwords existed stay valid."""
    material = str(getattr(record, "token_hash", "") or "")
    password_hash = str(getattr(record, "password_hash", "") or "")
    if password_hash:
        material += "|password|" + password_hash
    digest = hashlib.sha256(material.encode("utf-8", errors="ignore")).hexdigest()
    return digest[:12]


DISPLAY_NAME_MAX = 80


def normalize_display_name(value: Any) -> str:
    """One line, trimmed, at most DISPLAY_NAME_MAX characters, no control characters."""
    text = " ".join(str(value or "").split())
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:DISPLAY_NAME_MAX]


def generate_gateway_token() -> str:
    return "agw_" + secrets.token_urlsafe(32)


def hash_gateway_token(token: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        str(token or "").encode("utf-8", errors="ignore"),
        salt,
        _PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_gateway_token(token: str, token_hash: str) -> bool:
    try:
        scheme, iterations_raw, salt_hex, digest_hex = str(token_hash or "").split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iterations_raw)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            str(token or "").encode("utf-8", errors="ignore"),
            salt,
            iterations,
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def generate_openai_api_key() -> str:
    """A named API key for the OpenAI API at /v1 (backlog 1000). The `sk-` start is what OpenAI
    SDKs and apps expect of a key; the gateway never reads meaning into it (a key is recognized
    only by its hash in the registry)."""
    return "sk-agw-" + secrets.token_urlsafe(32)


OPENAI_KEY_LABEL_MAX = 80


@dataclass(frozen=True)
class OpenAIKeyRecord:
    """One named API key of an account (backlog 1000): valid at `/v1/*` only, hashed like a
    gateway token (PBKDF2), identified by `fingerprint` (SHA-256 of the key, 12 hex). The
    registry never holds the key itself: `sealed` says a copy is kept ENCRYPTED in the key
    store (`abstractgateway.openai_keys`, sealed with the data folder key) so its owner can reveal
    it again; a key made while revealing is off is hash-only (`sealed` false, field absent)."""

    label: str
    key_hash: str
    fingerprint: str
    created_at: str = ""
    created_by: str = ""
    sealed: bool = False

    def to_storage_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"label": self.label, "key_hash": self.key_hash, "fingerprint": self.fingerprint,
                               "created_at": self.created_at, "created_by": self.created_by}
        if self.sealed:
            out["sealed"] = True
        return out

    def public_dict(self) -> dict[str, Any]:
        return {"label": self.label, "fingerprint": self.fingerprint, "created_at": self.created_at or None,
                "created_by": self.created_by or None}


def _normalize_openai_keys(raw: Any) -> tuple[OpenAIKeyRecord, ...]:
    out: list[OpenAIKeyRecord] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        key_hash = str(item.get("key_hash") or "")
        fp = str(item.get("fingerprint") or "")
        if not key_hash or not fp or fp in seen:
            continue
        seen.add(fp)
        out.append(OpenAIKeyRecord(label=str(item.get("label") or "")[:OPENAI_KEY_LABEL_MAX], key_hash=key_hash,
                                   fingerprint=fp, created_at=str(item.get("created_at") or ""),
                                   created_by=str(item.get("created_by") or ""),
                                   sealed=item.get("sealed") is True))
    return tuple(out)


class OpenAIKeyError(ValueError):
    """A named-key request the registry refuses: `code` + one sentence (routes map it to HTTP)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


ARCHIVED_ENABLE_MESSAGE = "{user_id} is archived: unarchive it first, then turn Active on."


class AccountArchivedError(ValueError):
    """An archived account can't be switched on: it must be unarchived first (round 3)."""

    def __init__(self, user_id: str) -> None:
        super().__init__(ARCHIVED_ENABLE_MESSAGE.format(user_id=user_id))
        self.user_id = user_id


class EntityPrincipalGuardError(ValueError):
    """A write the entities lane owns was attempted through the generic
    admin users lane (backlog 0089, operator order c5305):

    - rotate/set token mints a live entity bearer that BY DESIGN must not
      exist (entity principals are born with the token discarded — door-
      issued secrets never travel);
    - roles/runtime_id edits re-shape the entity's door identity;
    - delete removes the name-collision guard and invites identity capture
      (a human user created under the slug would be adopted as the entity's
      principal by the next create).

    Raised at the REGISTRY chokepoint so the HTTP routes and the config CLI
    both refuse; routes translate it to 403 naming the entities lane.
    `enabled` (the door-side disable) and `email`/`scopes` stay editable per
    the filed spec."""


@dataclass(frozen=True)
class GatewayUserRecord:
    user_id: str
    tenant_id: str = "default"
    email: str = ""
    roles: tuple[str, ...] = ("user",)
    scopes: tuple[str, ...] = ()
    enabled: bool = True
    runtime_id: str = ""
    token_hash: str = ""
    token_fingerprint: str = ""
    created_at: str = ""
    updated_at: str = ""
    # Archive (round 3, operator decision "no pure deletion"): an archived account can't sign in
    # or act; its runtime, runs and history are kept. Additive fields: absent = not archived.
    archived: bool = False
    archived_at: str = ""
    archived_by: str = ""
    # "OpenAI API" capability (round 5): None = never set, read through `openai_api_allowed()`
    # (on for an active account). Additive: absent in users.json = None.
    openai_api: Optional[bool] = None
    # Named API keys for /v1 (round 16, backlog 1000). Additive: absent in users.json = none,
    # and a record without keys is stored exactly as before.
    openai_keys: tuple[OpenAIKeyRecord, ...] = ()
    # Password sign-in (0.18.0, passwords.py): the scrypt hash, "" = no password (token only).
    # Display name: what the console shows for the account, "" = the account id. Additive:
    # absent in users.json = none, and a record without them is stored exactly as before.
    password_hash: str = ""
    password_set_at: str = ""
    display_name: str = ""

    @property
    def key(self) -> str:
        return f"{self.tenant_id}:{self.user_id}"

    def openai_api_allowed(self) -> bool:
        """May this account use the OpenAI API at /v1? An explicit switch wins; never set = on
        for an active (enabled, not archived) account. Entities hold no token, so never."""
        if self.principal_kind == "entity" or self.archived:
            return False
        if self.openai_api is not None:
            return bool(self.openai_api)
        return bool(self.enabled)

    def to_storage_dict(self) -> dict[str, Any]:
        out = self._storage_core()
        if self.archived or self.archived_at:
            out["archived"] = bool(self.archived)
            out["archived_at"] = self.archived_at
            out["archived_by"] = self.archived_by
        if self.openai_api is not None:
            out["openai_api"] = bool(self.openai_api)
        if self.openai_keys:
            out["openai_keys"] = [k.to_storage_dict() for k in self.openai_keys]
        if self.password_hash:
            out["password_hash"] = self.password_hash
            out["password_set_at"] = self.password_set_at
        if self.display_name:
            out["display_name"] = self.display_name
        return out

    def _storage_core(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "tenant_id": self.tenant_id,
            "email": self.email,
            "roles": list(self.roles),
            "scopes": list(self.scopes),
            "enabled": bool(self.enabled),
            "runtime_id": self.runtime_id or self.user_id,
            "token_hash": self.token_hash,
            "token_fingerprint": self.token_fingerprint,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @property
    def principal_kind(self) -> str:
        """First-class kind (operator order c5305): "entity" for GW-H entity
        principals (roles convention), "human" for everyone else. ONE source
        — clients must never re-derive kind from roles again."""
        return "entity" if "entity" in {str(r).strip().lower() for r in self.roles} else "human"

    def public_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "tenant_id": self.tenant_id,
            "email": self.email,
            "roles": list(self.roles),
            "scopes": list(self.scopes),
            "enabled": bool(self.enabled),
            "runtime_id": self.runtime_id or self.user_id,
            "principal_kind": self.principal_kind,
            "archived": bool(self.archived),
            "archived_at": self.archived_at or None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "password_set": bool(self.password_hash),
            "display_name": self.display_name or None,
        }

    def to_principal(self, *, token_fingerprint_value: str = "") -> GatewayPrincipal:
        return GatewayPrincipal(
            user_id=self.user_id,
            tenant_id=self.tenant_id,
            roles=tuple(self.roles),
            scopes=tuple(self.scopes),
            token_fingerprint=token_fingerprint_value,
            runtime_id=self.runtime_id or self.user_id,
            source="user-registry",
        )


@dataclass(frozen=True)
class GatewayRuntimeReservation:
    tenant_id: str
    runtime_id: str
    owner_key: str
    owner_user_id: str
    reason: str = "deleted-user"
    created_at: str = ""
    updated_at: str = ""

    @property
    def key(self) -> str:
        return f"{self.tenant_id}:{self.runtime_id}"

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "runtime_id": self.runtime_id,
            "owner_key": self.owner_key,
            "owner_user_id": self.owner_user_id,
            "reason": self.reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def public_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "runtime_id": self.runtime_id,
            "owner_key": self.owner_key,
            "owner_user_id": self.owner_user_id,
            "reason": self.reason,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _normalize_record(raw: dict[str, Any]) -> GatewayUserRecord:
    user_id = safe_principal_component(raw.get("user_id"), default="")
    tenant_id = safe_principal_component(raw.get("tenant_id"), default="default")
    if not user_id:
        raise ValueError("user_id is required")

    def _normalize_str_list(value: Any) -> tuple[str, ...]:
        if isinstance(value, list):
            out: list[str] = []
            for item in value:
                s = str(item or "").strip()
                if s:
                    out.append(s)
            return tuple(out)
        return tuple(_split_csv(value))

    roles = _normalize_str_list(raw.get("roles"))
    scopes = _normalize_str_list(raw.get("scopes"))
    created_at = str(raw.get("created_at") or _now_utc_iso())
    updated_at = str(raw.get("updated_at") or created_at)
    return GatewayUserRecord(
        user_id=user_id,
        tenant_id=tenant_id,
        email=_normalize_email(raw.get("email")),
        roles=roles or ("user",),
        scopes=scopes,
        enabled=bool(raw.get("enabled", True)),
        runtime_id=safe_principal_component(raw.get("runtime_id") or user_id, default=user_id),
        token_hash=str(raw.get("token_hash") or ""),
        token_fingerprint=str(raw.get("token_fingerprint") or ""),
        created_at=created_at,
        updated_at=updated_at,
        archived=bool(raw.get("archived", False)),
        archived_at=str(raw.get("archived_at") or ""),
        archived_by=str(raw.get("archived_by") or ""),
        openai_api=raw["openai_api"] if isinstance(raw.get("openai_api"), bool) else None,
        openai_keys=_normalize_openai_keys(raw.get("openai_keys")),
        password_hash=str(raw.get("password_hash") or ""),
        password_set_at=str(raw.get("password_set_at") or ""),
        display_name=normalize_display_name(raw.get("display_name")),
    )


def _runtime_reservation_key(*, tenant_id: str, runtime_id: str) -> str:
    return f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(runtime_id, default='')}"


def _normalize_runtime_reservation(raw: dict[str, Any]) -> GatewayRuntimeReservation:
    tenant_id = safe_principal_component(raw.get("tenant_id"), default="default")
    runtime_id = safe_principal_component(raw.get("runtime_id"), default="")
    owner_user_id = safe_principal_component(raw.get("owner_user_id"), default="")
    owner_key = str(raw.get("owner_key") or "").strip()
    if not owner_key and owner_user_id:
        owner_key = f"{tenant_id}:{owner_user_id}"
    if not runtime_id or not owner_key:
        raise ValueError("runtime reservation requires runtime_id and owner_key")
    if not owner_user_id and ":" in owner_key:
        owner_user_id = safe_principal_component(owner_key.split(":", 1)[1], default="")
    created_at = str(raw.get("created_at") or _now_utc_iso())
    updated_at = str(raw.get("updated_at") or created_at)
    return GatewayRuntimeReservation(
        tenant_id=tenant_id,
        runtime_id=runtime_id,
        owner_key=owner_key,
        owner_user_id=owner_user_id,
        reason=str(raw.get("reason") or "deleted-user"),
        created_at=created_at,
        updated_at=updated_at,
    )


def _revoke_terminal_tokens(rec: "GatewayUserRecord") -> None:
    """The person's terminal-app tokens (in this process's memory) stop for good."""
    from .security.gateway_security import revoke_ephemeral_tokens_for

    revoke_ephemeral_tokens_for(rec.tenant_id, rec.user_id)


def _registry_lock(path: Path) -> threading.RLock:
    resolved = path.expanduser().resolve()
    with _LOCKS_GUARD:
        lock = _LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[resolved] = lock
        return lock


class GatewayUserRegistry:
    def __init__(self, path: Optional[Path] = None):
        self.path = (path or gateway_user_registry_path_from_env()).expanduser().resolve()
        self._lock = _registry_lock(self.path)

    def _load_store_unlocked(self) -> tuple[dict[str, GatewayUserRecord], dict[str, GatewayRuntimeReservation]]:
        if not self.path.exists():
            return {}, {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(f"Invalid Gateway user registry: {self.path}: {exc}") from exc
        records = data.get("users") if isinstance(data, dict) else None
        reservations = data.get("runtime_reservations") if isinstance(data, dict) else None
        reservation_out: dict[str, GatewayRuntimeReservation] = {}
        if isinstance(reservations, list):
            for item in reservations:
                if not isinstance(item, dict):
                    continue
                try:
                    reservation = _normalize_runtime_reservation(item)
                except ValueError:
                    continue
                reservation_out[reservation.key] = reservation
        if not isinstance(records, list):
            return {}, reservation_out
        out: dict[str, GatewayUserRecord] = {}
        for item in records:
            if not isinstance(item, dict):
                continue
            rec = _normalize_record(item)
            out[rec.key] = rec
        return out, reservation_out

    def _load_unlocked(self) -> dict[str, GatewayUserRecord]:
        records, _reservations = self._load_store_unlocked()
        return records

    def _save_store_unlocked(
        self,
        records: dict[str, GatewayUserRecord],
        reservations: dict[str, GatewayRuntimeReservation],
    ) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": _REGISTRY_VERSION,
            "updated_at": _now_utc_iso(),
            "runtime_reservations": [
                rec.to_storage_dict() for rec in sorted(reservations.values(), key=lambda r: (r.tenant_id, r.runtime_id))
            ],
            "users": [rec.to_storage_dict() for rec in sorted(records.values(), key=lambda r: (r.tenant_id, r.user_id))],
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

    def _save_unlocked(self, records: dict[str, GatewayUserRecord]) -> None:
        _existing_records, reservations = self._load_store_unlocked()
        self._save_store_unlocked(records, reservations)

    def _require_runtime_available_unlocked(
        self,
        records: dict[str, GatewayUserRecord],
        reservations: dict[str, GatewayRuntimeReservation],
        *,
        tenant_id: str,
        runtime_id: str,
        owner_key: str,
    ) -> None:
        tenant0 = safe_principal_component(tenant_id, default="default")
        runtime0 = safe_principal_component(runtime_id, default="")
        if not runtime0:
            raise ValueError("runtime_id is required")
        for rec in records.values():
            if rec.key == owner_key:
                continue
            if rec.tenant_id == tenant0 and (rec.runtime_id or rec.user_id) == runtime0:
                raise ValueError(f"Gateway runtime already assigned in tenant {tenant0}: {runtime0}")
        reservation = reservations.get(_runtime_reservation_key(tenant_id=tenant0, runtime_id=runtime0))
        if reservation is not None and reservation.owner_key != owner_key:
            raise ValueError(
                f"Gateway runtime already assigned or retained in tenant {tenant0}: {runtime0}"
            )

    def _reserve_runtime_unlocked(
        self,
        reservations: dict[str, GatewayRuntimeReservation],
        *,
        record: GatewayUserRecord,
        reason: str,
    ) -> None:
        tenant_id = safe_principal_component(record.tenant_id, default="default")
        runtime_id = safe_principal_component(record.runtime_id or record.user_id, default=record.user_id)
        if not runtime_id:
            return
        now = _now_utc_iso()
        key = _runtime_reservation_key(tenant_id=tenant_id, runtime_id=runtime_id)
        existing = reservations.get(key)
        created_at = existing.created_at if existing is not None else now
        reservations[key] = GatewayRuntimeReservation(
            tenant_id=tenant_id,
            runtime_id=runtime_id,
            owner_key=record.key,
            owner_user_id=record.user_id,
            reason=reason,
            created_at=created_at,
            updated_at=now,
        )

    def list_users(self) -> list[GatewayUserRecord]:
        with self._lock:
            return sorted(self._load_unlocked().values(), key=lambda r: (r.tenant_id, r.user_id))

    def list_runtime_reservations(self) -> list[GatewayRuntimeReservation]:
        with self._lock:
            _records, reservations = self._load_store_unlocked()
            return sorted(reservations.values(), key=lambda r: (r.tenant_id, r.runtime_id))

    def get_runtime_reservation(self, *, tenant_id: str = "default", runtime_id: str) -> Optional[GatewayRuntimeReservation]:
        key = _runtime_reservation_key(tenant_id=tenant_id, runtime_id=runtime_id)
        with self._lock:
            _records, reservations = self._load_store_unlocked()
            return reservations.get(key)

    def get_user(self, user_id: str, *, tenant_id: str = "default") -> Optional[GatewayUserRecord]:
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        with self._lock:
            return self._load_unlocked().get(key)

    def create_user(
        self,
        *,
        user_id: str,
        tenant_id: str = "default",
        roles: Optional[list[str]] = None,
        scopes: Optional[list[str]] = None,
        enabled: bool = True,
        runtime_id: Optional[str] = None,
        email: Optional[str] = None,
        token: Optional[str] = None,
    ) -> tuple[GatewayUserRecord, str]:
        user_id0 = safe_principal_component(user_id, default="")
        tenant_id0 = safe_principal_component(tenant_id, default="default")
        if not user_id0:
            raise ValueError("user_id is required")
        issued_token = str(token or "").strip() or generate_gateway_token()
        issued_token_fp = token_fingerprint(issued_token)
        now = _now_utc_iso()
        rec = GatewayUserRecord(
            user_id=user_id0,
            tenant_id=tenant_id0,
            email=_normalize_email(email),
            roles=tuple(roles or ["user"]),
            scopes=tuple(scopes or []),
            enabled=bool(enabled),
            runtime_id=safe_principal_component(runtime_id or user_id0, default=user_id0),
            token_hash=hash_gateway_token(issued_token),
            token_fingerprint=issued_token_fp,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            records, reservations = self._load_store_unlocked()
            if rec.key in records:
                raise ValueError(f"Gateway user already exists: {tenant_id0}/{user_id0}")
            self._require_runtime_available_unlocked(
                records,
                reservations,
                tenant_id=rec.tenant_id,
                runtime_id=rec.runtime_id or rec.user_id,
                owner_key=rec.key,
            )
            records[rec.key] = rec
            reservations.pop(_runtime_reservation_key(tenant_id=rec.tenant_id, runtime_id=rec.runtime_id or rec.user_id), None)
            self._save_store_unlocked(records, reservations)
        return rec, issued_token

    def update_user(
        self,
        *,
        user_id: str,
        tenant_id: str = "default",
        roles: Optional[list[str]] = None,
        scopes: Optional[list[str]] = None,
        enabled: Optional[bool] = None,
        runtime_id: Optional[str] = None,
        email: Optional[str] = None,
        token: Optional[str] = None,
        openai_api: Optional[bool] = None,
    ) -> tuple[GatewayUserRecord, Optional[str]]:
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        issued_token: Optional[str] = None
        with self._lock:
            records, reservations = self._load_store_unlocked()
            rec = records.get(key)
            if rec is None:
                raise KeyError(f"Gateway user not found: {tenant_id}/{user_id}")
            # 0089 guard: the entities lane owns entity principals' shape.
            # token (incl. rotate), roles and runtime_id refuse here — the
            # ONE chokepoint both HTTP and the config CLI pass through.
            if rec.principal_kind == "entity" and (
                token is not None or roles is not None or runtime_id is not None
            ):
                raise EntityPrincipalGuardError(
                    f"this principal belongs to summoned entity '{rec.user_id}' — "
                    "token rotation, roles and runtime_id are managed under /entities, "
                    "never the generic users lane (an entity bearer must not exist; "
                    "its door identity is not an admin edit)"
                )
            if rec.archived and enabled:
                raise AccountArchivedError(rec.user_id)
            token_hash = rec.token_hash
            token_fp = rec.token_fingerprint
            if token is not None:
                issued_token = str(token or "").strip() or generate_gateway_token()
                token_hash = hash_gateway_token(issued_token)
                token_fp = token_fingerprint(issued_token)
            updated = GatewayUserRecord(
                user_id=rec.user_id,
                tenant_id=rec.tenant_id,
                email=_normalize_email(email) if email is not None else rec.email,
                roles=tuple(roles) if roles is not None else rec.roles,
                scopes=tuple(scopes) if scopes is not None else rec.scopes,
                enabled=bool(enabled) if enabled is not None else rec.enabled,
                runtime_id=safe_principal_component(runtime_id or rec.runtime_id, default=rec.user_id),
                token_hash=token_hash,
                token_fingerprint=token_fp,
                created_at=rec.created_at,
                updated_at=_now_utc_iso(),
                archived=rec.archived,
                archived_at=rec.archived_at,
                archived_by=rec.archived_by,
                openai_api=bool(openai_api) if openai_api is not None else rec.openai_api,
                openai_keys=rec.openai_keys,
                password_hash=rec.password_hash,
                password_set_at=rec.password_set_at,
                display_name=rec.display_name,
            )
            self._require_runtime_available_unlocked(
                records,
                reservations,
                tenant_id=updated.tenant_id,
                runtime_id=updated.runtime_id or updated.user_id,
                owner_key=updated.key,
            )
            if (rec.runtime_id or rec.user_id) != (updated.runtime_id or updated.user_id):
                self._reserve_runtime_unlocked(reservations, record=rec, reason="runtime-reassigned")
            reservations.pop(_runtime_reservation_key(tenant_id=updated.tenant_id, runtime_id=updated.runtime_id or updated.user_id), None)
            records[key] = updated
            self._save_store_unlocked(records, reservations)
        if enabled is False or token is not None:
            _revoke_terminal_tokens(updated)  # switched off, or a new token: its terminal windows stop
        return updated, issued_token

    def set_archived(
        self, *, user_id: str, tenant_id: str = "default", archived: bool, actor: str = ""
    ) -> GatewayUserRecord:
        """Archive (or unarchive) an account: the ONE writer of the archive fields. Archiving also
        switches the account off (`enabled=false`); unarchiving leaves it off, so an admin turns
        Active on deliberately. Nothing else in the record (token, runtime, roles) changes, and
        nothing is removed: accounts are archived, never deleted. Entity principals too (the
        entities lane's guard covers token/roles/runtime_id, not these fields)."""
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        with self._lock:
            records, reservations = self._load_store_unlocked()
            rec = records.get(key)
            if rec is None:
                raise KeyError(f"Gateway user not found: {tenant_id}/{user_id}")
            now = _now_utc_iso()
            if archived:
                updated = dataclasses.replace(
                    rec, enabled=False, archived=True, archived_at=now, archived_by=str(actor or ""), updated_at=now
                )
            else:
                updated = dataclasses.replace(rec, enabled=False, archived=False, archived_at="", archived_by="", updated_at=now)
            records[key] = updated
            self._save_store_unlocked(records, reservations)
        _revoke_terminal_tokens(updated)  # archived, or unarchived switched off: none comes back
        return updated

    def migrate_openai_api_default(self) -> int:
        """Round-5 migration, run when the OpenAI API is turned on: every human account that never
        had the "OpenAI API" switch set gets it written explicitly — on for an active account, off
        for an inactive or archived one. Accounts created later default on while active. Returns
        how many records were written."""
        with self._lock:
            records, reservations = self._load_store_unlocked()
            changed = 0
            for key, rec in list(records.items()):
                if rec.principal_kind == "entity" or rec.openai_api is not None:
                    continue
                records[key] = dataclasses.replace(rec, openai_api=bool(rec.enabled and not rec.archived))
                changed += 1
            if changed:
                self._save_store_unlocked(records, reservations)
            return changed

    def transfer_runtime_reservation(
        self,
        *,
        tenant_id: str = "default",
        runtime_id: str,
        target_user_id: str,
    ) -> tuple[GatewayUserRecord, GatewayRuntimeReservation, str]:
        tenant0 = safe_principal_component(tenant_id, default="default")
        runtime0 = safe_principal_component(runtime_id, default="")
        target0 = safe_principal_component(target_user_id, default="")
        if not runtime0:
            raise ValueError("runtime_id is required")
        if not target0:
            raise ValueError("target_user_id is required")
        reservation_key = _runtime_reservation_key(tenant_id=tenant0, runtime_id=runtime0)
        target_key = f"{tenant0}:{target0}"
        with self._lock:
            records, reservations = self._load_store_unlocked()
            reservation = reservations.get(reservation_key)
            if reservation is None:
                raise KeyError(f"Gateway runtime reservation not found: {tenant0}/{runtime0}")
            if reservation.reason == "purging":
                raise ValueError(f"Gateway runtime purge is already in progress: {tenant0}/{runtime0}")
            target = records.get(target_key)
            if target is None:
                raise KeyError(f"Gateway user not found: {tenant0}/{target0}")
            # 0089 guard, transfer lane (adversary P0, 2026-07-25): a
            # reservation transfer rewrites the TARGET's runtime_id — the
            # same field update_user refuses for entity principals. Without
            # this the runtime_id guard is sidesteppable AND the entity's
            # runtime name is minted as a purgeable reservation (the exact
            # data-purge-on-a-living-entity hazard 0089 §3 names, reachable
            # with no delete). The chokepoint must be EVERY writer of the
            # field, not just update_user.
            if target.principal_kind == "entity":
                raise EntityPrincipalGuardError(
                    f"target principal belongs to summoned entity '{target.user_id}' — "
                    "its runtime is managed under /entities; a reservation transfer "
                    "cannot rewrite an entity principal's runtime_id"
                )
            for rec in records.values():
                if rec.key == target.key:
                    continue
                if rec.tenant_id == tenant0 and (rec.runtime_id or rec.user_id) == runtime0:
                    raise ValueError(f"Gateway runtime already assigned in tenant {tenant0}: {runtime0}")
            previous_runtime_id = safe_principal_component(target.runtime_id or target.user_id, default=target.user_id)
            updated = GatewayUserRecord(
                user_id=target.user_id,
                tenant_id=target.tenant_id,
                email=target.email,
                roles=target.roles,
                scopes=target.scopes,
                enabled=target.enabled,
                runtime_id=runtime0,
                token_hash=target.token_hash,
                token_fingerprint=target.token_fingerprint,
                created_at=target.created_at,
                updated_at=_now_utc_iso(),
                archived=target.archived,
                archived_at=target.archived_at,
                archived_by=target.archived_by,
                openai_api=target.openai_api,
                openai_keys=target.openai_keys,
                password_hash=target.password_hash,
                password_set_at=target.password_set_at,
                display_name=target.display_name,
            )
            if previous_runtime_id != runtime0:
                self._reserve_runtime_unlocked(reservations, record=target, reason="runtime-transferred")
            records[target.key] = updated
            reservations.pop(reservation_key, None)
            self._save_store_unlocked(records, reservations)
            return updated, reservation, previous_runtime_id

    def inactive_record_for(self, token: str) -> Optional[GatewayUserRecord]:
        """The deactivated or archived account this token belongs to, or None. Lets a door answer
        "not active" (403) instead of "wrong key" (401) to the holder of a real token."""
        if not token:
            return None
        with self._lock:
            records = self._load_unlocked()
        fp = token_fingerprint(token)
        for rec in records.values():
            if (rec.enabled and not rec.archived) or not rec.token_hash or rec.token_fingerprint != fp:
                continue
            if verify_gateway_token(token, rec.token_hash):
                return rec
        return None

    # ---- named API keys for /v1 (round 16, backlog 1000) ------------------------------

    def create_openai_key(self, *, user_id: str, tenant_id: str = "default", label: str,
                          created_by: str = "",
                          seal: Optional[Callable[[str, str, frozenset], bool]] = None) -> tuple[OpenAIKeyRecord, str]:
        """A new named key for this account: (its record, the key in clear). Refused for an
        unknown, entity or archived account and for a blank or reused label. `seal(fingerprint,
        key, every_live_fingerprint)` keeps an encrypted copy for owner reveal and answers whether
        it did; it runs before the registry is written, so a key is never listed as revealable
        without its sealed copy. Without `seal` the key is hash-only."""
        text = " ".join(str(label or "").split())
        if not text:
            raise OpenAIKeyError(400, "label_required", "Give the key a name, for example the app that will use it.")
        if len(text) > OPENAI_KEY_LABEL_MAX:
            raise OpenAIKeyError(400, "label_too_long", f"A key name has at most {OPENAI_KEY_LABEL_MAX} characters.")
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        with self._lock:
            records, reservations = self._load_store_unlocked()
            rec = records.get(key)
            if rec is None:
                raise OpenAIKeyError(404, "account_not_found", f"There is no account named {user_id!r} on this gateway.")
            if rec.principal_kind == "entity":
                raise OpenAIKeyError(409, "entity_no_key", "Entities never use the OpenAI API, so they have no API keys.")
            if rec.archived:
                raise OpenAIKeyError(409, "archived", f"{rec.user_id} is archived: unarchive it first.")
            if any(k.label.casefold() == text.casefold() for k in rec.openai_keys):
                raise OpenAIKeyError(409, "label_taken", f"There is already a key named {text!r}: choose another name.")
            issued = generate_openai_api_key()
            fp = token_fingerprint(issued)
            live = frozenset([fp] + [k.fingerprint for r in records.values() for k in r.openai_keys])
            sealed = bool(seal(fp, issued, live)) if seal is not None else False
            item = OpenAIKeyRecord(label=text, key_hash=hash_gateway_token(issued), fingerprint=fp,
                                   created_at=_now_utc_iso(), created_by=str(created_by or ""), sealed=sealed)
            records[key] = dataclasses.replace(rec, openai_keys=rec.openai_keys + (item,), updated_at=_now_utc_iso())
            self._save_store_unlocked(records, reservations)
            return item, issued

    def revoke_openai_key(self, *, user_id: str, tenant_id: str = "default", fingerprint: str) -> OpenAIKeyRecord:
        """Remove one named key; the next request with it is refused (the registry file changes,
        so every auth cache keyed on it is invalid at once)."""
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        fp = str(fingerprint or "").strip().lower()
        with self._lock:
            records, reservations = self._load_store_unlocked()
            rec = records.get(key)
            if rec is None:
                raise OpenAIKeyError(404, "account_not_found", f"There is no account named {user_id!r} on this gateway.")
            gone = next((k for k in rec.openai_keys if k.fingerprint == fp), None)
            if gone is None:
                raise OpenAIKeyError(404, "key_not_found", "There is no such key on this account (already revoked?).")
            records[key] = dataclasses.replace(rec, openai_keys=tuple(k for k in rec.openai_keys if k.fingerprint != fp),
                                               updated_at=_now_utc_iso())
            self._save_store_unlocked(records, reservations)
            return gone

    def clear_openai_key_seals(self) -> int:
        """Every key becomes hash-only (the admin turned owner reveal off): returns how many keys
        were revealable. The caller erases the sealed copies."""
        changed = 0
        with self._lock:
            records, reservations = self._load_store_unlocked()
            for key, rec in list(records.items()):
                if any(k.sealed for k in rec.openai_keys):
                    changed += sum(1 for k in rec.openai_keys if k.sealed)
                    records[key] = dataclasses.replace(
                        rec, openai_keys=tuple(dataclasses.replace(k, sealed=False) for k in rec.openai_keys))
            if changed:
                self._save_store_unlocked(records, reservations)
        return changed

    def openai_key_fingerprints(self) -> frozenset:
        with self._lock:
            records = self._load_unlocked()
        return frozenset(k.fingerprint for r in records.values() for k in r.openai_keys)

    def openai_key_owner(self, key: str) -> Optional[tuple[GatewayUserRecord, OpenAIKeyRecord]]:
        """The account and named key this text is, whatever the account's state, or None. One
        PBKDF2 check per key with the same fingerprint (normally one), never a scan of every hash."""
        if not key:
            return None
        fp = token_fingerprint(key)
        with self._lock:
            records = self._load_unlocked()
        for rec in records.values():
            for item in rec.openai_keys:
                if item.fingerprint == fp and verify_gateway_token(key, item.key_hash):
                    return rec, item
        return None

    def set_password(
        self, *, user_id: str, tenant_id: str = "default", password_hash: str, display_name: Optional[str] = None
    ) -> GatewayUserRecord:
        """Store (or with "" remove) the account's password hash; optionally its display name.
        Entities never hold a password (their door identity is not a sign-in)."""
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        with self._lock:
            records, reservations = self._load_store_unlocked()
            rec = records.get(key)
            if rec is None:
                raise KeyError(f"Gateway user not found: {tenant_id}/{user_id}")
            if rec.principal_kind == "entity":
                raise EntityPrincipalGuardError(
                    f"'{rec.user_id}' is a summoned entity: entities sign in through their door, never with a password"
                )
            now = _now_utc_iso()
            changes: dict[str, Any] = {
                "password_hash": str(password_hash or ""),
                "password_set_at": now if password_hash else "",
                "updated_at": now,
            }
            if display_name is not None:
                changes["display_name"] = normalize_display_name(display_name)
            updated = dataclasses.replace(rec, **changes)
            records[key] = updated
            self._save_store_unlocked(records, reservations)
        _revoke_terminal_tokens(updated)  # a new (or removed) password: its terminal windows stop
        return updated

    def set_display_name(self, *, user_id: str, tenant_id: str = "default", display_name: str) -> GatewayUserRecord:
        key = f"{safe_principal_component(tenant_id, default='default')}:{safe_principal_component(user_id, default='')}"
        with self._lock:
            records, reservations = self._load_store_unlocked()
            rec = records.get(key)
            if rec is None:
                raise KeyError(f"Gateway user not found: {tenant_id}/{user_id}")
            updated = dataclasses.replace(rec, display_name=normalize_display_name(display_name), updated_at=_now_utc_iso())
            records[key] = updated
            self._save_store_unlocked(records, reservations)
            return updated

    def find_sign_in_account(self, account: str, *, tenant_id: str = "default") -> Optional[GatewayUserRecord]:
        """The human account a sign-in form's "account" names: its account id, else the ONE
        account in the tenant whose display name matches (case-insensitive). Any state; the
        caller checks enabled/archived."""
        text = str(account or "").strip()
        if not text:
            return None
        tenant0 = safe_principal_component(tenant_id, default="default")
        with self._lock:
            records = self._load_unlocked()
        user0 = safe_principal_component(text, default="")
        rec = records.get(f"{tenant0}:{user0}") if user0 else None
        if rec is not None and rec.principal_kind != "entity":
            return rec
        wanted = normalize_display_name(text).casefold()
        matches = [
            r for r in records.values()
            if r.tenant_id == tenant0 and r.principal_kind != "entity" and r.display_name and r.display_name.casefold() == wanted
        ]
        return matches[0] if len(matches) == 1 else None

    def authenticate(self, token: str) -> Optional[GatewayPrincipal]:
        if not token:
            return None
        with self._lock:
            records = self._load_unlocked()
        fp = token_fingerprint(token)
        for rec in records.values():
            if not rec.enabled or rec.archived or not rec.token_hash:
                continue
            if verify_gateway_token(token, rec.token_hash):
                return rec.to_principal(token_fingerprint_value=fp)
        return None
