"""The JSON run store's session/children indexes are built at boot (runtime
J51-1), not by the first chat: on their own thread once the service is built."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_gateway_boot_warms_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractruntime import JsonFileRunStore
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env

    gateway_env(monkeypatch, tmp_path)
    warmed: list = []
    real = JsonFileRunStore.warm_session_index

    def spy(self):
        warmed.append(self)
        return real(self)

    monkeypatch.setattr(JsonFileRunStore, "warm_session_index", spy)
    from abstractgateway.app import app

    from abstractgateway.stores import wait_for_run_store_warms

    with TestClient(app) as c:
        assert c.get("/api/gateway/ping", headers=HEADERS).status_code == 200
        # Warmed beside the service, once it is built (stores.warm_json_run_store_in_background).
        assert wait_for_run_store_warms(timeout_s=30.0)
    assert warmed
