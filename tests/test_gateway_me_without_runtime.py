"""The console's first answers never wait for the person's runtime (owner report 2026-11-29: the Accounts tab,
and every first page after a restart, waited seconds).

`ServicePrewarmMiddleware` built the caller's runtime (their GatewayService: stores, runner, workflows) before
EVERY /api request, so `GET /me` waited for it, and for the boot gate, although it reads only the account
record. `/me`, `/me/accounts` and `/workspace/policy` now answer without it (`_NO_SERVICE_ROUTES`); the runtime is
built when something that needs it is asked, and the answers are byte-for-byte the ones a built runtime gives.
The real app (security + pre-warm middleware) runs here; the service build is counted through
`create_default_gateway_service`, the one constructor every build goes through.
"""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.basic

ROUTES = ("/api/gateway/me", "/api/gateway/me/accounts", "/api/gateway/workspace/policy")


@pytest.fixture()
def gw(monkeypatch: pytest.MonkeyPatch):
    pytest.importorskip("abstractmemory")
    from abstractmemory import DEFAULT_SPARK_TEMPLATE

    import abstractgateway.service as svc_mod
    from abstractgateway.entities import EntityRegistry
    from abstractgateway.users import GatewayUserRegistry, gateway_data_dir_from_env, gateway_user_registry_path_from_env

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    monkeypatch.setenv("ABSTRACTGATEWAY_RUNNER", "0")
    monkeypatch.setattr(svc_mod, "_boot_state", "ready")
    with svc_mod._service_lock:
        saved = dict(svc_mod._services_by_principal)
        svc_mod._services_by_principal.clear()
        svc_mod._building_keys.clear()
    svc_mod._build_futures.clear()
    svc_mod._build_errors.clear()

    data = gateway_data_dir_from_env()
    reg = GatewayUserRegistry()
    rec, token = reg.create_user(user_id="laurent", roles=["user"], email="laurent@example.test")
    plane = data / "users" / "default" / "laurent" / "runtime"
    spark = copy.deepcopy(dict(DEFAULT_SPARK_TEMPLATE))
    spark["name"], spark["spark"] = "Selka", 1
    EntityRegistry(data_dir=plane, embedder_factory=lambda: None, users_registry_path=gateway_user_registry_path_from_env()).create(
        name="Selka", spark=spark, created_by={"tenant_id": "default", "user_id": "laurent"})

    builds: List[Any] = []

    def counted_build(*, config: Any = None, **_kw: Any) -> Any:
        builds.append(Path(config.data_dir))
        # What a built runtime gives the listing: its entity registry over its own data dir.
        return SimpleNamespace(config=SimpleNamespace(runner_enabled=False, data_dir=config.data_dir), runner=None,
                               entity_registry=EntityRegistry(data_dir=Path(config.data_dir), embedder_factory=lambda: None,
                                                              users_registry_path=gateway_user_registry_path_from_env()))

    monkeypatch.setattr(svc_mod, "create_default_gateway_service", counted_build)
    from abstractgateway.app import app

    client = TestClient(app, base_url="http://127.0.0.1:8080", headers={"Authorization": f"Bearer {token}"}, client=("127.0.0.1", 50300))
    yield SimpleNamespace(client=client, builds=builds, svc=svc_mod, principal=rec.to_principal(), plane=plane)
    with svc_mod._service_lock:
        svc_mod._services_by_principal.clear()
        svc_mod._services_by_principal.update(saved)
        svc_mod._building_keys.clear()
    svc_mod._build_futures.clear()
    svc_mod._build_errors.clear()


def test_me_accounts_and_policy_answer_without_building_the_person_s_runtime(gw) -> None:
    before = {}
    for path in ROUTES:
        r = gw.client.get(path)
        assert r.status_code == 200, (path, r.text)
        before[path] = r.json()
    assert gw.builds == [], "none of the three built the person's runtime"
    assert gw.svc.principal_service_cached(gw.principal) is False
    assert before["/api/gateway/me"]["principal"]["user_id"] == "laurent"
    assert [a["id"] for a in before["/api/gateway/me/accounts"]["accounts"]] == ["laurent", "selka"]

    # `GET /me` says the runtime is not built yet (service.caller_runtime_state), without building it.
    assert before["/api/gateway/me"]["runtime"] == {"ready": False, "state": "not_built"}

    # A route that needs the runtime still builds it (once), and then the three answer exactly as before,
    # except that /me now says it is ready.
    gw.svc.get_gateway_service_for_principal(gw.principal)
    assert gw.builds == [gw.plane]
    for path in ROUTES:
        after = gw.client.get(path).json()
        if path == "/api/gateway/me":
            assert after.pop("runtime") == {"ready": True, "state": "ready"}
            before[path].pop("runtime")
        assert after == before[path], path
    assert gw.builds == [gw.plane]


def test_the_runtime_folder_is_the_one_the_service_uses(monkeypatch: pytest.MonkeyPatch) -> None:
    """`current_plane_data_dir` names exactly the data dir a built service gets
    (`_config_for_principal`), for a person and for the admin's default runtime (user accounts on);
    with accounts off, the one shared runtime's."""
    import abstractgateway.service as svc_mod
    from abstractgateway.config import GatewayHostConfig

    assert svc_mod.current_plane_data_dir() == Path(GatewayHostConfig.from_env().data_dir)
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    from abstractgateway.security.principal import GatewayPrincipal, reset_current_gateway_principal, set_current_gateway_principal

    for p in (GatewayPrincipal(user_id="laurent", roles=("user",), runtime_id="laurent"),
              GatewayPrincipal(user_id="admin", roles=("admin", "user"), runtime_id="default")):
        tok = set_current_gateway_principal(p)
        try:
            assert svc_mod.current_plane_data_dir() == Path(svc_mod._config_for_principal(p).data_dir), p.user_id
        finally:
            reset_current_gateway_principal(tok)
