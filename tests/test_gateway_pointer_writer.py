"""The local gateway pointer writer (root backlog 0943, gateway_pointer.py):
`serve` writes ~/.abstractframework/gateway.json once bound, under the
ownership rule; no token; atomic, 0600. Every test uses a scratch HOME
(conftest) and explicit paths: the real pointer is never touched."""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
from pathlib import Path

import pytest

from abstractgateway.gateway_pointer import (
    gateway_pointer_path,
    read_gateway_pointer,
    record_serve_pointer,
    serve_owns_pointer,
    write_gateway_pointer,
)


def test_the_pointer_lives_under_the_home(tmp_path: Path) -> None:
    assert gateway_pointer_path(tmp_path) == tmp_path / ".abstractframework" / "gateway.json"
    from conftest import _REAL_HOME

    assert not str(gateway_pointer_path()).startswith(_REAL_HOME + os.sep), "conftest must isolate HOME"


def test_write_is_the_contract_shape_private_and_tokenless(tmp_path: Path) -> None:
    p = tmp_path / "home" / ".abstractframework" / "gateway.json"
    write_gateway_pointer(url="http://127.0.0.1:8081", port=8081, data_dir=tmp_path / "data", written_by="serve", path=p)
    data = json.loads(p.read_text())
    assert set(data) == {"schema", "url", "port", "data_dir", "updated_at", "written_by"}
    assert data["schema"] == 1 and data["url"] == "http://127.0.0.1:8081" and data["port"] == 8081
    assert data["data_dir"] == str((tmp_path / "data").resolve()) and data["written_by"] == "serve"
    assert data["updated_at"].endswith("Z")
    if sys.platform != "win32":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert [x.name for x in p.parent.iterdir()] == ["gateway.json"], "no temp file left behind"
    with pytest.raises(ValueError):
        write_gateway_pointer(url="http://192.168.1.5:8081", port=8081, data_dir=tmp_path, written_by="serve", path=p)


def test_ownership_rule(tmp_path: Path) -> None:
    default = tmp_path / "default"
    other = tmp_path / "other"
    # No pointer at all: this gateway writes it, whatever its data dir (a service run from a
    # source checkout with its own data dir is the computer's gateway too).
    assert serve_owns_pointer(default, existing=None, default_data_dir=default, present=False)[0] is True
    assert serve_owns_pointer(other, existing=None, default_data_dir=default, present=False)[0] is True
    # A pointer that is there but cannot be read: only the default data dir's gateway rewrites it.
    assert serve_owns_pointer(default, existing=None, default_data_dir=default, present=True)[0] is True
    assert serve_owns_pointer(other, existing=None, default_data_dir=default, present=True)[0] is False
    mine = {"data_dir": str(other)}
    assert serve_owns_pointer(other, existing=mine, default_data_dir=default)[0] is True
    other.mkdir()
    assert serve_owns_pointer(default, existing=mine, default_data_dir=default)[0] is False, "the installer's custom data dir owns it"
    # ...while that folder exists: one that is gone is taken back by any gateway.
    gone = {"data_dir": str(tmp_path / "gone")}
    owns, why = serve_owns_pointer(other, existing=gone, default_data_dir=default)
    assert owns is True and "no longer exists" in why
    assert serve_owns_pointer(default, existing={"data_dir": ""}, default_data_dir=default)[0] is False, "no folder named: not taken"


def test_record_serve_pointer_two_gateways(tmp_path: Path) -> None:
    """The real gateway writes; a second gateway with its own data dir (the
    hermetic console, a pytest run) starts and never changes the file."""
    p = tmp_path / "home" / ".abstractframework" / "gateway.json"
    default = tmp_path / "default-data"
    default.mkdir()  # the real gateway's folder exists (one that is gone is taken back)
    written, why = record_serve_pointer(host="0.0.0.0", port=8081, data_dir=default, path=p, default_data_dir=default)
    assert written, why
    before = p.read_text()
    written, why = record_serve_pointer(host="127.0.0.1", port=18850, data_dir=tmp_path / "hermetic", path=p, default_data_dir=default)
    assert not written and "belongs to" in why
    assert p.read_text() == before
    # An admin moved the port and restarted: the owner rewrites.
    written, _ = record_serve_pointer(host="127.0.0.1", port=8095, data_dir=default, path=p, default_data_dir=default)
    assert written and read_gateway_pointer(p)["url"] == "http://127.0.0.1:8095"
    # A gateway bound to one LAN address only is not reachable on loopback.
    written, why = record_serve_pointer(host="192.168.1.5", port=8081, data_dir=default, path=p, default_data_dir=default)
    assert not written and "loopback" in why


def test_an_unreadable_pointer_is_rewritten_by_the_default_gateway_only(tmp_path: Path) -> None:
    p = tmp_path / ".abstractframework" / "gateway.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    default = tmp_path / "d"
    assert record_serve_pointer(host="127.0.0.1", port=9000, data_dir=tmp_path / "x", path=p, default_data_dir=default)[0] is False
    assert record_serve_pointer(host="127.0.0.1", port=9000, data_dir=default, path=p, default_data_dir=default)[0] is True


def test_serve_writes_the_pointer_after_bind_with_the_bound_port(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """`abstractgateway serve` on the default data dir (scratch HOME): the
    pointer appears once uvicorn reports it is bound."""
    from test_gateway_cli_serve_host_controls import _FakeServer, _serve  # the fake-uvicorn harness

    from abstractgateway.host_paths import user_data_dir

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(user_data_dir(home=home)))
    import abstractgateway.gateway_pointer as gp

    started_at_write = []
    real_record = gp.record_serve_pointer

    def record(**kw):
        started_at_write.append(_FakeServer.instances[-1].started)
        return real_record(**kw)

    monkeypatch.setattr(gp, "record_serve_pointer", record)
    _serve(monkeypatch)
    for t in threading.enumerate():
        if t.name == "gateway-pointer":
            t.join(timeout=3.0)
    assert started_at_write == [True], "written once, never before the listener is bound"
    data = read_gateway_pointer(gateway_pointer_path(home))
    assert data is not None and data["url"] == "http://127.0.0.1:9999" and data["written_by"] == "serve"
    assert "token" not in json.dumps(data).lower()


def test_serve_on_a_custom_data_dir_writes_a_missing_pointer_and_never_takes_another_one(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The real `serve` path (fake uvicorn): no pointer + a custom data dir -> written (the
    owner's service gateway); a pointer naming another data dir -> left exactly as it was.
    Neither ever holds the local terminal token."""
    from test_gateway_cli_serve_host_controls import _serve

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    data = tmp_path / "custom-data"
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(data))

    def serve_once() -> None:
        _serve(monkeypatch)
        for t in threading.enumerate():
            if t.name == "gateway-pointer":
                t.join(timeout=3.0)

    serve_once()
    got = read_gateway_pointer(gateway_pointer_path(home))
    assert got is not None and got["url"] == "http://127.0.0.1:9999" and got["data_dir"] == str(data.resolve())
    creds = data / "auth" / "local-terminal.json"
    assert creds.is_file(), "the same start wrote the local terminal credential"
    token = json.loads(creds.read_text())["token"]
    assert token not in gateway_pointer_path(home).read_text() and "token" not in got

    installer_data = tmp_path / "installer-data"
    installer_data.mkdir()
    other = write_gateway_pointer(url="http://127.0.0.1:8081", port=8081, data_dir=installer_data, written_by="installer", path=gateway_pointer_path(home))
    before = other.read_bytes()
    serve_once()
    assert other.read_bytes() == before, "a pointer naming another data dir that exists is never taken over"

    # That folder is gone (a test or dev gateway's, removed since): this gateway takes the pointer back.
    os.replace(installer_data, tmp_path / "installer-data-moved-away")
    serve_once()
    got = read_gateway_pointer(gateway_pointer_path(home))
    assert got is not None and got["data_dir"] == str(data.resolve()) and got["written_by"] == "serve"


def test_pointer_status_for_network_status(tmp_path: Path) -> None:
    from abstractgateway.gateway_pointer import pointer_status

    p = tmp_path / ".abstractframework" / "gateway.json"
    assert pointer_status(tmp_path / "d", running_port=8081, path=p)["present"] is False
    write_gateway_pointer(url="http://127.0.0.1:8081", port=8081, data_dir=tmp_path / "d", written_by="serve", path=p)
    st = pointer_status(tmp_path / "d", running_port=8081, path=p)
    assert st["url"] == "http://127.0.0.1:8081" and st["this_data_dir"] is True and st["matches_running"] is True
    st = pointer_status(tmp_path / "other", running_port=8095, path=p)
    assert st["this_data_dir"] is False and st["matches_running"] is False
    assert pointer_status(tmp_path / "d", running_port=None, path=p)["matches_running"] is None


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink and mode semantics")
def test_a_symlink_at_the_target_is_replaced_never_followed(tmp_path: Path) -> None:
    home = tmp_path / "home" / ".abstractframework"
    home.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("do not touch\n")
    p = home / "gateway.json"
    p.symlink_to(victim)
    write_gateway_pointer(url="http://127.0.0.1:8081", port=8081, data_dir=tmp_path / "data", written_by="serve", path=p)
    assert victim.read_text() == "do not touch\n", "the write followed the symlink"
    assert not p.is_symlink() and stat.S_IMODE(p.stat().st_mode) == 0o600
    assert json.loads(p.read_text())["port"] == 8081


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlink semantics")
def test_a_symlink_planted_at_a_predictable_temp_name_is_never_written_through(tmp_path: Path) -> None:
    home = tmp_path / "home" / ".abstractframework"
    home.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("do not touch\n")
    p = home / "gateway.json"
    # The old writer's temp name was gateway.json.<pid>.tmp.
    (home / f"gateway.json.{os.getpid()}.tmp").symlink_to(victim)
    write_gateway_pointer(url="http://127.0.0.1:8081", port=8081, data_dir=tmp_path / "data", written_by="serve", path=p)
    assert victim.read_text() == "do not touch\n"
    assert json.loads(p.read_text())["port"] == 8081 and stat.S_IMODE(p.stat().st_mode) == 0o600


def test_a_failed_write_leaves_no_temp_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.gateway_pointer as gp

    p = tmp_path / "home" / ".abstractframework" / "gateway.json"

    def _boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(gp.os, "replace", _boom)
    with pytest.raises(OSError):
        write_gateway_pointer(url="http://127.0.0.1:8081", port=8081, data_dir=tmp_path, written_by="serve", path=p)
    assert list(p.parent.iterdir()) == []
