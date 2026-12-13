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
        assert "does not export tool_schemas, bundle_paths, occurrence_resolver, start, stop" in seam.office_unavailable_reason()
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


def test_a_plane_whose_tools_are_not_declared_does_not_start(stub, gw) -> None:  # noqa: F811
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    svc = get_gateway_service()
    seam.office_stop(svc)
    stops = len(stub.CALLS["stop"])
    stub.DECLARE["on"] = False
    with pytest.raises(seam.OfficeSeamError) as e:
        seam.office_start(svc, local_admin_principal())
    assert e.value.reason_code == "office_tools_unstamped" and "office_stub_post" in str(e.value)
    assert len(stub.CALLS["stop"]) == stops + 1, "stop is called before the plane's start fails"


def test_a_failing_adapter_start_fails_the_plane_by_name(stub, gw) -> None:  # noqa: F811
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service

    svc = get_gateway_service()
    seam.office_stop(svc)
    stub.START_RAISES["exc"] = RuntimeError("hub file locked")
    with pytest.raises(seam.OfficeSeamError, match="office_start_failed: .*hub file locked"):
        seam.office_start(svc, local_admin_principal())


def test_a_taken_tool_name_or_a_schema_mismatch_fails_the_plane(stub, tmp_path: Path) -> None:
    with pytest.raises(seam.OfficeSeamError) as e:
        seam.office_tool_map({"office_stub_post"}, data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin")
    assert e.value.reason_code == "office_tool_name_collision"
    with pytest.raises(seam.OfficeSeamError) as e2:
        seam.office_tool_specs({"office_stub_post"})
    assert e2.value.reason_code == "office_tool_name_collision"
    stub.SCHEMA_NAMES["names"] = ["office_stub_other"]
    with pytest.raises(seam.OfficeSeamError) as e3:
        seam.office_tool_map(set(), data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin")
    assert e3.value.reason_code == "office_tool_schema_mismatch"


def test_the_runtimes_http_agora_tools_and_an_office_tool_never_share_a_name(stub, tmp_path: Path) -> None:
    """The reviewer's case: env-enabled HTTP `agora_*` tools must not win over a same-named office tool."""
    stub.TOOL_NAMES["names"] = ["agora_post_message"]
    stub.SCHEMA_NAMES["names"] = ["agora_post_message"]
    with pytest.raises(seam.OfficeSeamError, match="office_tool_name_collision"):
        seam.office_tool_map({"agora_post_message", "read_skill"}, data_dir=tmp_path, artifact_store=object(), tenant="default", user="admin")


# --- the occurrence resolver: workspaces first, then the adapter, the four-key rule ----------


def _workspaces(definition: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(input_data)
    out["workspace_access_mode"] = "workspace_only"
    return out


@pytest.mark.parametrize("write", [
    {"_runtime": {"agora_agent": "seat-a"}},
    {"_runtime": {"agora_agent": "seat-a", "provider": "p", "model": "m", "thinking": "high"}},
])
def test_the_resolver_may_set_the_seat_and_its_model_settings(write: Dict[str, Any]) -> None:
    from abstractgateway.automation_workspace_resolver import compose_occurrence_resolvers

    def seat(definition, data):
        rt = dict(data.get("_runtime") or {})
        rt.update(write["_runtime"])
        return {**data, "_runtime": rt}

    out = compose_occurrence_resolvers(_workspaces, [("abstractoffice", seat)])({"automation_id": "a1"}, {"prompt": "x"})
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

    resolve = compose_occurrence_resolvers(_workspaces, [("abstractoffice", bad)])
    with pytest.raises(OccurrenceResolverError, match=f"occurrence_resolver_overreach: .*{key.replace('.', '[.]')}"):
        resolve({"automation_id": "a1"}, {"prompt": "x"})


def test_the_resolver_must_answer_a_dict() -> None:
    from abstractgateway.automation_workspace_resolver import OccurrenceResolverError, compose_occurrence_resolvers

    with pytest.raises(OccurrenceResolverError, match="returned NoneType"):
        compose_occurrence_resolvers(_workspaces, [("abstractoffice", lambda d, i: None)])({}, {"prompt": "x"})


def test_an_occurrence_carries_the_seat_the_resolver_stamped(stub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env, write_echo_bundle
    from test_r13w2_automation_follow_default import _run_now

    seen: Dict[str, Any] = {}

    def seat(definition, data):
        seen["automation_id"] = definition.get("automation_id")
        rt = dict(data.get("_runtime") or {})
        rt["agora_agent"] = "seat-a"
        return {**data, "_runtime": rt}

    stub.RESOLVER["fn"] = seat
    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app) as c:
        r = c.post("/api/gateway/automations", headers=HEADERS, json={
            "request_id": "seat-stamp", "title": "seat",
            "target": {"bundle_ref": ref, "flow_id": "echo", "input_data": {"prompt": "x", "_runtime": {"agora_agent": "client-pick"}}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        assert r.status_code == 200, r.text
        aid = r.json()["automation_id"]
        from abstractruntime.core.models import EffectType

        from abstractgateway.service import get_gateway_service

        dispatch = get_gateway_service().host.runtime._handlers[EffectType.START_SUBWORKFLOW]
        assert dispatch.__name__ == "_guarded_start_subworkflow", "the occurrence is dispatched through the gateway's wrapper"
        run_vars = _run_now(c, aid, 1)
    assert run_vars["_runtime"]["agora_agent"] == "seat-a", "the server's seat, never the client's"
    assert seen["automation_id"] == aid, "the runtime hands the resolver the automation's own id"
    assert "workspace_root" in run_vars, "the workspace resolver still ran"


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
    assert "/api/gateway/office/echo" in out["paths"]


def test_the_api_process_of_a_split_gateway_answers_a_named_503(tmp_path: Path) -> None:
    prelude = "from abstractgateway.live_deltas import set_process_role\nset_process_role('api')"
    out = _app_probe(_PROBE.format(prelude=prelude), env={}, tmp_path=tmp_path, stub_root=write_stub(tmp_path))
    assert out["signed"] == 503 and out["body"]["detail"]["reason_code"] == "office_split_mode_unsupported", out
    assert "/api/gateway/office/echo" not in out["paths"], "the adapter's router is never mounted in the API process"


def test_a_required_office_that_does_not_load_answers_a_named_503(tmp_path: Path) -> None:
    out = _app_probe(_PROBE.format(prelude=""), env={seam.ENV_REQUIRED: "1"}, tmp_path=tmp_path, stub_root=None)
    assert out["signed"] == 503 and out["body"]["detail"]["reason_code"] == "office_unavailable", out
    assert "AbstractOffice is not installed" in out["body"]["detail"]["message"]


# --- the plane facade (seam_api.GatewayPlane) --------------------------------------------------


def test_the_plane_facade_creates_seats_appends_and_wakes_with_the_routes_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from abstractgateway import seam_api
    from abstractgateway.security.principal import local_admin_principal
    from abstractgateway.service import get_gateway_service
    from automations_fixtures import gateway_env, write_echo_bundle

    assert sorted(seam_api.__all__) == ["GatewayPlane", "SeamError", "process_role", "request_plane"]
    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app

    with TestClient(app):
        plane = seam_api.plane_for_service(get_gateway_service(), local_admin_principal())
        assert plane.data_dir.is_dir() and plane.user and plane.tenant
        assert not hasattr(plane, "start_run") and not hasattr(plane, "runtime") and not hasattr(plane, "host")

        conn = plane.create_connection(source_id="webhook.received", source_version=1, config={}, label="seat-a")
        cid = conn["connection_id"]
        assert plane.get_connection(cid)["connection_id"] == cid
        assert [c["connection_id"] for c in plane.list_connections(source_id="webhook.received")] == [cid]
        assert plane.get_connection("tc_" + "0" * 32) is None

        first = plane.append_trigger_event(cid, event_id="e1", data={"seat_id": "a"}, dedupe_key="a:sig:1")
        again = plane.append_trigger_event(cid, event_id="e2", data={"seat_id": "a"}, dedupe_key="a:sig:1")
        assert first == {"appended": True, "duplicate": False} and again == {"appended": False, "duplicate": True}
        inbox = get_gateway_service().host.runtime.event_inbox
        [event] = [e for e in inbox.read(stream=f"trigger:{cid}") if (e.get("payload") or e).get("dedupekey") == "a:sig:1"] or [None]
        assert event is not None and (event.get("payload") or event)["abstracttrust"] == "untrusted", "a webhook source is untrusted: derived, not chosen"
        assert plane.wake_connection(cid) == []

        created = plane.create_automation({
            "request_id": "seat-a", "title": "seat a",
            "target": {"bundle_ref": ref, "flow_id": "echo", "input_data": {"prompt": "x", "_runtime": {"agora_agent": "client-pick"}}},
            "trigger": {"source_id": "manual", "source_version": 1, "config": {}}})
        aid = created["automation_id"]
        detail = plane.get_automation(aid)
        assert "agora_agent" not in (detail["definition"]["target"]["input_data"].get("_runtime") or {}), "the route's allow-list applies"
        from automations_fixtures import wait_until

        assert plane.pause_automation(aid, command_id="p1")
        wait_until(lambda: plane.get_automation(aid)["summary"].get("status") == "paused" or None, timeout_s=30)
        assert plane.resume_automation(aid, command_id="r1")
        with pytest.raises(seam_api.SeamError) as e:
            plane.revise_automation("not-an-automation", command_id="x", changes={"title": "y"})
        assert e.value.status == 404
        with pytest.raises(seam_api.SeamError) as e2:
            plane.update_connection(cid, status="exploded")
        assert e2.value.reason_code == "invalid_connection"
