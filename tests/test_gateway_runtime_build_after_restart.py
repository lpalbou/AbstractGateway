"""Building a person's runtime after a restart (owner report 2026-11-29: "the tab accounts is very slow to load",
and every first screen that needs the person's runtime waited seconds after a restart).

Measured on a scratch gateway (nine runtimes, 26,000 runs in the admin's, the checkout's workflow folder: 283
bundle files, 477 flows): each runtime took 1.0 to 1.7 s to build, one after the other, for two reasons.

1. Every runtime compiled every workflow version in the workflow folder again (`_compile_workflows`: about 0.5 s
   of CPU each). A compiled workflow cannot be shared between runtimes (the compiler keeps per-run state on it),
   but whether a bundle FILE compiles, and each flow's workflow id and entry node, is the same for every runtime
   of one process. Now the first runtime that meets a file compiles it; every other one registers
   `_DeferredWorkflowSpec` objects and compiles a workflow's node handlers, for itself alone, the first time
   something needs them.
2. Each build ran one to five full garbage collections over everything built before it (0.3 to 0.6 s, growing
   with every runtime and every stored run). `serve --gc-tuning on` raised the thresholds only once the boot was
   done; it now raises them when the boot starts.
"""

from __future__ import annotations

import gc
import json
import os
import zipfile
from pathlib import Path
from typing import Any, Dict, List

import pytest

pytestmark = pytest.mark.basic


def _flow(flow_id: str) -> Dict[str, Any]:
    return {
        "id": flow_id,
        "name": flow_id,
        "entryNode": "start",
        "nodes": [
            {"id": "start", "type": "on_flow_start", "data": {"outputs": [{"id": "exec-out", "label": "", "type": "execution"}]}},
            {"id": "end", "type": "on_flow_end", "data": {"inputs": [{"id": "exec-in", "label": "", "type": "execution"}]}},
        ],
        "edges": [{"id": "e", "source": "start", "sourceHandle": "exec-out", "target": "end", "targetHandle": "exec-in"}],
    }


def _write_bundle(dir_: Path, *, bundle_id: str, version: str, flows: List[Dict[str, Any]]) -> Path:
    dir_.mkdir(parents=True, exist_ok=True)
    ids = [str(f["id"]) for f in flows]
    manifest = {
        "bundle_format_version": "1", "bundle_id": bundle_id, "bundle_version": version,
        "created_at": "2026-11-29T00:00:00+00:00",
        "entrypoints": [{"flow_id": ids[0], "name": ids[0], "description": "", "interfaces": []}],
        "default_entrypoint": ids[0],
        "flows": {fid: f"flows/{fid}.json" for fid in ids}, "artifacts": {}, "assets": {}, "metadata": {},
    }
    path = dir_ / f"{bundle_id}@{version}.flow"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        for f in flows:
            zf.writestr(f"flows/{f['id']}.json", json.dumps(f))
    return path


def _host(bundles: Path, data: Path):
    from abstractruntime.storage.artifacts import InMemoryArtifactStore
    from abstractruntime.storage.in_memory import InMemoryLedgerStore, InMemoryRunStore

    from abstractgateway.hosts.bundle_host import WorkflowBundleGatewayHost

    return WorkflowBundleGatewayHost.load_from_dir(
        bundles_dir=bundles, data_dir=data,
        run_store=InMemoryRunStore(), ledger_store=InMemoryLedgerStore(), artifact_store=InMemoryArtifactStore(),
    )


@pytest.fixture()
def compiles(monkeypatch: pytest.MonkeyPatch):
    """Every real compile of a bundle flow, by workflow id (the packaged controller and email workflows that every
    host also compiles are not bundle files and are left out)."""
    from abstractgateway.hosts import bundle_host

    seen: List[str] = []
    real = bundle_host.compile_visualflow

    def counted(raw: Any):
        seen.append(str(raw.get("id")))
        return real(raw)

    monkeypatch.setattr(bundle_host, "compile_visualflow", counted)
    return seen


def _bundle_ids(host: Any) -> List[str]:
    return sorted(w for w in host.specs if w.startswith(("alpha@", "beta@")))


def test_a_second_runtime_does_not_compile_the_bundle_files_again(tmp_path: Path, compiles: List[str]) -> None:
    from abstractgateway.hosts.bundle_host import _DeferredWorkflowSpec

    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root"), _flow("helper")])
    _write_bundle(flows, bundle_id="beta", version="0.0.1", flows=[_flow("root")])

    first = _host(flows, tmp_path / "admin")
    ids = _bundle_ids(first)
    assert ids == ["alpha@0.0.1:helper", "alpha@0.0.1:root", "beta@0.0.1:root"]
    assert sorted(compiles) == ids, "the first runtime compiles every flow of every bundle file"
    assert not any(isinstance(first.specs[w], _DeferredWorkflowSpec) for w in ids)

    del compiles[:]
    second = _host(flows, tmp_path / "laurent")
    assert compiles == [], "the same files, the same process: nothing is compiled for the second runtime"
    assert _bundle_ids(second) == ids
    for w in ids:
        spec = second.specs[w]
        assert isinstance(spec, _DeferredWorkflowSpec) and spec.compiled is False
        assert spec is second.workflow_registry.get(w), "one object in `specs` and in the registry, as before"
        assert spec is not first.specs[w], "never the other runtime's object"
        assert (spec.workflow_id, spec.entry_node) == (first.specs[w].workflow_id, first.specs[w].entry_node)

    # First use: that one workflow is compiled, for this runtime alone, once.
    used = second.specs["alpha@0.0.1:root"]
    handler = used.get_node(used.entry_node)
    assert compiles == ["alpha@0.0.1:root"] and used.compiled is True
    assert used.get_node(used.entry_node) is handler and compiles == ["alpha@0.0.1:root"]
    assert handler is not first.specs["alpha@0.0.1:root"].get_node("start"), "node handlers are never shared between runtimes"
    assert second.specs["beta@0.0.1:root"].compiled is False

    # Comparing or printing a deferred workflow never compiles it (a log line must not).
    idle = second.specs["beta@0.0.1:root"]
    assert idle == idle and idle != first.specs["beta@0.0.1:root"] and idle != second.specs["alpha@0.0.1:helper"]
    assert repr(idle) == "_DeferredWorkflowSpec(workflow_id='beta@0.0.1:root', entry_node='start', compiled=False)"
    assert idle.compiled is False and compiles == ["alpha@0.0.1:root"]


def test_a_deferred_workflow_copies_replaces_and_hashes_like_a_compiled_one(tmp_path: Path, compiles: List[str]) -> None:
    import copy
    import dataclasses

    from abstractgateway.hosts.bundle_host import _DeferredWorkflowSpec

    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    first = _host(flows, tmp_path / "admin")
    second = _host(flows, tmp_path / "laurent")
    plain, deferred = first.specs["alpha@0.0.1:root"], second.specs["alpha@0.0.1:root"]
    assert isinstance(deferred, _DeferredWorkflowSpec) and not isinstance(plain, _DeferredWorkflowSpec)
    del compiles[:]

    # A deep copy is an independent spec of the same workflow (still not compiled).
    twin = copy.deepcopy(deferred)
    assert isinstance(twin, _DeferredWorkflowSpec) and twin is not deferred and twin._raw is not deferred._raw
    assert (twin.workflow_id, twin.entry_node, twin.compiled) == (deferred.workflow_id, deferred.entry_node, False)
    assert sorted(twin.nodes) == sorted(plain.nodes) and deferred.compiled is False

    # `dataclasses.replace` reads the three fields (which compiles, as a compiled spec already is) and keeps the nodes.
    for spec in (plain, deferred):
        renamed = dataclasses.replace(spec, workflow_id="alpha@0.0.1:renamed")
        assert (renamed.workflow_id, renamed.entry_node) == ("alpha@0.0.1:renamed", spec.entry_node)
        assert renamed.nodes == spec.nodes and renamed.get_node("start") is spec.get_node("start")
    assert copy.deepcopy(deferred).compiled is True, "a compiled one is copied compiled"

    # Neither is hashable (a WorkflowSpec holds a dict).
    for spec in (plain, deferred):
        with pytest.raises(TypeError, match="unhashable"):
            hash(spec)


def test_a_run_on_a_deferred_workflow_runs_to_its_end(tmp_path: Path, compiles: List[str]) -> None:
    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    _host(flows, tmp_path / "admin")
    del compiles[:]
    host = _host(flows, tmp_path / "laurent")
    assert compiles == []

    run_id = host.start_run(flow_id="root", bundle_id="alpha@0.0.1", input_data={}, session_id="s1")
    for _ in range(10):
        runtime, spec = host.runtime_and_workflow_for_run(run_id)
        state = runtime.tick(workflow=spec, run_id=run_id, max_steps=50)
        if str(getattr(state.status, "value", state.status)) in {"completed", "failed", "cancelled"}:
            break
    assert str(getattr(state.status, "value", state.status)) == "completed"
    assert compiles == ["alpha@0.0.1:root"]


def test_a_changed_file_and_a_full_rebuild_are_compiled_for_real(tmp_path: Path, compiles: List[str]) -> None:
    from abstractgateway.hosts.bundle_host import _DeferredWorkflowSpec

    flows = tmp_path / "flows"
    path = _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    _host(flows, tmp_path / "admin")
    del compiles[:]

    # The file changes (an overwritten version): its record no longer matches, so the next runtime compiles it.
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root"), _flow("extra")])
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    changed = _host(flows, tmp_path / "laurent")
    assert sorted(compiles) == ["alpha@0.0.1:extra", "alpha@0.0.1:root"]
    assert not isinstance(changed.specs["alpha@0.0.1:root"], _DeferredWorkflowSpec)

    # A full rebuild (`POST /bundles/reload {"full": true}`) compiles everything for real.
    del compiles[:]
    out = changed.reload_bundles_from_disk(full=True)
    assert out["reload"]["kind"] == "full_rebuild"
    assert sorted(compiles) == ["alpha@0.0.1:extra", "alpha@0.0.1:root"]
    assert not isinstance(changed.specs["alpha@0.0.1:root"], _DeferredWorkflowSpec)


def test_a_bundle_that_does_not_compile_is_tried_by_every_runtime(tmp_path: Path, compiles: List[str]) -> None:
    flows = tmp_path / "flows"
    broken = _flow("root")
    broken["nodes"].append({"id": "x", "type": "no_such_node_type", "data": {"nodeType": "no_such_node_type"}})
    broken["edges"] = [{"id": "e", "source": "start", "sourceHandle": "exec-out", "target": "x", "targetHandle": "exec-in"}]
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[broken])
    _write_bundle(flows, bundle_id="beta", version="0.0.1", flows=[_flow("root")])

    first = _host(flows, tmp_path / "admin")
    assert "alpha" in first.skipped_bundles and "alpha@0.0.1:root" not in first.specs
    del compiles[:]
    second = _host(flows, tmp_path / "laurent")
    assert compiles == ["alpha@0.0.1:root"], "only a compile that succeeded is recorded: the failed one is tried again"
    assert second.skipped_bundles == first.skipped_bundles
    assert "beta@0.0.1:root" in second.specs


def test_a_deferred_workflow_that_no_longer_compiles_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractruntime.workflow_bundle import WorkflowBundleError

    from abstractgateway.hosts import bundle_host

    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    _host(flows, tmp_path / "admin")
    second = _host(flows, tmp_path / "laurent")

    def refuse(_raw: Any):
        raise ValueError("unknown node type")

    monkeypatch.setattr(bundle_host, "compile_visualflow", refuse)
    with pytest.raises(WorkflowBundleError, match="alpha@0.0.1:root.*fails to compile now: unknown node type"):
        second.specs["alpha@0.0.1:root"].get_node("start")


# ---------------------------------------------------------------- garbage collections during the boot


@pytest.fixture()
def gc_state():
    from abstractgateway import service

    thresholds, choice, before = gc.get_threshold(), service._gc_tuning_on, service._gc_thresholds_before_boot
    yield service
    gc.set_threshold(*thresholds)
    service._gc_tuning_on = choice
    service._gc_thresholds_before_boot = before


def _boot_and_read_thresholds(service: Any, monkeypatch: pytest.MonkeyPatch) -> tuple:
    """Run `begin_gateway_boot` with a boot that only records the thresholds in force while it builds."""
    seen: List[tuple] = []
    monkeypatch.setattr(service, "start_gateway_runner", lambda: seen.append(tuple(gc.get_threshold())))
    monkeypatch.setattr(service, "_apply_gc_tuning_after_boot", lambda: None)
    monkeypatch.setattr(service, "_boot_state", "idle")
    service.begin_gateway_boot()
    assert service.wait_for_gateway_boot(30.0) == "ready"
    return seen[0]


def test_serve_raises_the_thresholds_before_the_boot_builds_anything(gc_state, monkeypatch: pytest.MonkeyPatch) -> None:
    service = gc_state
    gc.set_threshold(700, 10, 10)
    service.set_gc_tuning(True, source="test")
    assert _boot_and_read_thresholds(service, monkeypatch) == service.GC_TUNED_THRESHOLDS
    # The line printed once the boot is done still names Python's own thresholds as "before".
    monkeypatch.setattr(gc, "freeze", lambda: None)
    out = service.apply_gc_tuning()
    assert out["thresholds_before"] == (700, 10, 10) and "700/10/10 -> " in out["line"]


@pytest.mark.parametrize("choice", [False, None])
def test_gc_tuning_off_or_not_serve_leaves_the_thresholds_alone(gc_state, monkeypatch: pytest.MonkeyPatch, choice) -> None:
    service = gc_state
    gc.set_threshold(700, 10, 10)
    monkeypatch.setattr(service, "_gc_tuning_on", choice)
    assert _boot_and_read_thresholds(service, monkeypatch) == (700, 10, 10)
    assert gc.get_threshold() == (700, 10, 10)
