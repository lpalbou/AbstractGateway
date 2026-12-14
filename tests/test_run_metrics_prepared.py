"""The conversation list's counts are read, never recounted (operator 2026-12-14: a first load after an update
took over 15 s; "you clearly didn't prepare the data so that the first load would be fast").

`GET /runs?include_metrics=true` totals each listed turn and every run below it. On the file store this used to
load each sub-run's whole state file (only to learn its id) and parse each sub-run's whole ledger, with a memo
kept in memory only: redone after every restart, and on every listing for a conversation still open. Now the
sub-runs are named by the run store's children index and each ledger's counters are kept beside it; the
gateway's boot brings them up to date.

Mutants this file kills (each checked by hand when it was written):
- `subtree_metrics` asks `list_children` on a store that has `child_run_ids` -> the no-load case fails;
- the counters are not kept across a restart -> the restart case fails;
- the boot does not prepare the counters -> the boot case fails.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, List

import pytest

from abstractruntime.core.models import RunState, RunStatus, StepRecord, StepStatus

from abstractgateway import run_metrics
from abstractgateway import stores as gateway_stores
from abstractgateway.stores import build_file_stores, prepare_ledger_metrics, warm_json_run_store_in_background

pytestmark = pytest.mark.basic


def _run(run_id: str, parent: str | None = None) -> RunState:
    return RunState(run_id=run_id, workflow_id="wf", status=RunStatus.COMPLETED, current_node="n", vars={}, parent_run_id=parent)


def _tools(run_id: str, n: int) -> StepRecord:
    return StepRecord(run_id=run_id, step_id=f"t{n}", node_id="n", status=StepStatus.COMPLETED,
                      effect={"type": "tool_calls", "payload": {"tool_calls": [{"name": "x"}] * n}}, result={})


def _seed(base: Path):
    stores = build_file_stores(base_dir=base)
    for run in (_run("root"), _run("child", "root"), _run("grandchild", "child"), _run("other")):
        stores.run_store.save(run)
    stores.ledger_store.append(_tools("root", 1))
    stores.ledger_store.append(_tools("child", 2))
    stores.ledger_store.append(_tools("grandchild", 4))
    stores.ledger_store.append(_tools("other", 8))
    return stores


def _spoil_ledgers(base: Path) -> None:
    """Same-length ledgers that would count nothing if they were parsed again."""
    for p in base.glob("ledger_*.jsonl"):
        data = p.read_bytes()
        changed = data.replace(b'"completed"', b'"cancelled"')
        assert len(changed) == len(data) and changed != data
        p.write_bytes(changed)


def test_the_subtree_is_counted_without_loading_a_run_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(tmp_path)
    stores = build_file_stores(base_dir=tmp_path)  # a fresh process

    def _no_load(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a run file was loaded to count a conversation")

    monkeypatch.setattr(type(stores.run_store.inner), "load", _no_load)
    monkeypatch.setattr(type(stores.run_store), "load", _no_load)
    totals = run_metrics.subtree_metrics(stores.run_store, stores.ledger_store, "root")
    assert totals == {"steps": 3, "llm_calls": 0, "tool_calls": 7, "tokens_total": 0}


def test_a_store_that_only_lists_children_is_still_counted(tmp_path: Path) -> None:
    stores = _seed(tmp_path)

    class OnlyListsChildren:
        def list_children(self, *, parent_run_id: str, status: Any = None) -> List[RunState]:
            return stores.run_store.list_children(parent_run_id=parent_run_id)

    assert run_metrics.subtree_metrics(OnlyListsChildren(), stores.ledger_store, "root")["tool_calls"] == 7


def test_after_a_restart_the_counts_are_read_not_recounted(tmp_path: Path) -> None:
    stores = _seed(tmp_path)
    run_metrics.clear_cache()
    items = [{"run_id": "root", "status": "completed", "updated_at": "t"}]
    run_metrics.attach_turn_metrics(items, stores.run_store, stores.ledger_store)
    assert items[0]["tool_calls"] == 7
    _spoil_ledgers(tmp_path)
    run_metrics.clear_cache()  # the gateway's own memo is gone with the process
    again = build_file_stores(base_dir=tmp_path)
    items = [{"run_id": "root", "status": "running", "updated_at": "t"}]  # an open conversation is asked every time
    run_metrics.attach_turn_metrics(items, again.run_store, again.ledger_store)
    assert items[0]["tool_calls"] == 7 and items[0]["steps"] == 3


def test_the_boot_prepares_every_ledgers_counters_in_a_process_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Measured 2026-12-14: counted on a thread of the gateway's process, the first page load after the
    upgrade took 24 s instead of 1.7 s (the interpreter lock); the child process costs it nothing."""
    _seed(tmp_path)
    assert not list(tmp_path.glob("*.met"))
    stores = build_file_stores(base_dir=tmp_path)
    gateway_stores.allow_ledger_metrics_preparation()
    env_path = os.pathsep.join(p for p in sys.path if p)  # the child imports abstractruntime as this process does
    monkeypatch.setenv("PYTHONPATH", env_path)
    assert prepare_ledger_metrics(stores) == 4
    assert sorted(p.name for p in tmp_path.glob("*.met")) == [f"ledger_{name}.met" for name in ("child", "grandchild", "other", "root")]
    assert json.loads((tmp_path / "ledger_other.met").read_text())["counts"]["tool_calls"] == 8
    _spoil_ledgers(tmp_path)  # prepared: the first list reads no ledger
    assert run_metrics.subtree_metrics(stores.run_store, stores.ledger_store, "root")["tool_calls"] == 7


def test_the_preparation_follows_the_index_warm_on_a_thread_the_boot_does_not_wait_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 2026-12-14: on its first run after an upgrade it parses every ledger there is; another account's
    runner waits for the index warms (`run_store_warms_in_progress`), never for this."""
    import threading

    _seed(tmp_path)
    stores = build_file_stores(base_dir=tmp_path)
    gateway_stores.allow_ledger_metrics_preparation()
    release, entered = threading.Event(), threading.Event()
    real = gateway_stores.prepare_ledger_metrics

    def held(given: Any) -> int:
        entered.set()
        assert release.wait(10)
        return real(given)

    monkeypatch.setattr(gateway_stores, "prepare_ledger_metrics", held)
    warm = warm_json_run_store_in_background(stores)
    warm.join(10)
    assert entered.wait(10)
    assert not warm.is_alive() and gateway_stores.run_store_warms_in_progress() == 0  # the boot goes on
    assert not list(tmp_path.glob("*.met"))
    release.set()
    thread = next(t for t in threading.enumerate() if t.name == "ledger-counters")
    thread.join(10)
    assert len(list(tmp_path.glob("*.met"))) == 4


def test_a_child_that_cannot_run_is_a_warning_not_a_failure(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    _seed(tmp_path)
    stores = build_file_stores(base_dir=tmp_path)
    gateway_stores.allow_ledger_metrics_preparation()
    with caplog.at_level("WARNING", logger="abstractgateway.stores"):
        assert prepare_ledger_metrics(stores, python=str(tmp_path / "no-such-python")) == 0
    assert "listings count what they show" in caplog.text
    assert not list(tmp_path.glob("*.met"))


def test_a_sqlite_store_has_nothing_to_prepare(tmp_path: Path) -> None:
    from abstractgateway.stores import build_sqlite_stores

    stores = build_sqlite_stores(base_dir=tmp_path)
    gateway_stores.allow_ledger_metrics_preparation()
    assert prepare_ledger_metrics(stores, python=str(tmp_path / "never-started")) == 0


def test_a_shutdown_ends_the_preparation(tmp_path: Path) -> None:
    _seed(tmp_path)
    stores = build_file_stores(base_dir=tmp_path)
    gateway_stores.stop_ledger_metrics_preparation()
    try:
        assert prepare_ledger_metrics(stores) == 0
        assert not list(tmp_path.glob("*.met"))
    finally:
        gateway_stores.allow_ledger_metrics_preparation()
