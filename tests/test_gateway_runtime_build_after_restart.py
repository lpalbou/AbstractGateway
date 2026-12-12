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
import time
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


# ---------------------------------------------------------------- compile verdicts kept across restarts
#
# The first runtime of a process compiled every bundle file again after each restart: measured on 280
# files (626 flows), 2.4 s of a 3.8 s build of the operator's runtime. The verdicts are kept on disk
# (`hosts/compile_verdicts.py`); a test simulates a new process by forgetting what is in memory.


def _restart() -> None:
    """What a new gateway process starts with: nothing compiled in memory, nothing loaded from disk."""
    from abstractgateway.hosts import bundle_host, compile_verdicts

    with bundle_host._compiled_here_lock:
        bundle_host._compiled_here.clear()
    compile_verdicts.reset_for_tests()


def test_after_a_restart_the_first_runtime_reuses_the_recorded_verdicts(tmp_path: Path, compiles: List[str]) -> None:
    from abstractgateway.hosts import compile_verdicts
    from abstractgateway.hosts.bundle_host import _DeferredWorkflowSpec

    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root"), _flow("helper")])
    _write_bundle(flows, bundle_id="beta", version="0.0.1", flows=[_flow("root")])
    before = _host(flows, tmp_path / "admin")
    ids = _bundle_ids(before)
    assert sorted(compiles) == ids
    assert compile_verdicts.store_path().is_file(), "the verdicts are written for the next process"

    _restart()
    del compiles[:]
    after = _host(flows, tmp_path / "admin")
    assert compiles == [], "unchanged files, same compiler: nothing compiled at the restart"
    assert _bundle_ids(after) == ids and after.skipped_bundles == before.skipped_bundles
    for w in ids:
        spec = after.specs[w]
        assert isinstance(spec, _DeferredWorkflowSpec) and spec.compiled is False
        assert (spec.workflow_id, spec.entry_node) == (before.specs[w].workflow_id, before.specs[w].entry_node)
    # First use compiles that workflow for real, as for a second runtime of one process.
    used = after.specs["alpha@0.0.1:root"]
    used.get_node(used.entry_node)
    assert compiles == ["alpha@0.0.1:root"]


def test_after_a_restart_a_changed_file_is_compiled_again(tmp_path: Path, compiles: List[str]) -> None:
    from abstractgateway.hosts.bundle_host import _DeferredWorkflowSpec

    flows = tmp_path / "flows"
    path = _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    _write_bundle(flows, bundle_id="beta", version="0.0.1", flows=[_flow("root")])
    _host(flows, tmp_path / "admin")

    # Overwritten while the gateway was stopped (same name, new content, new modification time).
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root"), _flow("extra")])
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    _restart()
    del compiles[:]
    host = _host(flows, tmp_path / "admin")
    assert sorted(compiles) == ["alpha@0.0.1:extra", "alpha@0.0.1:root"], "only the changed file is compiled"
    assert not isinstance(host.specs["alpha@0.0.1:root"], _DeferredWorkflowSpec)
    assert isinstance(host.specs["beta@0.0.1:root"], _DeferredWorkflowSpec)


def test_after_a_restart_with_another_compiler_everything_is_compiled_again(
    tmp_path: Path, compiles: List[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from abstractgateway.hosts import compile_verdicts

    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    _write_bundle(flows, bundle_id="beta", version="0.0.1", flows=[_flow("root")])
    _host(flows, tmp_path / "admin")

    # An update of AbstractRuntime's compiler (or of the gateway's bundle host): another fingerprint.
    _restart()
    monkeypatch.setattr(compile_verdicts, "compiler_fingerprint", lambda: "another-compiler")
    del compiles[:]
    _host(flows, tmp_path / "admin")
    assert sorted(compiles) == ["alpha@0.0.1:root", "beta@0.0.1:root"]

    # ...and the verdicts are recorded anew under that compiler.
    _restart()
    del compiles[:]
    _host(flows, tmp_path / "admin")
    assert compiles == []


def test_after_a_restart_a_bundle_that_did_not_compile_is_tried_again(tmp_path: Path, compiles: List[str]) -> None:
    flows = tmp_path / "flows"
    broken = _flow("root")
    broken["nodes"].append({"id": "x", "type": "no_such_node_type", "data": {"nodeType": "no_such_node_type"}})
    broken["edges"] = [{"id": "e", "source": "start", "sourceHandle": "exec-out", "target": "x", "targetHandle": "exec-in"}]
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[broken])
    first = _host(flows, tmp_path / "admin")
    assert "alpha" in first.skipped_bundles

    _restart()
    del compiles[:]
    again = _host(flows, tmp_path / "admin")
    assert compiles == ["alpha@0.0.1:root"], "a failure is never recorded: it is compiled, and skipped, again"
    assert again.skipped_bundles == first.skipped_bundles and "alpha@0.0.1:root" not in again.specs


def test_an_unreadable_verdict_file_is_ignored_and_rewritten(tmp_path: Path, compiles: List[str]) -> None:
    from abstractgateway.hosts import compile_verdicts

    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    _host(flows, tmp_path / "admin")
    store = compile_verdicts.store_path()
    store.write_text("{not json", encoding="utf-8")

    _restart()
    del compiles[:]
    _host(flows, tmp_path / "admin")
    assert compiles == ["alpha@0.0.1:root"]
    assert json.loads(store.read_text(encoding="utf-8"))["format"] == compile_verdicts.FORMAT

    # A removed bundle file leaves the record at the next write.
    for p in flows.glob("*.flow"):
        p.unlink()
    _write_bundle(flows, bundle_id="beta", version="0.0.1", flows=[_flow("root")])
    _restart()
    _host(flows, tmp_path / "admin")
    keys = list(json.loads(store.read_text(encoding="utf-8"))["entries"])
    assert len(keys) == 1 and "\x00beta\x000.0.1" in keys[0]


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


# ---------------------------------------------------------------- flow JSON read once while the boot warms runtimes


@pytest.fixture()
def shared_flows():
    from abstractgateway.hosts import bundle_host

    bundle_host.share_flow_json(True)
    yield bundle_host
    bundle_host.share_flow_json(False)


def _reads(monkeypatch: pytest.MonkeyPatch) -> List[str]:
    from abstractruntime.workflow_bundle import WorkflowBundle

    seen: List[str] = []
    real = WorkflowBundle.read_json

    def counted(self, rel):
        seen.append(str(rel))
        return real(self, rel)

    monkeypatch.setattr(WorkflowBundle, "read_json", counted)
    return seen


def test_while_the_boot_shares_them_a_later_runtime_reads_no_bundle_file(
    tmp_path: Path, shared_flows: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    flows = tmp_path / "flows"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root"), _flow("helper")])
    reads = _reads(monkeypatch)
    first = _host(flows, tmp_path / "admin")
    assert sorted(reads) == ["flows/helper.json", "flows/root.json"]
    del reads[:]
    second = _host(flows, tmp_path / "laurent")
    assert reads == [], "the second runtime gets the flows from the first one's copy"
    assert _bundle_ids(second) == _bundle_ids(first)
    third = _host(flows, tmp_path / "selka")
    assert reads == []
    for w in _bundle_ids(first):
        # Two later runtimes: the same flow, never the same objects.
        a, b = second.specs[w]._raw, third.specs[w]._raw
        assert a == b and a is not b and a["nodes"] is not b["nodes"] and a["nodes"][0]["data"] is not b["nodes"][0]["data"]

    # Not shared any more (the warm-up ended): read from the file, as before.
    shared_flows.share_flow_json(False)
    _host(flows, tmp_path / "fourth")
    assert sorted(reads) == ["flows/helper.json", "flows/root.json"]


def test_a_shared_flow_is_an_independent_copy_and_a_changed_file_is_read_again(tmp_path: Path, shared_flows: Any) -> None:
    from abstractruntime.workflow_bundle import open_workflow_bundle

    from abstractgateway.hosts.bundle_host import _file_signature, _read_flow_json

    flows = tmp_path / "flows"
    path = _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[_flow("root")])
    ckey = ("alpha", "0.0.1", _file_signature(path))
    b = open_workflow_bundle(path)
    one = _read_flow_json(b, ckey, "flows/root.json")
    two = _read_flow_json(b, ckey, "flows/root.json")
    assert one == two == b.read_json("flows/root.json"), "an exact copy (marshal round-trips JSON types)"
    assert json.dumps(two, sort_keys=True) == json.dumps(one, sort_keys=True)
    # Nothing is shared: changing one reader's nested values changes no other reader's.
    one["nodes"][0]["data"]["outputs"].append({"id": "x"})
    one["nodes"][0]["id"] = "changed"
    three = _read_flow_json(b, ckey, "flows/root.json")
    assert three == two and three["nodes"][0]["id"] == "start" and len(three["nodes"][0]["data"]["outputs"]) == 1

    # A new file at the same path (another signature): read from the file.
    other = _flow("root")
    other["name"] = "renamed"
    _write_bundle(flows, bundle_id="alpha", version="0.0.1", flows=[other])
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    ckey2 = ("alpha", "0.0.1", _file_signature(path))
    assert _read_flow_json(open_workflow_bundle(path), ckey2, "flows/root.json")["name"] == "renamed"


def test_the_verdict_file_follows_the_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`store_path` is resolved once per exported data dir (a build asks for it per bundle file), and a
    different data dir is a different file."""
    from abstractgateway.hosts import compile_verdicts

    compile_verdicts.reset_for_tests()
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "a"))
    a = compile_verdicts.store_path()
    assert a == (tmp_path / "a").resolve() / "cache" / compile_verdicts.STORE_NAME
    assert compile_verdicts.store_path() is a
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "b"))
    assert compile_verdicts.store_path() == (tmp_path / "b").resolve() / "cache" / compile_verdicts.STORE_NAME
    compile_verdicts.reset_for_tests()


# ---------------------------------------------------------------- verdicts: content, compiler, failure at first use
# (an independent review's scenarios B1, B3, B4, B5)


def _alpha(dir_: Path, flow: Dict[str, Any], pad: int) -> Path:
    """alpha@0.0.1 with one flow, stored uncompressed and padded: two contents can have the same size."""
    dir_.mkdir(parents=True, exist_ok=True)
    manifest = {
        "bundle_format_version": "1", "bundle_id": "alpha", "bundle_version": "0.0.1",
        "created_at": "2026-11-29T00:00:00+00:00",
        "entrypoints": [{"flow_id": "root", "name": "root", "description": "", "interfaces": []}],
        "default_entrypoint": "root", "flows": {"root": "flows/root.json"}, "artifacts": {}, "assets": {}, "metadata": {},
    }
    path = dir_ / "alpha@0.0.1.flow"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("flows/root.json", json.dumps(flow) + " " * pad)
    return path


def _broken() -> Dict[str, Any]:
    flow = _flow("root")
    flow["nodes"].append({"id": "x", "type": "no_such_node_type", "data": {"nodeType": "no_such_node_type"}})
    flow["edges"] = [{"id": "e", "source": "start", "sourceHandle": "exec-out", "target": "x", "targetHandle": "exec-in"}]
    return flow


def test_b1_other_content_with_the_same_size_and_time_is_compiled_again(tmp_path: Path, compiles: List[str]) -> None:
    """A restore or `cp -p` puts another content at the same path with the same size and modification time:
    the verdict is keyed on the bytes, so the file is compiled at the restart and, broken, left out with its
    reason (HEAD's answer), instead of listed and failing at the first run."""
    flows = tmp_path / "flows"
    good_len, bad_len = len(json.dumps(_flow("root"))), len(json.dumps(_broken()))
    path = _alpha(flows, _flow("root"), pad=(bad_len - good_len) + 10)
    st = path.stat()
    assert "alpha@0.0.1:root" in _host(flows, tmp_path / "admin").specs

    _alpha(flows, _broken(), pad=10)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (st.st_size, st.st_mtime_ns)
    _restart()
    del compiles[:]
    host = _host(flows, tmp_path / "admin")
    assert compiles == ["alpha@0.0.1:root"], "compiled again: the bytes changed"
    assert "alpha@0.0.1:root" not in host.specs and "alpha" in host.skipped_bundles


def test_b1_a_changed_file_with_the_same_flows_is_compiled_again(tmp_path: Path, compiles: List[str]) -> None:
    """Same flow set, other content (the verdict's file comparison itself, not the flow ids)."""
    flows = tmp_path / "flows"
    _alpha(flows, _flow("root"), pad=1)
    _host(flows, tmp_path / "admin")
    changed = _flow("root")
    changed["name"] = "renamed"
    _alpha(flows, changed, pad=1)
    _restart()
    del compiles[:]
    _host(flows, tmp_path / "admin")
    assert compiles == ["alpha@0.0.1:root"]


def test_b4_a_recorded_workflow_that_fails_at_first_use_is_dropped_and_skipped_after_a_restart(
    tmp_path: Path, compiles: List[str]
) -> None:
    """A verdict that says a broken file compiles (forged here; in practice a compiler change the fingerprint
    missed): the first use fails saying so, the verdict is dropped and saved at once, and the next restart
    compiles the file and leaves it out with its reason."""
    from abstractruntime.workflow_bundle import WorkflowBundleError

    from abstractgateway.hosts import compile_verdicts

    flows = tmp_path / "flows"
    path = _alpha(flows, _broken(), pad=10)
    assert "alpha" in _host(flows, tmp_path / "admin").skipped_bundles
    store = compile_verdicts.store_path()
    store.parent.mkdir(parents=True, exist_ok=True)
    key = f"{path}\x00alpha\x000.0.1"
    store.write_text(json.dumps({"format": compile_verdicts.FORMAT, "fingerprint": compile_verdicts.compiler_fingerprint(), "entries": {
        key: {"path": str(path), "sha256": compile_verdicts.file_digest(str(path)), "flows": {"root": ["alpha@0.0.1:root", "start"]}}}}))
    _restart()
    host = _host(flows, tmp_path / "admin")
    assert "alpha@0.0.1:root" in host.specs, "the forged verdict is believed once"
    with pytest.raises(WorkflowBundleError, match="fails to compile now.*after a restart it is checked again"):
        host.specs["alpha@0.0.1:root"].get_node("start")
    assert key not in json.loads(store.read_text())["entries"], "dropped and saved at once"

    _restart()
    del compiles[:]
    healed = _host(flows, tmp_path / "admin")
    assert compiles == ["alpha@0.0.1:root"] and "alpha" in healed.skipped_bundles and "alpha@0.0.1:root" not in healed.specs


def test_b3_the_fingerprint_covers_python_and_the_packages_the_compile_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.hosts import compile_verdicts

    modules = {m for m, _ in compile_verdicts.FINGERPRINT_PACKAGES}
    assert {"abstractruntime", "abstractcore", "abstractagent", "pydantic", "RestrictedPython"} <= modules
    compile_verdicts.reset_for_tests()
    base = compile_verdicts.compiler_fingerprint()
    for module in ("RestrictedPython", "pydantic", "abstractcore"):
        compile_verdicts.reset_for_tests()
        real = compile_verdicts._package_part
        monkeypatch.setattr(compile_verdicts, "_package_part", lambda m, d, real=real, module=module: real(m, d) + ("!" if m == module else ""))
        assert compile_verdicts.compiler_fingerprint() != base, module
        monkeypatch.setattr(compile_verdicts, "_package_part", real)
    compile_verdicts.reset_for_tests()
    monkeypatch.setattr(compile_verdicts.sys, "version", compile_verdicts.sys.version + " (another build)")
    assert compile_verdicts.compiler_fingerprint() != base, "the Python version"
    compile_verdicts.reset_for_tests()


def test_b3_a_source_checkout_s_edit_changes_the_fingerprint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An editable package's version does not move when its code does: its files' sizes and times are hashed."""
    import importlib.util

    from abstractgateway.hosts import compile_verdicts

    pkg = tmp_path / "srcpkg" / "fakepkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("x = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path / "srcpkg"))
    importlib.invalidate_caches()
    one = compile_verdicts._package_part("fakepkg", "fakepkg")
    (pkg / "__init__.py").write_text("x = 22\n")
    assert compile_verdicts._package_part("fakepkg", "fakepkg") != one


def test_b5_a_crashed_writer_s_temp_file_is_removed(tmp_path: Path, compiles: List[str]) -> None:
    from abstractgateway.hosts import compile_verdicts

    flows = tmp_path / "flows"
    _alpha(flows, _flow("root"), pad=10)
    _host(flows, tmp_path / "admin")
    store = compile_verdicts.store_path()
    old = store.with_name(f".{store.name}.99999.1.tmp")
    fresh = store.with_name(f".{store.name}.99998.1.tmp")
    old.write_text("{")
    fresh.write_text("{")  # may be another process writing right now: kept
    past = time.time() - compile_verdicts.STALE_TEMP_AGE_S - 60
    os.utime(old, (past, past))
    _restart()
    _host(flows, tmp_path / "admin")
    assert not old.exists() and fresh.exists()
