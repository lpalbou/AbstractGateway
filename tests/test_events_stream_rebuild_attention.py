"""The boot repair of attention events reads only what is above each automation's floor
(2026-12-12: every runner start read every automation's whole controller ledger, about 2 s for
120 automations of 150 occurrences, while the first page load waited). The controller's own
`attention_seq` says whether anything is above the floor; only that tail is read."""

from __future__ import annotations

from pathlib import Path
from typing import Any, List

import pytest

from abstractgateway.events_stream import UserEventStream, rebuild_attention


def _stores(tmp_path: Path):
    from abstractruntime.storage.json_files import JsonFileRunStore, JsonlLedgerStore

    return JsonFileRunStore(tmp_path / "runs"), JsonlLedgerStore(tmp_path / "runs")


def _automation(rs, ls, n: int) -> str:
    from automations_fixtures import controller_run
    from abstractruntime.automations.ledger import _step_record

    ctl = controller_run(title="Watch", attention_seq=n)
    for i in range(1, n + 1):
        att = {"kind": "notify", "seq": i, "title": "t", "body": "b"}
        ls.append(_step_record(ctl, name="automation.completed", key=f"automation:completed:{ctl.run_id}:{i}",
                               payload={"run_id": f"r{i}", "index": i, "status": "completed", "attempts": 1, "attention": att},
                               node_id="n", at="2026-12-12T00:00:00+00:00"))
    rs.save(ctl)
    return str(ctl.run_id)


def _add(rs, ls, aid: str, seq: int) -> None:
    from abstractruntime.automations.ledger import _step_record

    ctl = rs.load(aid)
    att = {"kind": "notify", "seq": seq, "title": "t", "body": "b"}
    ls.append(_step_record(ctl, name="automation.completed", key=f"automation:completed:{aid}:{seq}",
                           payload={"run_id": f"r{seq}", "index": seq, "status": "completed", "attempts": 1, "attention": att},
                           node_id="n", at="2026-12-12T00:00:00+00:00"))
    ctl.vars["_runtime"]["automation"]["attention_seq"] = seq
    rs.save(ctl)


def test_the_boot_repair_reads_only_above_the_floor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractruntime.storage.json_files import JsonlLedgerStore

    rs, ls = _stores(tmp_path)
    ids = [_automation(rs, ls, 30) for _ in range(3)]
    stream = UserEventStream(tmp_path / "data", "default", "admin")
    stream.append("run.started", event_id="seed", data={"run_id": "x"})
    full: List[str] = []
    real = JsonlLedgerStore.list
    monkeypatch.setattr(JsonlLedgerStore, "list", lambda self, rid: (full.append(rid), real(self, rid))[1])

    assert rebuild_attention(stream, rs, ls) == {"automations": 3, "appended": 0}  # the baseline
    assert stream.state()["attention_floor"] == {aid: 30 for aid in ids}
    assert full == []  # no ledger read for a baseline
    assert rebuild_attention(stream, rs, ls) == {"automations": 3, "appended": 0}  # nothing above any floor
    assert full == []

    # A crash between two attention records and their events: exactly those are appended.
    _add(rs, ls, ids[1], 31)
    _add(rs, ls, ids[1], 32)
    assert rebuild_attention(stream, rs, ls) == {"automations": 3, "appended": 2}
    raised = [e["data"] for e in stream.read(after=0, limit=100) if e["type"] == "attention.raised"]
    assert [(d["automation_id"], d["seq"]) for d in raised] == [(ids[1], 31), (ids[1], 32)]
    assert full == []  # the tail only (read backwards), never the whole ledger
    assert rebuild_attention(stream, rs, ls)["appended"] == 0
