"""A slow request is named in the service log at the default log level (operator 2026-12-14: a page waited
over 20 s for the gateway and the log held nothing, because the line was a warning and the console shows
errors only)."""
from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.basic


def test_a_slow_request_is_written_to_the_log_whatever_the_log_level(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from abstractgateway.app import app

    logging.getLogger("abstractgateway.timing").setLevel(logging.ERROR)  # the default console level
    with TestClient(app) as client:
        monkeypatch.setenv("ABSTRACTGATEWAY_SLOW_REQUEST_MS", "100000")
        capsys.readouterr()
        assert client.get("/api/health?secret=typed-words").status_code == 200
        assert "[SLOW]" not in capsys.readouterr().err  # a fast request says nothing
        monkeypatch.setenv("ABSTRACTGATEWAY_SLOW_REQUEST_MS", "0")
        response = client.get("/api/health?secret=typed-words")
        assert response.status_code == 200 and response.headers["X-Gateway-Duration-Ms"]
        slow_write = client.post("/api/gateway/does-not-exist", json={})  # a write: long by nature, not listed
    err = capsys.readouterr().err
    lines = [l for l in err.splitlines() if l.startswith("[SLOW] ")]
    assert len(lines) == 1 and slow_write.status_code >= 400
    stamp, method, path, arrow, status, _in, ms, unit = lines[0].split(" ")[1:]
    assert (method, path, arrow, status, unit) == ("GET", "/api/health", "->", "200", "ms") and int(ms) >= 0
    assert len(stamp) == 20 and stamp.endswith("Z") and stamp[10] == "T"  # when: a plain log file has no times
    assert "typed-words" not in err  # the path only, never the query


def test_a_log_that_cannot_be_written_never_fails_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 2026-12-14: stderr can be a pipe whose reader is gone (a tray, a supervisor)."""
    import sys

    from abstractgateway.app import app

    class Broken:
        def write(self, _text: str) -> int:
            raise BrokenPipeError("the reader is gone")

        def flush(self) -> None:
            raise BrokenPipeError("the reader is gone")

    with TestClient(app) as client:
        monkeypatch.setenv("ABSTRACTGATEWAY_SLOW_REQUEST_MS", "0")
        with monkeypatch.context() as during_the_request:
            during_the_request.setattr(sys, "stderr", Broken())
            status = client.get("/api/health").status_code
        assert status == 200
