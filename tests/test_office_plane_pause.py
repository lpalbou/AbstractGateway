"""`GatewayPlane.is_paused()` / `on_resume(callback)`: a seam package's fixed code sees the gateway's pause (the tray's or
the console's, `host_control`) and is told when it resumes, so it acts on nothing while the runner ticks nothing."""

from __future__ import annotations

from pathlib import Path

import pytest

from abstractgateway import host_control

pytestmark = pytest.mark.basic


@pytest.fixture(autouse=True)
def _reset_host_control():
    host_control._reset_for_tests()
    yield
    host_control._reset_for_tests()


@pytest.fixture()
def planes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    gateway_env(monkeypatch, tmp_path)
    from abstractgateway.app import app

    with TestClient(app):
        host_control._reset_for_tests()
        (tmp_path / "pause").mkdir()
        host_control.configure(tmp_path / "pause")
        svc = get_gateway_service()
        yield seam_api.plane_for_service(svc, local_admin_principal()), seam_api.RequestPlane(svc, local_admin_principal())


def test_the_plane_says_paused_while_the_gateway_is_paused_and_tells_a_listener_on_resume(planes) -> None:
    background, person = planes
    assert background.is_paused() is False and person.is_paused() is False

    class Office:
        resumed = 0

        def wake(self) -> None:
            self.resumed += 1

    office = Office()
    background.on_resume(office.wake)
    host_control.pause(by="default/admin", reason="need the GPU")
    assert background.is_paused() is True and person.is_paused() is True
    assert office.resumed == 0, "a pause is not a resume"
    host_control.resume(by="default/admin")
    assert background.is_paused() is False and office.resumed == 1
    host_control.resume(by="default/admin")  # already running: still told (idempotent resume)
    assert office.resumed == 2


def test_on_resume_refuses_what_is_not_callable(planes) -> None:
    from abstractgateway.seam_api import SeamError

    background, _ = planes
    with pytest.raises(SeamError):
        background.on_resume("not a function")  # type: ignore[arg-type]
