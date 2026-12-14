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
