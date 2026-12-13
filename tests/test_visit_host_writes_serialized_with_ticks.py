"""The gateway's writes into a RUNNING visit never land inside one of its ticks (AbstractRuntime 0.27.0's seal).

The runtime seals a run's permission-bearing values around every node step and fails the run by name when they change
inside a step. The gateway writes three of them into a visit that may be running: a participant's join re-signs the
entity stamp (`EntityVisitHost.join`), the session's tool policy is replaced (`PUT /entities/{name}/visit/{id}/tool-policy`),
and the policy's last decision is recorded (`entity_session_tools`). Every one of those writes, and every tick of a
visit (`EntityVisitHost._drive`, `_resume`), is made under the home's one writer lease (`_acquire_lease`), so a write
waits for the tick in progress to end. This test holds the lease as a tick does and shows the writer's acquisition
waits until it is released.
"""

from __future__ import annotations

import inspect
import threading
import time
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.basic


def test_a_writer_waits_for_the_tick_holding_the_homes_lease(tmp_path: Path) -> None:
    from abstractruntime.storage.lease import acquire_directory_lease

    from abstractgateway.entity_visits import EntityVisitHost

    host = EntityVisitHost.__new__(EntityVisitHost)
    host._no_wait = threading.local()
    er = types.SimpleNamespace(home=types.SimpleNamespace(home_dir=str(tmp_path)))

    tick = acquire_directory_lease(tmp_path, holder="visit-host")  # a tick in progress holds it
    acquired = {}

    def writer() -> None:
        lease = host._acquire_lease(er)
        acquired["at"] = time.monotonic()
        lease.release()

    thread = threading.Thread(target=writer)
    thread.start()
    time.sleep(1.2)
    assert "at" not in acquired, "the writer must not get in while the tick holds the lease"
    released_at = time.monotonic()
    tick.release()
    thread.join(timeout=10)
    assert acquired.get("at", 0) >= released_at, "the writer got the lease only after the tick released it"


def test_every_writer_of_a_running_visit_and_every_tick_take_the_lease() -> None:
    from abstractgateway import entity_session_tools, entity_visits
    from abstractgateway.routes import session_tools

    host = entity_visits.EntityVisitHost
    for fn in (host._drive, host._resume, host.join_participant):
        assert "self._acquire_lease(er)" in inspect.getsource(fn), fn.__name__
    assert "host._acquire_lease(er)" in inspect.getsource(session_tools.set_entity_session_tool_policy)
    assert "_acquire_lease(er)" in inspect.getsource(entity_session_tools)
