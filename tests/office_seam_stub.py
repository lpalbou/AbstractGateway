"""A stub `abstractoffice.gateway` (contract `abstractoffice/untracked/contracts/gateway-seam.md`), written as a real
package into a test's folder so the seam's own import path is exercised (tests/test_abstractoffice_seam.py)."""

from __future__ import annotations

import sys
from pathlib import Path

STUB_GATEWAY = '''
from fastapi import APIRouter, Request

from abstractgateway.seam_api import request_plane

TOOL = "office_stub_post"
CALLS = {"tool_map": [], "start": [], "stop": [], "resolver": []}
RESOLVER = {"fn": None}
SCHEMA_NAMES = {"names": None}
TOOL_NAMES = {"names": None}
START_RAISES = {"exc": None}
TOOL_MAP_RAISES = {"exc": None}
BUNDLES = {"paths": []}
trigger_source_ids = ("webhook.received",)
REGISTRATION = {"handle": None}
DECLARE = {"on": True}

router = APIRouter()
write_router = APIRouter()


@router.get("/whoami")
def whoami(request: Request):
    plane = request_plane(request)
    return {"tenant": plane.tenant, "user": plane.user}


def _write(request: Request):
    request_plane(request)
    return {"ok": True}


# The package's six write routes (office-write-routes.md), as the gateway's authorization contract sees them.
write_router.add_api_route("/rooms", _write, methods=["POST"])
write_router.add_api_route("/rooms/{room}/messages", _write, methods=["POST"])
write_router.add_api_route("/rooms/{room}/power", _write, methods=["PUT"])
write_router.add_api_route("/rooms/{room}/seats/{seat}/profile", _write, methods=["PUT"])
write_router.add_api_route("/rooms/{room}/upgrade", _write, methods=["POST"])
write_router.add_api_route("/rooms/{room}/close", _write, methods=["POST"])


def _post(*, text: str = "", _agora_agent: str = "", _runtime_call_id: str = ""):
    if not _agora_agent:
        raise ValueError("no seat")
    return {"seat": _agora_agent, "call_id": _runtime_call_id, "text": text}


def tool_map(*, data_dir, artifact_store, tenant, user):
    if TOOL_MAP_RAISES["exc"] is not None:
        raise TOOL_MAP_RAISES["exc"]
    CALLS["tool_map"].append({"data_dir": str(data_dir), "tenant": tenant, "user": user})
    names = TOOL_NAMES["names"] or [TOOL]
    return {n: _post for n in names}


def tool_schemas():
    names = SCHEMA_NAMES["names"] or [TOOL]
    return [{"name": n, "description": "Post to the room (stub).",
             "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}
            for n in names]


def bundle_paths(root_data_dir):
    return list(BUNDLES["paths"])


def occurrence_resolver(*, data_dir, tenant, user):
    CALLS["resolver"].append({"data_dir": str(data_dir), "tenant": tenant, "user": user})
    return RESOLVER["fn"]


def start(plane):
    if START_RAISES["exc"] is not None:
        raise START_RAISES["exc"]
    if DECLARE["on"]:
        from abstractruntime.core.tool_stamps import register_stamped_tools

        REGISTRATION["handle"] = register_stamped_tools(
            TOOL_NAMES["names"] or [TOOL], effect_class="read", network_reach="none", seat=True, call_id=True)
    CALLS["start"].append(plane)


def stop(plane):
    from abstractruntime.core.tool_stamps import unregister_stamped_tools

    if REGISTRATION["handle"] is not None:
        unregister_stamped_tools(REGISTRATION["handle"])
        REGISTRATION["handle"] = None
    CALLS["stop"].append(plane)
'''


def write_office_bundle(root: Path, *, bundle_id: str = "office-stub", version: str = "1.0.0") -> Path:
    """A bundle shipped by the stub adapter (its `bundle_paths`): the echo flow under the office's own bundle id, and
    `turn`, a flow that runs `echo` as a sub-run (a seat's turn is a tree of runs)."""
    import json
    import zipfile

    from automations_fixtures import echo_flow

    x_in, x_out = {"id": "exec-in", "label": "", "type": "execution"}, {"id": "exec-out", "label": "", "type": "execution"}
    turn = {"id": "turn", "name": "turn", "entryNode": "start", "nodes": [
        {"id": "start", "type": "on_flow_start", "data": {"nodeType": "on_flow_start", "outputs": [x_out]}},
        {"id": "sub", "type": "subflow", "data": {"nodeType": "subflow", "subflowId": "echo", "inputs": [x_in], "outputs": [x_out]}},
        {"id": "end", "type": "on_flow_end", "data": {"nodeType": "on_flow_end", "inputs": [x_in]}},
    ], "edges": [
        {"source": "start", "sourceHandle": "exec-out", "target": "sub", "targetHandle": "exec-in"},
        {"source": "sub", "sourceHandle": "exec-out", "target": "end", "targetHandle": "exec-in"},
    ]}
    # `try`: a person's one command (contract product-preview.md 6b): the start's `tool_calls` straight into one
    # tool_calls node, its results the flow's output.
    try_flow = {"id": "try", "name": "try", "entryNode": "start", "nodes": [
        {"id": "start", "type": "on_flow_start", "data": {"nodeType": "on_flow_start", "outputs": [
            x_out, {"id": "tool_calls", "label": "tool_calls", "type": "array"}]}},
        {"id": "tools", "type": "tool_calls", "data": {"nodeType": "tool_calls", "inputs": [
            x_in, {"id": "tool_calls", "label": "tool_calls", "type": "array"}],
            "outputs": [x_out, {"id": "results", "label": "results", "type": "array"}]}},
        {"id": "end", "type": "on_flow_end", "data": {"nodeType": "on_flow_end", "inputs": [
            x_in, {"id": "results", "label": "results", "type": "array"}]}},
    ], "edges": [
        {"source": "start", "sourceHandle": "exec-out", "target": "tools", "targetHandle": "exec-in"},
        {"source": "start", "sourceHandle": "tool_calls", "target": "tools", "targetHandle": "tool_calls"},
        {"source": "tools", "sourceHandle": "exec-out", "target": "end", "targetHandle": "exec-in"},
        {"source": "tools", "sourceHandle": "results", "target": "end", "targetHandle": "results"},
    ]}
    # `turn_try`: a person's command run in a SUB-run (the shape of a seat's turn: the agent's run below the seat
    # flow's), so what crosses the hop (`_runtime`, host_values_cross_the_hop) is what the command sees.
    turn_try = {"id": "turn_try", "name": "turn_try", "entryNode": "start", "nodes": [
        {"id": "start", "type": "on_flow_start", "data": {"nodeType": "on_flow_start", "outputs": [
            x_out, {"id": "tool_calls", "label": "tool_calls", "type": "array"}]}},
        {"id": "sub", "type": "subflow", "data": {"nodeType": "subflow", "subflowId": "try", "inputs": [
            x_in, {"id": "tool_calls", "label": "tool_calls", "type": "array"}],
            "outputs": [x_out, {"id": "results", "label": "results", "type": "array"}]}},
        {"id": "end", "type": "on_flow_end", "data": {"nodeType": "on_flow_end", "inputs": [
            x_in, {"id": "results", "label": "results", "type": "array"}]}},
    ], "edges": [
        {"source": "start", "sourceHandle": "exec-out", "target": "sub", "targetHandle": "exec-in"},
        {"source": "start", "sourceHandle": "tool_calls", "target": "sub", "targetHandle": "tool_calls"},
        {"source": "sub", "sourceHandle": "exec-out", "target": "end", "targetHandle": "exec-in"},
        {"source": "sub", "sourceHandle": "results", "target": "end", "targetHandle": "results"},
    ]}
    path = root / f"{bundle_id}@{version}.flow"
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({
            "bundle_format_version": "1", "bundle_id": bundle_id, "bundle_version": version,
            "created_at": "2026-12-13T00:00:00+00:00",
            "entrypoints": [{"flow_id": "echo", "name": "echo", "description": "", "interfaces": []},
                            {"flow_id": "turn", "name": "turn", "description": "", "interfaces": []},
                            {"flow_id": "try", "name": "try", "description": "", "interfaces": []},
                            {"flow_id": "turn_try", "name": "turn_try", "description": "", "interfaces": []}],
            "flows": {"echo": "flows/echo.json", "turn": "flows/turn.json", "try": "flows/try.json", "turn_try": "flows/turn_try.json"},
            "artifacts": {}, "assets": {}, "metadata": {}}))
        zf.writestr("flows/echo.json", json.dumps(echo_flow()))
        zf.writestr("flows/turn.json", json.dumps(turn))
        zf.writestr("flows/try.json", json.dumps(try_flow))
        zf.writestr("flows/turn_try.json", json.dumps(turn_try))
    return path


def write_stub(root: Path, *, gateway_source: str = STUB_GATEWAY) -> Path:
    pkg = root / "office_stub" / "abstractoffice"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "gateway.py").write_text(gateway_source, encoding="utf-8")
    return root / "office_stub"


def forget_stub_modules() -> None:
    for name in [n for n in sys.modules if n == "abstractoffice" or n.startswith("abstractoffice.")]:
        del sys.modules[name]
