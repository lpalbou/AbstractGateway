"""The reads a client's first page makes pay their one-time costs at boot, not on the first person's
first request (operator 2026-12-14: a first load after an update waited over 20 s; measured, the
first call of each start read cost 1.3-2.6 s of imports and plugin loading, and three of them ran whole
on the event loop, so every other request waited for them).

Mutants this file kills:
- a warm step names something that does not exist (NameError inside the step) -> the no-step-skipped case fails;
- the boot no longer starts the warm-up -> the boot case fails;
- `list_bundles`, `list_workflow_catalog` or `discovery_tools` run on the event loop again -> the loop case fails.
"""
from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from abstractgateway import workflow_folder

pytestmark = pytest.mark.basic


def _serve_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    from tests.test_gateway_runs_list_endpoint import _write_min_bundle  # the repo's smallest bundle

    bundles = tmp_path / "bundles"
    _write_min_bundle(bundles_dir=bundles, bundle_id="bundle-warm", flow_id="root")
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", bundles.resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", "t")
    monkeypatch.setenv("ABSTRACTGATEWAY_ALLOWED_ORIGINS", "*")
    return {"Authorization": "Bearer t"}


def test_every_warm_step_runs_and_none_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    _serve_env(tmp_path, monkeypatch)
    from abstractgateway.app import app
    from abstractgateway.routes.gateway import warm_start_reads

    from abstractgateway.service import get_gateway_service

    with TestClient(app):
        with caplog.at_level("INFO", logger="abstractgateway.routes.gateway"):
            took = warm_start_reads(get_gateway_service())
    assert sorted(took) == ["bundles", "capabilities", "capability defaults", "policy", "tools"]
    assert all(seconds >= 0 for seconds in took.values())
    assert "skipped" not in caplog.text, caplog.text


def test_the_boot_starts_the_warm_up_and_the_stop_joins_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _serve_env(tmp_path, monkeypatch)
    from abstractgateway import service as gateway_service

    ran = threading.Event()
    monkeypatch.setattr("abstractgateway.routes.gateway.warm_start_reads", lambda svc, should_stop=None: ran.set() or {"tools": 0.0})
    from abstractgateway.app import app

    with TestClient(app):
        assert ran.wait(20), "the boot did not start the start-reads warm-up"
    warm = gateway_service._start_reads_warm_thread
    assert warm is not None and not warm.is_alive(), "the stop did not wait for the warm-up"


@pytest.mark.parametrize("path", ["bundles?all_versions=true&include_drafts=false", "workflow-catalog?scope=tenant", "discovery/tools"])
def test_the_start_reads_leave_the_event_loop_free(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    """While one of these reads runs, the loop keeps answering: a cheap request sent at the same time is
    not held behind it. The read is slowed down inside its own body (a worker thread) to make it visible."""
    headers = _serve_env(tmp_path, monkeypatch)
    from abstractgateway.routes import gateway as routes

    name = {"bundles?all_versions=true&include_drafts=false": "_list_bundles_sync", "workflow-catalog?scope=tenant": "_list_workflow_catalog_sync", "discovery/tools": "_discovery_tools_sync"}[path]
    real = getattr(routes, name)

    inside, release = threading.Event(), threading.Event()

    def slow(*args, **kwargs):
        inside.set()  # the body has started: on the loop, nothing else would run now
        release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(routes, name, slow)
    from abstractgateway.app import app

    with TestClient(app) as client:
        client.get("/api/health")
        release.set()  # the first read goes through at once: the service is built, the measured read is not the first
        client.get(f"/api/gateway/{path}", headers=headers)
        inside.clear()
        release.clear()
        results: dict = {}

        def read() -> None:
            results["read"] = client.get(f"/api/gateway/{path}", headers=headers).status_code

        t = threading.Thread(target=read)
        t.start()
        assert inside.wait(15)
        t0 = time.perf_counter()
        health = client.get("/api/health")
        waited = time.perf_counter() - t0
        release.set()
        t.join(15)
    assert health.status_code == 200 and results["read"] == 200
    assert waited < 0.75, f"/api/health waited {waited:.2f}s behind {path}: its body runs on the event loop"
    assert asyncio.iscoroutinefunction(getattr(routes, name.replace("_sync", "").lstrip("_")))
