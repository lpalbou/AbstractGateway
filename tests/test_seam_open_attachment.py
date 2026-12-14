"""`RequestPlane.open_attachment` (contract section 3b): a seam package reads an attachment the CALLER handed in, from
the caller's own store, by its reference only, with the session rule a run start applies; the size before the bytes,
the content as a stream. Another account's attachment, another session's, an unknown id and a reference carrying a
path are refused."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from abstractgateway import workflow_folder

PROBE = "/api/gateway/office-probe/open-attachment"
ADMIN = {"Authorization": "Bearer admin-token"}


def _probe(request: Request, artifact: str = "", session_id: str = "", path: str = "") -> dict:
    """What a seam package's route would do: open the caller's attachment and read it in chunks."""
    from abstractgateway import seam_api

    ref = {"$artifact": artifact}
    if path:
        ref["file_path"] = path
    try:
        reader = seam_api.request_plane(request).open_attachment(ref, session_id=session_id)
    except seam_api.SeamError as exc:
        return {"status": exc.status, "reason_code": exc.reason_code, "message": exc.message}
    size_before = reader.size
    content = b"".join(reader.chunks(size=4))
    with reader as fh:
        again = fh.read()
    return {"status": 200, "size": size_before, "filename": reader.filename, "content_type": reader.content_type,
            "content": content.decode(), "again": again == content, "sha256": reader.sha256}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bundles = tmp_path / "bundles"
    bundles.mkdir()
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", bundles.resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", "admin-token")
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    monkeypatch.setenv("ABSTRACTGATEWAY_POLL_S", "0.05")
    from abstractgateway.app import app

    app.add_api_route(PROBE, _probe, methods=["GET"])
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != PROBE]


def _user(c: TestClient, user_id: str) -> dict:
    r = c.post("/api/gateway/admin/users", headers=ADMIN,
               json={"user_id": user_id, "tenant_id": "default", "roles": ["user"], "runtime_id": user_id})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _upload(c: TestClient, headers: dict, session_id: str, name: str, body: bytes) -> dict:
    r = c.post("/api/gateway/attachments/upload", headers=headers, data={"session_id": session_id},
               files={"file": (name, body, "application/zip")})
    assert r.status_code == 200, r.text
    return r.json()["attachment"]


def _open(c: TestClient, headers: dict, **params) -> dict:
    r = c.get(PROBE, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_callers_own_attachment_is_read_as_a_stream_with_its_size_first(client: TestClient) -> None:
    alice = _user(client, "alice")
    ref = _upload(client, alice, "s1", "project.zip", b"PK-project-bytes")
    got = _open(client, alice, artifact=ref["$artifact"], session_id="s1")
    assert got == {"status": 200, "size": 16, "filename": "project.zip", "content_type": "application/zip",
                   "content": "PK-project-bytes", "again": True, "sha256": ref["sha256"]}


def test_another_accounts_attachment_reads_as_not_found(client: TestClient) -> None:
    alice, bob = _user(client, "alice"), _user(client, "bob")
    ref = _upload(client, alice, "s1", "project.zip", b"alice only")
    got = _open(client, bob, artifact=ref["$artifact"], session_id="s1")
    assert got == {"status": 404, "reason_code": "attachment_not_found", "message": f"Artifact '{ref['$artifact']}' not found"}


def test_another_sessions_attachment_reads_as_not_found(client: TestClient) -> None:
    alice = _user(client, "alice")
    ref = _upload(client, alice, "s1", "project.zip", b"session one")
    got = _open(client, alice, artifact=ref["$artifact"], session_id="s2")
    assert got["status"] == 404 and got["reason_code"] == "attachment_not_found"
    assert _open(client, alice, artifact=ref["$artifact"], session_id="")["reason_code"] == "session_required"


def test_an_unknown_id_reads_as_not_found(client: TestClient) -> None:
    alice = _user(client, "alice")
    _upload(client, alice, "s1", "project.zip", b"x")
    got = _open(client, alice, artifact="0123456789abcdef0123456789abcdef", session_id="s1")
    assert got["status"] == 404 and got["reason_code"] == "attachment_not_found"


def test_a_reference_carrying_a_path_is_refused_before_any_read(client: TestClient, tmp_path: Path) -> None:
    from abstractgateway.client_media import MEDIA_REFUSAL

    alice = _user(client, "alice")
    ref = _upload(client, alice, "s1", "project.zip", b"own bytes")
    secret = tmp_path / "secret.txt"
    secret.write_text("not for the model")
    got = _open(client, alice, artifact=ref["$artifact"], session_id="s1", path=str(secret))
    assert got == {"status": 400, "reason_code": "media_not_an_attachment", "message": MEDIA_REFUSAL}


def test_the_limit_the_package_states_is_the_gateways(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    person = seam_api.RequestPlane(get_gateway_service(), local_admin_principal())
    assert person.max_attachment_bytes() == 25 * 1024 * 1024
    monkeypatch.setenv("ABSTRACTGATEWAY_MAX_ATTACHMENT_BYTES", "1000")
    assert person.max_attachment_bytes() == 1000
