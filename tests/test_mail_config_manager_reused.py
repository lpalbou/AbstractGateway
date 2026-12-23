"""One AbstractCore ConfigurationManager per mailbox config file, reused until the file changes.

Found by a thread dump of a stalled office (2026-12-23): every automation creation (`routes/automations.py`
`_guarded_input_data` -> `mail/accounts.py` `self_address` -> the account store's settings) and every mail tick
(`mail/worker.py` -> `email_usable`) built a fresh `ConfigurationManager(apply_env=False)`, and each one seeds and judges
the recommended capability defaults (`route_engine_missing` per route). A room of 3-4 seats paid it per seat, past
30 s. The gateway's account store now keeps the manager it built, keyed by the config file's path and its
modification time and size, and builds a new one when the file changes or after its own write.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


@pytest.fixture()
def counted_managers(monkeypatch: pytest.MonkeyPatch):
    """Every ConfigurationManager built from here on is counted (the account store imports the class when it builds
    one, so the module attribute is what it gets)."""
    import abstractcore.config.manager as manager_mod

    from abstractgateway.mail import accounts

    built: list = []
    real = manager_mod.ConfigurationManager

    class Counted(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            built.append(kwargs.get("config_file") or (args[1] if len(args) > 1 else None))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(manager_mod, "ConfigurationManager", Counted)
    reset = getattr(accounts, "_reset_config_manager_cache_for_tests", None)
    if reset is not None:
        reset()
    yield built
    if reset is not None:
        reset()


@pytest.fixture()
def plane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from abstractgateway.mail import accounts
    from abstractgateway.mail.accounts import EmailPlane

    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(accounts, "registered_address", lambda _plane: "")
    monkeypatch.setattr(accounts, "admin_email_enabled", lambda _plane: True)
    return EmailPlane("default", "alice", "default", tmp_path / "mailplane", True)


def test_two_automation_creations_and_a_mail_tick_build_one_manager(plane, counted_managers) -> None:
    from abstractgateway.mail.accounts import email_usable, self_address

    assert self_address(plane) == ""  # the first creation's "self" (no account connected)
    assert self_address(plane) == ""  # the second creation's
    assert email_usable(plane) is False  # a mail tick
    assert len(counted_managers) == 1, f"one manager for one unchanged config file, built {len(counted_managers)}"


def test_a_changed_config_file_builds_a_new_manager(plane, counted_managers) -> None:
    from abstractgateway.mail.accounts import account_store, self_address

    self_address(plane)
    cfg = Path(account_store(plane).config_file)
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"email": {"registered_address": "me@example.org"}}), encoding="utf-8")
    st = cfg.stat()
    os.utime(cfg, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))  # a later time, whatever the clock's grain
    self_address(plane)
    assert len(counted_managers) == 2
    self_address(plane)
    assert len(counted_managers) == 2


def test_the_stores_own_write_is_read_back_at_once(plane, counted_managers) -> None:
    from abstractgateway.mail.accounts import account_store

    store = account_store(plane)
    before = store.settings().registered_address
    store.set_registered_address("me@example.org")
    assert account_store(plane).settings().registered_address == "me@example.org" != before
