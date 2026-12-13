"""The optional AbstractOffice integration (the `abstractoffice` Python package, when installed).

AbstractGateway has no plugin loader; like `abstractnote_seam.py` this module is one explicit seam. Its contract,
both sides, is `abstractoffice/untracked/contracts/gateway-seam.md`. With `abstractoffice.gateway` importable:

- its `router` is mounted under `/api/gateway` (app.py), in the `combined` role only;
- its tools are bound to each plane (`hosts/bundle_host.py`, beside AbstractNote's) and their schemas join the
  Agent node's tool registry (`_build_gateway_react_logic`); a name already taken fails the plane's start
  (`office_tool_name_collision`): nothing is merged silently. Nothing is added to the static auto-approve set: a
  seat's tools are pre-approved by its automation's per-run grant, elsewhere they ask;
- its workflows load as framework bundles in every plane's private registry;
- its occurrence resolver is composed after the gateway's workspace resolver, under the four-key rule
  (`automation_workspace_resolver.py`);
- `start(plane)` / `stop(plane)` run with each plane's runner (service.py), then the gateway verifies that the
  runtime stamps every office tool (`check_tools_stamped`).

Without the package every function answers "nothing" and the gateway behaves exactly as before. A missing or broken
package never fails the boot. `ABSTRACTGATEWAY_OFFICE=1` says the office is required: then a missing package mounts a
router answering 503 `office_unavailable` and the planes' boot warnings say why. In the `api` role (split mode) the
seam never calls the adapter and mounts a router answering 503 `office_split_mode_unsupported`.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

logger = logging.getLogger(__name__)

ENV_REQUIRED = "ABSTRACTGATEWAY_OFFICE"
#: What `abstractoffice.gateway` must export (contract section 2).
REQUIRED_EXPORTS = ("router", "tool_map", "tool_schemas", "bundle_paths", "occurrence_resolver", "start", "stop")

_lock = threading.Lock()
_state: Dict[str, Any] = {}
#: data_dir -> the tool names bound for that plane (checked against the runtime's stamps at start).
_plane_tools: Dict[str, List[str]] = {}
#: data_dir -> the plane facade handed to `start` (the same object goes to `stop`).
_started: Dict[str, Any] = {}


def _key(data_dir: Any) -> str:
    return str(Path(str(data_dir)).expanduser().resolve())


class OfficeSeamError(RuntimeError):
    """A configuration error of the office seam; fails the plane's start."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(f"{reason_code}: {message}")
        self.reason_code = reason_code
        self.message = message


def _load() -> Optional[Any]:
    with _lock:
        if "module" not in _state:
            module = None
            reason = None
            try:
                import abstractoffice.gateway as module  # type: ignore[no-redef]

                missing = [n for n in REQUIRED_EXPORTS if not hasattr(module, n)]
                if missing:
                    reason = f"abstractoffice.gateway does not export {', '.join(missing)}"
                    module = None
            except ImportError as e:
                reason = f"AbstractOffice is not installed ({e})"
            except Exception as e:  # noqa: BLE001 - a broken package must not take the gateway down
                reason = f"AbstractOffice is installed but cannot be loaded ({type(e).__name__}: {e})"
            _state["module"] = module
            _state["reason"] = reason
            if module is not None:
                logger.info("AbstractOffice is installed: office routes, tools, workflows and seat stamps are enabled")
            elif office_required():
                logger.error("The office is required (%s=1) but unavailable: %s", ENV_REQUIRED, reason)
            else:
                logger.info("%s: the office integration is off", reason)
        return _state["module"]


def office_required() -> bool:
    import os

    return str(os.environ.get(ENV_REQUIRED, "")).strip().lower() in {"1", "true", "yes", "on"}


def office_available() -> bool:
    return _load() is not None


def office_unavailable_reason() -> Optional[str]:
    _load()
    return _state.get("reason")


def office_boot_warning() -> Optional[str]:
    """The line every plane's boot warnings carry when the office is required and unavailable."""
    if office_required() and not office_available():
        return f"#FALLBACK office disabled: {office_unavailable_reason()}"
    return None


def _refusing_router(reason_code: str, message: str) -> Any:
    from fastapi import APIRouter
    from fastapi.responses import JSONResponse

    router = APIRouter()

    @router.api_route("/office", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    @router.api_route("/office/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def office_refused(rest: str = "") -> Any:
        return JSONResponse(status_code=503, content={"detail": {"reason_code": reason_code, "message": message}})

    return router


def office_router() -> Optional[Any]:
    """What app.py mounts under `/api/gateway` (None: nothing)."""
    from .split_mode import role

    process = role()
    if process == "api":
        if not (office_available() or office_required()):
            return None
        return _refusing_router(
            "office_split_mode_unsupported",
            "The office runs in a combined gateway only for now (abstractgateway serve); this is the API process of a split gateway.",
        )
    if process == "runner":
        return None
    module = _load()
    if module is None:
        if office_required():
            return _refusing_router("office_unavailable", f"The office is not available: {office_unavailable_reason()}")
        return None
    return module.router


def office_tool_map(existing: Iterable[str], *, data_dir: Path, artifact_store: Any, tenant: str, user: str) -> Dict[str, Callable[..., Any]]:
    """The plane's office tools ({} without the adapter). Raises OfficeSeamError when a name is already taken by
    `existing` (the plane's tool map so far) or when the tools and their schemas do not name the same tools."""
    module = _load()
    if module is None:
        return {}
    tools = dict(module.tool_map(data_dir=Path(data_dir), artifact_store=artifact_store, tenant=str(tenant), user=str(user)))
    taken = sorted(set(tools) & set(existing))
    if taken:
        raise OfficeSeamError("office_tool_name_collision", f"office tools {taken} are already tools of this plane")
    schema_names = {str(s.get("name") or "") for s in module.tool_schemas()}
    if schema_names != set(tools):
        raise OfficeSeamError(
            "office_tool_schema_mismatch",
            f"tool_map names {sorted(tools)} and tool_schemas names {sorted(schema_names)} differ",
        )
    with _lock:
        _plane_tools[_key(data_dir)] = sorted(tools)
    return tools


def office_tool_specs(existing: Iterable[str]) -> List[Dict[str, Any]]:
    """The office tools' schemas for the Agent node's registry ([] without the adapter). Raises OfficeSeamError when
    a name is already in the registry (`existing`)."""
    module = _load()
    if module is None:
        return []
    specs = [dict(s) for s in module.tool_schemas()]
    taken = sorted({str(s.get("name") or "") for s in specs} & set(existing))
    if taken:
        raise OfficeSeamError("office_tool_name_collision", f"office tool schemas {taken} are already in the Agent tool registry")
    return specs


def office_bundle_paths(root_data_dir: Path) -> List[Path]:
    module = _load()
    if module is None:
        return []
    return [Path(p) for p in module.bundle_paths(Path(root_data_dir))]


def office_occurrence_resolver(*, data_dir: Path, tenant: str, user: str) -> Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]]:
    module = _load()
    if module is None:
        return None
    resolver = module.occurrence_resolver(data_dir=Path(data_dir), tenant=str(tenant), user=str(user))
    if resolver is not None and not callable(resolver):
        raise OfficeSeamError("office_resolver_invalid", "occurrence_resolver returned something that is not callable")
    return resolver


def check_tools_stamped(names: Iterable[str]) -> None:
    """Every office tool must be declared to the runtime by the adapter (the seat, the call id and the tool's facts).
    The ONE place that calls the runtime's check (`abstractruntime.core.tool_stamps.require_stamped_tools`), turned
    into the seam's named error."""
    wanted = sorted(set(names))
    if not wanted:
        return
    try:
        from abstractruntime.core.tool_stamps import ToolStampError, require_stamped_tools
    except ImportError as e:
        raise OfficeSeamError("office_tools_unstamped", f"this AbstractRuntime has no tool stamp registry ({e})") from None
    try:
        require_stamped_tools(wanted)
    except ToolStampError as e:
        raise OfficeSeamError("office_tools_unstamped", str(e)) from None


def office_start(service: Any, principal: Any) -> None:
    """After a plane's runner started: the adapter's `start(plane)`, then the stamp check. Raises OfficeSeamError
    (after calling `stop`) when either fails."""
    module = _load()
    if module is None:
        return
    from .seam_api import plane_for_service

    plane = plane_for_service(service, principal)
    key = _key(plane.data_dir)
    with _lock:
        if key in _started:
            return
        _started[key] = plane
    try:
        module.start(plane)
    except Exception as e:  # noqa: BLE001 - named, after the adapter is stopped
        office_stop(service)
        raise OfficeSeamError("office_start_failed", f"abstractoffice.gateway.start failed: {type(e).__name__}: {e}") from e
    with _lock:
        names = list(_plane_tools.get(key, []))
    try:
        check_tools_stamped(names)
    except OfficeSeamError:
        office_stop(service)
        raise


def office_stop(service: Any) -> None:
    """At the plane's stop (and after a failed start): the adapter's `stop(plane)`. Never raises."""
    module = _load()
    if module is None:
        return
    key = _key(service.config.data_dir)
    with _lock:
        plane = _started.pop(key, None)
    if plane is None:
        return
    try:
        module.stop(plane)
    except Exception:  # noqa: BLE001 - a stop must keep going
        logger.exception("abstractoffice.gateway.stop failed for %s", key)


def _reset_for_tests() -> None:
    with _lock:
        _state.clear()
        _plane_tools.clear()
        _started.clear()


__all__ = [
    "ENV_REQUIRED",
    "OfficeSeamError",
    "check_tools_stamped",
    "office_available",
    "office_boot_warning",
    "office_bundle_paths",
    "office_occurrence_resolver",
    "office_required",
    "office_router",
    "office_start",
    "office_stop",
    "office_tool_map",
    "office_tool_specs",
    "office_unavailable_reason",
]
