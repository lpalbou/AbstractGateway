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
REGISTRATION = {"handle": None}
DECLARE = {"on": True}

router = APIRouter()


@router.get("/office/whoami")
def whoami(request: Request):
    plane = request_plane(request)
    return {"tenant": plane.tenant, "user": plane.user}


@router.post("/office/echo")
def echo(request: Request, body: dict):
    request_plane(request)
    return {"echo": body}


def _post(*, text: str = "", _agora_agent: str = "", _runtime_call_id: str = ""):
    if not _agora_agent:
        raise ValueError("no seat")
    return {"seat": _agora_agent, "call_id": _runtime_call_id, "text": text}


def tool_map(*, data_dir, artifact_store, tenant, user):
    CALLS["tool_map"].append({"data_dir": str(data_dir), "tenant": tenant, "user": user})
    names = TOOL_NAMES["names"] or [TOOL]
    return {n: _post for n in names}


def tool_schemas():
    names = SCHEMA_NAMES["names"] or [TOOL]
    return [{"name": n, "description": "Post to the room (stub).",
             "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}
            for n in names]


def bundle_paths(root_data_dir):
    return []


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


def write_stub(root: Path, *, gateway_source: str = STUB_GATEWAY) -> Path:
    pkg = root / "office_stub" / "abstractoffice"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "gateway.py").write_text(gateway_source, encoding="utf-8")
    return root / "office_stub"


def forget_stub_modules() -> None:
    for name in [n for n in sys.modules if n == "abstractoffice" or n.startswith("abstractoffice.")]:
        del sys.modules[name]
