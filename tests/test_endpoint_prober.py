"""The endpoint prober (endpoint_prober.py): a run parked on `endpoint_unreachable:<base_url>` resumes when the endpoint
answers again; bounded, backing off, nothing sent but a TCP connection; and `GatewayPlane.model_services()` (contract
abstractoffice `untracked/contracts/model-service-health.md`)."""

from __future__ import annotations

import socket
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

pytestmark = pytest.mark.basic

pytest.importorskip("abstractmemory")

from abstractgateway import endpoint_prober as ep  # noqa: E402


def _parked(run_id: str, key: str, *, attempt: int = 1, since: str = "2026-12-14T10:00:00+00:00") -> Any:
    target = key[len(ep.WAIT_PREFIX):]
    return SimpleNamespace(run_id=run_id, waiting=SimpleNamespace(wait_key=key, details={
        "base_url": target if target.startswith("http") else None, "provider": "lmstudio", "attempt": attempt,
        "since": since, "cause": "connection refused"}))


class _Runs:
    def __init__(self, runs: List[Any]) -> None:
        self.runs = runs

    def list_runs(self, **kw):
        return list(self.runs)


class _Commands:
    def __init__(self) -> None:
        self.records: List[Any] = []
        self.ids: set = set()

    def append(self, record):
        accepted = record.command_id not in self.ids
        self.ids.add(record.command_id)
        if accepted:
            self.records.append(record)
        return SimpleNamespace(accepted=accepted)


def test_an_address_is_probed_a_provider_name_is_not():
    assert ep.probe_address("http://127.0.0.1:1234/v1") == ("127.0.0.1", 1234)
    assert ep.probe_address("https://llm.example.test/v1") == ("llm.example.test", 443)
    assert ep.probe_address("http://[::1]:8000") == ("::1", 8000)
    for no in ("lmstudio", "", "file:///x", "http://", "ftp://h:21"):
        assert ep.probe_address(no) is None, no


def test_it_backs_off_and_resumes_every_parked_run_once_when_the_endpoint_answers():
    key = ep.WAIT_PREFIX + "http://127.0.0.1:9/v1"
    named = ep.WAIT_PREFIX + "mlx"
    runs = _Runs([_parked("r1", key), _parked("r2", key, attempt=3), _parked("r3", named)])
    commands, nudged, answers = _Commands(), [], []
    now = [1000.0]
    calls: List[tuple] = []

    def probe(host, port):
        calls.append((host, port))
        return (answers.pop(0) if answers else False), "ConnectionRefusedError"

    prober = ep.EndpointProber(run_store=lambda: runs, command_store=commands, nudge=nudged.append, probe=probe, clock=lambda: now[0])
    answers.append(False)
    out = prober.scan_once()
    assert out == {"probed": [key], "answered": [], "resumed": 0} and calls == [("127.0.0.1", 9)]
    st = prober.state()
    assert st[key]["probed"] is True and st[key]["answered"] is False and "Refused" in st[key]["last_error"]
    assert st[named]["probed"] is False and st[named]["next_probe_at"] is None, "a provider name has no address to probe"
    # backing off: 5 s after the first failure, then 10 s, 20 s ... never more than 5 minutes
    last = now[0]
    for wait in (5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0):
        now[0] = last + wait - 0.01
        assert prober.scan_once()["probed"] == [], wait
        now[0] = last + wait + 0.01
        assert prober.scan_once()["probed"] == [key], wait
        last = now[0]
    answers.append(True)
    now[0] += 301
    out = prober.scan_once()
    assert out["answered"] == [key] and out["resumed"] == 2 and nudged == [None]
    assert sorted(r.run_id for r in commands.records) == ["r1", "r2"]
    for r in commands.records:
        assert r.type == "resume" and r.payload == {"wait_key": key, "payload": {}} and r.client_id == ep.ACTOR
    # the same park is resumed once (its id holds the run, the key and the attempt); a new park is resumed again
    answers.append(True)
    now[0] += 6
    assert prober.scan_once()["resumed"] == 0
    runs.runs = [_parked("r1", key, attempt=2)]
    answers.append(True)
    now[0] += 6
    assert prober.scan_once()["resumed"] == 1
    # nobody waits on it any more: forgotten
    runs.runs = []
    prober.scan_once()
    assert prober.state() == {}


def test_a_pass_probes_at_most_max_endpoints():
    runs = _Runs([_parked(f"r{i}", ep.WAIT_PREFIX + f"http://10.0.0.{i}:80") for i in range(ep.MAX_ENDPOINTS + 5)])
    probed: List[tuple] = []
    prober = ep.EndpointProber(run_store=lambda: runs, command_store=_Commands(), nudge=lambda _r: None,
                               probe=lambda h, p: (probed.append((h, p)), (False, "x"))[1], clock=lambda: 0.0)
    assert len(prober.scan_once()["probed"]) == ep.MAX_ENDPOINTS


@pytest.fixture
def listener():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    received: List[bytes] = []
    srv.settimeout(0.2)
    stop = threading.Event()

    def accept():
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
                conn.settimeout(0.5)
                try:
                    received.append(conn.recv(1024))
                except OSError:
                    received.append(b"")
                conn.close()
            except OSError:
                continue

    th = threading.Thread(target=accept, daemon=True)
    th.start()
    yield srv.getsockname()[1], received
    stop.set()
    th.join(2)
    srv.close()


def test_the_probe_is_one_tcp_connection_and_sends_nothing(listener):
    port, received = listener
    assert ep.tcp_answers("127.0.0.1", port) == (True, "")
    import time

    time.sleep(0.6)
    assert received == [b""], "nothing sent: no request, header, key or token"
    closed = socket.socket()
    closed.bind(("127.0.0.1", 0))
    free = closed.getsockname()[1]
    closed.close()
    ok, why = ep.tcp_answers("127.0.0.1", free, timeout_s=1.0)
    assert ok is False and why


# --- through a real gateway: the runner's prober resumes a parked run, and the seam reads the outage ----------------


def test_the_runners_prober_resumes_a_parked_run_and_the_seam_reads_it(monkeypatch, tmp_path: Path, listener):
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, wait_until, write_echo_bundle

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service
    from abstractruntime.core.models import RunStatus, WaitReason, WaitState

    monkeypatch.setattr(ep, "SCAN_INTERVAL_S", 0.2)
    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    port, _received = listener
    from abstractgateway.app import app

    with TestClient(app) as c:
        r = c.post("/api/gateway/runs/start", headers=HEADERS, json={"bundle_id": ref, "flow_id": "ask", "input_data": {}})
        run_id = r.json()["run_id"]
        store = get_gateway_service().host.run_store
        asked = wait_until(lambda: (lambda x: x if x is not None and x.status == RunStatus.WAITING else None)(store.load(run_id)), timeout_s=20)
        ask_key = asked.waiting.wait_key
        # Park it as the runtime parks a model call whose endpoint did not answer (here on a port nobody listens on).
        closed = socket.socket()
        closed.bind(("127.0.0.1", 0))
        dead = closed.getsockname()[1]
        closed.close()
        dead_key = f"{ep.WAIT_PREFIX}http://127.0.0.1:{dead}/v1"
        asked.waiting = WaitState(reason=WaitReason.EVENT, wait_key=dead_key, resume_to_node=asked.current_node,
                                  details={"base_url": f"http://127.0.0.1:{dead}/v1", "provider": "openai-compatible",
                                           "cause": "connection refused", "attempt": 1, "since": "2026-12-14T10:00:00+00:00"})
        store.save(asked)
        prober = get_gateway_service().runner.endpoint_prober
        wait_until(lambda: prober.state().get(dead_key, {}).get("answered") is False, timeout_s=10)
        assert store.load(run_id).waiting.wait_key == dead_key, "still parked while nothing answers"
        # The seam's read: this run is not an office run, so the office sees nothing of it.
        person = seam_api.RequestPlane(get_gateway_service(), local_admin_principal())
        assert person.model_services() == []
        monkeypatch.setattr(seam_api.GatewayPlane, "_require_office_run", lambda self, rid: None)  # as if it were one
        rows = person.model_services()
        assert len(rows) == 1 and rows[0]["wait_key"] == dead_key and rows[0]["reachable"] is False
        assert rows[0]["runs"] == [run_id] and rows[0]["cause"] == "connection refused" and rows[0]["probe"]["probed"] is True
        assert rows[0]["probe"]["answered"] is False
        # Now the endpoint answers (a listener on the parked address): the prober resumes the run, which re-plans
        # its node (here the question again).
        live_key = f"{ep.WAIT_PREFIX}http://127.0.0.1:{port}/v1"
        parked = store.load(run_id)
        parked.waiting = WaitState(reason=WaitReason.EVENT, wait_key=live_key, resume_to_node=parked.current_node,
                                   details={"base_url": f"http://127.0.0.1:{port}/v1", "attempt": 1})
        store.save(parked)
        back = wait_until(lambda: (lambda x: x if x is not None and x.waiting is not None and x.waiting.wait_key == ask_key else None)(store.load(run_id)), timeout_s=20)
        assert back.status == RunStatus.WAITING
        assert person.model_services() == []
