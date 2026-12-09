"""An admin signed in to the console may UPDATE an installed app from any computer.

Installing software on the gateway host follows `allow_engine_install` (by default: only someone
at the gateway machine, or everyone on a loopback-only gateway). Updating an app the gateway
already installed to the same package's newer release is the admin's to do from wherever they
are, unless an admin turned installs off (a stored OFF still stops it). A fresh install keeps the
install rule. (No network, no Node.js.)
"""

from __future__ import annotations

from pathlib import Path

import pytest

from abstractgateway import apps_manager as am
from abstractgateway.runtime_config import allow_app_update_for_caller

REMOTE_ADMIN = {"local": False, "same_machine": False, "admin": True, "gateway_url": "https://gw.example"}
REMOTE_USER = {"local": False, "same_machine": False, "admin": False, "gateway_url": "https://gw.example"}


class _Offline:
    def __call__(self, req, timeout=None):
        import urllib.error

        raise urllib.error.URLError("offline")


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------


def _policy(value: bool, source: str) -> dict:
    return {"value": value, "source": source, "bind_host": "0.0.0.0", "loopback_bind": False}


def test_default_policy_lets_a_remote_admin_update() -> None:
    out = allow_app_update_for_caller(_policy(False, "default"), caller_on_this_machine=False, admin=True)
    assert out["value"] is True and out["source"] == "default_admin_update"


def test_default_policy_still_refuses_a_remote_non_admin() -> None:
    out = allow_app_update_for_caller(_policy(False, "default"), caller_on_this_machine=False, admin=False)
    assert out["value"] is False and out["source"] == "default"


def test_a_stored_off_stops_admin_updates_too() -> None:
    out = allow_app_update_for_caller(_policy(False, "stored"), caller_on_this_machine=False, admin=True)
    assert out["value"] is False and out["source"] == "stored"
    out = allow_app_update_for_caller(_policy(False, "stored"), caller_on_this_machine=True, admin=True)
    assert out["value"] is False


def test_whatever_installs_allow_updates_allow() -> None:
    assert allow_app_update_for_caller(_policy(True, "stored"), caller_on_this_machine=False, admin=False)["value"] is True
    out = allow_app_update_for_caller(_policy(False, "default"), caller_on_this_machine=True, admin=False)
    assert out["value"] is True and out["source"] == "default_same_machine"


# ---------------------------------------------------------------------------
# The manager
# ---------------------------------------------------------------------------


@pytest.fixture()
def world(tmp_path: Path):
    rule = {"install": False, "stored_off": False}

    def install_allowed(*, same_machine: bool = False) -> bool:
        return rule["install"]

    def update_allowed(*, same_machine: bool = False, admin: bool = False) -> bool:
        policy = _policy(False, "stored" if rule["stored_off"] else "default")
        return bool(allow_app_update_for_caller(policy, caller_on_this_machine=same_machine, admin=admin)["value"])

    m = am.AppsManager(tmp_path / "runtime", urlopen=_Offline(), install_allowed=install_allowed, update_allowed=update_allowed)
    installed = {"code": "0.16.4"}
    m.installed_version = lambda app_id: installed.get(app_id)  # type: ignore[method-assign]
    return m, rule, installed


def test_update_allowed_for_a_remote_admin_only(world) -> None:
    m, rule, _ = world
    assert m.install_allowed(same_machine=False) is False
    assert m.update_allowed(same_machine=False, admin=True) is True
    assert m.update_allowed(same_machine=False, admin=False) is False
    rule["stored_off"] = True
    assert m.update_allowed(same_machine=False, admin=True) is False


def test_a_manager_without_an_update_rule_keeps_the_install_rule(tmp_path: Path) -> None:
    m = am.AppsManager(tmp_path / "runtime", urlopen=_Offline(), install_allowed=lambda: False)
    assert m.update_allowed(same_machine=False, admin=True) is False


def test_the_card_offers_update_to_a_remote_admin(world) -> None:
    m, _rule, _ = world
    spec = am.spec_for("code")
    row = m.app_row(spec, latest="0.16.6", caller=REMOTE_ADMIN)
    assert row["update_available"] is True and "update" in row["actions"]
    row = m.app_row(spec, latest="0.16.6", caller=REMOTE_USER)
    assert "update" not in row["actions"]


def test_the_card_offers_no_update_after_a_stored_off(world) -> None:
    m, rule, _ = world
    rule["stored_off"] = True
    row = m.app_row(am.spec_for("code"), latest="0.16.6", caller=REMOTE_ADMIN)
    assert "update" not in row["actions"]


def test_a_remote_admin_update_job_passes_the_policy(world) -> None:
    m, _rule, _ = world
    job, created = m.start_install("code", update=True, admin=True, run_inline=True, same_machine=False)
    d = job.to_dict()
    assert created and job.admin_update is True
    # Offline here: the job gets past the policy (in the route and in the job) and fails on npm.
    assert "turned off" not in str(d.get("error") or "") + str(d.get("message") or ""), d


def test_a_remote_admin_cannot_fresh_install_by_calling_it_an_update(world) -> None:
    m, _rule, installed = world
    installed.clear()
    with pytest.raises(am.InstallsNotAllowed):
        m.start_install("code", update=True, admin=True, run_inline=True, same_machine=False)


def test_a_remote_non_admin_or_a_stored_off_is_refused(world) -> None:
    m, rule, _ = world
    with pytest.raises(am.InstallsNotAllowed):
        m.start_install("code", update=True, admin=False, run_inline=True, same_machine=False)
    rule["stored_off"] = True
    with pytest.raises(am.InstallsNotAllowed):
        m.start_install("code", update=True, admin=True, run_inline=True, same_machine=False)


def test_a_remote_admin_update_only_moves_forward(world) -> None:
    m, _rule, _ = world
    for older_or_same in ("0.1.0", "0.16.4"):
        with pytest.raises(am.InstallsNotAllowed):
            m.start_install("code", update=True, admin=True, version=older_or_same, run_inline=True, same_machine=False)
    job, _created = m.start_install("code", update=True, admin=True, version="0.16.6", run_inline=True, same_machine=False)
    assert job.admin_update is True


def test_an_app_uninstalled_after_the_update_was_queued_is_not_reinstalled(world, monkeypatch: pytest.MonkeyPatch) -> None:
    m, _rule, installed = world
    real = m.start_install
    job, _ = real("code", update=True, admin=True, run_inline=False, same_machine=False)
    installed.clear()
    with pytest.raises(am.InstallsNotAllowed):
        m._install_app(job, am.spec_for("code"), None, am._Phase(job, 0.0, 100.0))
