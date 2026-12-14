"""Previews of a room's product (previews.py; contract abstractoffice `untracked/contracts/product-preview.md`).

A seam package names a fixed copy in its own storage (`<plane data dir>/abstractoffice/`) through
`RequestPlane.open_preview`; the gateway serves it at `/previews/<secret>/` with a policy that runs the page in an
opaque origin, the web off unless the person allowed it. Pinned here through the real app and its middleware:
the headers on every response, only the copy's own files, no link followed, a changed copy refused, the address
ending (idle, age, its owner, a disabled account), another account's files never nameable, and what a page's
own request to the gateway meets (`Origin: null`).
"""

from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest

pytestmark = pytest.mark.basic

pytest.importorskip("abstractmemory")

PAGE = b"<!DOCTYPE html>\n<html><head><script type=module src=app.js></script></head><body>sum</body></html>\n"
SCRIPT = b"import data from './data/numbers.json' with {type: 'json'}; document.body.append(String(data.length));\n"
DATA = b"[1, 2, 3]\n"


def _lay_copy(storage: Path, files: Dict[str, bytes], *, snapshot: str = "s1") -> List[Dict[str, Any]]:
    """Files laid as the room package's snapshots are (read-only, under its storage), as `open_preview` takes them."""
    root = storage / "rooms" / "r1" / "snapshots" / snapshot / "files"
    out = []
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, 0o444)
        out.append({"path": rel, "file": str(p), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return out


@pytest.fixture
def gw(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The real app, two accounts (alice, bob) in user mode, and a request plane for each."""
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env

    from abstractgateway import previews, seam_api
    from abstractgateway.service import get_gateway_service_for_principal
    from abstractgateway.users import GatewayUserRegistry

    gateway_env(monkeypatch, tmp_path, origins="http://testserver")
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    previews.REGISTRY.clear()
    from abstractgateway.app import app

    with TestClient(app) as c:
        tokens = {}
        for user in ("alice", "bob"):
            r = c.post("/api/gateway/admin/users", headers=HEADERS, json={"user_id": user, "tenant_id": "default", "roles": ["user"]})
            assert r.status_code == 200, r.text
            tokens[user] = r.json()["token"]
        planes = {}
        for user in ("alice", "bob"):
            p = GatewayUserRegistry().get_user(user).to_principal()
            planes[user] = seam_api.RequestPlane(get_gateway_service_for_principal(p), p)
            (planes[user].data_dir / previews.SEAM_STORAGE_DIR).mkdir(parents=True, exist_ok=True)
        yield c, planes, {u: {"Authorization": f"Bearer {t}"} for u, t in tokens.items()}
    previews.REGISTRY.clear()


def _storage(plane: Any) -> Path:
    return plane.data_dir / "abstractoffice"


def _isolating(headers: Any) -> None:
    csp = headers["content-security-policy"]
    assert csp.startswith("sandbox allow-scripts allow-forms allow-modals allow-downloads;") or csp.startswith("sandbox;"), csp
    assert "allow-same-origin" not in csp and "allow-top-navigation" not in csp and "allow-popups" not in csp
    assert "frame-ancestors 'self'" in csp
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store"
    assert headers["access-control-allow-origin"] == "null"
    assert "access-control-allow-credentials" not in headers
    assert "set-cookie" not in headers


def test_a_preview_serves_its_copy_with_the_web_off_and_the_page_in_an_opaque_origin(gw) -> None:
    c, planes, _auth = gw
    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE, "app.js": SCRIPT, "data/numbers.json": DATA})
    answer = planes["alice"].open_preview(files, entry="index.html", label="room r1, result")
    assert answer["preview_id"].startswith("pv_") and answer["files"] == 3 and answer["web"] == "off"
    assert answer["entry_path"] == answer["path"] + "index.html" and answer["path"].startswith("/previews/")
    assert len(answer["path"].split("/")[2]) >= 43, "256 random bits"

    r = c.get(answer["entry_path"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    _isolating(r.headers)
    base = "http://testserver" + answer["path"]
    csp = r.headers["content-security-policy"]
    assert f"default-src {base} 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' data: blob:" in csp
    assert f"form-action {base}" in csp and f"base-uri {base}" in csp and "object-src 'none'" in csp
    # the one change to the product's bytes: the storage stand-in right after the doctype, nothing else
    from abstractgateway.previews import STORAGE_STAND_IN

    assert r.content == b"<!DOCTYPE html>" + STORAGE_STAND_IN + PAGE[len(b"<!DOCTYPE html>"):]
    assert r.headers["content-length"] == str(len(r.content))

    assert c.get(answer["path"]).content == r.content, "the empty path is the entry"
    js = c.get(answer["path"] + "app.js")
    assert js.status_code == 200 and js.content == SCRIPT and js.headers["content-type"] == "text/javascript; charset=utf-8"
    _isolating(js.headers)
    part = c.get(answer["path"] + "data/numbers.json", headers={"Range": "bytes=1-3"})
    assert part.status_code == 206 and part.content == DATA[1:4] and part.headers["content-type"] == "application/json"
    head = c.head(answer["path"] + "app.js")
    assert head.status_code == 200 and head.content == b"" and head.headers["content-length"] == str(len(SCRIPT))
    # the gateway's own CORS (any origin reflected, credentials allowed) never answers for a preview
    for origin in ("null", "https://evil.example"):
        r = c.get(answer["path"] + "app.js", headers={"Origin": origin})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "null", origin
        assert "access-control-allow-credentials" not in r.headers, origin
    assert c.options(answer["path"] + "app.js", headers={"Origin": "null", "Access-Control-Request-Method": "GET"}).status_code == 405


def test_the_web_is_opened_only_for_a_preview_the_person_allowed(gw) -> None:
    c, planes, _auth = gw
    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE})
    shut = planes["alice"].open_preview(files, entry="index.html")
    opened = planes["alice"].open_preview(files, entry="index.html", web=True)
    assert opened["web"] == "allowed"
    assert planes["alice"].open_preview(files, entry="index.html", web="yes")["web"] == "off", "only True opens it"
    assert "default-src" in c.get(shut["entry_path"]).headers["content-security-policy"]
    csp = c.get(opened["entry_path"]).headers["content-security-policy"]
    assert "default-src" not in csp and "allow-same-origin" not in csp and "frame-ancestors 'self'" in csp


def test_only_the_copy_s_own_listed_files_are_served(gw) -> None:
    c, planes, _auth = gw
    storage = _storage(planes["alice"])
    files = _lay_copy(storage, {"index.html": PAGE, "docs/index.html": PAGE})
    (storage / "rooms" / "r1" / "snapshots" / "s1" / "manifest.json").write_text("{}")
    (storage / "rooms" / "r1" / "snapshots" / "s1" / "files" / "unlisted.txt").write_text("not in the list")
    answer = planes["alice"].open_preview(files, entry="index.html")
    base = answer["path"]
    for path in ("unlisted.txt", "../manifest.json", "..%2Fmanifest.json", "%2e%2e/manifest.json", "docs/../../manifest.json",
                 ".env", "nothing/here.js"):
        r = c.get(base + path)
        # a `..` the client resolves before sending lands on another address (410), else the path is not listed (404)
        assert (r.status_code, r.json()["reason"]) in ((404, "preview_file_not_found"), (410, "preview_ended")), (path, r.text)
        _isolating(r.headers)
    folder = c.get(base + "docs", follow_redirects=False)
    assert folder.status_code == 308 and folder.headers["location"] == "docs/"
    assert c.get(base + "docs/").status_code == 200


def test_an_address_that_never_existed_or_ended_is_410_with_the_same_headers(gw, monkeypatch) -> None:
    c, planes, auth = gw
    from abstractgateway import previews

    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE})
    r = c.get("/previews/" + "x" * 43 + "/index.html", headers={"Sec-Fetch-Mode": "navigate"})
    assert r.status_code == 410 and r.headers["content-type"].startswith("text/html")
    _isolating(r.headers)
    assert r.headers["content-security-policy"].startswith("sandbox; default-src 'none'")

    idle = planes["alice"].open_preview(files, entry="index.html")
    old = planes["alice"].open_preview(files, entry="index.html")
    for p in previews.REGISTRY._by_secret.values():
        if p.preview_id == idle["preview_id"]:
            p.last_used -= previews.IDLE_S + 1
        if p.preview_id == old["preview_id"]:
            p.created -= previews.MAX_AGE_S + 1
    assert c.get(idle["entry_path"]).status_code == 410
    assert c.get(old["entry_path"]).status_code == 410

    # its owner ends it at once; another account cannot
    live = planes["alice"].open_preview(files, entry="index.html")
    assert c.delete(f"/api/gateway/previews/{live['preview_id']}", headers=auth["bob"]).status_code == 404
    assert c.get(live["entry_path"]).status_code == 200
    ended = c.delete(f"/api/gateway/previews/{live['preview_id']}", headers=auth["alice"])
    assert ended.status_code == 200 and ended.json() == {"ok": True, "preview_id": live["preview_id"], "ended": True}
    assert c.get(live["entry_path"]).status_code == 410
    assert c.delete(f"/api/gateway/previews/{live['preview_id']}", headers=auth["alice"]).status_code == 404


def test_a_disabled_account_s_previews_stop_answering(gw, monkeypatch) -> None:
    c, planes, _auth = gw
    from abstractgateway import previews
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setattr(previews, "ACCOUNT_CHECK_S", 0.0)
    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE})
    answer = planes["alice"].open_preview(files, entry="index.html")
    assert c.get(answer["entry_path"]).status_code == 200
    GatewayUserRegistry().update_user(user_id="alice", enabled=False)
    assert c.get(answer["entry_path"]).status_code == 410


def test_an_account_holds_at_most_eight_live_previews(gw) -> None:
    c, planes, _auth = gw
    from abstractgateway import previews

    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE})
    made = [planes["alice"].open_preview(files, entry="index.html") for _ in range(previews.PER_ACCOUNT + 1)]
    assert c.get(made[0]["entry_path"]).status_code == 410, "the ninth ends the oldest"
    assert all(c.get(m["entry_path"]).status_code == 200 for m in made[1:])


def test_a_copy_is_refused_unless_it_lies_in_the_package_s_storage_unchanged_and_without_links(gw, tmp_path) -> None:
    c, planes, _auth = gw
    from abstractgateway.seam_api import SeamError

    alice, bob = planes["alice"], planes["bob"]
    files = _lay_copy(_storage(alice), {"index.html": PAGE, "app.js": SCRIPT})

    def refused(plane, fs, entry="index.html", **kw):
        with pytest.raises(SeamError) as e:
            plane.open_preview(fs, entry=entry, **kw)
        return e.value.status, e.value.reason_code

    # another account's copy is not in this account's storage
    assert refused(bob, files) == (403, "preview_outside_storage")
    # a seat's live folder (the gateway's workspaces) is never in the package's storage
    ws = alice.data_dir / "workspaces" / "session-automation-x"
    ws.mkdir(parents=True)
    (ws / "index.html").write_bytes(PAGE)
    live = [{"path": "index.html", "file": str(ws / "index.html"), "bytes": len(PAGE), "sha256": hashlib.sha256(PAGE).hexdigest()}]
    assert refused(alice, live) == (403, "preview_outside_storage")
    assert refused(alice, [dict(files[0], file=str(_storage(alice) / ".." / "workspaces" / "session-automation-x" / "index.html"))]) == (403, "preview_outside_storage")
    # a link inside the storage, to a file outside it or inside it, is never followed
    secret = tmp_path / "host-secret.txt"
    secret.write_text("the host's file")
    link = _storage(alice) / "rooms" / "r1" / "snapshots" / "s1" / "files" / "secret.txt"
    link.symlink_to(secret)
    assert refused(alice, files + [{"path": "secret.txt", "file": str(link), "bytes": secret.stat().st_size,
                                    "sha256": hashlib.sha256(secret.read_bytes()).hexdigest()}]) == (403, "preview_outside_storage")
    inner = _storage(alice) / "rooms" / "r1" / "snapshots" / "s1" / "files" / "again.js"
    inner.symlink_to(_storage(alice) / "rooms" / "r1" / "snapshots" / "s1" / "files" / "app.js")
    assert refused(alice, files + [dict(files[1], path="again.js", file=str(inner))]) == (403, "preview_outside_storage")
    # the copy as recorded: size and checksum
    assert refused(alice, [dict(files[0], sha256="0" * 64)]) == (409, "preview_copy_changed")
    assert refused(alice, [dict(files[0], bytes=1)]) == (409, "preview_copy_changed")
    # served paths: clean, relative, no hidden segment, each once; the entry is one of them
    for bad in ("/index.html", "../index.html", "a/../index.html", "a//b", ".env", "x/.git/config", "a\\b", "a\x00b", "", "./x"):
        assert refused(alice, [dict(files[0], path=bad)], entry=bad) == (400, "preview_invalid_path"), bad
    assert refused(alice, [files[0], dict(files[0])]) == (400, "preview_invalid_path")
    assert refused(alice, files, entry="missing.html") == (400, "preview_entry_missing")
    from abstractgateway import previews

    with pytest.raises(previews.PreviewRefused) as e:
        previews.open_preview(alice._principal, data_dir=alice.data_dir, files=files, entry="index.html", max_files=1)
    assert e.value.reason_code == "preview_too_large" and e.value.status == 413


def test_a_file_changed_or_swapped_for_a_link_after_the_preview_was_made_is_not_served(gw, tmp_path) -> None:
    c, planes, _auth = gw
    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE, "app.js": SCRIPT, "data/numbers.json": DATA})
    answer = planes["alice"].open_preview(files, entry="index.html")
    stored = Path(files[1]["file"])
    os.chmod(stored, 0o644)
    stored.write_bytes(SCRIPT + b"// longer\n")
    r = c.get(answer["path"] + "app.js")
    assert r.status_code == 409 and r.json()["reason"] == "preview_copy_changed"
    _isolating(r.headers)
    data = Path(files[2]["file"])
    folder = data.parent
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "numbers.json").write_bytes(DATA)
    os.chmod(data, 0o644)
    data.unlink()
    folder.rmdir()
    folder.symlink_to(outside, target_is_directory=True)
    r = c.get(answer["path"] + "data/numbers.json")
    assert r.status_code in (403, 409) and r.json()["reason"] in ("preview_outside_storage", "preview_copy_changed"), r.text


def test_what_a_preview_page_s_own_request_to_the_gateway_meets(gw) -> None:
    """A page with an opaque origin sends `Origin: null` (and no cookie: SameSite Lax, cross-site). Even WITH a
    valid credential attached, the API refuses that origin before reading it."""
    c, planes, auth = gw
    files = _lay_copy(_storage(planes["alice"]), {"index.html": PAGE})
    answer = planes["alice"].open_preview(files, entry="index.html")
    me = c.get("/api/gateway/me", headers={**auth["alice"]})
    assert me.status_code == 200
    for method, path in (("GET", "/api/gateway/me"), ("DELETE", f"/api/gateway/previews/{answer['preview_id']}"),
                         ("GET", "/api/gateway/office/rooms")):
        r = c.request(method, path, headers={**auth["alice"], "Origin": "null"})
        assert r.status_code == 403, (path, r.status_code, r.text)
    assert c.get(answer["entry_path"]).status_code == 200, "the refused DELETE ended nothing"
