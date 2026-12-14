"""`GatewayPlane.run_live_text` (contract abstractoffice `untracked/contracts/gateway-seam.md`): the text a model call of
an office run is writing now, from the gateway's in-memory live stream only, for runs of the office's automations only."""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.basic

pytest.importorskip("abstractmemory")


def test_the_tail_of_the_open_call_then_ended(monkeypatch, tmp_path: Path):
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env

    from abstractgateway import seam_api
    from abstractgateway.live_deltas import get_hub, scope_key
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service
    from abstractruntime.core.models import RunState

    gateway_env(monkeypatch, tmp_path)
    from abstractgateway.app import app

    with TestClient(app):
        svc = get_gateway_service()
        store = svc.host.run_store
        root = RunState.new(workflow_id="occurrence", entry_node="n", vars={})
        root.run_id = "occ-1"
        store.save(root)
        agent = RunState.new(workflow_id="agent", entry_node="n", vars={}, parent_run_id="occ-1")
        agent.run_id = "agent-1"
        store.save(agent)
        other = RunState.new(workflow_id="x", entry_node="n", vars={})
        other.run_id = "not-office"
        store.save(other)
        office = {"occ-1", "agent-1"}

        def require(self, rid):
            if rid not in office:
                raise seam_api.SeamError(404, "run_not_found", "x")

        monkeypatch.setattr(seam_api.GatewayPlane, "_require_office_run", require)
        plane = seam_api.plane_for_service(svc, local_admin_principal())
        scope, hub = scope_key(svc.host.data_dir), get_hub()
        chain = ("agent-1", "occ-1")

        def delta(seq, text, channel="content", call="c1", kind="llm.delta"):
            ev = {"kind": kind, "run_id": "agent-1", "parent_run_id": "occ-1", "node_id": "n", "call_id": call, "seq": seq}
            ev.update({"text": text, "channel": channel} if kind == "llm.delta" else {"reason": "completed"})
            hub.publish(scope, ev, chain)

        assert plane.run_live_text("occ-1") == {"call_id": None, "run_id": None, "channel": None, "text_tail": "", "ended": True}
        delta(0, "thinking...", channel="reasoning")
        delta(1, "Hello ")
        delta(2, "world, the sum is 6")
        got = plane.run_live_text("occ-1", max_chars=12)
        assert got == {"call_id": "c1", "run_id": "agent-1", "channel": "content", "text_tail": "the sum is 6", "ended": False}
        assert plane.run_live_text("agent-1")["text_tail"].endswith("the sum is 6"), "the run itself, not only its parent"
        delta(3, "", kind="llm.delta_end")
        assert plane.run_live_text("occ-1")["ended"] is True, "the call ended: its text is the run's record now"
        with pytest.raises(seam_api.SeamError) as e:
            plane.run_live_text("not-office")
        assert e.value.status == 404
        for bad in (0, 4001, "x"):
            with pytest.raises(seam_api.SeamError):
                plane.run_live_text("occ-1", max_chars=bad)


def test_run_limits_reads_how_full_each_model_calling_run_is(monkeypatch, tmp_path: Path):
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service
    from abstractruntime.core.models import RunState, StepRecord, StepStatus

    gateway_env(monkeypatch, tmp_path)
    from abstractgateway.app import app

    with TestClient(app):
        svc = get_gateway_service()
        store, ledger = svc.host.run_store, svc.host.ledger_store
        root = RunState.new(workflow_id="occurrence", entry_node="n", vars={})
        root.run_id = "occ-2"
        store.save(root)
        agent = RunState.new(workflow_id="agent", entry_node="n", parent_run_id="occ-2",
                             vars={"_limits": {"estimated_tokens_used": 96000, "current_iteration": 7, "max_iterations": 25}})
        agent.run_id = "agent-2"
        store.save(agent)
        unknown = RunState.new(workflow_id="agent", entry_node="n", parent_run_id="occ-2",
                               vars={"_limits": {"estimated_tokens_used": 3000, "max_input_tokens": 12000}})
        unknown.run_id = "agent-3"
        store.save(unknown)
        for rid, model in (("agent-2", "gpt-4o"), ("agent-3", "a-model-nobody-knows")):
            ledger.append(StepRecord(run_id=rid, step_id=f"{rid}-1", node_id="llm", status=StepStatus.COMPLETED,
                                     effect={"type": "llm_call", "payload": {"provider": "openai", "model": model}}))
        monkeypatch.setattr(seam_api.GatewayPlane, "_require_office_run",
                            lambda self, rid: None if rid.startswith(("occ-", "agent-")) else (_ for _ in ()).throw(seam_api.SeamError(404, "run_not_found", "x")))
        plane = seam_api.plane_for_service(svc, local_admin_principal())
        rows = {r["run_id"]: r for r in plane.run_limits("occ-2")["runs"]}
        assert set(rows) == {"agent-2", "agent-3"}, "the occurrence itself made no model call and counts nothing"
        a = rows["agent-2"]
        assert (a["model"], a["estimated_used"], a["context_window"], a["context_pct"]) == ("gpt-4o", 96000, 128000, 0.75), a
        assert (a["current_iteration"], a["max_iterations"], a["budget_pct"]) == (7, 25, None)
        u = rows["agent-3"]
        assert u["context_window"] is None and u["context_pct"] is None, "a model the registry does not know: no guessed window"
        assert u["budget_pct"] == 0.25
        with pytest.raises(seam_api.SeamError):
            plane.run_limits("not-office")
