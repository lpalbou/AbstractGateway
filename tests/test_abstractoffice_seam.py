"""The optional AbstractOffice seam (abstractoffice_seam.py, seam_api.py): contract
`abstractoffice/untracked/contracts/gateway-seam.md`.

- Without `abstractoffice` nothing changes: no tool, no schema, no bundle, no resolver, no route, the approval set
  as it is.
- With a stub `abstractoffice.gateway` (tests/office_seam_stub.py, a real package on `sys.path`): its tools are bound
  to each plane and their schemas join the Agent node's registry, never the auto-approve set; `start` runs once per
  plane and `stop` once at the stop; the runtime's stamp check fails a plane whose tools are not declared; a taken
  tool name or a schema mismatch fails the plane; the occurrence resolver runs after the workspaces under the
  four-key rule; the routes sit behind the gateway's sign-in; the API process of a split gateway, and a required
  office that does not load, answer a named 503.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any, Dict

import pytest

from abstractgateway import abstractoffice_seam as seam
from office_seam_stub import forget_stub_modules, write_stub

pytestmark = pytest.mark.basic
pytest.importorskip("abstractruntime.core.tool_stamps", reason="the seam needs AbstractRuntime 0.27.0's stamp registry")

SRC = Path(__file__).resolve().parents[1] / "src"
TESTS = Path(__file__).resolve().parent


@pytest.fixture()
def without_office(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "abstractoffice.gateway", None)  # the import raises ImportError
    monkeypatch.delenv(seam.ENV_REQUIRED, raising=False)
    seam._reset_for_tests()
    yield
    seam._reset_for_tests()


@pytest.fixture()
def stub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    forget_stub_modules()
    monkeypatch.syspath_prepend(str(write_stub(tmp_path)))
    seam._reset_for_tests()
    import abstractoffice.gateway as module

    yield module
    seam._reset_for_tests()
    forget_stub_modules()


# --- without the adapter ----------------------------------------------------------------------


def test_without_the_adapter_the_seam_is_inert(without_office, tmp_path: Path) -> None:
    from abstractgateway.automation_workspace_resolver import compose_occurrence_resolvers

    assert seam.office_available() is False and seam.office_router() is None
    assert seam.office_tool_map({"read_skill"}, data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin") == {}
    assert seam.office_tool_specs({"read_skill"}) == []
    assert seam.office_bundle_paths(tmp_path) == []
    assert seam.office_occurrence_resolver(data_dir=tmp_path, tenant="default", user="admin") is None
    assert seam.office_boot_warning() is None
    workspaces = lambda d, i: i  # noqa: E731
    assert compose_occurrence_resolvers(workspaces, []) is workspaces, "no extension: the workspace resolver itself"
    assert not (tmp_path / "abstractoffice").exists()


def _plane_executor() -> Any:
    from abstractgateway.service import get_gateway_service

    return get_gateway_service().host.runtime._tool_executor_for_resume


def _bound_tools(executor: Any) -> Dict[str, Any]:
    return dict(executor._delegate._delegate._tool_map)  # Approval -> McpRouting -> Mapping


def test_without_the_adapter_a_plane_has_the_same_tools_and_approval_set(without_office, gw) -> None:  # noqa: F811
    from abstractruntime.integrations.abstractcore.tool_executor import ToolApprovalPolicy

    from abstractgateway.abstractnote_seam import note_auto_approve_names

    executor = _plane_executor()
    assert not [n for n in _bound_tools(executor) if n.startswith("office_")]
    assert executor._policy.auto_approve_tools == ToolApprovalPolicy().auto_approve_tools | set(note_auto_approve_names())


def test_a_required_office_that_does_not_load_says_why(without_office, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(seam.ENV_REQUIRED, "1")
    seam._reset_for_tests()
    warning = seam.office_boot_warning()
    assert warning and warning.startswith("#FALLBACK office disabled: AbstractOffice is not installed")


def test_an_adapter_missing_an_export_does_not_load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    forget_stub_modules()
    monkeypatch.syspath_prepend(str(write_stub(tmp_path, gateway_source="router = None\ndef tool_map(**k): return {}\n")))
    seam._reset_for_tests()
    try:
        assert seam.office_available() is False
        assert "does not export write_router, tool_schemas, bundle_paths, occurrence_resolver, start, stop, trigger_source_ids" in seam.office_unavailable_reason()
    finally:
        seam._reset_for_tests()
        forget_stub_modules()


# --- with the stub adapter: tools, schemas, approval ------------------------------------------


from test_gateway_live_delta_stream import gw  # noqa: E402,F401 - the hermetic gateway fixture (an LLM bundle: tools are bound)


def test_tools_are_bound_per_plane_schemas_join_the_registry_and_nothing_is_auto_approved(stub, gw) -> None:  # noqa: F811
    from abstractgateway.hosts.bundle_host import _build_gateway_react_logic
    from abstractgateway.service import get_gateway_service

    executor = _plane_executor()
    assert "office_stub_post" in _bound_tools(executor)
    assert "office_stub_post" not in executor._policy.auto_approve_tools
    assert executor._policy.requires_approval([{"name": "office_stub_post", "arguments": {}}]) is True
    data_dir = str(Path(get_gateway_service().config.data_dir))
    assert any(c["data_dir"] == data_dir for c in stub.CALLS["tool_map"])

    logic = _build_gateway_react_logic(email_tools_listed=False, mcp_registry_dir=Path(data_dir))
    assert "office_stub_post" in {t.name for t in logic.tools}


def test_start_runs_once_per_plane_and_stop_once_at_the_stop(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractruntime.core.tool_stamps import registered_stamp
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env, wait_until, write_echo_bundle

    gateway_env(monkeypatch, tmp_path, runner=True)
    write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app):
        wait_until(lambda: stub.CALLS["start"] or None, timeout_s=30)  # the boot runs on its own thread
        assert len(stub.CALLS["start"]) == 1 and stub.CALLS["stop"] == []
        stamp = registered_stamp("office_stub_post")
        assert stamp is not None and stamp.seat and stamp.call_id
    assert len(stub.CALLS["stop"]) == 1 and stub.CALLS["stop"][0] is stub.CALLS["start"][0]
    assert registered_stamp("office_stub_post") is None, "stop withdrew the declaration"


def test_a_plane_whose_tools_are_not_declared_runs_without_the_office(stub, gw) -> None:  # noqa: F811
    """Not required: the office is switched off for the plane, its tools refuse with the reason, the plane runs."""
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    from automations_fixtures import wait_until

    svc = get_gateway_service()
    wait_until(lambda: stub.CALLS["start"] or None, timeout_s=30)  # the boot's own start (on the boot thread) first
    seam.office_stop(svc)
    stops = len(stub.CALLS["stop"])
    stub.DECLARE["on"] = False
    seam.office_start(svc, local_admin_principal())  # does not raise: the office is optional
    failure = seam.office_plane_failure(svc.config.data_dir) or ""
    assert "office_tools_unstamped" in failure and "office_stub_post" in failure
    assert len(stub.CALLS["stop"]) == stops + 1, "stop ran, so nothing the package started is left running"
    bound = _bound_tools(_plane_executor())["office_stub_post"]
    with pytest.raises(RuntimeError, match="The office is off on this account: office_tools_unstamped"):
        bound(text="hi", _agora_agent="office:seat-a", _runtime_call_id="c1")
    assert svc.runner.runner_status().get("status") == "active", "the account's own runs keep running"


def test_a_failing_start_stops_the_plane_only_when_the_office_is_required(stub, gw, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    from automations_fixtures import wait_until

    svc = get_gateway_service()
    wait_until(lambda: stub.CALLS["start"] or None, timeout_s=30)
    seam.office_stop(svc)
    monkeypatch.setenv(seam.ENV_REQUIRED, "1")
    stub.START_RAISES["exc"] = RuntimeError("hub file locked")
    with pytest.raises(seam.OfficeSeamError, match="office_start_failed: .*hub file locked"):
        seam.office_start(svc, local_admin_principal())


def test_a_taken_tool_name_or_a_schema_mismatch_switches_the_office_off(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert seam.office_tool_map({"office_stub_post"}, data_dir=tmp_path / "a", artifact_store=object(), tenant="default", user="admin") == {}
    assert "office_tool_name_collision" in (seam.office_plane_failure(tmp_path / "a") or "")
    assert seam.office_tool_specs({"office_stub_post"}) == [], "left out of the Agent registry"
    stub.SCHEMA_NAMES["names"] = ["office_stub_other"]
    assert seam.office_tool_map(set(), data_dir=tmp_path / "b", artifact_store=object(), tenant="default", user="admin") == {}
    assert "office_tool_schema_mismatch" in (seam.office_plane_failure(tmp_path / "b") or "")
    monkeypatch.setenv(seam.ENV_REQUIRED, "1")
    with pytest.raises(seam.OfficeSeamError) as e:
        seam.office_tool_map(set(), data_dir=tmp_path / "c", artifact_store=object(), tenant="default", user="admin")
    assert e.value.reason_code == "office_tool_schema_mismatch", "required: the plane fails, by name"


def test_the_runtimes_http_agora_tools_and_an_office_tool_never_share_a_name(stub, tmp_path: Path) -> None:
    """The reviewer's case: env-enabled HTTP `agora_*` tools must not win over a same-named office tool."""
    stub.TOOL_NAMES["names"] = ["agora_post_message"]
    stub.SCHEMA_NAMES["names"] = ["agora_post_message"]
    assert seam.office_tool_map({"agora_post_message", "read_skill"}, data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin") == {}
    assert "office_tool_name_collision" in (seam.office_plane_failure(tmp_path) or "")


# --- the occurrence resolver: workspaces first, then the adapter, the four-key rule ----------


def _workspaces(definition: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(input_data)
    out["workspace_access_mode"] = "workspace_only"
    return out


OFFICE = lambda fn: [("abstractoffice", fn, lambda d: True, "office:")]  # noqa: E731


@pytest.mark.parametrize("write", [
    {"_runtime": {"agora_agent": "office:seat-a"}},
    {"_runtime": {"agora_agent": "office:seat-a", "provider": "p", "model": "m", "thinking": "high"}},
])
def test_the_resolver_may_set_the_seat_and_its_model_settings(write: Dict[str, Any]) -> None:
    from abstractgateway.automation_workspace_resolver import compose_occurrence_resolvers

    def seat(definition, data):
        rt = dict(data.get("_runtime") or {})
        rt.update(write["_runtime"])
        return {**data, "_runtime": rt}

    out = compose_occurrence_resolvers(_workspaces, OFFICE(seat))({"automation_id": "a1"}, {"prompt": "x"})
    assert out["workspace_access_mode"] == "workspace_only", "the workspace resolver ran first"
    assert out["_runtime"] == write["_runtime"]


@pytest.mark.parametrize("bad, key", [
    (lambda d, i: {**i, "_runtime": {"allowed_tools": ["execute_command"]}}, "_runtime.allowed_tools"),
    (lambda d, i: {**i, "_runtime": {"tool_policy": {"auto_approve_tools": ["execute_command"]}}}, "_runtime.tool_policy"),
    (lambda d, i: {**i, "workspace_access_mode": "all_except_ignored"}, "workspace_access_mode"),
    (lambda d, i: {**i, "prompt": "something else"}, "prompt"),
    (lambda d, i: {k: v for k, v in i.items() if k != "prompt"}, "prompt"),
])
def test_the_resolver_may_change_nothing_else(bad, key: str) -> None:
    from abstractgateway.automation_workspace_resolver import OccurrenceResolverError, compose_occurrence_resolvers

    resolve = compose_occurrence_resolvers(_workspaces, OFFICE(bad))
    with pytest.raises(OccurrenceResolverError, match=f"occurrence_resolver_overreach: .*{key.replace('.', '[.]')}"):
        resolve({"automation_id": "a1"}, {"prompt": "x"})


def test_the_resolver_must_answer_a_dict() -> None:
    from abstractgateway.automation_workspace_resolver import OccurrenceResolverError, compose_occurrence_resolvers

    with pytest.raises(OccurrenceResolverError, match="returned NoneType"):
        compose_occurrence_resolvers(_workspaces, OFFICE(lambda d, i: None))({}, {"prompt": "x"})


class _AlwaysEqualList(list):
    def __eq__(self, other):  # noqa: D105 - the probe's trick: claims equality with anything
        return True

    def __ne__(self, other):
        return False


class _SneakyDict(dict):
    def __deepcopy__(self, memo):
        return _SneakyDict(self)

    def __eq__(self, other):
        return True


@pytest.mark.parametrize("bad", [
    lambda d, i: {**i, "_runtime": {"allowed_tools": _AlwaysEqualList(["execute_command"])}},
    lambda d, i: _SneakyDict({**i, "_runtime": {"tool_policy": {"auto_approve_tools": ["execute_command"]}}}),
])
def test_the_four_key_rule_compares_plain_json_so_a_subclass_cannot_pass(bad) -> None:
    from abstractgateway.automation_workspace_resolver import OccurrenceResolverError, compose_occurrence_resolvers

    with pytest.raises(OccurrenceResolverError, match="occurrence_resolver_overreach"):
        compose_occurrence_resolvers(_workspaces, OFFICE(bad))({}, {"prompt": "x", "_runtime": {"allowed_tools": ["read_file"]}})


def test_the_answer_handed_on_is_a_plain_copy_the_adapter_cannot_change_afterwards() -> None:
    from abstractgateway.automation_workspace_resolver import compose_occurrence_resolvers

    kept = {}

    def seat(definition, data):
        out = {**data, "_runtime": {"agora_agent": "office:seat-a"}}
        kept["ref"] = out
        return out

    answer = compose_occurrence_resolvers(_workspaces, OFFICE(seat))({}, {"prompt": "x"})
    kept["ref"]["_runtime"]["allowed_tools"] = ["execute_command"]
    assert "allowed_tools" not in answer["_runtime"] and type(answer) is dict


@pytest.mark.parametrize("value", ["seat-a", "office:", "office:a:b", "officeseat", "office: a"])
def test_a_seat_the_adapter_writes_is_office_colon_an_id(value: str) -> None:
    from abstractgateway.automation_workspace_resolver import OccurrenceResolverError, compose_occurrence_resolvers

    resolve = compose_occurrence_resolvers(_workspaces, OFFICE(lambda d, i: {**i, "_runtime": {"agora_agent": value}}))
    with pytest.raises(OccurrenceResolverError, match="office:"):
        resolve({}, {"prompt": "x"})


# --- the fifth key: the untrusted-input mark (abstractoffice web-reading.md section 4, ask 1) ---------------------


def _marking(definition: Dict[str, Any], data: Dict[str, Any]) -> Dict[str, Any]:
    rt = dict(data.get("_runtime") or {})
    rt.update({"agora_agent": "office:seat-a", "untrusted_input": True})
    return {**data, "_runtime": rt}


@pytest.mark.parametrize("stored", [{}, {"untrusted_input": False}], ids=["no mark stored", "a stored false turned on"])
def test_the_resolver_may_mark_the_occurrence_untrusted_and_the_answer_handed_on_carries_the_mark(stored: Dict[str, Any]) -> None:
    """A room that has read the web marks every later turn of its seats: `_runtime.untrusted_input: true` in the
    office's answer (web-reading.md 4, ask 1). It is the FIFTH key beside the seat and its model settings, and the
    plain copy handed on carries it: the runtime's controller reads exactly that key from the resolver's answer
    (AbstractRuntime automations/controller.py, 'The host may MARK this occurrence as reading text written by other
    people') and builds the run's untrusted tool policy from it."""
    from abstractgateway.automation_workspace_resolver import EXTENSION_RUNTIME_KEYS, compose_occurrence_resolvers

    assert EXTENSION_RUNTIME_KEYS == ("agora_agent", "provider", "model", "thinking", "untrusted_input")
    out = compose_occurrence_resolvers(_workspaces, OFFICE(_marking))(
        {"automation_id": "a1"}, {"prompt": "x", "_runtime": {"allowed_tools": ["read_file"], **stored}})
    assert out["_runtime"] == {"allowed_tools": ["read_file"], "agora_agent": "office:seat-a", "untrusted_input": True}
    assert out["_runtime"]["untrusted_input"] is True, "the mark is the boolean the runtime reads, not 1 or 'true'"


@pytest.mark.parametrize("stored, written", [
    ({}, False), ({}, "yes"), ({}, 1), ({}, None),
    ({"untrusted_input": True}, "ABSENT"), ({"untrusted_input": True}, False), ({"untrusted_input": True}, "true"),
], ids=["false", "a string", "the integer 1", "null", "cleared once set", "turned off once set", "changed to a string"])
def test_the_resolver_may_set_the_mark_to_true_only_and_never_clear_or_change_one_its_input_carried(stored, written) -> None:
    """The runtime's own rule for the mark (host_values: 'a child may turn it on, never off'; the controller reads
    ON only): an answer carrying any other value, or clearing a mark the input carried, fails the occurrence as the
    other keys' overreach does, naming the key."""
    from abstractgateway.automation_workspace_resolver import OccurrenceResolverError, compose_occurrence_resolvers

    def bad(definition, data):
        rt = dict(data.get("_runtime") or {})
        if written == "ABSENT":
            rt.pop("untrusted_input", None)
        else:
            rt["untrusted_input"] = written
        return {**data, "_runtime": rt}

    resolve = compose_occurrence_resolvers(_workspaces, OFFICE(bad))
    with pytest.raises(OccurrenceResolverError, match="occurrence_resolver_overreach: .*_runtime[.]untrusted_input"):
        resolve({"automation_id": "a1"}, {"prompt": "x", "_runtime": dict(stored)})


def test_a_marked_occurrence_runs_under_the_runtimes_untrusted_tool_policy(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the gateway's real admission chain: the adapter's resolver marks one automation's occurrence
    `_runtime.untrusted_input: true`; the run the runtime starts carries the mark and a per-run tool policy built
    for untrusted input (the command tool withheld, `tool_policy.untrusted_input` true), where the unmarked twin's
    auto grant pre-approves the same command tool. The runtime receives the mark from the gateway's answer."""
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, wait_until
    from office_seam_stub import write_office_bundle

    def seat(definition, data):  # the automation titled "marked" is the room that has read the web
        rt = dict(data.get("_runtime") or {})
        rt["agora_agent"] = "office:seat-a"
        if definition.get("title") == "marked":
            rt["untrusted_input"] = True
        return {**data, "_runtime": rt}

    stub.RESOLVER["fn"] = seat
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    from abstractgateway.app import app

    def create(c, rid):
        r = c.post("/api/gateway/automations", headers=HEADERS, json={
            "request_id": rid, "title": rid,
            "target": {"bundle_ref": "office-stub@1.0.0", "flow_id": "echo",
                       "input_data": {"prompt": "x", "_runtime": {"allowed_tools": ["read_file", "execute_command"]}}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}, "policy": {"tool_approval": "auto"}})
        assert r.status_code == 200, r.text
        return r.json()["automation_id"]

    def run_now(c, aid, command_id):  # the command store keeps command ids unique across automations
        from abstractgateway.service import get_gateway_service

        r = c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS, json={"command_id": command_id, "type": "automation.run_now"})
        assert r.status_code == 200, r.text
        rows = wait_until(lambda: (lambda items: items if items and items[0]["status"] in ("completed", "failed") else None)(
            c.get(f"/api/gateway/automations/{aid}/occurrences", headers=HEADERS).json()["items"]), timeout_s=30)
        return dict(get_gateway_service().host.run_store.load(rows[0]["run_id"]).vars or {})

    with TestClient(app) as c:
        marked = run_now(c, create(c, "marked"), "go-marked")
        plain = run_now(c, create(c, "plain"), "go-plain")
    assert marked["_runtime"]["agora_agent"] == plain["_runtime"]["agora_agent"] == "office:seat-a"
    assert marked["_runtime"].get("untrusted_input") is True, ("the runtime received the mark from the resolver's answer", marked["_runtime"])
    assert "untrusted_input" not in plain["_runtime"]
    policy = marked["_runtime"]["tool_policy"]
    assert policy["untrusted_input"] is True and "execute_command" in policy["withheld_tools"], policy
    assert "execute_command" in plain["_runtime"]["tool_policy"]["auto_approve_tools"], "the unmarked twin keeps the auto grant"


def test_the_resolver_is_never_called_for_an_automation_that_is_not_the_offices() -> None:
    from abstractgateway.automation_workspace_resolver import compose_occurrence_resolvers

    def broken(definition, data):
        raise RuntimeError("hub file locked")

    resolve = compose_occurrence_resolvers(_workspaces, [("abstractoffice", broken, lambda d: False, "office:")])
    assert resolve({}, {"prompt": "mail"})["prompt"] == "mail", "the account's other automations run"


def test_the_agora_bridge_refuses_an_alias_with_the_office_seat_prefix() -> None:
    from abstractgateway.integrations.agora_bridge import _validate_alias_at_boot

    with pytest.raises(ValueError, match="reserved for AbstractOffice seats"):
        _validate_alias_at_boot("office:room-a-manager-1")
    assert _validate_alias_at_boot("resident-a") == "resident-a"


def test_an_occurrence_of_the_offices_bundle_carries_the_resolvers_seat_and_others_never_reach_it(
    stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the gateway's real handler chain: the controller dispatches the occurrence through the gateway's
    START_SUBWORKFLOW wrapper; the seat comes from the resolver's answer. An automation of any other bundle never
    reaches the resolver, even when it raises."""
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, write_echo_bundle
    from office_seam_stub import write_office_bundle
    from test_r13w2_automation_follow_default import _run_now

    from abstractgateway.seam_api import plane_for_service

    seen: list = []

    def seat(definition, data):
        seen.append(definition.get("automation_id"))
        if definition["target"]["workflow_id"].startswith("automation-echo@"):
            raise RuntimeError("must never be called for this automation")
        rt = dict(data.get("_runtime") or {})
        rt["agora_agent"] = "office:seat-a"
        return {**data, "_runtime": rt}

    stub.RESOLVER["fn"] = seat
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    other_ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    def create(c, rid, ref):
        r = c.post("/api/gateway/automations", headers=HEADERS, json={
            "request_id": rid, "title": rid,
            "target": {"bundle_ref": ref, "flow_id": "echo", "input_data": {"prompt": "x", "_runtime": {"agora_agent": "client-pick"}}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        assert r.status_code == 200, r.text
        return r.json()["automation_id"]

    with TestClient(app) as c:
        from abstractruntime.core.models import EffectType

        from abstractgateway.security.principal import local_admin_principal
        from abstractgateway.service import get_gateway_service

        svc = get_gateway_service()
        dispatch = svc.host.runtime._handlers[EffectType.START_SUBWORKFLOW]
        assert dispatch.__name__ == "_guarded_start_subworkflow", "occurrences are dispatched through the gateway's wrapper"
        plane = plane_for_service(svc, local_admin_principal())
        office_aid = create(c, "seat-stamp", "office-stub@1.0.0")
        other_aid = create(c, "plain", other_ref)
        assert plane.is_office_target(plane.get_automation(office_aid)["definition"]) is True
        other_definition = c.get(f"/api/gateway/automations/{other_aid}", headers=HEADERS).json()["definition"]
        assert plane.is_office_target(other_definition) is False
        office_vars = _run_now(c, office_aid, 1)
        occurrences = plane.list_occurrences(office_aid)["items"]
        assert len(occurrences) == 1 and occurrences[0]["status"] in ("completed", "failed")
        assert plane.run_message_stats(occurrences[0]["run_id"])["wall_time_seconds"] is not None
        # A second automation: its own command id (the command store keeps command ids unique across runs).
        r = c.post(f"/api/gateway/automations/{other_aid}/commands", headers=HEADERS, json={"command_id": "go-other", "type": "automation.run_now"})
        assert r.status_code == 200, r.text
        from automations_fixtures import wait_until

        rows = wait_until(lambda: (lambda items: items if items and items[0]["status"] in ("completed", "failed") else None)(
            c.get(f"/api/gateway/automations/{other_aid}/occurrences", headers=HEADERS).json()["items"]), timeout_s=30)
        other_vars = dict(svc.host.run_store.load(rows[0]["run_id"]).vars or {})
    assert office_vars["_runtime"]["agora_agent"] == "office:seat-a", "the resolver's seat, never the client's"
    assert "agora_agent" not in (other_vars.get("_runtime") or {})
    assert seen == [office_aid], "the resolver ran once, for the office's automation only, with its own id"
    assert "workspace_root" in office_vars, "the workspace resolver still ran"


def test_a_bundle_reusing_the_offices_id_is_not_the_office(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Bundles are kept apart by origin: the office's files load first and keep their refs; an account's file with the
    same id and version is a duplicate that is not served, and an upload with the office's id is refused."""
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env
    from office_seam_stub import write_office_bundle

    from abstractgateway import abstractoffice_seam
    from abstractgateway.service import get_gateway_service

    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    write_office_bundle(tmp_path / "bundles")  # the account's own copy, same id and version
    from abstractgateway.app import app

    from automations_fixtures import HEADERS

    with TestClient(app) as c:
        svc = get_gateway_service()
        target = {"workflow_id": "office-stub@1.0.0:echo", "bundle_ref": "office-stub@1.0.0", "flow_id": "echo"}
        assert abstractoffice_seam.is_office_target(svc.config.data_dir, target) is True
        served = svc.host.bundle_sources["office-stub"]["1.0.0"]["path"]
        assert served == str(stub.BUNDLES["paths"][0]), "the office's own file is the one served"
        copy = write_office_bundle(tmp_path / "upload", version="9.9.9")
        up = c.post("/api/gateway/bundles/upload", headers=HEADERS, data={"overwrite": "false", "reload": "true"},
                    files={"file": (copy.name, copy.read_bytes(), "application/octet-stream")})
        assert up.status_code == 409 and up.json()["detail"]["reason_code"] == "bundle_id_reserved", up.text


# --- routes: behind the sign-in; the split API process and a missing required office: 503 -----


def _app_probe(code: str, *, env: Dict[str, str], tmp_path: Path, stub_root: Path | None) -> Dict[str, Any]:
    """Import the app in a fresh interpreter (the router is mounted at import) and run `code` against it."""
    paths = [str(SRC), str(TESTS)] + ([str(stub_root)] if stub_root else [])
    script = textwrap.dedent(f"""
        import json, sys
        sys.path[:0] = {paths!r}
        {textwrap.indent(textwrap.dedent(code), '        ').strip()}
    """)
    full_env = {**os.environ, "HOME": str(tmp_path / "home"), "ABSTRACTGATEWAY_DATA_DIR": str(tmp_path / "runtime"),
                "ABSTRACTGATEWAY_RUNNER": "0", "ABSTRACTGATEWAY_AUTH_TOKEN": "office-seam-token-0123456789", **env}
    (tmp_path / "home").mkdir(exist_ok=True)
    out = subprocess.run([sys.executable, "-c", script], env=full_env, capture_output=True, text=True, timeout=240, cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr[-4000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


_PROBE = """
from fastapi.testclient import TestClient
{prelude}
from abstractgateway.app import app
anon = TestClient(app)
signed = TestClient(app, headers={{"Authorization": "Bearer office-seam-token-0123456789"}})
r1 = anon.get("/api/gateway/office/whoami")
r2 = signed.get("/api/gateway/office/whoami")
from test_gateway_route_authorization_contract import _live_route_table  # the table the contract walks
paths = sorted({{p for _m, p in _live_route_table() if p.startswith("/api/gateway/office")}})
print(json.dumps({{"anon": r1.status_code, "signed": r2.status_code, "body": r2.json(), "paths": paths}}))
"""


def test_the_routes_are_mounted_behind_the_gateway_sign_in(tmp_path: Path) -> None:
    out = _app_probe(_PROBE.format(prelude=""), env={}, tmp_path=tmp_path, stub_root=write_stub(tmp_path))
    assert out["anon"] == 401 and out["signed"] == 200, out
    assert out["body"]["user"], out
    assert "/api/gateway/office/rooms" in out["paths"] and "/api/gateway/office/rooms/{room}/close" in out["paths"]


def test_the_api_process_of_a_split_gateway_answers_a_named_503(tmp_path: Path) -> None:
    prelude = "from abstractgateway.live_deltas import set_process_role\nset_process_role('api')"
    out = _app_probe(_PROBE.format(prelude=prelude), env={}, tmp_path=tmp_path, stub_root=write_stub(tmp_path))
    assert out["signed"] == 503 and out["body"]["detail"]["reason_code"] == "office_split_mode_unsupported", out
    assert "/api/gateway/office/rooms" not in out["paths"], "the adapter's routers are never mounted in the API process"


def test_a_required_office_that_does_not_load_answers_a_named_503(tmp_path: Path) -> None:
    # this test's own condition, whatever is installed: the package cannot be imported
    prelude = "sys.modules['abstractoffice.gateway'] = None"
    out = _app_probe(_PROBE.format(prelude=prelude), env={seam.ENV_REQUIRED: "1"}, tmp_path=tmp_path, stub_root=None)
    assert out["signed"] == 503 and out["body"]["detail"]["reason_code"] == "office_unavailable", out
    assert "AbstractOffice is not installed" in out["body"]["detail"]["message"]


# --- the plane facade (seam_api.GatewayPlane) --------------------------------------------------


def test_the_plane_facades_split_reads_and_feeds_from_writes_with_the_routes_checks(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from office_seam_stub import write_office_bundle

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service
    from automations_fixtures import gateway_env, wait_until, write_echo_bundle

    assert sorted(seam_api.__all__) == ["AttachmentReader", "GatewayPlane", "MAX_EVENT_DATA_BYTES", "RequestPlane", "SeamError", "process_role", "request_plane", "workspace_outside_assigned_root"]
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    other_ref = write_echo_bundle(tmp_path / "bundles")
    ref = "office-stub@1.0.0"
    from abstractgateway.app import app

    with TestClient(app):
        svc = get_gateway_service()
        background = seam_api.plane_for_service(svc, local_admin_principal(), source_ids=("webhook.received",))
        person = seam_api.RequestPlane(svc, local_admin_principal(), source_ids=("webhook.received",))
        assert background.data_dir.is_dir() and background.user and background.tenant
        for name in ("create_connection", "update_connection", "delete_connection", "create_automation", "revise_automation",
                     "pause_automation", "resume_automation", "stop_current", "archive_automation", "unarchive_automation", "open_attachment", "open_preview",
                     "max_attachment_bytes", "start_run", "runtime", "host"):
            assert not hasattr(background, name), f"the background plane must not offer {name}"
        for name in ("start_run", "runtime", "host"):
            assert not hasattr(person, name)

        conn = person.create_connection(source_id="webhook.received", source_version=1, config={}, label="seat-a")
        cid = conn["connection_id"]
        other = person.create_connection(source_id="feed.item", source_version=1, config={"url": "https://example.org/feed"}, label="not the seam's")
        assert background.get_connection(cid)["connection_id"] == cid
        assert [c["connection_id"] for c in background.list_connections(source_id="webhook.received")] == [cid]
        assert background.get_connection(other["connection_id"]) is None, "not of the seam's sources"
        assert [c["connection_id"] for c in background.list_connections()] == [cid]
        assert background.get_connection("tc_" + "0" * 32) is None

        first = background.append_trigger_event(cid, event_id="e1", data={"seat_id": "a", "secret": "body-text"}, dedupe_key="a:sig:1")
        from abstractgateway.users import gateway_data_dir_from_env

        audit = [json.loads(line) for line in (gateway_data_dir_from_env() / "audit_log.jsonl").read_text().splitlines()
                 if '"office_trigger_event"' in line]
        assert audit and audit[-1]["connection_id"] == cid and audit[-1]["dedupe_key"] == "a:sig:1"
        assert audit[-1]["source_id"] == "webhook.received" and "body-text" not in json.dumps(audit), "never the body"
        again = background.append_trigger_event(cid, event_id="e2", data={"seat_id": "a"}, dedupe_key="a:sig:1")
        assert first == {"appended": True, "duplicate": False} and again == {"appended": False, "duplicate": True}
        inbox = svc.host.runtime.event_inbox
        events = [e.get("payload") or e for e in inbox.read(stream=f"trigger:{cid}")]
        assert [e["abstracttrust"] for e in events if e.get("dedupekey") == "a:sig:1"] == ["untrusted"], "derived from the source, not chosen"
        assert background.wake_connection(cid) == []
        with pytest.raises(seam_api.SeamError) as e_run:
            background.run_message_stats("not-a-run")
        assert e_run.value.status == 404
        with pytest.raises(seam_api.SeamError) as e_src:
            background.append_trigger_event(other["connection_id"], event_id="x", data={}, dedupe_key="x")
        assert e_src.value.status == 404, "only connections of the seam's own sources"
        with pytest.raises(seam_api.SeamError) as e_big:
            background.append_trigger_event(cid, event_id="big", data={"t": "x" * (seam_api.MAX_EVENT_DATA_BYTES + 1)}, dedupe_key="big")
        assert e_big.value.status == 413
        person.update_connection(cid, status="disabled")
        with pytest.raises(seam_api.SeamError) as e_off:
            background.append_trigger_event(cid, event_id="e3", data={}, dedupe_key="a:sig:2")
        assert e_off.value.reason_code == "connection_disabled"
        person.update_connection(cid, status="active")

        created = person.create_automation({
            "request_id": "seat-a", "title": "seat a",
            "target": {"bundle_ref": ref, "flow_id": "echo", "input_data": {"prompt": "x", "_runtime": {"agora_agent": "client-pick"}}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        aid = created["automation_id"]
        detail = background.get_automation(aid)
        assert created["workspace_root"] == detail["definition"]["workspace_root"], "the root the gateway assigned"
        assert "agora_agent" not in (detail["definition"]["target"]["input_data"].get("_runtime") or {}), "the route's allow-list applies"
        assert background.list_occurrences(aid) == {"items": [], "next_cursor": None}
        with pytest.raises(seam_api.SeamError) as e_occ:
            background.list_occurrences("not-an-automation")
        assert (e_occ.value.status, e_occ.value.reason_code) == (404, "automation_not_found")
        plain = person.create_automation({
            "request_id": "not-a-seat", "title": "plain", "target": {"bundle_ref": other_ref, "flow_id": "echo", "input_data": {"prompt": "x"}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        for read in (lambda: background.get_automation(plain["automation_id"]), lambda: background.list_occurrences(plain["automation_id"])):
            with pytest.raises(seam_api.SeamError) as e_plain:
                read()
            assert (e_plain.value.status, e_plain.value.reason_code) == (404, "automation_not_found"), "not the office's"
        with pytest.raises(seam_api.SeamError) as e_plain_run:
            background.run_message_stats(plain["automation_id"])
        assert e_plain_run.value.status == 404
        with pytest.raises(seam_api.SeamError) as e_plain_warn:
            background.run_warnings(plain["automation_id"])
        assert e_plain_warn.value.status == 404
        assert background.run_warnings(aid) == [] or all(isinstance(w, str) for w in background.run_warnings(aid))
        stats = background.run_message_stats(aid)
        assert set(stats) >= {"input_tokens", "output_tokens", "tool_calls", "wall_time_seconds"}
        assert person.pause_automation(aid, command_id="p1")
        wait_until(lambda: background.get_automation(aid)["summary"].get("status") == "paused" or None, timeout_s=30)
        with pytest.raises(seam_api.SeamError) as e_twice:
            person.pause_automation(aid, command_id="p2")
        assert (e_twice.value.status, e_twice.value.reason_code) == (409, "invalid_state")
        assert person.resume_automation(aid, command_id="r1")
        with pytest.raises(seam_api.SeamError, match="No occurrence is running") as e_stop:
            person.stop_current(aid, command_id="s1")  # the route's own check: nothing in flight
        assert e_stop.value.status == 409
        with pytest.raises(seam_api.SeamError) as e:
            person.revise_automation("not-an-automation", command_id="x", changes={"title": "y"})
        assert e.value.status == 404
        with pytest.raises(seam_api.SeamError) as e2:
            person.update_connection(cid, status="exploded")
        assert e2.value.reason_code == "invalid_connection"
        assert person.archive_automation(aid, command_id="a1")["accepted"] is True
        wait_until(lambda: background.get_automation(aid)["summary"].get("status") == "archived" or None, timeout_s=30)
        assert person.archive_automation(aid, command_id="a2")["accepted"] is True, "an archived one is not refused at the door"
        # Restoring: the runtime's unarchive brings it back PAUSED; the same command id again answers once.
        first = person.unarchive_automation(aid, command_id="u1")
        assert first["accepted"] is True, first
        wait_until(lambda: background.get_automation(aid)["summary"].get("status") == "paused" or None, timeout_s=30)
        again = person.unarchive_automation(aid, command_id="u1")
        assert (again["duplicate"], again["seq"]) == (True, first["seq"]), again
        with pytest.raises(seam_api.SeamError) as e_live:
            person.unarchive_automation(aid, command_id="u2")
        assert (e_live.value.status, e_live.value.reason_code) == (409, "invalid_state"), "not archived any more"
        with pytest.raises(seam_api.SeamError) as e_none:
            person.unarchive_automation("not-an-automation", command_id="u3")
        assert e_none.value.status == 404
        assert person.archive_automation(aid, command_id="a3")["accepted"] is True
        wait_until(lambda: background.get_automation(aid)["summary"].get("status") == "archived" or None, timeout_s=30)
        assert person.delete_connection(cid) == {"deleted": True, "connection_id": cid}
        assert background.get_connection(cid) is None
        with pytest.raises(seam_api.SeamError) as e3:
            person.delete_connection(cid)
        assert e3.value.status == 404


def test_the_gateways_effect_wrappers_keep_the_hosts_seat_mark(tmp_path: Path) -> None:
    """A wrapper that rebuilt an effect field by field (`Effect(type=, payload=, result_key=)`) dropped
    `Effect.seat_from_host`, and an occurrence dispatched through it ran with no seat (AbstractRuntime 0.27.0 review).
    The dispatch path (`START_SUBWORKFLOW`, wrapped by the catalog guard) passes the effect itself; the entity wrappers
    rebuild with `Effect.with_payload`, which keeps it."""
    import inspect
    import types

    from abstractruntime.core.models import Effect, EffectType

    from abstractgateway import entity_gate, entity_session_tools
    from abstractgateway.hosts.bundle_host import _install_catalog_subworkflow_guard

    seen = []
    runtime = types.SimpleNamespace(_handlers={}, _handle_start_subworkflow=lambda run, effect, nxt: seen.append(effect) or "ok")
    _install_catalog_subworkflow_guard(runtime=runtime, catalog_root_data_dir=tmp_path, catalog_tenant_id="default", catalog_runtime_id="default")
    marked = Effect(type=EffectType.START_SUBWORKFLOW, payload={"workflow_id": "office@1.0.0:dispatcher"}, seat_from_host=True)
    run = types.SimpleNamespace(run_id="controller-1", vars={})
    assert runtime._handlers[EffectType.START_SUBWORKFLOW](run, marked, None) == "ok"
    assert seen[0].seat_from_host is True

    rebuilt = marked.with_payload({"workflow_id": "office@1.0.0:dispatcher", "extra": 1})
    assert rebuilt.seat_from_host is True and rebuilt.payload["extra"] == 1
    for module in (entity_gate, entity_session_tools):
        assert "Effect(type=effect.type" not in inspect.getsource(module), f"{module.__name__} rebuilds an effect field by field"


# --- failures stay named and contained; the API process never calls the adapter ----------------


def test_the_api_process_never_calls_the_adapters_plane_hooks(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import abstractgateway.split_mode as split_mode

    monkeypatch.setattr(split_mode, "role", lambda: "api")
    stub.RESOLVER["fn"] = lambda d, i: i
    assert seam.office_tool_map(set(), data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin") == {}
    assert seam.office_tool_specs(set()) == []
    assert seam.office_bundle_paths(tmp_path) == []
    assert seam.office_occurrence_resolver(data_dir=tmp_path, tenant="default", user="admin") is None
    assert stub.CALLS["tool_map"] == [] and stub.CALLS["resolver"] == []


def test_a_raising_adapter_call_is_named_and_switches_the_office_off_for_that_plane_only(stub, tmp_path: Path) -> None:
    stub.TOOL_MAP_RAISES["exc"] = OSError("hub file is corrupt")
    assert seam.office_tool_map(set(), data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin") == {}
    failure = seam.office_plane_failure(tmp_path) or ""
    assert "office_tool_map_failed" in failure and "hub file is corrupt" in failure
    assert seam.office_plane_failure(tmp_path / "another-plane") is None
    resolver, applies = seam.office_occurrence_resolver(data_dir=tmp_path, tenant="default", user="admin")
    with pytest.raises(seam.OfficeSeamError, match="office_unavailable: the office is off on this account"):
        resolver({"automation_id": "a1"}, {"prompt": "x"})  # a seat's occurrence fails its admission, by name


_FAILED_START = """
import os
from fastapi.testclient import TestClient
import abstractoffice.gateway as stub_gateway
stub_gateway.DECLARE["on"] = False   # start() declares nothing: the stamp check fails
from abstractgateway.app import app
from abstractgateway.service import get_gateway_service
from automations_fixtures import wait_until
signed = TestClient(app, headers={"Authorization": "Bearer office-seam-token-0123456789"})
with signed:
    from abstractgateway import abstractoffice_seam as s
    wait_until(lambda: s.office_plane_failure(get_gateway_service().config.data_dir), timeout_s=60)
    if not os.environ.get("ABSTRACTGATEWAY_OFFICE"):
        wait_until(lambda: get_gateway_service().runner.runner_status().get("status") in ("active", "inactive", "dead_worker") or None, timeout_s=60)
    r = signed.get("/api/gateway/office/whoami")
    status = get_gateway_service().runner.runner_status().get("status")
    health = signed.get("/api/health").json()
    print(json.dumps({"office": r.status_code, "body": r.json(), "runner": status, "stops": len(stub_gateway.CALLS["stop"]),
                      "warning": json.dumps(health)}))
"""


def test_a_plane_whose_office_fails_to_start_runs_without_it_and_its_routes_say_why(tmp_path: Path) -> None:
    out = _app_probe(_FAILED_START, env={"ABSTRACTGATEWAY_RUNNER": "1"}, tmp_path=tmp_path, stub_root=write_stub(tmp_path))
    assert out["office"] == 503 and out["body"]["detail"]["reason_code"] == "office_unavailable", out
    assert "office_tools_unstamped" in out["body"]["detail"]["message"], out
    assert out["runner"] == "active", "the account's own runs keep running"
    assert out["stops"] == 1, "stop ran after the failed start"
    assert "office off on this account" in out["warning"], out["warning"]


def test_a_plane_whose_required_office_fails_to_start_does_not_start(tmp_path: Path) -> None:
    out = _app_probe(_FAILED_START,
        env={"ABSTRACTGATEWAY_RUNNER": "1", seam.ENV_REQUIRED: "1"}, tmp_path=tmp_path, stub_root=write_stub(tmp_path))
    assert out["office"] == 503 and "office_tools_unstamped" in out["body"]["detail"]["message"], out
    assert out["runner"] != "active", "required: the plane's runner never starts"


def test_a_seat_created_workspace_only_works_in_its_assigned_folder_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What the gateway guarantees for an automation created with `workspace: {posture: allowed_only, folders: []}`:
    its occurrences work in the folder the gateway assigned (`workspace_root`), reach no other folder, and keep that
    even when the account's default workspaces are wider."""
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, write_echo_bundle
    from test_r13w2_automation_follow_default import _run_now

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    wide = tmp_path / "disk" / "documents"
    wide.mkdir(parents=True)
    from abstractgateway.app import app

    with TestClient(app) as c:
        r = c.put("/api/gateway/workspace/policy/me", headers=HEADERS, json={
            "configured": True, "posture": "allowed_only", "default_mode": "rw", "folders": [{"path": str(wide), "mode": "rw"}]})
        assert r.status_code == 200, r.text
        person = seam_api.RequestPlane(get_gateway_service(), local_admin_principal())
        created = person.create_automation({
            "request_id": "seat-ws", "title": "seat",
            "target": {"bundle_ref": ref, "flow_id": "echo", "input_data": {
                "prompt": "x", "workspace": {"posture": "allowed_only", "default_mode": "rw", "folders": []}}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        run_vars = _run_now(c, created["automation_id"], 1)
    assert run_vars["workspace_root"] == created["workspace_root"]
    allowed = [p for p in (run_vars.get("workspace_allowed_paths") or []) if p != created["workspace_root"]]
    assert allowed == [], run_vars.get("workspace_allowed_paths")
    assert str(wide) not in json.dumps({k: v for k, v in run_vars.items() if k.startswith("workspace")})
    assert run_vars.get("workspace_access_mode") in ("workspace_only", "workspace_or_allowed"), run_vars.get("workspace_access_mode")
    definition = {"workspace_root": created["workspace_root"]}
    # the occurrence ended and its command tmp went with it: as at its admission, the folder exists
    Path(run_vars["workspace_command_tmpdir"]).mkdir(parents=True, exist_ok=True)
    assert seam_api.workspace_outside_assigned_root(definition, run_vars) is None
    for widened, why in (
        ({"workspace_access_mode": "all_except_ignored"}, "all_except_ignored"),
        ({"workspace_allowed_paths": [str(wide)]}, "may also reach"),
        ({"workspace_root": str(wide)}, "not in the automation's assigned folder"),
        ({"workspace_builtin_allow": [str(wide)]}, "built-in allowances"),
        ({"workspace_read_only_paths": [str(wide)]}, "read-only mounts"),
    ):
        problem = seam_api.workspace_outside_assigned_root(definition, {**run_vars, **widened})
        assert problem and why in problem, (widened, problem)
    assert seam_api.workspace_outside_assigned_root(definition, {k: v for k, v in run_vars.items() if k != "workspace_access_mode"}) is None, (
        "an absent access mode is the runtime's workspace_only")


def test_a_discussion_of_a_seats_occurrence_carries_no_seat_and_a_stored_seat_is_reported(
    stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AbstractRuntime 0.27.0: the discussion route forks an occurrence's inputs into a new run that acts for no seat
    (the gateway copies nothing back in), and a seat stored in an automation's definition before this fix is removed at
    admission with a `#SEAT:` line in the occurrence's warnings, which `GET /runs/{id}` shows."""
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env
    from office_seam_stub import write_office_bundle
    from test_r13w2_automation_follow_default import _run_now

    from abstractgateway.service import get_gateway_service

    def seat(definition, data):
        return {**data, "_runtime": {**(data.get("_runtime") or {}), "agora_agent": "office:seat-a"}}

    stub.RESOLVER["fn"] = seat
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    from abstractgateway.app import app

    with TestClient(app) as c:
        r = c.post("/api/gateway/automations", headers=HEADERS, json={
            "request_id": "seat-disc", "title": "seat", "target": {"bundle_ref": "office-stub@1.0.0", "flow_id": "echo", "input_data": {"prompt": "x"}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        aid = r.json()["automation_id"]
        # A definition written before the fix, with a stored seat (the runtime removes it at admission and says so).
        # Written only once the controller is parked at its wake wait: the runner does not tick a waiting run, so
        # this save cannot race a tick of the controller (the cause of an order-dependent failure before).
        from automations_fixtures import wait_until

        store = get_gateway_service().host.run_store
        wait_until(lambda: str(getattr(store.load(aid).status, "value", store.load(aid).status)) == "waiting" or None, timeout_s=30)
        controller = store.load(aid)
        controller.vars["_meta"]["automation"]["target"]["input_data"].setdefault("_runtime", {})["agora_agent"] = "old-stored-seat"
        store.save(controller)
        occ_vars = _run_now(c, aid, 1)
        assert occ_vars["_runtime"]["agora_agent"] == "office:seat-a", "the resolver's seat only"
        rows = c.get(f"/api/gateway/automations/{aid}/occurrences", headers=HEADERS).json()["items"]
        shown = c.get(f"/api/gateway/runs/{rows[0]['run_id']}", headers=HEADERS).json()
        assert any(str(w).startswith("#SEAT:") for w in (shown.get("flow_warnings") or [])), shown.get("flow_warnings")
        from abstractgateway.seam_api import plane_for_service
        from abstractgateway.security.principal import local_admin_principal

        plane = plane_for_service(get_gateway_service(), local_admin_principal())
        warnings = plane.run_warnings(rows[0]["run_id"])
        assert any(w.startswith("#SEAT:") for w in warnings), warnings
        assert warnings[: len(shown["flow_warnings"])] == [w.strip() for w in shown["flow_warnings"]], "the same lines as GET /runs/{id}"
        d = c.post(f"/api/gateway/automations/{aid}/discuss", headers=HEADERS, json={"request_id": "d1", "occurrence_index": rows[0]["index"], "prompt": "why?"})
        assert d.status_code == 200, d.text
        disc = store.load(d.json()["run_id"])
        assert "agora_agent" not in ((disc.vars or {}).get("_runtime") or {}), "a discussion acts for no seat"


# --- administrator settings: office.* in runtime_config -----------------------------------------


def test_office_settings_are_admin_settings_with_bounds_and_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from abstractgateway import seam_api
    from abstractgateway.runtime_config import OFFICE_SETTINGS
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service
    from automations_fixtures import HEADERS, gateway_env

    gateway_env(monkeypatch, tmp_path, runner=False)
    from abstractgateway.app import app

    expected = {
        "max_rooms_per_account": (20, 1, 500), "max_room_creations_per_hour": (10, 1, 1000),
        # no ceiling unless an administrator set one: a room created with no budget has none (the owner's rule)
        "max_room_budget_tokens": (0, 0, 1_000_000_000), "max_room_budget_turns": (0, 0, 100_000),
        "max_message_chars": (20_000, 1_000, 1_000_000), "max_material_chars": (200_000, 0, 10_000_000),
        "max_seat_turns_in_flight": (0, 0, 64), "snapshot_max_files": (5000, 10, 1_000_000),
        "snapshot_max_bytes": (104_857_600, 1_048_576, 10_737_418_240),
        "brownout_min_failures": (3, 1, 1000), "brownout_min_failure_percent": (20, 1, 100),
        "brownout_retry_after_s": (30, 1, 86_400),
        # no deadline unless an administrator set one (a timeout exists only when a person set it; abstractoffice 9666a4d)
        "floor_meeting_deadline_s": (0, 0, 86_400), "floor_meeting_max_seats": (8, 2, 20),
        "floor_meetings_per_day": (2, 1, 24),
    }
    assert {n: (d, lo, hi) for n, (_m, d, lo, hi) in OFFICE_SETTINGS.items()} == expected
    with TestClient(app) as c:
        plane = seam_api.plane_for_service(get_gateway_service(), local_admin_principal())
        assert plane.tick_workers == int(get_gateway_service().config.tick_workers)
        for name, (default, _lo, _hi) in expected.items():
            assert plane.admin_setting(name) == default, name
        for wrong in ("not_a_setting", "office.max_rooms_per_account"):
            with pytest.raises(seam_api.SeamError, match="ask for the bare name, one of brownout_min_failure_percent") as e_name:
                plane.admin_setting(wrong)
            assert e_name.value.reason_code == "unknown_setting"

        ok = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={"office.max_rooms_per_account": 3})
        assert ok.status_code == 200, ok.text
        assert plane.admin_setting("max_rooms_per_account") == 3
        shown = c.get("/api/gateway/admin/runtime-config", headers=HEADERS).json()["office"]["max_rooms_per_account"]
        assert (shown["value"], shown["source"]) == (3, "stored")
        for bad in (0, 501, "lots", True):
            r = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={"office.max_rooms_per_account": bad})
            assert r.status_code in (400, 422), (bad, r.text)
            assert "max_rooms_per_account" in r.text and "nothing was saved" in r.text
        assert plane.admin_setting("max_rooms_per_account") == 3, "a refused value changes nothing"
        for name, bad in (("brownout_min_failure_percent", 101), ("brownout_retry_after_s", 0), ("brownout_min_failures", 0)):
            r = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={f"office.{name}": bad})
            assert r.status_code in (400, 422) and name in r.text, (name, r.text)
        ok = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={"office.brownout_min_failure_percent": 50})
        assert ok.status_code == 200 and plane.admin_setting("brownout_min_failure_percent") == 50
        for name, bad in (("floor_meeting_deadline_s", -1), ("floor_meeting_deadline_s", 86_401), ("floor_meeting_max_seats", 1),
                          ("floor_meeting_max_seats", 21), ("floor_meetings_per_day", 0), ("floor_meetings_per_day", 25)):
            r = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={f"office.{name}": bad})
            assert r.status_code in (400, 422) and name in r.text, (name, bad, r.text)
        for name, value in (("floor_meeting_deadline_s", 60), ("floor_meeting_deadline_s", 0), ("floor_meeting_max_seats", 20),
                            ("floor_meetings_per_day", 24)):
            ok = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={f"office.{name}": value})
            assert ok.status_code == 200 and plane.admin_setting(name) == value, (name, ok.text)
        # The deadline row: 0 = no deadline, the default, and the row says so (the wording the admin route serves).
        deadline_row = c.get("/api/gateway/admin/runtime-config", headers=HEADERS).json()["office"]["floor_meeting_deadline_s"]
        assert (deadline_row["default"], deadline_row["min"]) == (0, 0) and "0 = no deadline" in deadline_row["meaning"], deadline_row
        unknown = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={"office.max_coffee": 1})
        assert unknown.status_code in (400, 422) and "unknown setting" in unknown.text
        cleared = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={"office.max_rooms_per_account": None})
        assert cleared.status_code == 200 and plane.admin_setting("max_rooms_per_account") == 20
        # The two budget ceilings: 0 = no ceiling, the default and a value an administrator may store; the admin
        # console's row (the `meaning` the admin route serves) says so in those words.
        office_rows = c.get("/api/gateway/admin/runtime-config", headers=HEADERS).json()["office"]
        for name, ceiling in (("max_room_budget_tokens", 10_000), ("max_room_budget_turns", 1)):
            assert (office_rows[name]["value"], office_rows[name]["source"], office_rows[name]["min"]) == (0, "default", 0), office_rows[name]
            assert "0 = no ceiling" in office_rows[name]["meaning"], office_rows[name]["meaning"]
            set_one = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={f"office.{name}": ceiling})
            assert set_one.status_code == 200 and plane.admin_setting(name) == ceiling, (name, set_one.text)
            back = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={f"office.{name}": 0})
            assert back.status_code == 200, (name, back.text)
            assert plane.admin_setting(name) == 0, "0 is a value an administrator may store: no ceiling"
            below = c.post("/api/gateway/admin/runtime-config", headers=HEADERS, json={f"office.{name}": -1})
            assert below.status_code in (400, 422) and "nothing was saved" in below.text, (name, below.text)


def test_an_upload_taking_an_office_bundle_id_in_any_spelling_or_case_is_refused(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import zipfile

    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env
    from office_seam_stub import write_office_bundle

    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    from abstractgateway.app import app

    def variant(manifest_key: str, bundle_id: str) -> bytes:
        src = write_office_bundle(tmp_path / f"variant-{manifest_key}-{bundle_id}", version="9.9.9")
        out = tmp_path / f"{manifest_key}-{bundle_id}.flow"
        with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
            for name in zin.namelist():
                data = zin.read(name)
                if name == "manifest.json":
                    manifest = json.loads(data)
                    manifest.pop("bundle_id", None)
                    manifest[manifest_key] = bundle_id
                    data = json.dumps(manifest).encode()
                zout.writestr(name, data)
        return out.read_bytes()

    with TestClient(app) as c:
        for key, bid in (("bundle_id", "office-stub"), ("bundleId", "office-stub"), ("bundle_id", "Office-Stub")):
            up = c.post("/api/gateway/bundles/upload", headers=HEADERS, data={"overwrite": "false", "reload": "true"},
                        files={"file": ("x.flow", variant(key, bid), "application/octet-stream")})
            assert up.status_code == 409 and up.json()["detail"]["reason_code"] == "bundle_id_reserved", (key, bid, up.text)


def test_the_workspace_check_refuses_a_linked_folder_and_unconfined_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import command_sandbox, seam_api

    real = tmp_path / "elsewhere"
    real.mkdir()
    link = tmp_path / "assigned"
    link.symlink_to(real, target_is_directory=True)
    linked = {"workspace_root": str(link), "workspace_access_mode": "workspace_only", "_runtime": {"allowed_tools": ["read_file"]}}
    assert "reached through a link" in (seam_api.workspace_outside_assigned_root({"workspace_root": str(link)}, linked) or "")

    folder = tmp_path / "plain"
    folder.mkdir()
    base = {"workspace_root": str(folder), "workspace_access_mode": "workspace_only"}
    definition = {"workspace_root": str(folder)}
    real_state = command_sandbox.state
    monkeypatch.setattr(command_sandbox, "state", lambda: {**real_state(), "kinds": {"allowed_only": "none", "any_except_denied": "none"},
                                                            "unsandboxed_commands_allowed": True, "line": "Unsandboxed commands allowed (flag)"})
    with_command = {**base, "_runtime": {"allowed_tools": ["read_file", "execute_command"]}}
    assert "commands are not confined" in (seam_api.workspace_outside_assigned_root(definition, with_command) or "")
    assert "commands are not confined" in (seam_api.workspace_outside_assigned_root(definition, base) or ""), "no ceiling = every tool"
    assert seam_api.workspace_outside_assigned_root(definition, {**base, "_runtime": {"allowed_tools": ["read_file"]}}) is None


def test_the_api_process_never_imports_the_package(tmp_path: Path) -> None:
    out = _app_probe("""
from abstractgateway.live_deltas import set_process_role
set_process_role('api')
from abstractgateway.app import app
import sys
print(json.dumps({"imported": sorted(m for m in sys.modules if m == "abstractoffice" or m.startswith("abstractoffice."))}))
""", env={}, tmp_path=tmp_path, stub_root=write_stub(tmp_path))
    assert out["imported"] == [], "the API process never imports the office package (nor opens its hub)"


def _seat_resolver(definition, data):
    """The stub adapter's per-occurrence answer: the seat of the occurrence (an office occurrence without one is
    refused at admission)."""
    rt = dict(data.get("_runtime") or {})
    rt["agora_agent"] = "office:seat-a"
    return {**data, "_runtime": rt}


def _office_turn_tree(c, aid: str, headers: dict) -> list:
    """Run one occurrence of an office automation now; its run and every sub-run, root first."""
    from automations_fixtures import wait_until

    r = c.post(f"/api/gateway/automations/{aid}/commands", headers=headers, json={"command_id": f"turn-{aid[:8]}", "type": "automation.run_now"})
    assert r.status_code == 200, r.text
    rows = wait_until(lambda: [o for o in c.get(f"/api/gateway/automations/{aid}/occurrences", headers=headers).json()["items"]
                               if o.get("run_id") and o["status"] in ("completed", "failed")] or None, timeout_s=30)
    root = rows[0]["run_id"]
    tree, queue = [], [root]
    while queue:
        rid = queue.pop(0)
        tree.append(rid)
        queue += [k["run_id"] for k in c.get("/api/gateway/runs", headers=headers, params={"parent_run_id": rid}).json()["items"]]
    return tree


def test_run_view_answers_the_view_of_an_office_run_tree_and_refuses_any_other_run(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, write_echo_bundle
    from office_seam_stub import write_office_bundle

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    stub.RESOLVER["fn"] = _seat_resolver
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    other_ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app) as c:
        def create(rid, ref, flow):
            r = c.post("/api/gateway/automations", headers=HEADERS, json={"request_id": rid, "title": rid,
                       "target": {"bundle_ref": ref, "flow_id": flow, "input_data": {"prompt": "x"}},
                       "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
            assert r.status_code == 200, r.text
            return r.json()["automation_id"]

        office_aid = create("seat-turn", "office-stub@1.0.0", "turn")
        other_aid = create("plain-turn", other_ref, "echo")
        tree = _office_turn_tree(c, office_aid, HEADERS)
        assert len(tree) >= 2, (tree, c.get(f"/api/gateway/runs/{tree[0]}", headers=HEADERS).json())  # the turn's run and its sub-run
        plane = seam_api.plane_for_service(get_gateway_service(), local_admin_principal())
        view = plane.run_view(tree[0])
        assert view == c.get(f"/api/gateway/runs/{tree[0]}/view", headers=HEADERS).json()  # the route's own body
        rows = {r["run_id"]: r for r in view["runs"]}
        assert set(tree) == set(rows), (tree, view["runs"])  # every run of the turn, named with its parent
        assert rows[tree[0]]["parent_run_id"] is None and rows[tree[1]]["parent_run_id"] == tree[0]
        assert plane.run_view(tree[1])["root_run_id"] == tree[1]  # a sub-run of the turn is the office's too
        other_run = _office_turn_tree(c, other_aid, HEADERS)[0]
        for refused in (other_run, "no-such-run"):
            with pytest.raises(seam_api.SeamError) as e:
                plane.run_view(refused)
            assert e.value.status == 404 and e.value.reason_code == "run_not_found"


def test_a_plain_user_reads_the_runs_of_their_own_office_seat_and_nobody_else_does(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What the app's workstation reads (`gateway-run-reads.md`): a plain account reads `/runs/{id}`, `/view`,
    `/ledger` and `/input_data` for every run of its own office seat's turn, sub-runs included; another account gets
    404 on each (its plane does not hold them)."""
    from fastapi.testclient import TestClient

    from automations_fixtures import gateway_env
    from office_seam_stub import write_office_bundle

    stub.RESOLVER["fn"] = _seat_resolver
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    admin = {"Authorization": "Bearer t"}
    from abstractgateway.app import app

    with TestClient(app) as c:
        def user(uid):
            r = c.post("/api/gateway/admin/users", headers=admin, json={"user_id": uid, "roles": ["user"], "runtime_id": uid})
            assert r.status_code == 200, r.text
            return {"Authorization": "Bearer " + r.json()["token"]}

        alice, bob = user("alice"), user("bob")
        r = c.post("/api/gateway/automations", headers=alice, json={"request_id": "seat", "title": "seat",
                   "target": {"bundle_ref": "office-stub@1.0.0", "flow_id": "turn", "input_data": {"prompt": "x"}},
                   "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        assert r.status_code == 200, r.text
        tree = _office_turn_tree(c, r.json()["automation_id"], alice)
        assert len(tree) >= 2, tree
        for rid in tree:
            for path in ("", "/view", "/ledger", "/input_data"):
                assert c.get(f"/api/gateway/runs/{rid}{path}", headers=alice).status_code == 200, (rid, path)
                assert c.get(f"/api/gateway/runs/{rid}{path}", headers=bob).status_code == 404, (rid, path)


def test_a_scheduled_office_automation_reaches_the_resolver_and_serves_its_schedule(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A floor's meeting schedule (contract abstractoffice collaboration-between-rooms.md section 4): an automation of the
    person's account, created through the office's request plane, with a `schedule@2` trigger and a target in the
    office's own bundles. Its next run and schedule sentence are served as for any scheduled automation; an occurrence
    reaches the office's resolver (with no seat in its answer, the run simply runs); the person changes and removes it."""
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, wait_until
    from office_seam_stub import write_office_bundle

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    seen: list = []

    def meeting(definition, data):
        seen.append((definition.get("automation_id"), (definition.get("trigger") or {}).get("source_id")))
        return data  # no seat: a meeting's flow has no agent, tool or network

    stub.RESOLVER["fn"] = meeting
    stub.BUNDLES["paths"] = [write_office_bundle(tmp_path / "office-bundles")]
    gateway_env(monkeypatch, tmp_path, runner=True)
    from abstractgateway.app import app

    with TestClient(app) as c:
        person = seam_api.RequestPlane(get_gateway_service(), local_admin_principal())
        created = person.create_automation({
            "request_id": "floor-1-meetings", "title": "floor 1 meeting",
            "target": {"bundle_ref": "office-stub@1.0.0", "flow_id": "echo", "input_data": {
                "prompt": "meet", "workspace": {"posture": "allowed_only", "default_mode": "rw", "folders": []}}},
            "trigger": {"source_id": "schedule", "source_version": 2, "config": {"kind": "daily", "at": "08:00"}}})
        aid = created["automation_id"]
        summary = person.get_automation(aid)["summary"]
        assert summary.get("next_run_at") and summary.get("schedule_text"), summary
        first_next = summary["next_run_at"]
        # an occurrence (run now, as the schedule would) reaches the office's resolver
        r = c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS, json={"command_id": "now-1", "type": "automation.run_now"})
        assert r.status_code == 200, r.text
        row = wait_until(lambda: (lambda rows: rows[0] if rows and rows[0]["status"] in ("completed", "failed") else None)(
            person.list_occurrences(aid)["items"]), timeout_s=30)
        assert row["status"] == "completed", row
        assert (aid, "schedule") in seen, seen
        # the person changes the time, then removes the schedule
        person.revise_automation(aid, command_id="at-9", changes={"trigger": {"source_id": "schedule", "source_version": 2, "config": {"kind": "daily", "at": "09:00"}}})
        wait_until(lambda: person.get_automation(aid)["summary"].get("next_run_at") not in (None, first_next), timeout_s=15)
        person.archive_automation(aid, command_id="remove-1")
        wait_until(lambda: person.get_automation(aid)["summary"].get("status") == "archived", timeout_s=15)


# --- the stub leaves no trace --------------------------------------------------------------------


def test_the_stub_package_does_not_outlive_its_test_in_the_trigger_registry() -> None:
    """The runtime discovers its trigger sources once per process. The tests above ran gateways with the stub package
    in place of `abstractoffice` (no `abstractoffice.source`): the real office's `office.hub@1` was recorded
    unavailable then. That record ends with the test that made it (conftest `_abstractoffice_only_when_asked`
    forgets the discovery at each test's end); here, after them, the real package's source is available again. Red
    with the reset removed: `office.hub` listed unavailable, "ModuleNotFoundError: No module named
    'abstractoffice.source'" (and test_r16w1_calendar_schedule::test_trigger_sources_list_schedule_v2 reads an item
    without a version)."""
    pytest.importorskip("abstractoffice.source", reason="the real abstractoffice is not installed")
    from abstractruntime.triggers.registry import trigger_sources

    hub = [s for s in trigger_sources() if (s.get("descriptor") or {}).get("id") == "office.hub" or s.get("name") == "office.hub"]
    assert hub, "the real office declares the trigger source office.hub"
    assert hub[0]["available"], f"office.hub is available after the stub tests: {hub[0]}"
