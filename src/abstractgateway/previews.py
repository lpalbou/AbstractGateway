"""Previews: a page a room of agents made, run in the person's browser, isolated from the gateway.

Contract: `abstractoffice/untracked/contracts/product-preview.md`. A seam package (AbstractOffice) names the files of
a FIXED copy in its own storage (`<plane data dir>/abstractoffice/`), through `seam_api.RequestPlane.open_preview`,
for the signed-in caller; the gateway answers a preview address `/previews/<secret>/` on its own address.

Why it is safe to run the page's scripts on the gateway's address:
- every response under `/previews/` says `Content-Security-Policy: sandbox allow-scripts ...` WITHOUT
  `allow-same-origin`: the browser gives the page an opaque origin (`null`), whatever frame holds it, so it reads
  nothing of the office's or the console's page, and every request it makes carries `Origin: null`, which the API's
  security middleware and the app proxy refuse before reading any credential; the session cookies are SameSite Lax
  and HttpOnly, and a request from an opaque origin is cross-site, so they are not even sent;
- a page with an opaque origin sends no cookie, so the address itself is the credential: 256 random bits, in this
  process's memory only, ending 20 minutes after its last use and 4 hours after it was made, at most 8 per account,
  ended by its owner (`DELETE /api/gateway/previews/{id}`), refused once the account is disabled or archived;
- the web is off unless the person allowed it for this one preview (the owner's ruling: no external communication
  by default): the policy names the preview's own address as the only source of everything the page loads, sends
  or submits (`preview_csp`);
- only the paths the package listed are served, from inside its storage, with no link followed (`open_slice`, and
  the real path must equal the written one), each file's size and SHA-256 checked when the preview is made and its
  size at each request.

The one change made to the product's bytes: each HTML page gets `STORAGE_STAND_IN` right after its doctype. A page
with an opaque origin has no localStorage, sessionStorage or cookie (reading them throws); the stand-in keeps those
in the page's memory so a product does not fail at its first line. A reload starts empty.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.responses import StreamingResponse

PREVIEW_PREFIX = "/previews"
#: The seam package's own storage under a plane's data folder: the only place a previewed file may lie.
SEAM_STORAGE_DIR = "abstractoffice"
IDLE_S = 20 * 60
MAX_AGE_S = 4 * 60 * 60
PER_ACCOUNT = 8
ACCOUNT_CHECK_S = 5.0
MAX_PATH_CHARS = 1024
MAX_LABEL_CHARS = 200

SANDBOX = "sandbox allow-scripts allow-forms allow-modals allow-downloads"
#: On EVERY response under /previews/ (files and refusals alike), beside its Content-Security-Policy.
PREVIEW_HEADERS: Dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    # The page's origin is opaque (`null`), so its module scripts, `import()` and `fetch` of its own files are
    # cross-origin CORS requests (Fetch: a module script's request mode is "cors"): without this they are refused.
    # No Access-Control-Allow-Credentials: no browser attaches a credential to such a read, and the answer is the
    # same for whoever holds the address.
    "Access-Control-Allow-Origin": "null",
}
#: A refusal (an ended address, a path not in the copy) loads nothing at all.
REFUSAL_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'"
_HOST_RE = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(:\d{1,5})?$")


def preview_csp(base: str, *, web: bool) -> str:
    """The policy of a preview's file. `base` is the preview's own address (`<scheme>://<host>/previews/<secret>/`).

    The web OFF (the default, the owner's ruling: no external communication unless the person grants it): every
    fetch (scripts, styles, pictures, fonts, media, fetch/WebSocket, frames, workers, manifest) and every form may
    reach only `base`, plus inline code and `data:` / `blob:` addresses. The web ON for this one preview (the
    person's explicit act, recorded by the package): no source is limited. Both: the sandbox without
    `allow-same-origin`, framed by the gateway's own pages only, no plugin, `<base>` only to the copy."""
    if web:
        return f"{SANDBOX}; frame-ancestors 'self'; object-src 'none'; base-uri {base}"
    return (
        f"{SANDBOX}; default-src {base} 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' data: blob:; "
        f"form-action {base}; frame-ancestors 'self'; object-src 'none'; base-uri {base}"
    )


STORAGE_STAND_IN = (
    b'<script data-abstractgateway-preview>(function(){"use strict";'
    b"function mem(){var m=new Map(),s={getItem:function(k){k=String(k);return m.has(k)?m.get(k):null},"
    b"setItem:function(k,v){m.set(String(k),String(v))},removeItem:function(k){m.delete(String(k))},"
    b"clear:function(){m.clear()},key:function(i){var a=Array.from(m.keys());return i>=0&&i<a.length?a[i]:null}};"
    b'Object.defineProperty(s,"length",{get:function(){return m.size}});return s}'
    b'["localStorage","sessionStorage"].forEach(function(n){try{window[n]}catch(e){'
    b"try{Object.defineProperty(window,n,{value:mem(),configurable:true})}catch(_){}}});"
    b'try{document.cookie}catch(e){try{Object.defineProperty(document,"cookie",'
    b'{get:function(){return""},set:function(){},configurable:true})}catch(_){}}'
    b"})();</script>"
)
_DOCTYPE_RE = re.compile(rb"^(?:\xef\xbb\xbf)?\s*<!doctype[^>]*>", re.IGNORECASE)

_TYPES = {
    ".html": "text/html", ".htm": "text/html",
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".cjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".json": "application/json", ".map": "application/json", ".webmanifest": "application/manifest+json",
    ".wasm": "application/wasm", ".svg": "image/svg+xml", ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8", ".csv": "text/csv; charset=utf-8", ".xml": "application/xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".avif": "image/avif", ".ico": "image/x-icon", ".bmp": "image/bmp",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4",
    ".mp4": "video/mp4", ".webm": "video/webm", ".pdf": "application/pdf",
    ".glb": "model/gltf-binary", ".gltf": "model/gltf+json",
}


class PreviewRefused(Exception):
    """A refusal with the status and reason code the contract names."""

    def __init__(self, status: int, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.status = int(status)
        self.reason_code = str(reason_code)
        self.message = str(message)


def content_type(path: str) -> str:
    import mimetypes

    suffix = Path(path).suffix.lower()
    return _TYPES.get(suffix) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def is_html(path: str) -> bool:
    return Path(path).suffix.lower() in (".html", ".htm")


def clean_served_path(raw: Any) -> str:
    """A served path as the package names it: relative, `/`-separated, no empty, `.`, `..` or hidden segment, no
    backslash or control character. Returned unchanged when clean; PreviewRefused 400 otherwise."""
    text = raw if isinstance(raw, str) else ""
    bad = (
        not text
        or len(text) > MAX_PATH_CHARS
        or text.startswith("/")
        or "\\" in text
        or any(ord(c) < 32 or ord(c) == 127 for c in text)
        or any(not seg or seg.startswith(".") for seg in text.split("/"))
    )
    if bad:
        raise PreviewRefused(400, "preview_invalid_path", f"{str(raw)[:120]!r} is not a clean relative path (no '..', "
                             "no leading '/', no backslash, no empty or hidden segment)")
    return text


def with_stand_in(page: bytes) -> bytes:
    """The page with STORAGE_STAND_IN first: right after its doctype (before it, a page would render in quirks
    mode), else at the very start."""
    m = _DOCTYPE_RE.match(page)
    at = m.end() if m else 0
    return page[:at] + STORAGE_STAND_IN + page[at:]


@dataclass
class _File:
    rel: str  # relative to the storage's real path
    size: int


@dataclass
class Preview:
    preview_id: str
    secret: str
    principal: Any
    storage: Path  # the real path of <plane data dir>/abstractoffice
    files: Dict[str, _File]
    entry: str
    label: str
    created: float
    last_used: float = field(default=0.0)
    web: bool = False  # the web allowed for this preview (the person's explicit act); off by default

    @property
    def owner(self) -> Tuple[str, str]:
        return (str(self.principal.tenant_id), str(self.principal.user_id))

    def ended(self, now: float) -> bool:
        return now - self.last_used > IDLE_S or now - self.created > MAX_AGE_S


class PreviewRegistry:
    """Live previews of this process (memory only: a restart ends every one)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_secret: Dict[str, Preview] = {}
        self._accounts: Dict[Tuple[str, str], Tuple[float, bool]] = {}

    def _sweep(self, now: float) -> None:
        for secret in [s for s, p in self._by_secret.items() if p.ended(now)]:
            del self._by_secret[secret]

    def add(self, preview: Preview) -> None:
        with self._lock:
            self._sweep(preview.created)
            self._by_secret[preview.secret] = preview
            mine = sorted((p for p in self._by_secret.values() if p.owner == preview.owner), key=lambda p: p.created)
            for old in mine[: max(0, len(mine) - PER_ACCOUNT)]:
                del self._by_secret[old.secret]

    def lookup(self, secret: str) -> Optional[Preview]:
        """The live preview of this address (its last use now), or None."""
        now = time.time()
        with self._lock:
            p = self._by_secret.get(str(secret))
            if p is None:
                return None
            if p.ended(now):
                del self._by_secret[p.secret]
                return None
        if not self._account_active(p.principal, now):
            return None
        p.last_used = now
        return p

    def end(self, preview_id: str, principal: Any) -> bool:
        owner = (str(principal.tenant_id), str(principal.user_id))
        with self._lock:
            for secret, p in list(self._by_secret.items()):
                if p.preview_id == str(preview_id) and p.owner == owner:
                    del self._by_secret[secret]
                    return True
        return False

    def _account_active(self, principal: Any, now: float) -> bool:
        """The account as it is NOW (read again at most every ACCOUNT_CHECK_S): a registry account must be enabled
        and not archived; the operator's shared token (no record) and a gateway without accounts keep theirs."""
        key = (str(principal.tenant_id), str(principal.user_id))
        hit = self._accounts.get(key)
        if hit is not None and now - hit[0] < ACCOUNT_CHECK_S:
            return hit[1]
        from .security.gateway_security import OPERATOR_SOURCES
        from .users import GatewayUserRegistry, gateway_user_auth_enabled

        try:
            rec = GatewayUserRegistry().get_user(key[1], tenant_id=key[0])
        except Exception:  # noqa: BLE001 - an unreadable registry refuses, uncached
            return False
        if rec is not None:
            active = bool(rec.enabled) and not bool(rec.archived)
        else:
            active = getattr(principal, "source", "") in OPERATOR_SOURCES or not gateway_user_auth_enabled()
        self._accounts[key] = (now, active)
        return active

    def clear(self) -> None:
        with self._lock:
            self._by_secret.clear()
            self._accounts.clear()


REGISTRY = PreviewRegistry()


def _relative_in_storage(file: Any, storage: Path, storage_real: Path) -> str:
    """The stored file's path relative to the storage (written under its literal or its real path), or refused."""
    p = Path(str(file or ""))
    if not p.is_absolute():
        raise PreviewRefused(403, "preview_outside_storage", f"{str(file)[:200]!r} is not an absolute path in the office's storage")
    norm = Path(os.path.normpath(str(p)))
    for base in (storage, storage_real):
        try:
            rel = norm.relative_to(base).as_posix()
        except ValueError:
            continue
        if rel and rel != "." and not rel.startswith("../"):
            return rel
    raise PreviewRefused(403, "preview_outside_storage", f"{norm} is not inside the office's own storage ({storage})")


def _open_stored(storage_real: Path, rel: str, *, range_header: Optional[str] = None) -> Any:
    """`open_slice` of a stored file, with no link anywhere below the storage: its real path must be the written one."""
    from .workspace_browse import WorkspacePathError, open_slice

    try:
        sl = open_slice(storage_real, rel, range_header=range_header)
    except WorkspacePathError as exc:
        if exc.status == 416:
            raise
        if exc.status == 403:  # a link to elsewhere, or the file swapped while it was opened
            raise PreviewRefused(403, "preview_outside_storage", f"{rel!r} of the copy leads outside the office's storage: {exc.message}") from None
        raise PreviewRefused(409, "preview_copy_changed", f"{rel!r} of the copy cannot be read as a plain file: {exc.message}") from None
    if Path(sl.path) != storage_real / rel:
        os.close(sl.fd)
        raise PreviewRefused(403, "preview_outside_storage", f"{rel!r} is reached through a link: nothing is served through a link")
    return sl


def open_preview(principal: Any, *, data_dir: Path, files: Iterable[Mapping[str, Any]], entry: str, label: str = "",
                 web: bool = False, max_files: int) -> Dict[str, Any]:
    """Make a preview of a fixed copy for `principal` (blocking: it hashes every file). Contract section 3."""
    storage = Path(os.path.normpath(str(Path(data_dir) / SEAM_STORAGE_DIR)))
    if storage.is_symlink() or not storage.is_dir():
        raise PreviewRefused(403, "preview_outside_storage", f"the office's storage {storage} is not a plain folder")
    storage_real = Path(os.path.realpath(str(storage)))
    items = list(files or [])
    if len(items) > int(max_files):
        raise PreviewRefused(413, "preview_too_large", f"the copy names {len(items)} files, above the {int(max_files)} a snapshot may hold")
    listed: Dict[str, _File] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise PreviewRefused(400, "preview_invalid_path", "each file is {path, file, bytes, sha256}")
        served = clean_served_path(item.get("path"))
        if served in listed:
            raise PreviewRefused(400, "preview_invalid_path", f"{served!r} is named twice")
        rel = _relative_in_storage(item.get("file"), storage, storage_real)
        try:
            want_size = int(item.get("bytes"))
        except (TypeError, ValueError):
            raise PreviewRefused(400, "preview_invalid_path", f"{served!r} has no size (bytes)") from None
        want_sha = str(item.get("sha256") or "").lower()
        sl = _open_stored(storage_real, rel)
        digest = hashlib.sha256()
        for chunk in sl.iter_bytes():  # closes the descriptor
            digest.update(chunk)
        if sl.size != want_size or digest.hexdigest() != want_sha:
            raise PreviewRefused(409, "preview_copy_changed", f"{served!r} no longer matches the copy as recorded (size or SHA-256)")
        listed[served] = _File(rel=rel, size=want_size)
    entry_path = entry if isinstance(entry, str) else ""
    if entry_path not in listed:
        raise PreviewRefused(400, "preview_entry_missing", f"the entry {str(entry)[:120]!r} is not a file of the copy")
    now = time.time()
    preview = Preview(
        preview_id="pv_" + secrets.token_hex(8),
        secret=secrets.token_urlsafe(32),
        principal=principal,
        storage=storage_real,
        files=listed,
        entry=entry_path,
        label=str(label or "")[:MAX_LABEL_CHARS],
        created=now,
        last_used=now,
        web=web is True,
    )
    REGISTRY.add(preview)
    import datetime
    from urllib.parse import quote

    base = f"{PREVIEW_PREFIX}/{preview.secret}/"
    return {
        "preview_id": preview.preview_id,
        "path": base,
        "entry_path": base + quote(entry_path, safe="/"),
        "files": len(listed),
        "idle_seconds": IDLE_S,
        "web": "allowed" if preview.web else "off",
        "expires_at": datetime.datetime.fromtimestamp(now + MAX_AGE_S, tz=datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
    }


# -- HTTP ------------------------------------------------------------------------------------------------------------

router = APIRouter(tags=["previews"])  # outside /api/gateway: the address is the credential
api_router = APIRouter(tags=["previews"])  # under /api/gateway, signed in


def _refusal(request: Request, status: int, reason: str, title: str, message: str) -> Response:
    mode = str(request.headers.get("sec-fetch-mode") or "").lower()
    wants_page = mode == "navigate" or (not mode and "text/html" in str(request.headers.get("accept") or "").lower())
    if wants_page:
        body = (
            "<!doctype html><meta charset=utf-8><title>" + escape(title) + "</title>"
            "<body style=\"font:15px/1.5 -apple-system,system-ui,sans-serif;max-width:40rem;margin:4rem auto;padding:0 1rem\">"
            f"<h1 style=\"font-size:1.3rem\">{escape(title)}</h1><p>{escape(message)}</p></body>"
        )
        return Response(body, status_code=status, media_type="text/html; charset=utf-8", headers=_refusal_headers())
    return JSONResponse(status_code=status, content={"ok": False, "reason": reason, "message": message}, headers=_refusal_headers())


def _refusal_headers() -> Dict[str, str]:
    return {**PREVIEW_HEADERS, "Content-Security-Policy": REFUSAL_CSP}


def _ended(request: Request) -> Response:
    return _refusal(request, 410, "preview_ended", "This preview has ended",
                    "A preview lasts 20 minutes after its last use and at most 4 hours. Open it again from the office.")


@router.api_route(PREVIEW_PREFIX + "/{secret}/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def preview_file(request: Request, secret: str, path: str) -> Response:
    """One file of a preview's copy (blocking file reads: FastAPI runs this sync route in its thread pool)."""
    from .workspace_browse import WorkspacePathError

    host = str(request.headers.get("host") or "")
    if not _HOST_RE.match(host):
        # The policy names the preview's own address from the Host the browser used: one it cannot name is refused.
        return _refusal(request, 400, "invalid_host", "This address cannot be served",
                        "The Host this request was sent to is not a host name or address a preview can be served on.")
    preview = REGISTRY.lookup(secret)
    if preview is None:
        return _ended(request)
    csp = preview_csp(f"{request.url.scheme}://{host}{PREVIEW_PREFIX}/{preview.secret}/", web=preview.web)
    if path == "":
        path = preview.entry
    elif path.endswith("/"):
        path += "index.html"
    f = preview.files.get(path)
    if f is None:
        if (path + "/index.html") in preview.files:
            # A folder named without its slash: relative to /previews/<secret>/a/b, "b/" is the folder.
            return Response(status_code=308, headers={**PREVIEW_HEADERS, "Content-Security-Policy": csp,
                                                      "Location": path.rsplit("/", 1)[-1] + "/"})
        return _refusal(request, 404, "preview_file_not_found", "Not in this copy", f"{path[:200]!r} is not a file of this copy.")
    html = is_html(path)
    try:
        sl = _open_stored(preview.storage, f.rel, range_header=None if html else request.headers.get("range"))
    except PreviewRefused as exc:
        return _refusal(request, exc.status, exc.reason_code, "This file cannot be served", exc.message)
    except WorkspacePathError as exc:  # 416: a range outside the file
        return _refusal(request, exc.status, "range_not_satisfiable", "Range not satisfiable", exc.message)
    if sl.size != f.size:
        os.close(sl.fd)
        return _refusal(request, 409, "preview_copy_changed", "This copy changed", f"{path[:200]!r} no longer has its recorded size.")
    headers = {k: v for k, v in sl.headers().items() if k != "Content-Security-Policy"}
    headers.update(PREVIEW_HEADERS)
    headers["Content-Security-Policy"] = csp
    ctype = content_type(path)
    if html:
        body = b"".join(sl.iter_bytes())
        page = with_stand_in(body)
        headers.pop("Accept-Ranges", None)
        headers["Content-Length"] = str(len(page))
        if request.method == "HEAD":
            return Response(status_code=200, headers=headers, media_type=ctype)
        return Response(page, status_code=200, headers=headers, media_type=ctype)
    if request.method == "HEAD":
        os.close(sl.fd)
        return Response(status_code=206 if sl.partial else 200, headers=headers, media_type=ctype)
    return StreamingResponse(sl.iter_bytes(), status_code=206 if sl.partial else 200, headers=headers, media_type=ctype)


@api_router.delete("/gateway/previews/{preview_id}")
def end_preview(request: Request, preview_id: str) -> Dict[str, Any]:
    """End one of the caller's own previews at once (404 for an unknown, ended or another account's)."""
    from fastapi import HTTPException

    from .routes.gateway import _principal_from_request

    principal = _principal_from_request(request)
    if not REGISTRY.end(preview_id, principal):
        raise HTTPException(status_code=404, detail={"reason_code": "preview_not_found", "message": f"No live preview {preview_id!r} of yours."})
    return {"ok": True, "preview_id": str(preview_id), "ended": True}


__all__ = ["PREVIEW_HEADERS", "REFUSAL_CSP", "preview_csp", "PreviewRefused", "REGISTRY", "open_preview", "router", "api_router"]
