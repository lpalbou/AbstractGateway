"""Gateway security middleware (backlog 309).

Security goals (v0):
- Bearer token auth for gateway endpoints (mutating + read endpoints by default).
- Origin allowlist checks when Origin is present (DNS rebinding / browser-origin defense).
- Abuse resistance: request body limits, concurrency limits, auth failure lockouts.

Design constraints:
- Must not break durability semantics (command idempotency, replay-first ledger).
- Must stay dependency-light (stdlib + Starlette/FastAPI already in the server).
"""

from __future__ import annotations

import asyncio
import datetime
import fnmatch
import hmac
import hashlib
import json
import logging
import os
import threading
import time
import uuid
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

from ..shutdown_drain import began as _shutdown_began
from ..work_pools import off_loop
from ..users import GatewayUserRegistry, gateway_user_auth_enabled, token_fingerprint
from .principal import (
    GatewayPrincipal,
    local_admin_principal,
    local_readonly_principal,
    reset_current_gateway_principal,
    set_current_gateway_principal,
)
from .authorization import authorize_gateway_principal, gateway_route_authorization_requirement
from .sessions import (
    GatewaySessionStore,
    gateway_csrf_header_name,
    gateway_session_header_name,
    gateway_session_id_from_cookie_header,
    gateway_session_id_from_value,
    legacy_token_fingerprints,
)

logger = logging.getLogger(__name__)

_AUDIT_LOCK = threading.Lock()


def _as_bool(raw: Any, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if not s:
        return default
    if s in {"1", "true", "yes", "on"}:
        return True
    if s in {"0", "false", "no", "off"}:
        return False
    return default


def _split_csv(raw: Optional[str]) -> list[str]:
    if raw is None:
        return []
    out: list[str] = []
    for part in str(raw).split(","):
        p = part.strip()
        if p:
            out.append(p)
    return out


def _is_loopback_ip(host: str) -> bool:
    h = str(host or "").strip().lower()
    if h in {"localhost", "testclient"}:
        return True
    # Dual-stack binds (`--host ::`) hand a v4 client over as ::ffff:127.0.0.1;
    # 127.0.0.0/8 aliases (WSL, some distros) are loopback too.
    if h.startswith("::ffff:"):
        h = h[len("::ffff:"):]
    try:
        import ipaddress

        return bool(ipaddress.ip_address(h).is_loopback)
    except ValueError:
        return False


def _is_loopback_address(host: str) -> bool:
    """A real loopback IP address (never a name): the peer of a proxy on this machine."""
    h = str(host or "").strip().lower()
    if h.startswith("::ffff:"):
        h = h[len("::ffff:"):]
    try:
        import ipaddress

        return bool(ipaddress.ip_address(h).is_loopback)
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Ephemeral loopback-only admin tokens (desktop tray helper, 2026-09-05)
#
# The gateway mints one random token per process for the tray helper it
# spawns, hands it over on the child's stdin, and registers it here. The
# token is accepted ONLY when the request's raw socket peer is loopback —
# never through X-Forwarded-For, whatever `trust_proxy` says — and only for
# this process's lifetime (nothing is written to disk). It resolves to the
# same local admin principal as the static operator token. Registry access
# is constant-time per token like `_token_valid`.
# ---------------------------------------------------------------------------

_EPHEMERAL_TOKENS_LOCK = threading.Lock()
_EPHEMERAL_TOKENS: Dict[str, str] = {}  # token -> label
# token -> the principal it acts as (a terminal app
# opened from the console signs in as the CALLER, not as the operator). A
# token without an entry here is the tray's: the local admin principal.
_EPHEMERAL_PRINCIPALS: Dict[str, Any] = {}


def register_ephemeral_loopback_token(token: str, *, label: str, principal: Any = None) -> None:
    tok = str(token or "").strip()
    if len(tok) < 16:
        raise ValueError("ephemeral loopback tokens must be at least 16 characters")
    with _EPHEMERAL_TOKENS_LOCK:
        _EPHEMERAL_TOKENS[tok] = str(label or "ephemeral")
        if principal is not None:
            _EPHEMERAL_PRINCIPALS[tok] = principal
        else:
            _EPHEMERAL_PRINCIPALS.pop(tok, None)


def revoke_ephemeral_tokens_for(tenant_id: str, user_id: str) -> int:
    """Revoke every loopback token bound to this person (their terminal windows'), except the
    local terminal credential (a file credential of the built-in admin, renewed by deleting the
    file). Called when the account is disabled or archived, its token or password changes, or
    the person signs out: a revoked token never comes back. Returns how many were revoked."""
    with _EPHEMERAL_TOKENS_LOCK:
        victims = [
            t for t, p in _EPHEMERAL_PRINCIPALS.items()
            if _EPHEMERAL_TOKENS.get(t) != LOCAL_TERMINAL_LABEL
            and str(getattr(p, "tenant_id", "") or "default") == str(tenant_id or "default")
            and str(getattr(p, "user_id", "")) == str(user_id)
        ]
        for t in victims:
            _EPHEMERAL_TOKENS.pop(t, None)
            _EPHEMERAL_PRINCIPALS.pop(t, None)
    return len(victims)


def revoke_ephemeral_loopback_token(token: str) -> None:
    with _EPHEMERAL_TOKENS_LOCK:
        _EPHEMERAL_TOKENS.pop(str(token or "").strip(), None)
        _EPHEMERAL_PRINCIPALS.pop(str(token or "").strip(), None)


def ephemeral_loopback_identity(token: str, *, peer_ip: Optional[str]) -> Optional[Tuple[str, Any]]:
    """(label, principal or None) for a registered token presented by a
    loopback SOCKET peer; None otherwise. Constant-time per token."""
    if not token or not _is_loopback_ip(str(peer_ip or "")):
        return None
    with _EPHEMERAL_TOKENS_LOCK:
        candidates = list(_EPHEMERAL_TOKENS.items())
        principals = dict(_EPHEMERAL_PRINCIPALS)
    found: Optional[Tuple[str, Any]] = None
    for t, label in candidates:
        if hmac.compare_digest(str(token), str(t)):
            found = (label, principals.get(t))
    return found


# The local terminal credential (local_terminal.py) is one entry of this
# registry under LOCAL_TERMINAL_LABEL. Its token lives in a file and outlives a
# terminal session, so it carries two more conditions than the other entries
# (GatewaySecurityMiddleware._authenticate_token): the request comes STRAIGHT
# from this computer (`_direct_from_this_machine`: no relaying proxy, such as
# the `tailscale serve` the gateway runs in front of itself), and the account
# it acts as is still active at that request.
LOCAL_TERMINAL_LABEL = "local-terminal"
# The operator's own credentials: the shared token the gateway was started with and the desktop
# tray's process token. They act as the operator identity (`local_admin_principal`, default/admin)
# whatever accounts exist, are not an account of the registry, and are never looked up there.
TRAY_SOURCE = "loopback-ephemeral:desktop-tray"
OPERATOR_SOURCES = frozenset({"legacy-token", TRAY_SOURCE})
# Its public proof route (routes/local_terminal.py): no sign-in, no audit line.
LOCAL_TERMINAL_PROOF_PATH = "/api/gateway/local-terminal/proof"

# Every header a relaying HTTP proxy adds (never one a local client sends):
# `tailscale serve` sets X-Forwarded-For/-Host/-Proto (and Tailscale-User-*,
# Tailscale-Headers-Info, Tailscale-App-Capabilities for a tailnet user);
# Cloudflare Tunnel (cloudflared) Cf-Connecting-Ip, Cf-Ray, Cf-Visitor, CDN-Loop
# and X-Forwarded-*; nginx configs X-Real-IP, X-Forwarded-*, X-Client-IP,
# True-Client-IP, ingress-nginx X-Original-Forwarded-For, X-Forwarded-Scheme,
# X-Scheme; Caddy, Apache and others Forwarded or Via; the framework's app
# servers their marker. One of them on a request = it was relayed, whoever sits
# behind the proxy.
_RELAY_HEADERS = frozenset({
    b"forwarded", b"via", b"x-real-ip", b"x-client-ip", b"true-client-ip",
    b"x-forwarded-for", b"x-forwarded-host", b"x-forwarded-proto", b"x-forwarded-port", b"x-forwarded-server",
    b"x-forwarded-scheme", b"x-scheme", b"x-original-forwarded-for",
    b"cf-connecting-ip", b"cf-ray", b"cf-visitor", b"cdn-loop",
    b"x-abstractframework-app-proxy",
    b"tailscale-user-login", b"tailscale-user-name", b"tailscale-user-profile-pic", b"tailscale-app-capabilities",
    b"tailscale-headers-info",
})


def _is_loopback_authority(value: str) -> bool:
    """A Host header that names this computer's loopback: `127.0.0.1[:port]`
    (any 127/8 address), `[::1][:port]` or `localhost[:port]`, nothing else."""
    h = str(value or "").strip().lower()
    if h.startswith("["):
        end = h.find("]")
        if end < 0:
            return False
        name, rest = h[1:end], h[end + 1:]
    else:
        name, sep, port = h.partition(":")
        rest = sep + port
    if rest and not (rest.startswith(":") and rest[1:].isdigit()):
        return False
    return name == "localhost" or _is_loopback_address(name)


def ephemeral_loopback_token_valid(token: str, *, peer_ip: Optional[str]) -> bool:
    """Constant-time membership check, gated on a loopback SOCKET peer."""
    if not token or not _is_loopback_ip(str(peer_ip or "")):
        return False
    with _EPHEMERAL_TOKENS_LOCK:
        candidates = list(_EPHEMERAL_TOKENS.keys())
    for t in candidates:
        if hmac.compare_digest(str(token), str(t)):
            return True
    return False


def _env(name: str, fallback: Optional[str] = None) -> Optional[str]:
    v = os.getenv(name)
    if v is not None and str(v).strip():
        return v
    if fallback:
        v2 = os.getenv(fallback)
        if v2 is not None and str(v2).strip():
            return v2
    return None


def _now_utc_iso() -> str:
    try:
        return datetime.datetime.now(datetime.timezone.utc).isoformat()
    except Exception:
        # Best-effort: avoid ever throwing in security middleware.
        return ""


def _sha256_hex(text: str) -> str:
    try:
        h = hashlib.sha256()
        h.update(str(text or "").encode("utf-8", errors="ignore"))
        return h.hexdigest()
    except Exception:
        return ""


def _audit_data_dir_from_env() -> Path:
    raw = (
        os.getenv("ABSTRACTGATEWAY_DATA_DIR")
        or os.getenv("ABSTRACTFLOW_RUNTIME_DIR")
        or os.getenv("ABSTRACTFLOW_GATEWAY_DATA_DIR")
    )
    try:
        if not raw or not str(raw).strip():
            from ..host_paths import default_data_dir

            return default_data_dir()
        return Path(str(raw)).expanduser().resolve()
    except Exception:
        return Path("./runtime").resolve()


def _audit_log_enabled(*, default: bool) -> bool:
    raw = os.getenv("ABSTRACTGATEWAY_AUDIT_LOG")
    if raw is None:
        return bool(default)
    return _as_bool(raw, bool(default))


def _audit_log_max_bytes() -> int:
    raw = os.getenv("ABSTRACTGATEWAY_AUDIT_LOG_MAX_BYTES") or ""
    try:
        v = int(str(raw).strip())
        return max(0, v)
    except Exception:
        # Default: 50MB (bounded, but large enough for multi-day local dev).
        return 50 * 1024 * 1024


def _audit_log_rotations() -> int:
    raw = os.getenv("ABSTRACTGATEWAY_AUDIT_LOG_ROTATIONS") or ""
    try:
        v = int(str(raw).strip())
        return max(0, min(200, v))
    except Exception:
        return 10


def _audit_header_allowlist() -> Tuple[str, ...]:
    raw = os.getenv("ABSTRACTGATEWAY_AUDIT_LOG_HEADERS") or ""
    if not str(raw).strip():
        return ("x-client-id", "x-client-version", "x-forwarded-for")
    out: list[str] = []
    for part in str(raw).split(","):
        p = part.strip().lower()
        if p:
            out.append(p)
    return tuple(out)


def _audit_redact_query(query_string: bytes) -> str:
    # Do not log full query params by default (can contain secrets). Keep only keys.
    try:
        qs = (query_string or b"").decode("utf-8", errors="replace")
    except Exception:
        return ""
    if not qs:
        return ""
    # Parse best-effort without importing urllib for speed/robustness.
    parts = []
    for kv in qs.split("&"):
        if not kv:
            continue
        k = kv.split("=", 1)[0].strip()
        if k:
            parts.append(k)
    if not parts:
        return ""
    parts = parts[:50]
    return "&".join([f"{k}=<redacted>" for k in parts])


@dataclass(frozen=True)
class GatewayAuthPolicy:
    """Configuration for the Run Gateway security layer."""

    # Enable/disable middleware entirely (escape hatch).
    enabled: bool = True

    # Auth tokens (shared secret list; any token is accepted).
    tokens: Tuple[str, ...] = ()

    # File-backed user registry auth. When enabled, bearer tokens resolve to
    # concrete principals and request-scoped Gateway services.
    user_auth_enabled: bool = False

    # Default: protect both reads and writes.
    protect_read_endpoints: bool = True
    protect_write_endpoints: bool = True

    # Dev-only convenience: allow unauthenticated reads *from loopback only*.
    dev_allow_unauthenticated_reads_on_loopback: bool = False

    # Origin allowlist. Only applied when Origin header is present.
    # Supports '*' suffix wildcard for prefix matches (e.g., 'http://localhost:*').
    allowed_origins: Tuple[str, ...] = ("http://localhost:*", "http://127.0.0.1:*")

    # Abuse resistance.
    #
    # 10MB, not the former 256KB. This limit is abuse resistance for API calls,
    # but VisualFlow documents go through the same write path, and a saved flow
    # is a whole authored artifact rather than a request payload: the editor
    # expands every flow on load (template pin docs, canonical pins, regenerated
    # code bodies), so a shipped 92-node example serializes to ~308KB and could
    # never be saved again after a single edit. Refusing to store a user's work
    # is a far worse outcome than accepting a large document.
    max_body_bytes: int = 10 * 1024 * 1024
    # Upload endpoints can legitimately exceed `max_body_bytes` (multipart). 0 means "auto"
    # (derived from the explicit endpoint caps).
    max_upload_body_bytes: int = 0
    # Endpoint caps (mirrors /attachments/upload and /bundles/upload defaults).
    max_attachment_bytes: int = 25 * 1024 * 1024
    max_bundle_bytes: int = 75 * 1024 * 1024
    # 256, not the former 64 (2026-12-30 incident review): slots are cheap
    # once they recycle on disconnect, and one box runs a tray, seven browser
    # apps and several agent seats. The accidental protection the small pool
    # gave the 40-thread sync-route pool and the 4-thread heavy pool is now
    # explicit occupancy visibility instead (concurrency_snapshot, the 429
    # detail); revisit upward once the heavy-pool starvation lane lands.
    max_concurrency: int = 256
    # Fairness: one CREDENTIAL (token fingerprint / session / source — NOT
    # one principal: everything local resolves to the one "admin" principal,
    # so a per-principal cap would be a single shared bucket) cannot hold the
    # whole pool. 0 disables the cap.
    max_concurrency_per_credential: int = 64
    max_sse_connections: int = 32

    # Auth failure lockout. Threshold is per-IP and one box runs MANY apps
    # (c2341): 10 presented-invalid credentials within the decay window is
    # still instant refusal for a brute-forcer (exponential backoff from
    # there), while a stale cookie in one app no longer locks the machine.
    lockout_after_failures: int = 10
    lockout_base_s: float = 1.0
    lockout_max_s: float = 60.0

    # Proxy trust (X-Forwarded-For)
    trust_proxy: bool = False


def load_gateway_auth_policy_from_env() -> GatewayAuthPolicy:
    """Load GatewayAuthPolicy from environment variables.

    Canonical env vars:
    - ABSTRACTGATEWAY_SECURITY=1|0
    - ABSTRACTGATEWAY_AUTH_TOKEN / ABSTRACTGATEWAY_AUTH_TOKENS (comma-separated)
    - ABSTRACTGATEWAY_PROTECT_READ=1|0
    - ABSTRACTGATEWAY_PROTECT_WRITE=1|0
    - ABSTRACTGATEWAY_DEV_READ_NO_AUTH=1|0 (loopback only)
    - ABSTRACTGATEWAY_ALLOWED_ORIGINS (comma-separated; supports '*' suffix wildcard)
    - ABSTRACTGATEWAY_MAX_BODY_BYTES
    - ABSTRACTGATEWAY_MAX_UPLOAD_BODY_BYTES
    - ABSTRACTGATEWAY_MAX_ATTACHMENT_BYTES
    - ABSTRACTGATEWAY_MAX_BUNDLE_BYTES
    - ABSTRACTGATEWAY_MAX_CONCURRENCY (deprecated, ADR 0056: use `serve
      --max-concurrency` or the stored `limits.max_concurrency` setting)
    - ABSTRACTGATEWAY_MAX_SSE (deprecated likewise: `--max-streams` /
      `limits.max_streams`)
    - ABSTRACTGATEWAY_LOCKOUT_AFTER
    - ABSTRACTGATEWAY_LOCKOUT_BASE_S
    - ABSTRACTGATEWAY_LOCKOUT_MAX_S
    - ABSTRACTGATEWAY_TRUST_PROXY=1|0

    Compatibility fallbacks (legacy):
    - ABSTRACTFLOW_GATEWAY_*
    """

    enabled = _as_bool(_env("ABSTRACTGATEWAY_SECURITY", "ABSTRACTFLOW_GATEWAY_SECURITY") or "1", True)

    tokens = []
    tokens.extend(_split_csv(_env("ABSTRACTGATEWAY_AUTH_TOKEN", "ABSTRACTFLOW_GATEWAY_AUTH_TOKEN")))
    tokens.extend(_split_csv(_env("ABSTRACTGATEWAY_AUTH_TOKENS", "ABSTRACTFLOW_GATEWAY_AUTH_TOKENS")))
    # Deduplicate while preserving order
    seen: set[str] = set()
    tokens2: list[str] = []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            tokens2.append(t)

    protect_read = _as_bool(_env("ABSTRACTGATEWAY_PROTECT_READ", "ABSTRACTFLOW_GATEWAY_PROTECT_READ") or "1", True)
    protect_write = _as_bool(_env("ABSTRACTGATEWAY_PROTECT_WRITE", "ABSTRACTFLOW_GATEWAY_PROTECT_WRITE") or "1", True)
    dev_read_no_auth = _as_bool(_env("ABSTRACTGATEWAY_DEV_READ_NO_AUTH", "ABSTRACTFLOW_GATEWAY_DEV_READ_NO_AUTH") or "0", False)

    allowed_origins_raw = _env("ABSTRACTGATEWAY_ALLOWED_ORIGINS", "ABSTRACTFLOW_GATEWAY_ALLOWED_ORIGINS")
    allowed_origins = (
        tuple(_split_csv(allowed_origins_raw))
        if allowed_origins_raw
        else ("http://localhost:*", "http://127.0.0.1:*")
    )

    def _as_int(name: str, fallback: str, default: int) -> int:
        raw = _env(name, fallback)
        if raw is None or not str(raw).strip():
            return default
        try:
            return int(str(raw).strip())
        except Exception:
            return default

    def _as_float(name: str, fallback: str, default: float) -> float:
        raw = _env(name, fallback)
        if raw is None or not str(raw).strip():
            return default
        try:
            return float(str(raw).strip())
        except Exception:
            return default

    max_body = _as_int("ABSTRACTGATEWAY_MAX_BODY_BYTES", "ABSTRACTFLOW_GATEWAY_MAX_BODY_BYTES", 10 * 1024 * 1024)
    max_upload_body = _as_int("ABSTRACTGATEWAY_MAX_UPLOAD_BODY_BYTES", "ABSTRACTFLOW_GATEWAY_MAX_UPLOAD_BODY_BYTES", 0)
    max_attach = _as_int(
        "ABSTRACTGATEWAY_MAX_ATTACHMENT_BYTES",
        "ABSTRACTFLOW_GATEWAY_MAX_ATTACHMENT_BYTES",
        25 * 1024 * 1024,
    )
    max_bundle = _as_int(
        "ABSTRACTGATEWAY_MAX_BUNDLE_BYTES",
        "ABSTRACTFLOW_GATEWAY_MAX_BUNDLE_BYTES",
        75 * 1024 * 1024,
    )
    # Concurrency limits are flags and stored settings (ADR 0056): the serve
    # flags travel the launch-settings seam because uvicorn imports the app
    # by string and this loader runs at import. The old env spellings remain
    # as deprecated fallbacks that warn (resolve_concurrency_limit).
    from ..runtime_config import (
        MAX_CONCURRENCY_KEY,
        MAX_PER_CREDENTIAL_KEY,
        MAX_STREAMS_KEY,
        resolve_concurrency_limit,
    )

    data_dir = _audit_data_dir_from_env()
    try:
        max_conc = int(resolve_concurrency_limit(data_dir, MAX_CONCURRENCY_KEY)["value"])
        max_per_cred = int(resolve_concurrency_limit(data_dir, MAX_PER_CREDENTIAL_KEY)["value"])
        max_sse = int(resolve_concurrency_limit(data_dir, MAX_STREAMS_KEY)["value"])
    except Exception:
        logging.getLogger("abstractgateway.security").exception(
            "#FALLBACK concurrency limits unreadable — using the defaults (256 / 64 / 32)"
        )
        max_conc, max_per_cred, max_sse = 256, 64, 32
    lockout_after = _as_int("ABSTRACTGATEWAY_LOCKOUT_AFTER", "ABSTRACTFLOW_GATEWAY_LOCKOUT_AFTER", 10)
    lockout_base = _as_float("ABSTRACTGATEWAY_LOCKOUT_BASE_S", "ABSTRACTFLOW_GATEWAY_LOCKOUT_BASE_S", 1.0)
    lockout_max = _as_float("ABSTRACTGATEWAY_LOCKOUT_MAX_S", "ABSTRACTFLOW_GATEWAY_LOCKOUT_MAX_S", 60.0)
    trust_proxy = _as_bool(_env("ABSTRACTGATEWAY_TRUST_PROXY", "ABSTRACTFLOW_GATEWAY_TRUST_PROXY") or "0", False)
    user_auth = gateway_user_auth_enabled()

    return GatewayAuthPolicy(
        enabled=enabled,
        tokens=tuple(tokens2),
        user_auth_enabled=bool(user_auth),
        protect_read_endpoints=bool(protect_read),
        protect_write_endpoints=bool(protect_write),
        dev_allow_unauthenticated_reads_on_loopback=bool(dev_read_no_auth),
        allowed_origins=tuple(allowed_origins),
        max_body_bytes=max(0, int(max_body)),
        max_upload_body_bytes=max(0, int(max_upload_body)),
        max_attachment_bytes=max(1, int(max_attach)) if int(max_attach) > 0 else 25 * 1024 * 1024,
        max_bundle_bytes=max(1, int(max_bundle)) if int(max_bundle) > 0 else 75 * 1024 * 1024,
        max_concurrency=max(1, int(max_conc)),
        max_concurrency_per_credential=max(0, int(max_per_cred)),
        max_sse_connections=max(1, int(max_sse)),
        lockout_after_failures=max(1, int(lockout_after)),
        lockout_base_s=max(0.0, float(lockout_base)),
        lockout_max_s=max(0.0, float(lockout_max)),
        trust_proxy=bool(trust_proxy),
    )


class _AuthLockoutTracker:
    """In-memory auth failure tracker (v0).

    This is intentionally process-local. In production, prefer infra-level rate limiting
    at the reverse proxy + WAF, and treat this as a safety net.

    SEMANTICS (operator incident 2026-07-15, c2341 — every app on the box
    answered 429): the tracker throttles CREDENTIAL GUESSING, never
    presence. Only PRESENTED-and-invalid credentials count as failures;
    a request with no credential is a login prompt (401), not a guess —
    on a single machine every thin client feature-probes before sign-in,
    and counting those locked the shared loopback IP for everyone.
    Failures DECAY (a stale-cookie app retrying in the background must
    not ratchet the counter all day), and a VALID credential always
    passes and clears the state — enforced by the middleware ordering
    (verify first), which kills the deadlock where a locked IP rejected
    the very credentials that would have cleared it.
    """

    def __init__(
        self,
        *,
        after_failures: int,
        base_s: float,
        max_s: float,
        max_entries: int = 10_000,
        decay_s: float = 900.0,
    ) -> None:
        self._after = max(1, int(after_failures))
        self._base = max(0.0, float(base_s))
        self._max = max(0.0, float(max_s))
        self._max_entries = max(100, int(max_entries))
        self._decay_s = max(0.0, float(decay_s))
        self._lock = threading.Lock()
        # ip -> (fail_count, locked_until_epoch_s, last_failure_epoch_s)
        self._state: Dict[str, Tuple[int, float, float]] = {}

    def _decayed(self, ip: str, now: float) -> Tuple[int, float, float]:
        fc, until, last = self._state.get(ip, (0, 0.0, 0.0))
        # A quiet window resets the ratchet: old failures stop counting
        # toward the exponential backoff (all-day ratchet defect, c2341).
        if self._decay_s > 0 and last > 0 and (now - last) > self._decay_s and until <= now:
            self._state.pop(ip, None)
            return (0, 0.0, 0.0)
        return (fc, until, last)

    def check_locked(self, ip: str) -> Optional[int]:
        now = time.time()
        with self._lock:
            _fc, until, _last = self._decayed(ip, now)
            if until > now:
                return int(max(0.0, until - now))
            return None

    def record_failure(self, ip: str) -> Optional[int]:
        now = time.time()
        with self._lock:
            if len(self._state) > self._max_entries:
                # best-effort pruning: drop arbitrary entries
                for k in list(self._state.keys())[:1000]:
                    self._state.pop(k, None)
            fc, until, _last = self._decayed(ip, now)
            fc += 1

            if fc < self._after:
                self._state[ip] = (fc, 0.0, now)
                return None

            # Exponential backoff from the threshold.
            exp = max(0, fc - self._after)
            lock_s = self._base * (2**exp) if self._base > 0 else 0.0
            if self._max > 0:
                lock_s = min(lock_s, self._max)
            until2 = now + lock_s
            self._state[ip] = (fc, until2, now)
            return int(lock_s)

    def record_success(self, ip: str) -> None:
        with self._lock:
            if ip in self._state:
                self._state.pop(ip, None)


_auth_scan_pool_lock = threading.Lock()
_auth_scan_executor: Any = None


def _auth_scan_pool(workers: int) -> Any:
    """The bearer-token registry scans' own pool (see GatewaySecurityMiddleware): never `light`.
    It stops with the other pools (`work_pools.shutdown_all`: queued scans cancelled, threads
    joined within the same bound); a pool already stopped is replaced on the next use."""
    global _auth_scan_executor
    with _auth_scan_pool_lock:
        if _auth_scan_executor is None or getattr(_auth_scan_executor, "_shutdown", False):
            from concurrent.futures import ThreadPoolExecutor

            from ..work_pools import register_extra_pool

            _auth_scan_executor = ThreadPoolExecutor(max_workers=max(1, int(workers)), thread_name_prefix="gw-auth-scan")
            register_extra_pool("auth-scan", _auth_scan_executor)
        return _auth_scan_executor


class _ScanCancelled(Exception):
    """The token's registry scan was cancelled because the gateway is stopping."""


# Long-lived stream routes hold STREAM-pool slots, never main-pool slots
# (2026-12-30 incident: /me/events/stream — hours-lived, one per app — held
# main-pool slots and dominated the oldest-held signal). A stream route is
# registered WHERE IT IS DEFINED (`register_stream_route`, called beside the
# route decorator), so the next stream cannot silently miss this set.
_STREAM_ROUTE_SUFFIXES: set = {
    "/ledger/stream",
    "/view/stream",
    "/voice/tts/stream",
}


def register_stream_route(suffix: str) -> None:
    """Mark a route path suffix as a long-lived stream (call beside the route
    definition). Stream requests use the stream pool and are exempt from the
    main pool's oldest-held diagnosis."""
    s = str(suffix or "").strip()
    if s:
        _STREAM_ROUTE_SUFFIXES.add(s)


# Last-writer-wins by design: one gateway process holds ONE security
# middleware; a test that builds several reads the newest one's snapshot.
_ACTIVE_MIDDLEWARE: Optional["weakref.ReferenceType"] = None


def concurrency_snapshot() -> Optional[Dict[str, Any]]:
    """Aggregate slot occupancy for /api/health (which sits OUTSIDE this
    middleware). Numbers only — no paths, no principals: the route is
    unauthenticated and must not leak what the gateway is doing."""
    mw = _ACTIVE_MIDDLEWARE() if _ACTIVE_MIDDLEWARE is not None else None
    if mw is None:
        return None
    now = time.time()
    main = [s for s in mw._slots.values() if not s.get("stream")]
    streams = sum(1 for s in mw._slots.values() if s.get("stream"))
    oldest = 0.0
    for s in main:
        age = now - float(s.get("acquired_at") or now)
        if age > oldest:
            oldest = age
    return {
        "used": len(main),
        "max": int(mw._policy.max_concurrency),
        "oldest_held_s": round(oldest, 1),
        "draining": int(mw._draining),
        "streams_used": int(streams),
        "streams_max": int(mw._policy.max_sse_connections),
    }


# Every synthetic receive is built in asgi_receive (the R13.1 structural
# guard keeps it that way: a hand-rolled replay that answers without
# suspending is how the 2026-10-04 event-loop spin came in).
from ..asgi_receive import bodyless_receive as _bodyless_receive
from ..asgi_receive import disconnect_tail as _disconnect_tail
from ..asgi_receive import tee_arm_after_body as _tee_arm_after_body


async def _watch_disconnect(receive, disconnected: "asyncio.Event") -> None:
    """Drain the real channel until it reports http.disconnect. A transport
    error from receive() counts as the client being gone — the watcher must
    never die unhandled (its wake is read as a departure signal).

    The middleware does not control the channel it is handed: a synthetic
    receive that answers every call immediately with end-of-body (the R13.1
    spin class — hand-rolled test replays do exactly this) must not let this
    loop monopolize the event loop. Two guards: after end-of-body the only
    message a conforming channel may deliver is http.disconnect, so a SECOND
    end-of-body ends the watch with no verdict (the handler's normal
    completion still releases the slot); and every iteration yields to the
    loop, because awaiting a coroutine that never suspends does not."""
    body_done = False
    try:
        while True:
            message = await receive()
            mtype = message.get("type")
            if mtype == "http.disconnect":
                disconnected.set()
                return
            if mtype == "http.request" and not message.get("more_body", False):
                if body_done:
                    logging.getLogger("abstractgateway.security").warning(
                        "disconnect watch ended with no verdict: the channel "
                        "answered a second end-of-body without suspending "
                        "(synthetic or non-conforming receive)"
                    )
                    return
                body_done = True
            await asyncio.sleep(0)
    except asyncio.CancelledError:
        # The handler finished first; the watch ends without a verdict.
        raise
    except Exception:
        disconnected.set()
        return


class GatewaySecurityMiddleware:
    """ASGI middleware to secure /api/gateway/* endpoints."""

    def __init__(self, app: Any, *, policy: GatewayAuthPolicy):
        self._app = app
        self._policy = policy
        self._sema = asyncio.Semaphore(int(policy.max_concurrency))
        self._sse_sema = asyncio.Semaphore(int(policy.max_sse_connections))
        # Held slots, keyed by an opaque per-request object: path, method,
        # acquired_at, state, stream, credential. Maintained ONLY by the
        # acquire/release path; read by _occupancy_detail (the 429 that says
        # WHY) and concurrency_snapshot (/api/health — 2026-12-30 incident:
        # 10h of blind 429s).
        self._slots: dict = {}
        # Slots held per (credential, pool): token fp / session / source,
        # "main" or "stream".
        self._cred_held: Dict[Any, int] = {}
        # A credential's writes still draining for gone clients: counted
        # against its cap at ADMISSION (adversarial review 4: without this,
        # a POST+disconnect loop multiplies server-side work unbounded).
        # Incremented in the drain branch, decremented ONLY by _reap.
        self._cred_draining: Dict[str, int] = {}
        # Writes whose client left: slot released, handler still finishing.
        self._draining: int = 0
        # STRONG references to abandoned handler tasks (asyncio holds tasks
        # weakly): without these, a draining write awaiting request-local
        # state is garbage-collected mid-write — "Task was destroyed but it
        # is pending", the torn write the drain path exists to prevent.
        self._abandoned: set = set()
        global _ACTIVE_MIDDLEWARE
        _ACTIVE_MIDDLEWARE = weakref.ref(self)
        self._lockouts = _AuthLockoutTracker(
            after_failures=policy.lockout_after_failures,
            base_s=policy.lockout_base_s,
            max_s=policy.lockout_max_s,
        )

        if policy.enabled:
            if policy.protect_write_endpoints and not policy.tokens and not policy.user_auth_enabled:
                logger.warning(
                    "Gateway security enabled, but no auth token configured "
                    "(ABSTRACTGATEWAY_AUTH_TOKEN). Mutating endpoints will be rejected."
                )

        self._audit_enabled = _audit_log_enabled(default=bool(policy.enabled))
        self._audit_max_bytes = int(_audit_log_max_bytes())
        self._audit_rotations = int(_audit_log_rotations())
        self._audit_headers = _audit_header_allowlist()

    def _audit_append(self, entry: Dict[str, Any]) -> None:
        if not self._audit_enabled:
            return
        try:
            line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        except Exception:
            return
        data = line.encode("utf-8", errors="replace")
        try:
            with _AUDIT_LOCK:
                path = (_audit_data_dir_from_env() / "audit_log.jsonl").resolve()
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                except Exception:
                    return

                # Rotate if needed (best-effort).
                try:
                    max_bytes = int(self._audit_max_bytes)
                except Exception:
                    max_bytes = 0
                if max_bytes > 0 and path.exists():
                    try:
                        size = int(path.stat().st_size)
                    except Exception:
                        size = 0
                    if size >= max_bytes:
                        ts = _now_utc_iso().replace(":", "").replace("-", "")
                        rotated = path.with_name(f"audit_log.{ts}.jsonl")
                        try:
                            path.replace(rotated)
                        except Exception:
                            # If rotation fails, keep appending to the same file.
                            pass
                        else:
                            # Best-effort pruning: keep only N rotated files.
                            keep = int(self._audit_rotations)
                            if keep > 0:
                                try:
                                    olds = sorted(
                                        path.parent.glob("audit_log.*.jsonl"),
                                        key=lambda p: p.name,
                                        reverse=True,
                                    )
                                    for p in olds[keep:]:
                                        try:
                                            p.unlink()
                                        except Exception:
                                            pass
                                except Exception:
                                    pass

                with open(path, "ab") as f:
                    f.write(data)
        except Exception:
            # Never break request handling due to audit logging.
            return

    # ---------------------------
    # Helpers
    # ---------------------------

    def _header(self, scope: dict, name: str) -> Optional[str]:
        key = name.lower().encode("utf-8")
        for k, v in scope.get("headers") or []:
            if k == key:
                try:
                    return v.decode("utf-8")
                except Exception:
                    return None
        return None

    # -- live reverse-proxy settings ------------------------------
    #
    # `allowed_origins` and `trust_proxy` are ALSO stored settings (network
    # exposure, POST /api/gateway/network), read per request so a console or
    # CLI change applies to the next request. Stored origins are ADDED to the
    # start-time list (an origins env value set at start overrides them).
    # Trust follows network_exposure.resolve_trust_proxy: the stored setting,
    # else the launch environment, else off - the same rule as the
    # same-machine check. Unreadable settings: the start-time policy alone
    # applies, logged at ERROR.

    def _live_reverse_proxy(self) -> Any:
        try:
            from ..network_exposure import live_reverse_proxy

            return live_reverse_proxy()
        except Exception as exc:  # noqa: BLE001
            if not getattr(self, "_live_proxy_error_logged", False):
                self._live_proxy_error_logged = True
                logger.error(
                    "#FALLBACK reverse-proxy settings unreadable (%s: %s): applying only the origins and proxy "
                    "trust this gateway was started with",
                    type(exc).__name__,
                    exc,
                )
            return None

    def _effective_allowed_origins(self) -> Tuple[str, ...]:
        base = tuple(self._policy.allowed_origins or ())
        live = self._live_reverse_proxy()
        if live is None or not live.extra_origins:
            return base
        return base + tuple(o for o in live.extra_origins if o not in base)

    def _effective_trust_proxy(self) -> bool:
        # One precedence everywhere (network_exposure.resolve_trust_proxy):
        # the stored setting, else the launch environment, else off. Only
        # when the settings cannot be read does the start-time value apply.
        live = self._live_reverse_proxy()
        if live is None:
            return bool(self._policy.trust_proxy)
        return bool(live.trust_proxy)

    def _client_ip(self, scope: dict) -> str:
        # X-Forwarded-For is believed from a proxy on THIS machine (loopback
        # peer: `tailscale serve`, a local nginx) by default; from any peer
        # only when the admin trusts proxies elsewhere (`trust_proxy`).
        xff = self._header(scope, "x-forwarded-for")
        if xff and (_is_loopback_address(self._socket_peer_ip(scope)) or self._effective_trust_proxy()):
            first = xff.split(",")[0].strip()
            if first:
                return first
        client = scope.get("client")
        if isinstance(client, (list, tuple)) and client and isinstance(client[0], str):
            return client[0]
        return "unknown"

    @staticmethod
    def _socket_peer_ip(scope: dict) -> str:
        """The RAW socket peer — deliberately ignores X-Forwarded-For (the
        ephemeral tray token must never be reachable through a proxy)."""
        client = scope.get("client")
        if isinstance(client, (list, tuple)) and client and isinstance(client[0], str):
            return client[0]
        return "unknown"

    @classmethod
    def _direct_from_this_machine(cls, scope: dict) -> bool:
        """The request came straight from a program on this computer: the
        socket peer is a loopback IP address, no header a relaying proxy adds
        is present (`_RELAY_HEADERS`), and the one Host header names loopback.

        A proxy on this computer connects from 127.0.0.1, so the peer alone
        proves nothing. `serve` lets uvicorn believe X-Forwarded-For from a
        loopback peer: a request `tailscale serve` relays already reaches here
        with the remote address as peer; and it also carries X-Forwarded-*
        and the remote Host (`<name>.ts.net`). Each of the three refuses it."""
        if not _is_loopback_address(cls._socket_peer_ip(scope)):
            return False
        host: Optional[str] = None
        for k, v in scope.get("headers") or []:
            name = bytes(k).lower()
            if name in _RELAY_HEADERS:
                return False
            if name == b"host":
                if host is not None:
                    return False
                host = bytes(v).decode("latin-1")
        return host is not None and _is_loopback_authority(host)

    def _active_account(self, principal: Any) -> Optional[GatewayPrincipal]:
        """The registry account `principal` names, as it is NOW (its roles
        included); None once it is gone, disabled or archived. The registry
        is read again only when its file changed (as `_registry_file_identity`)."""
        ident = self._registry_file_identity()
        cache = getattr(self, "_active_accounts", None)
        if cache is None or cache[0] != ident:
            cache = (ident, {})
            self._active_accounts = cache
        key = (str(principal.tenant_id), str(principal.user_id))
        if key in cache[1]:
            return cache[1][key]
        try:
            rec = GatewayUserRegistry().get_user(str(principal.user_id), tenant_id=str(principal.tenant_id))
        except Exception as e:  # noqa: BLE001 - an unreadable registry refuses, uncached
            logger.warning("Gateway user registry unreadable for a loopback terminal credential: %s", e)
            return None
        live = rec.to_principal() if rec is not None and rec.enabled and not rec.archived else None
        cache[1][key] = live
        return live

    def _origin_allowed(self, origin: str) -> bool:
        o = str(origin or "").strip()
        if not o:
            return True
        allowed = self._effective_allowed_origins()
        if not allowed:
            return False
        for pattern in allowed:
            p = str(pattern or "").strip()
            if not p:
                continue
            if p == "*":
                return True
            # Glob-style matching (fnmatch): supports patterns like
            # - http://localhost:*
            # - https://*.ngrok-free.app
            if any(ch in p for ch in ("*", "?", "[")):
                if fnmatch.fnmatchcase(o, p):
                    return True
                continue
            if o == p:
                return True
        return False

    def _https_same_origin(self, scope: dict, origin: str) -> bool:
        """An https page asking its own address: Origin `https://<Host>` on a
        request that itself arrived over TLS (scope scheme https/wss: native
        TLS, or X-Forwarded-Proto from a proxy on THIS machine, the only peer
        uvicorn believes it from, cli.py). This is `tailscale serve` (or any
        TLS-terminating reverse proxy here, Host preserved) in front of the
        loopback gateway. DNS rebinding cannot produce it: the Origin is
        written by the browser, and a rebound `https://evil.example` page
        would need a certificate for that name from the proxy here. A plain
        http Origin never qualifies (the rebinding case)."""
        from urllib.parse import urlsplit

        if str(scope.get("scheme") or "").lower() not in ("https", "wss"):
            return False
        try:
            o = urlsplit(str(origin).strip())
        except ValueError:
            return False
        if o.scheme != "https" or not o.netloc or o.path or o.query or o.fragment:
            return False
        host = str(self._header(scope, "host") or "").strip().lower()
        if not host:
            return False

        def norm(netloc: str) -> str:
            n = netloc.lower()
            return n[: -len(":443")] if n.endswith(":443") else n

        return norm(o.netloc) == norm(host)

    def _detected_origin(self, scope: dict, origin: str) -> bool:
        """A page served by this gateway at one of the addresses it detects
        on this machine (LAN IPs, `<name>.local`, the Tailscale name and IPs):
        `http://<detected host>:<this listener's port>`, or `https://<Tailscale
        name>` (`tailscale serve`). No manual origin entry is needed for them.
        DNS rebinding cannot produce it: a rebound page keeps its own name."""
        from urllib.parse import urlsplit

        try:
            o = urlsplit(str(origin).strip())
            port = o.port
        except ValueError:
            return False
        host = (o.hostname or "").lower()
        if not host or o.path or o.query or o.fragment:
            return False
        try:
            from ..network_exposure import detected_hosts

            known = detected_hosts()
        except Exception:  # noqa: BLE001 - discovery must never break a request
            return False
        if o.scheme == "http":
            server = scope.get("server")
            listen = server[1] if isinstance(server, (list, tuple)) and len(server) > 1 else None
            return host in known["hosts"] and listen is not None and (port or 80) == int(listen)
        if o.scheme == "https":
            return host in known["https_hosts"] and (port or 443) == 443
        return False

    def _origin_accepted(self, scope: dict, origin: str) -> bool:
        return (self._origin_allowed(origin) or self._https_same_origin(scope, origin)
                or self._detected_origin(scope, origin))

    async def _serve_openai_api(self, scope, receive, send, path: str) -> None:
        """`/v1/*`: resolve the caller's gateway token (their API key) into
        `state.gateway_principal`, count refused keys toward the lockout,
        and write one audit line per request (the OpenAI API page's logs)."""
        from ..core_endpoint import UsageCapture

        ip = self._client_ip(scope)
        started = time.time()
        request_id = (self._header(scope, "x-request-id") or "").strip() or uuid.uuid4().hex
        auth = self._header(scope, "authorization") or ""
        token = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ""
        # A named API key (backlog 1000) first: found by its fingerprint, so a key never pays the
        # registry's per-account PBKDF2 scan that a gateway token needs.
        named = self._openai_key_owner(token) if token else None
        key_item = None
        principal = None
        if named is not None:
            rec, key_item = named
            if rec.enabled and not rec.archived:
                import dataclasses

                principal = dataclasses.replace(rec.to_principal(token_fingerprint_value=key_item.fingerprint),
                                                source="openai-key")
        elif token:
            try:
                principal = await self._authenticate_token_off_loop(token, peer_ip=self._socket_peer_ip(scope), scope=scope)
            except _ScanCancelled:
                await self._send_json(send, status=503, payload={"error": {
                    "message": "The gateway is stopping; try again in a moment.", "type": "server_error", "param": None,
                    "code": "gateway_stopping"}}, headers=[(b"retry-after", b"1")])
                return
        if token and principal is None and named is None:
            wait = self._lockouts.check_locked(ip)
            if wait:
                await self._send_json(send, status=429, payload={"error": {
                    "message": "Too many refused keys from this address: try again later.",
                    "type": "rate_limit_error", "param": None, "code": "auth_lockout"}},
                    headers=[(b"retry-after", str(int(wait)).encode("utf-8"))])
                return
        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["gateway_principal"] = principal
            if key_item is not None:
                state["openai_key"] = {"label": key_item.label, "fingerprint": key_item.fingerprint}
        capture = UsageCapture()
        capture.request_start(self._header(scope, "content-type") or "")
        status = {"code": 0}

        async def _receive():
            message = await receive()
            if message.get("type") == "http.request":
                capture.request_chunk(message.get("body") or b"")
            return message

        async def _send(message):
            if message.get("type") == "http.response.start":
                status["code"] = int(message.get("status") or 0)
                capture.response_start(message)
                headers = list(message.get("headers") or [])
                if not any(bytes(k).lower() == b"x-request-id" for k, _ in headers):
                    headers.append((b"x-request-id", request_id.encode("utf-8")))
                message = dict(message, headers=headers)
            elif message.get("type") == "http.response.body":
                capture.response_chunk(message.get("body") or b"")
            await send(message)

        try:
            await self._app(scope, _receive, _send)
        finally:
            if token and principal is None and named is None and status["code"] == 401:
                self._lockouts.record_failure(ip)
            elif principal is not None:
                self._lockouts.record_success(ip)
            if key_item is not None:
                # Which app called: the key's name in this request's log line, and its last use.
                api_key_note = {"key_label": key_item.label, "key_fingerprint": key_item.fingerprint}
                if principal is not None:
                    try:
                        from ..openai_keys import record_use

                        await off_loop("light", record_use, key_item.fingerprint, str(ip))
                    except Exception:  # noqa: BLE001 - last-used is best effort, never breaks a request
                        pass
            else:
                api_key_note = {}
            note = state.get("openai_api") if isinstance(state, dict) else None
            note = note if isinstance(note, dict) else {}
            api: Dict[str, Any] = {"client": note.get("client") or ("refused" if status["code"] in (401, 403) else "unknown")}
            api.update(api_key_note)
            api.update(capture.summary())
            # A stream without stream_options.include_usage hides usage from the
            # client; the boundary still noted it for this log.
            if isinstance(note.get("usage"), dict):
                usage = note["usage"]
                for key, alt in (("prompt_tokens", "input_tokens"), ("completion_tokens", "output_tokens")):
                    value = usage.get(key, usage.get(alt))
                    if key not in api and isinstance(value, int):
                        api[key] = value
            run_id = (self._header(scope, "x-abstractcore-run-id") or "").strip()
            if run_id:
                api["run_id"] = run_id[:200]
            if note.get("client_class"):
                api["client_class"] = note["client_class"]
            if note.get("ended"):
                api["ended"] = note["ended"]
            # The request and response as recorded, credentials removed (the page's log rows expand to it).
            try:
                from ..core_endpoint import read_settings as _endpoint_settings
                from ..users import gateway_data_dir_from_env as _data_dir

                internal = _endpoint_settings(_data_dir()).token
            except Exception:  # noqa: BLE001 - the record must never break a request
                internal = ""
            try:
                api.update(capture.record(secrets=(token, internal)))
            except Exception:  # noqa: BLE001
                api["request"] = {"omitted": "could not be recorded"}
            entry: Dict[str, Any] = {
                "ts": _now_utc_iso(),
                "request_id": request_id,
                "ip": str(ip),
                "method": str(scope.get("method") or "GET").upper(),
                "path": path,
                "status": int(status["code"] or 0),
                "duration_ms": int(max(0.0, time.time() - started) * 1000.0),
                "openai_api": api,
            }
            if principal is not None:
                entry["principal_user_id"] = str(principal.user_id)
                entry["principal_tenant_id"] = str(principal.tenant_id)
                # Where the credential came from: `loopback-ephemeral:local-terminal` for this
                # computer's terminal sign-in, `user-registry` for the account's own token, ...
                entry["principal_source"] = str(principal.source)
            elif note.get("run_as"):
                # Open mode: the request ran as the account the admin chose; it is that account's.
                entry["principal_user_id"] = str(note["run_as"])
                entry["principal_tenant_id"] = "default"
                api["run_as"] = str(note["run_as"])
            ua = self._header(scope, "user-agent")
            if ua:
                entry["user_agent"] = str(ua)[:300]
            self._audit_append(entry)

    def _openai_key_owner(self, token: str):
        """(account record, named key) when `token` is a named API key of this gateway (any
        account state), else None. Successful lookups are cached like tokens: keyed on the key's
        SHA-256 and invalidated the instant the registry file changes, so a revoke applies at the
        next request."""
        if not token:
            return None
        registry_id = self._registry_file_identity()
        if registry_id == ("absent",):
            return None
        cache_key = hashlib.sha256(str(token).encode("utf-8", errors="ignore")).hexdigest()
        cache = getattr(self, "_key_cache", None)
        if cache is None:
            cache = {}
            self._key_cache = cache
        hit = cache.get(cache_key)
        if hit is not None and hit[0] == registry_id:
            return hit[1]
        try:
            found = GatewayUserRegistry().openai_key_owner(token)
        except Exception as e:  # noqa: BLE001
            logger.warning("Gateway named-key lookup failed: %s", e)
            return None
        if found is not None:
            if len(cache) >= self._AUTH_CACHE_MAX:
                cache.clear()
            cache[cache_key] = (registry_id, found)
        return found

    def _token_valid(self, token: str) -> bool:
        # Constant-time compare against any configured token.
        for t in self._policy.tokens:
            if hmac.compare_digest(str(token), str(t)):
                return True
        return False

    # -- verified-token cache (idle-CPU incident, framework c4144) ----------
    #
    # Under user auth, EVERY bearer request ran the registry scan FIRST:
    # per enabled record one PBKDF2 verification at 260k iterations
    # (~100ms CPU each) — ~0.5s of pure CPU per request on a 5-user
    # registry, even when the token was the static operator token that the
    # cheap constant-time compare would accept afterwards. A handful of
    # connected app pollers (observer board, entity app, assistant) burned
    # a full core on a gateway with ZERO runs. PBKDF2's cost is the point
    # AT REST (an exfiltrated users.json resists brute force); re-deriving
    # it per request adds nothing — the cache keys on the token's sha256
    # and invalidates the instant the registry FILE identity changes
    # (mtime_ns, ino, size — same-mtime rewrites still caught by inode),
    # so revocation/rotation takes effect at the next request exactly as
    # before. Only SUCCESSFUL authentications are cached: unknown tokens
    # stay uncacheable (the lockout layer owns brute force; a failure
    # cache would be an attacker-fillable map).

    _AUTH_CACHE_MAX = 256

    def _registry_file_identity(self) -> tuple:
        try:
            from ..users import gateway_user_registry_path_from_env

            st = gateway_user_registry_path_from_env().stat()
            return (st.st_mtime_ns, st.st_ino, st.st_size)
        except FileNotFoundError:
            return ("absent",)
        except Exception:
            return ("unreadable",)

    # ---------------------------------------------------------------- bearer tokens
    #
    # HEAD answered a bearer token in one synchronous function ON the event loop: the ephemeral
    # loopback rule (this caller's socket peer and scope), the cache of successful checks (keyed by
    # the token's SHA-256 and the registry file's identity), the registry scan (one PBKDF2-SHA256
    # of 260,000 iterations per account until the owner is found: 0.12 s each, 1.2 s for the ninth
    # account, during which the whole gateway stood still), then the shared operator token.
    #
    # The same steps, in the same order, now run like this (`_authenticate_token_off_loop`):
    # - everything that depends on the caller (the ephemeral rule with ITS peer and scope, the
    #   cache read with the registry identity IT observes, the shared operator token) runs on that
    #   caller's own request, on the loop, exactly as on HEAD (`_token_before_registry`,
    #   `_token_cache_hit`, `_token_after_registry`);
    # - only the registry scan runs in a thread (`_token_registry_scan`): a pure function of the
    #   token and the registry file, with no input from any request. It returns the principal and
    #   the registry identity it read (read again if the file changed during the scan);
    # - concurrent requests share a scan only when they present the same token AND observed the
    #   same registry identity on arrival: a request that arrives after an account was disabled
    #   (the file changed) never joins a scan that started before;
    # - scans run in their own pool of `AUTH_SCAN_WORKERS` threads, never the `light` pool: a flood
    #   of unknown tokens queues there (PBKDF2 releases the GIL: at most that many cores) while
    #   sign-ins, `/me` and streams keep their pool.
    # `_authenticate_token` (synchronous) is the same composition without the thread, for callers
    # that are not on the loop.

    AUTH_SCAN_WORKERS = 2

    def _token_user_auth(self) -> bool:
        return bool(self._policy.user_auth_enabled or gateway_user_auth_enabled())

    def _token_before_registry(
        self, token: str, *, peer_ip: Optional[str] = None, scope: Optional[dict] = None
    ) -> Tuple[bool, Optional[GatewayPrincipal]]:
        """(True, answer) when this caller's token is decided without the registry: empty, or an
        ephemeral loopback token presented by a loopback peer (HEAD's first step, unchanged:
        depends on THIS caller's peer and scope, so it is never shared). Else (False, None)."""
        if not token:
            return True, None
        # Ephemeral loopback token (tray helper): checked FIRST and never
        # cached — the cache is keyed on the token alone and a cached hit
        # would answer for a non-loopback peer later. Cheap (hmac compare),
        # so it also spares the PBKDF2 registry scan under user auth.
        ephemeral = ephemeral_loopback_identity(token, peer_ip=peer_ip) if peer_ip is not None else None
        if ephemeral is None:
            return False, None
        import dataclasses

        label, bound = ephemeral
        if label == LOCAL_TERMINAL_LABEL:
            # The local terminal credential: straight from this computer
            # only, and as the account is now (LOCAL_TERMINAL_LABEL).
            if scope is None or bound is None or not self._direct_from_this_machine(scope):
                return True, None
            live = self._active_account(bound)
            if live is None:
                return True, None
            return True, dataclasses.replace(live, token_fingerprint=token_fingerprint(token), source=f"loopback-ephemeral:{label}")
        if bound is not None:
            # A terminal app opened for a signed-in caller (apps_manager
            # launch-tui): that caller's own identity, never more, AS THE ACCOUNT IS NOW
            # (security review 2026-11-29): archived, disabled or gone -> refused; its roles
            # and scopes from the current record, not from when the window was opened. The
            # operator's shared token has no account record: its identity is kept.
            if getattr(bound, "source", "") not in OPERATOR_SOURCES:
                live = self._active_account(bound)
                if live is None:
                    return True, None
                bound = live
            return True, dataclasses.replace(bound, token_fingerprint=token_fingerprint(token), source=f"loopback-ephemeral:{label}")
        # Same identity as the operator (one operator, one world), but the
        # audit log must be able to tell the desktop helper from a human.
        return True, dataclasses.replace(
            local_admin_principal(token_fingerprint=token_fingerprint(token)),
            source=TRAY_SOURCE,
        )

    def _token_registry_id(self) -> tuple:
        return self._registry_file_identity() if self._token_user_auth() else ("no-user-auth",)

    def _token_cache_hit(self, token: str, registry_id: tuple) -> Optional[GatewayPrincipal]:
        cache = getattr(self, "_auth_cache", None)
        if cache is None:
            return None
        hit = cache.get(hashlib.sha256(str(token).encode("utf-8", errors="ignore")).hexdigest())
        if hit is not None and hit[0] == registry_id:
            return hit[1]
        return None

    def _token_registry_scan(self, token: str) -> Tuple[Optional[GatewayPrincipal], Optional[tuple]]:
        """THE shared, threaded step: the token against the account registry (PBKDF2 per account).
        Depends on the token and the registry file only. Returns (principal or None, the registry
        identity the answer was read under), or identity None when the file kept changing."""
        for _ in range(3):
            before = self._registry_file_identity()
            principal: Optional[GatewayPrincipal] = None
            try:
                principal = GatewayUserRegistry().authenticate(token)
            except Exception as e:
                logger.warning("Gateway user registry auth failed: %s", e)
            if self._registry_file_identity() == before:
                return principal, before
        return principal, None

    def _token_after_registry(
        self, token: str, principal: Optional[GatewayPrincipal], registry_id: Optional[tuple]
    ) -> Optional[GatewayPrincipal]:
        """HEAD's last steps, on the caller's own request: the shared operator token, then the
        cache of successful checks (under the registry identity the answer was read under)."""
        if principal is None and self._token_valid(token):
            principal = local_admin_principal(token_fingerprint=token_fingerprint(token))
        if principal is not None and registry_id is not None:
            cache = getattr(self, "_auth_cache", None)
            if cache is None:
                cache = {}
                self._auth_cache = cache
            if len(cache) >= self._AUTH_CACHE_MAX:
                cache.clear()  # tiny cardinality in practice; simplest bound
            cache[hashlib.sha256(str(token).encode("utf-8", errors="ignore")).hexdigest()] = (registry_id, principal)
        return principal

    def _authenticate_token(self, token: str, *, peer_ip: Optional[str] = None, scope: Optional[dict] = None) -> Optional[GatewayPrincipal]:
        """The principal a bearer token names, or None (synchronous: not for the event loop)."""
        decided, principal = self._token_before_registry(token, peer_ip=peer_ip, scope=scope)
        if decided:
            return principal
        registry_id = self._token_registry_id()
        hit = self._token_cache_hit(token, registry_id)
        if hit is not None:
            return hit
        scanned: Optional[GatewayPrincipal] = None
        if self._token_user_auth():
            scanned, registry_id = self._token_registry_scan(token)
        return self._token_after_registry(token, scanned, registry_id)

    async def _authenticate_token_off_loop(
        self, token: str, *, peer_ip: Optional[str] = None, scope: Optional[dict] = None
    ) -> Optional[GatewayPrincipal]:
        """`_authenticate_token` for a request handled ON the event loop (see the block above):
        only the registry scan leaves the loop, and only it is shared."""
        decided, principal = self._token_before_registry(token, peer_ip=peer_ip, scope=scope)
        if decided:
            return principal
        registry_id = self._token_registry_id()
        hit = self._token_cache_hit(token, registry_id)
        if hit is not None:
            return hit
        if not self._token_user_auth():
            return self._token_after_registry(token, None, registry_id)
        key = (hashlib.sha256(str(token).encode("utf-8", errors="ignore")).hexdigest(), registry_id)
        inflight = getattr(self, "_auth_inflight", None)
        if inflight is None:
            inflight = {}
            self._auth_inflight = inflight
        fut = inflight.get(key)
        if fut is None:
            loop = asyncio.get_running_loop()
            fut = loop.run_in_executor(_auth_scan_pool(self.AUTH_SCAN_WORKERS), self._token_registry_scan, token)
            inflight[key] = fut

            def _done(f: "asyncio.Future[Any]", k: tuple = key) -> None:
                if inflight.get(k) is f:
                    inflight.pop(k, None)
                if not f.cancelled():
                    f.exception()  # consumed even when every waiter went away

            fut.add_done_callback(_done)
        # One disconnected client must not cancel the scan another request waits for.
        try:
            scanned, read_id = await asyncio.shield(fut)
        except asyncio.CancelledError:
            if fut.cancelled():
                # Not this request: its scan, cancelled by the pools' stop (`work_pools.shutdown_all`).
                raise _ScanCancelled() from None
            raise
        return self._token_after_registry(token, scanned, read_id)

    def _authenticate_session_cookie(self, cookie_header: Optional[str]) -> Optional[tuple[GatewayPrincipal, str]]:
        session_id = gateway_session_id_from_cookie_header(cookie_header)
        if not session_id:
            return None
        principal = GatewaySessionStore().authenticate_session(
            session_id,
            legacy_token_fingerprints=legacy_token_fingerprints(tuple(self._policy.tokens or ())),
        )
        if principal is None:
            return None
        return principal, session_id

    def _authenticate_session_header(self, session_value: Optional[str]) -> Optional[tuple[GatewayPrincipal, str]]:
        session_id = gateway_session_id_from_value(session_value)
        if not session_id:
            return None
        principal = GatewaySessionStore().authenticate_session(
            session_id,
            legacy_token_fingerprints=legacy_token_fingerprints(tuple(self._policy.tokens or ())),
        )
        if principal is None:
            return None
        return principal, session_id

    def _public_auth_path(self, path: str, method: str) -> bool:
        p = path.rstrip("/")
        if method == "POST" and p in {"/api/gateway/session/login", "/api/gateway/session/claim"}:
            # /session/claim enforces its own loopback-peer rule in the route.
            return True
        if method == "POST" and p in {"/api/gateway/session/recovery/request", "/api/gateway/session/recovery/redeem"}:
            # Account recovery by email (mail/recovery.py): single-use hashed
            # codes, rate-limited per account and client address, a constant
            # answer (no enumeration).
            return True
        if p == "/api/gateway/session/onboarding" and method in {"GET", "HEAD", "POST"}:
            # First-run onboarding (routes/session_passwords.py): answers only while the data dir
            # is unclaimed, browser requests only, attempt-limited, and needs the setup code
            # unless the request comes straight from this machine.
            return True
        if method in {"GET", "HEAD"} and p == "/api/gateway/session/recovery":
            # Whether the sign-in page offers the email options: one gateway-wide
            # boolean, never per account.
            return True
        if method == "POST" and p == "/api/gateway/apps/desktop-handover":
            # The desktop Assistant has no credentials yet: the route itself
            # answers direct loopback callers only, with a one-time code.
            return True
        if method == "POST" and p == LOCAL_TERMINAL_PROOF_PATH:
            # routes/local_terminal.py: answers only a request straight from this computer
            # (404 otherwise), from memory, with a proof that never reveals the token.
            return True
        if method in {"GET", "HEAD"} and p == "/api/gateway/about":
            # Versions and project links only: no paths, no secrets.
            return True
        if self._signed_webhook_path(p, method):
            return True
        return False

    @staticmethod
    def _signed_webhook_path(path: str, method: str) -> bool:
        """The trigger webhook ingress (routes/triggers.py, framework backlog 1042): the
        Standard Webhooks signature with the connection's secret is the auth (no bearer token,
        no origin allowlist); rate limited and body capped in the route."""
        p = path.rstrip("/")
        prefix = "/api/gateway/triggers/webhooks/"
        return method == "POST" and p.startswith(prefix) and "/" not in p[len(prefix):] and bool(p[len(prefix):])

    def _route_authorization_requirement(self, path: str, method: str) -> Optional[dict[str, str]]:
        requirement = gateway_route_authorization_requirement(path, method)
        return requirement.public_dict() if requirement is not None else None

    async def _reject_forbidden_route(self, send, *, requirement: dict[str, str]) -> None:
        await self._send_json(
            send,
            status=403,
            payload={
                "detail": "Admin principal required",
                "reason_code": requirement.get("reason_code") or "admin_required",
                "required_role": "admin",
                "resource_class": requirement.get("resource") or "gateway",
                "action": requirement.get("action") or "",
            },
        )

    async def _send_json(
        self,
        send,
        *,
        status: int,
        payload: Dict[str, Any],
        headers: Optional[list[tuple[bytes, bytes]]] = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs = [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("utf-8")),
        ]
        if headers:
            hdrs.extend(headers)
        await send({"type": "http.response.start", "status": int(status), "headers": hdrs})
        await send({"type": "http.response.body", "body": body})

    async def _reject(
        self, send, *, status: int, detail: str, headers: Optional[list[tuple[bytes, bytes]]] = None
    ) -> None:
        await self._send_json(send, status=status, payload={"detail": detail}, headers=headers)

    def _occupancy_detail(self, *, stream: bool = False, authenticated: bool = True) -> str:
        """The 429 names the occupancy of the pool that REFUSED (a stream
        429 must not report the main pool), so the next 10-hour incident is
        a one-glance diagnosis. The oldest holder's method+path appears
        only for an ADMIN caller: under the user registry it is another
        user's activity (run ids, session paths), and public auth paths
        (login, onboarding) reach the semaphore with no principal at all —
        everyone else gets aggregate numbers only, the same rule as
        /api/health. (On a single-owner box every local caller resolves to
        the admin principal, so the diagnosis is as rich as before.)"""
        now = time.time()
        held_slots = [s for s in self._slots.values() if bool(s.get("stream")) == bool(stream)]
        cap = int(self._policy.max_sse_connections if stream else self._policy.max_concurrency)
        label = "stream limit" if stream else "concurrency limit"
        oldest = 0.0
        held = ""
        for s in held_slots:
            age = now - float(s.get("acquired_at") or now)
            if age > oldest:
                oldest = age
                held = f"{s.get('method')} {s.get('path')}"
        if held_slots:
            msg = f"Too Many Requests ({label}: {len(held_slots)}/{cap} in flight, oldest held {int(oldest)}s"
            if authenticated and held:
                msg += f": {held}"
            return msg + ")"
        return f"Too Many Requests ({label})"

    async def _try_acquire(self, sem: asyncio.Semaphore, *, timeout_s: float = 0.01) -> bool:
        try:
            await asyncio.wait_for(sem.acquire(), timeout=float(timeout_s))
            return True
        except Exception:
            return False

    # ---------------------------
    # ASGI entrypoint
    # ---------------------------

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self._app(scope, receive, send)

        path = str(scope.get("path") or "")
        if path.startswith("/core/") or path == "/v1" or path.startswith("/v1/"):
            # The OpenAI-compatible API (core_endpoint.py) and its deprecated
            # /core/v1 alias. Browser access follows the same live Network
            # origin policy as the Gateway API.
            origin = self._header(scope, "origin")
            # A browser SDK that sends a key may call from any page (the key is
            # the credential; no cookie rides along). Without a key, only the
            # accepted origins (Open mode from this gateway's own pages).
            keyed = (self._header(scope, "authorization") or "").lower().startswith("bearer ")
            if origin is not None and not keyed and not self._origin_accepted(scope, origin):
                if path.startswith("/core/"):
                    await self._reject(send, status=403, detail="Forbidden (origin not allowed)")
                else:
                    await self._send_json(send, status=403, payload={"error": {
                        "message": "This web page's origin may not use the API without a key.",
                        "type": "permission_error", "param": None, "code": "origin_not_allowed"}})
                return
            if path.startswith("/core/"):
                return await self._app(scope, receive, send)
            return await self._serve_openai_api(scope, receive, send, path)
        if not path.startswith("/api/gateway"):
            return await self._app(scope, receive, send)

        if not self._policy.enabled:
            return await self._app(scope, receive, send)

        method = str(scope.get("method") or "GET").upper()
        is_read = method in {"GET", "HEAD"}
        is_write = method in {"POST", "PUT", "PATCH", "DELETE"}
        ip = self._client_ip(scope)

        request_id = (self._header(scope, "x-request-id") or "").strip()
        if not request_id:
            request_id = uuid.uuid4().hex

        started_at_s = time.time()
        status_code: Optional[int] = None
        error: Optional[str] = None
        auth_required: bool = False
        presented_token_fp: str = ""
        principal: Optional[GatewayPrincipal] = None
        session_id: str = ""
        session_authenticated: bool = False

        response_started: bool = False
        # A drained write's audit row waits for the handler's real outcome
        # (the done-callback finalizes it; the outer finally skips it).
        audit_deferred: Dict[str, bool] = {"deferred": False}

        async def _send_wrapped(message: dict) -> None:
            nonlocal status_code, response_started
            if message.get("type") == "http.response.start":
                response_started = True
                try:
                    status_code = int(message.get("status") or 0)
                except Exception:
                    status_code = 0

                try:
                    hdrs = list(message.get("headers") or [])
                except Exception:
                    hdrs = []
                has_rid = False
                for k, _v in hdrs:
                    try:
                        if bytes(k).lower() == b"x-request-id":
                            has_rid = True
                            break
                    except Exception:
                        continue
                if not has_rid:
                    hdrs.append((b"x-request-id", str(request_id).encode("utf-8")))
                message = dict(message)
                message["headers"] = hdrs
            await send(message)

        def _finalize_audit() -> None:
            if not is_write or path == LOCAL_TERMINAL_PROOF_PATH:
                return
            if not self._audit_enabled:
                return
            now = time.time()
            duration_ms = int(max(0.0, (now - float(started_at_s))) * 1000.0)
            qs = scope.get("query_string") or b""
            entry: Dict[str, Any] = {
                "ts": _now_utc_iso(),
                "request_id": str(request_id),
                "ip": str(ip),
                "method": str(method),
                "path": str(path),
                "query": _audit_redact_query(qs if isinstance(qs, (bytes, bytearray)) else b""),
                "status": int(status_code or 0),
                "duration_ms": int(duration_ms),
                "auth_required": bool(auth_required),
            }
            if presented_token_fp:
                entry["auth_token_fp"] = str(presented_token_fp)
            if principal is not None:
                entry["principal_user_id"] = str(principal.user_id)
                entry["principal_tenant_id"] = str(principal.tenant_id)
                # Where the credential came from: `loopback-ephemeral:local-terminal` for this
                # computer's terminal sign-in, `user-registry` for the account's own token, ...
                entry["principal_source"] = str(principal.source)

            origin = self._header(scope, "origin")
            if origin:
                entry["origin"] = str(origin)
            ua = self._header(scope, "user-agent")
            if ua:
                entry["user_agent"] = str(ua)
            cl = self._header(scope, "content-length")
            if cl and str(cl).strip().isdigit():
                try:
                    entry["bytes_in"] = int(str(cl).strip())
                except Exception:
                    pass

            headers_out: Dict[str, str] = {}
            for hn in self._audit_headers:
                try:
                    v = self._header(scope, hn)
                except Exception:
                    v = None
                if v is None:
                    continue
                headers_out[str(hn)] = str(v)
            if headers_out:
                entry["headers"] = headers_out

            if error:
                entry["error"] = str(error)

            # A route may attach what it changed (request.state.audit_detail,
            # e.g. POST /network's setting_change {from, to} per field).
            st = scope.get("state")
            detail = st.get("audit_detail") if isinstance(st, dict) else None
            if isinstance(detail, dict):
                for k, v in detail.items():
                    if k not in entry:
                        entry[str(k)] = v

            self._audit_append(entry)

        try:
            # Origin checks (only when Origin is present).
            origin = self._header(scope, "origin")
            if origin is not None and not self._signed_webhook_path(path, method) and not self._origin_accepted(scope, origin):
                await self._reject(_send_wrapped, status=403, detail="Forbidden (origin not allowed)")
                return

            # NOTE (operator incident 2026-07-15, c2341): the lockout gate
            # deliberately runs AFTER credential verification now, inside
            # the invalid-credential branch below. The old pre-auth 429
            # rejected VALID credentials from a locked IP — on a one-box
            # deployment every app shares the loopback IP, so one app's
            # stale cookie locked out every other app AND the very sign-in
            # that would have cleared the state (a deadlock the operator
            # saw as "all apps: Too Many Requests"). Lockout throttles
            # credential GUESSING, never presence.

            # Auth decision.
            auth_required = False
            public_auth_path = self._public_auth_path(path, method)
            if is_write and self._policy.protect_write_endpoints and not public_auth_path:
                auth_required = True
            if is_read and self._policy.protect_read_endpoints and not public_auth_path:
                # Optional dev escape hatch (loopback-only).
                if self._policy.dev_allow_unauthenticated_reads_on_loopback and _is_loopback_ip(ip):
                    auth_required = False
                else:
                    auth_required = True

            # OPTIONS preflight: allow through (but still origin-checked above).
            if method == "OPTIONS":
                return await self._app(scope, receive, _send_wrapped)

            if auth_required:
                if not self._policy.tokens and not self._policy.user_auth_enabled and not gateway_user_auth_enabled():
                    await self._reject(_send_wrapped, status=503, detail="Gateway auth required but no token configured")
                    return
                auth = self._header(scope, "authorization") or ""
                token = ""
                if auth.lower().startswith("bearer "):
                    token = auth.split(" ", 1)[1].strip()
                if not token and is_read:
                    # SSE/EventSource cannot set headers: accept the
                    # credential as ?access_token= on READS ONLY (writes
                    # keep the header/session discipline). The audit log
                    # already redacts query VALUES (keys-only logging).
                    try:
                        from urllib.parse import parse_qs

                        qs = scope.get("query_string") or b""
                        values = parse_qs(qs.decode("utf-8", errors="replace")).get("access_token") or []
                        token = str(values[0]).strip() if values else ""
                    except Exception:
                        token = ""
                if token:
                    presented_token_fp = _sha256_hex(token)[:12]
                    try:
                        principal = await self._authenticate_token_off_loop(token, peer_ip=self._socket_peer_ip(scope), scope=scope)
                    except _ScanCancelled:
                        await self._reject(_send_wrapped, status=503, detail="The gateway is stopping; try again in a moment.",
                                           headers=[(b"retry-after", b"1")])
                        return
                else:
                    session_auth = self._authenticate_session_header(
                        self._header(scope, gateway_session_header_name())
                    )
                    if session_auth is None:
                        session_auth = self._authenticate_session_cookie(self._header(scope, "cookie"))
                    if session_auth is not None:
                        principal, session_id = session_auth
                        session_authenticated = True
                if principal is None and token and self._openai_key_owner(token) is not None:
                    from ..openai_keys import ENDPOINT_ONLY

                    error = "openai_api_key_outside_v1"
                    await self._send_json(
                        _send_wrapped,
                        status=401,
                        payload={"detail": ENDPOINT_ONLY, "reason_code": "openai_api_key"},
                        headers=[(b"www-authenticate", b"Bearer")],
                    )
                    return
                if principal is None:
                    presented_credential = bool(token) or bool(
                        self._header(scope, gateway_session_header_name())
                        or gateway_session_id_from_cookie_header(self._header(scope, "cookie"))
                    )
                    if presented_credential:
                        # A presented-and-INVALID credential is a guess:
                        # count it, and refuse 429 only when this IP is in
                        # a lockout window (checked here, post-verification
                        # — valid credentials never see the lock).
                        locked_now = self._lockouts.check_locked(ip)
                        lock = self._lockouts.record_failure(ip)
                        wait = max(int(locked_now or 0), int(lock or 0))
                        if wait > 0:
                            await self._reject(
                                _send_wrapped,
                                status=429,
                                detail="Too Many Requests (auth lockout)",
                                headers=[(b"retry-after", str(int(wait)).encode("utf-8"))],
                            )
                            return
                    # No credential presented = a login prompt, not a
                    # guess (feature probes from every app on the box
                    # counted as failures before c2341 — collective
                    # punishment on the shared loopback IP).
                    await self._reject(
                        _send_wrapped,
                        status=401,
                        detail="Unauthorized",
                        headers=[(b"www-authenticate", b"Bearer")],
                    )
                    return
                self._lockouts.record_success(ip)
            elif principal is None:
                if public_auth_path:
                    principal = None
                elif is_read and self._policy.dev_allow_unauthenticated_reads_on_loopback and _is_loopback_ip(ip):
                    principal = local_readonly_principal()
                else:
                    principal = local_admin_principal()

            if session_authenticated and is_write:
                csrf_token = self._header(scope, gateway_csrf_header_name()) or ""
                if not GatewaySessionStore().verify_csrf_token(session_id, csrf_token):
                    await self._send_json(
                        _send_wrapped,
                        status=403,
                        payload={
                            "detail": "Gateway browser session CSRF token missing or invalid",
                            "reason_code": "csrf_required",
                        },
                    )
                    return

            requirement = self._route_authorization_requirement(path, method)
            if requirement is not None and requirement.get("required_role") == "admin_or_creator":
                # An entity's settings (R16.5): admins pass here; the entity routers'
                # `entity_settings_guard` decides everyone else (the entity's creator may).
                requirement = None
            if requirement is not None:
                decision = authorize_gateway_principal(
                    principal,
                    resource=requirement.get("resource") or "gateway",
                    action=requirement.get("action") or method,
                    admin_required=True,
                )
                if not decision.allowed:
                    await self._reject_forbidden_route(_send_wrapped, requirement=requirement)
                    return

            try:
                state = scope.setdefault("state", {})
                if isinstance(state, dict):
                    state["gateway_principal"] = principal
                    if session_id:
                        state["gateway_session_id"] = session_id
                scope["abstractgateway.principal"] = principal
                if session_id:
                    scope["abstractgateway.session_id"] = session_id
            except Exception:
                pass

            def _upload_kind(path: str) -> str:
                p = str(path or "").rstrip("/")
                if p.endswith("/attachments/upload"):
                    return "attachments"
                if p.endswith("/bundles/upload"):
                    return "bundles"
                if p.endswith("/voice/clones"):
                    return "voice_clones"  # a reference recording (routes/voice_library.py, 25 MB)
                return ""

            # Body size limits (for mutating endpoints).
            buffered_body: Optional[bytes] = None
            max_body_bytes = int(self._policy.max_body_bytes)
            upload_kind = _upload_kind(path)
            if upload_kind:
                # Multipart requests include boundary + part headers in `Content-Length`.
                # This overhead is typically tiny (KBs), but we allow a conservative cushion so the
                # security layer cannot reject a valid upload that is still within the endpoint's
                # per-file cap (e.g. 25MB for /attachments/upload).
                overhead = 2 * 1024 * 1024
                if upload_kind == "attachments":
                    endpoint_cap = int(self._policy.max_attachment_bytes)
                elif upload_kind == "voice_clones":
                    from ..routes.voice_library import MAX_REFERENCE_AUDIO_BYTES

                    endpoint_cap = int(MAX_REFERENCE_AUDIO_BYTES)
                else:
                    endpoint_cap = int(self._policy.max_bundle_bytes)
                max_body_bytes = max(0, int(endpoint_cap) + int(overhead))
                if int(self._policy.max_upload_body_bytes) > 0:
                    max_body_bytes = min(max_body_bytes, int(self._policy.max_upload_body_bytes))

            if is_write and max_body_bytes > 0:
                cl = self._header(scope, "content-length")
                if cl is not None:
                    try:
                        content_length = int(cl)
                        if content_length > int(max_body_bytes):
                            await self._reject(
                                _send_wrapped,
                                status=413,
                                detail=f"Payload Too Large ({content_length} bytes > {int(max_body_bytes)} bytes)",
                            )
                            return
                    except Exception:
                        pass
                else:
                    # No content-length: buffer up to limit+1, then replay.
                    limit = int(max_body_bytes)
                    chunks: list[bytes] = []
                    size = 0
                    more = True
                    while more:
                        message = await receive()
                        # A non-suspending channel must not starve the loop
                        # while we buffer (the R13.1 class — same guard as the
                        # disconnect watch). Before the type checks: `continue`
                        # must not skip the yield.
                        await asyncio.sleep(0)
                        mtype = message.get("type")
                        if mtype == "http.disconnect":
                            # The client left mid-upload. uvicorn's receive()
                            # returns this WITHOUT suspending once the socket
                            # is gone, so `continue` here was a synchronous
                            # spin that froze the whole event loop until the
                            # watchdog killed the process (R13.1 class;
                            # 2026-12-30 adversarial review, finding 2).
                            return
                        if mtype != "http.request":
                            continue
                        body = message.get("body", b"") or b""
                        more = bool(message.get("more_body", False))
                        if body:
                            chunks.append(body)
                            size += len(body)
                            if size > limit:
                                await self._reject(
                                    _send_wrapped, status=413, detail=f"Payload Too Large ({size} bytes > {limit} bytes)"
                                )
                                return
                    buffered_body = b"".join(chunks)

            # Concurrency limits: separate pool for long-lived streams
            # (registered beside their route definitions, never guessed
            # from a suffix list here).
            is_stream = any(path.endswith(s) for s in _STREAM_ROUTE_SUFFIXES)
            sem = self._sse_sema if is_stream else self._sema
            # The authenticated liveness probe never queues behind the pool:
            # a probe that can 429 is decoration (2026-12-30: every route
            # answered 429 for 10h and nothing could say why). Auth already
            # ran above; the ping route must stay O(1) and touch no pool.
            bypass_sema = path == "/api/gateway/ping" and method in {"GET", "HEAD"}
            # The credential this request holds its slot AS. Never the
            # principal: everything local resolves to the one "admin"
            # principal, so a per-principal cap would be one shared bucket.
            if presented_token_fp:
                credential_key = f"token:{presented_token_fp}"
            elif session_id:
                credential_key = f"session:{session_id}"
            elif principal is not None:
                credential_key = f"source:{principal.source}"
            else:
                credential_key = f"ip:{ip}"
            cred_counted = False
            cred_slot_key = (credential_key, "stream" if is_stream else "main")
            if not bypass_sema:
                # Drain ceiling (adversarial review 4, blocker 1): release-
                # on-disconnect must not let a POST+disconnect loop stack
                # unbounded server-side work. While as many writes are
                # still draining for gone clients as the pool holds, a new
                # non-stream write is refused outright, by name.
                if is_write and not is_stream and self._draining >= int(self._policy.max_concurrency):
                    await self._reject(
                        _send_wrapped,
                        status=429,
                        detail=(
                            f"Too Many Requests ({int(self._draining)} writes are still "
                            "finishing for clients that left; try again shortly)"
                        ),
                        headers=[(b"retry-after", b"1")],
                    )
                    return
                # ORDER MATTERS for the refusal's words: the pool check
                # runs before the credential check, so when BOTH are
                # binding the 429 describes the pool ("2/2 in flight"),
                # which is the constraint every caller shares. Flipping
                # the order would make the message the per-credential one
                # — if that ever happens, the message must still describe
                # the binding constraint (gates_extended case J watches
                # this).
                acquired = await self._try_acquire(sem)
                if not acquired:
                    await self._reject(
                        _send_wrapped,
                        status=429,
                        detail=self._occupancy_detail(
                            stream=is_stream,
                            authenticated=principal is not None and principal.is_admin(),
                        ),
                        headers=[(b"retry-after", b"1")],
                    )
                    return
                # Per-credential cap (fairness): checked AFTER the global
                # acquire, with no await between check and increment (atomic
                # on the event loop), and decremented by the SAME
                # single-owner release as the global slot — two counters
                # with two owners would be two chances to double-release.
                # Main pool: the configured cap, and the credential's
                # still-draining writes count against it (freed only when
                # the handler truly finishes, in _reap). Stream pool: a
                # derived allowance of half the pool, so one app's
                # EventSource reconnect leak cannot hold every stream slot.
                if is_stream:
                    cred_cap = max(1, int(self._policy.max_sse_connections) // 2)
                else:
                    cred_cap = int(self._policy.max_concurrency_per_credential)
                if cred_cap > 0:
                    held_by_cred = int(self._cred_held.get(cred_slot_key, 0))
                    draining_by_cred = 0 if is_stream else int(self._cred_draining.get(credential_key, 0))
                    if held_by_cred + draining_by_cred >= cred_cap:
                        try:
                            sem.release()
                        except Exception:
                            pass
                        if is_stream:
                            detail = (
                                f"Too Many Requests (this credential holds "
                                f"{held_by_cred}/{cred_cap} stream slots)"
                            )
                        else:
                            detail = f"Too Many Requests (this credential holds {held_by_cred}"
                            if draining_by_cred:
                                detail += f" slots and {draining_by_cred} still-draining writes"
                            else:
                                detail += " slots"
                            detail += f", cap {cred_cap})"
                        await self._reject(
                            _send_wrapped,
                            status=429,
                            detail=detail,
                            headers=[(b"retry-after", b"1")],
                        )
                        return
                    self._cred_held[cred_slot_key] = held_by_cred + 1
                    cred_counted = True

            # Release has exactly ONE owner: asyncio.Semaphore.release() is
            # unbounded, so a double release would permanently inflate the
            # cap — the invisible mirror image of the leak (review F5).
            slot_key = object()
            slot_state = {
                "path": path,
                "method": method,
                "acquired_at": time.time(),
                "state": "running",
                "stream": bool(is_stream),
                "credential": credential_key,
            }
            if not bypass_sema:
                self._slots[slot_key] = slot_state
            _released = {"done": False}

            def _release_once(state: str = "done") -> None:
                if _released["done"]:
                    return
                _released["done"] = True
                slot_state["state"] = state
                self._slots.pop(slot_key, None)
                if cred_counted:
                    held_now = int(self._cred_held.get(cred_slot_key, 1))
                    if held_now <= 1:
                        self._cred_held.pop(cred_slot_key, None)
                    else:
                        self._cred_held[cred_slot_key] = held_now - 1
                if not bypass_sema:
                    try:
                        sem.release()
                    except Exception:
                        pass

            principal_token = set_current_gateway_principal(principal)
            try:
                if bypass_sema:
                    # The probe holds no slot, so there is nothing to
                    # reclaim on a disconnect: it stays on the direct
                    # path (overhead budget: <50µs over the old ping).
                    return await self._app(scope, receive, _send_wrapped)

                # WHO OWNS THE BODY decides who reads the raw channel
                # (review F6): bodyless requests and buffered (chunked)
                # writes — the middleware owns it; the handler gets a
                # synthetic receive and the watcher owns the real one from
                # the start. Content-Length bodies — the HANDLER owns
                # receive and the flow control while the body streams, and
                # the tee hands the channel to the watcher the moment the
                # last chunk passes through (DESIGN §1a: an ordinary JSON
                # POST parked on a starved pool was the incident's most
                # common shape). A handler that parks WITHOUT ever reading
                # its body stays unwatched until it returns — that residue
                # is visible in the slot registry.
                # Body headers matter only on writes: no gateway GET/HEAD
                # route reads a body, and honoring an attacker-supplied
                # Content-Length on a read would let the client OPT OUT of
                # the disconnect watch (slot held until return — the very
                # leak this fix removes). A read's stray body chunks are
                # drained and discarded by the watcher.
                has_body = False
                if is_write:
                    cl_hdr = self._header(scope, "content-length")
                    if cl_hdr is not None:
                        try:
                            has_body = int(cl_hdr) > 0
                        except Exception:
                            has_body = True
                    if (self._header(scope, "transfer-encoding") or "").strip():
                        has_body = True

                disconnected = asyncio.Event()
                armed: Dict[str, Any] = {"watcher": None}

                def _arm_watcher() -> None:
                    # From here the watcher is the real channel's SINGLE
                    # reader (two concurrent readers would race for its
                    # messages).
                    if armed["watcher"] is None:
                        armed["watcher"] = asyncio.ensure_future(_watch_disconnect(receive, disconnected))

                if buffered_body is not None:
                    # Replay the buffered body, then a tail that suspends
                    # until the REAL channel reported the client gone
                    # (R13.1: the tail must never answer without
                    # suspending).
                    from ..asgi_receive import replay_body_receive

                    handler_receive = replay_body_receive(
                        buffered_body, then=_disconnect_tail(disconnected)
                    )
                    _arm_watcher()
                elif not has_body:
                    handler_receive = _bodyless_receive(disconnected)
                    _arm_watcher()
                else:
                    handler_receive = _tee_arm_after_body(receive, disconnected, _arm_watcher)

                handler_task = asyncio.ensure_future(
                    self._app(scope, handler_receive, _send_wrapped)
                )
                # The wake signal is the EVENT, not the watcher task: on the
                # tee path the watcher arms only once the body completed.
                gone = asyncio.ensure_future(disconnected.wait())
                try:
                    try:
                        await asyncio.wait(
                            {handler_task, gone},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                    except asyncio.CancelledError:
                        # The middleware's own task is being cancelled (hard
                        # shutdown): propagate to the handler instead of
                        # orphaning it unsupervised (review F10a).
                        handler_task.cancel()
                        raise

                    if handler_task.done():
                        return await handler_task

                    # The client-gone signal fired. uvicorn also yields
                    # http.disconnect once the response completed — that is
                    # a handler FINISHING, not a client leaving (review
                    # F9a).
                    if response_started:
                        return await handler_task

                    # At stop-begin, EndStreamsOnShutdown (outermost)
                    # synthesizes http.disconnect to every GET. Its
                    # documented contract: live streams end at once
                    # (response_started, above); every OTHER request keeps
                    # the bounded drain window. Keep that contract — during
                    # a shutdown a not-yet-answering GET is awaited, not
                    # cancelled; uvicorn bounds the wait.
                    if _shutdown_began():
                        return await handler_task

                    # A genuine client departure mid-request. Reads are safe
                    # to cancel; writes are NOT — cancellation at an
                    # arbitrary await point tears multi-step writes, and
                    # mass client timeouts are exactly the incident
                    # condition (review F4). Either way the SLOT frees NOW:
                    # release never waits on the handler actually finishing
                    # — a sync route cannot be awaited-after-cancel
                    # (review F3).
                    draining = False
                    drain_cred = False
                    if method in {"GET", "HEAD"}:
                        handler_task.cancel()
                        _release_once("cancelled-client-gone")
                    else:
                        draining = True
                        self._draining += 1
                        if cred_counted and not is_stream:
                            # The credential's budget stays charged while
                            # its write drains (decremented only by _reap):
                            # without this, a POST+disconnect loop frees
                            # its budget at drain time and stacks work.
                            self._cred_draining[credential_key] = (
                                int(self._cred_draining.get(credential_key, 0)) + 1
                            )
                            drain_cred = True
                        _release_once("draining-client-gone")
                        # The audit row waits for the handler's real
                        # outcome: finalizing now would record status 0 for
                        # every drained write.
                        audit_deferred["deferred"] = True
                    # Hold the abandoned task STRONGLY: asyncio keeps only
                    # weak task references, and a draining write awaiting
                    # request-local state would otherwise be
                    # garbage-collected mid-write ("Task was destroyed but
                    # it is pending" — a torn write, silently).
                    self._abandoned.add(handler_task)

                    def _reap(task) -> None:
                        nonlocal error
                        self._abandoned.discard(task)
                        if draining:
                            self._draining -= 1
                        if drain_cred:
                            n_drain = int(self._cred_draining.get(credential_key, 1))
                            if n_drain <= 1:
                                self._cred_draining.pop(credential_key, None)
                            else:
                                self._cred_draining[credential_key] = n_drain - 1
                        if not task.cancelled():
                            exc = task.exception()
                            if exc is not None:
                                logging.getLogger("abstractgateway.security").warning(
                                    "handler for %s %s failed after its client left: %r",
                                    method,
                                    path,
                                    exc,
                                )
                                # A drained handler that died pre-response
                                # would otherwise audit as a bare status 0.
                                error = f"{type(exc).__name__}: {exc}"
                        if audit_deferred["deferred"]:
                            _finalize_audit()

                    handler_task.add_done_callback(_reap)
                    return
                finally:
                    gone.cancel()
                    if armed["watcher"] is not None:
                        armed["watcher"].cancel()
                    _release_once()
            except BaseException:
                _release_once("error")
                raise
            finally:
                reset_current_gateway_principal(principal_token)
        except Exception as e:
            try:
                error = str(e)
            except Exception:
                error = "error"
            # CORS-safe failure (resilience wave 2026-07-21, adversary P2-7):
            # an exception raised INSIDE this middleware (auth/session/CSRF
            # store faults) used to re-raise past the outer CORSMiddleware —
            # Starlette's ServerErrorMiddleware then returned a raw 500
            # WITHOUT CORS headers, which browsers mask as a generic
            # "Failed to fetch" (the exact incident class the app-level
            # handler was added for, reborn one layer out). Send a JSON 500
            # through _send_wrapped so it exits through CORSMiddleware; only
            # re-raise when the response already started (nothing sane can
            # be sent mid-stream).
            logging.getLogger("abstractgateway.security").exception(
                "GatewaySecurityMiddleware failed handling %s %s", method, path
            )
            if response_started:
                raise
            try:
                await self._send_json(
                    _send_wrapped,
                    status=500,
                    payload={"detail": f"Internal error: {type(e).__name__}: {e}"},
                )
            except Exception:
                raise e
        finally:
            if not audit_deferred["deferred"]:
                _finalize_audit()
