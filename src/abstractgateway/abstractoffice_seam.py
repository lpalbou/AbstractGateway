"""The optional AbstractOffice integration (the `abstractoffice` Python package, when installed).

AbstractGateway has no plugin loader; like `abstractnote_seam.py` this module is one explicit seam. Its contract,
both sides, is `abstractoffice/untracked/contracts/gateway-seam.md`. With `abstractoffice.gateway` importable, in a
combined gateway (`serve`) or a split gateway's runner:

- its `router` is mounted by the gateway under `/api/gateway/office` (the gateway sets the prefix, so no adapter
  route can sit anywhere else); in the API process of a split gateway the seam mounts a router answering 503
  `office_split_mode_unsupported` and never calls the adapter at all;
- its tools are bound to each plane (`hosts/bundle_host.py`, beside AbstractNote's) and their schemas join the
  Agent node's tool registry; a name already taken fails the plane (`office_tool_name_collision`). Nothing is added
  to the static auto-approve set;
- its workflows load as framework bundles; the gateway records which bundle refs (and content hashes) came from
  them, and the occurrence resolver runs only for automations whose target is one of those (`is_office_target`);
- its occurrence resolver is composed after the workspace resolver under the four-key rule
  (`automation_workspace_resolver.py`), and a seat it writes must carry `OFFICE_SEAT_PREFIX`;
- `start(plane)` runs BEFORE each plane's runner starts ticking (the adapter declares its tools to the runtime's
  stamp registry there); the gateway then checks every office tool is declared (`check_tools_stamped`).

Every call into the adapter is caught and named (`OfficeSeamError`). A failure switches the office OFF for that plane
and the plane starts without it: no office tool bound (or, after a failed `start`, every office tool refuses with the
reason), no seat stamped (the office's automations fail their admission with the reason), its office routes answer 503
`office_unavailable`, and the plane's boot warnings say why. The account's own runs are never stopped by the office.
Only when the operator required the office (`ABSTRACTGATEWAY_OFFICE=1`) does a failure stop the plane, by name. A
missing package never fails the boot; with the setting it is a named 503 and a boot warning.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from fastapi import Request

logger = logging.getLogger(__name__)

ENV_REQUIRED = "ABSTRACTGATEWAY_OFFICE"
#: The prefix every seat value the adapter's resolver writes into `_runtime.agora_agent` carries. An agora alias is a
#: lowercase slug (`[a-z0-9]+(-[a-z0-9]+)*`), so no alias of the agora bridge or of the runtime's HTTP agora tools can
#: ever equal a seat: the two identity spaces cannot meet.
OFFICE_SEAT_PREFIX = "office:"
#: What `abstractoffice.gateway` must export (contract section 2).
REQUIRED_EXPORTS = ("router", "write_router", "tool_map", "tool_schemas", "bundle_paths", "occurrence_resolver", "start",
                    "stop", "trigger_source_ids")

_lock = threading.Lock()
_state: Dict[str, Any] = {}
#: plane key -> the tool names bound for that plane (checked against the runtime's stamps at start).
_plane_tools: Dict[str, List[str]] = {}
#: plane key -> {bundle ref: the file it was loaded from} of the adapter's bundles this plane's registry really serves.
_office_bundles: Dict[str, Dict[str, str]] = {}
#: plane key -> the plane facade handed to `start` (the same object goes to `stop`).
_started: Dict[str, Any] = {}
#: plane key -> why the office failed on that plane (its routes answer it).
_failed: Dict[str, str] = {}


class OfficeSeamError(RuntimeError):
    """A failure of the office seam or of the adapter; fails the plane, by name."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(f"{reason_code}: {message}")
        self.reason_code = reason_code
        self.message = message


def _key(data_dir: Any) -> str:
    return str(Path(str(data_dir)).expanduser().resolve())


def _role() -> str:
    from .split_mode import role

    return role()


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


def _plane_module() -> Optional[Any]:
    """The adapter for a plane hook: never in the API process of a split gateway (contract section 1)."""
    if _role() == "api":
        return None
    return _load()


def _call(hook: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Every call into the adapter: an exception becomes the named `office_<hook>_failed`."""
    try:
        return fn(*args, **kwargs)
    except OfficeSeamError:
        raise
    except Exception as e:  # noqa: BLE001 - named, never a bare 500
        raise OfficeSeamError(f"office_{hook}_failed", f"abstractoffice.gateway.{hook} failed: {type(e).__name__}: {e}") from e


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


def office_source_ids() -> Tuple[str, ...]:
    """The trigger source ids the adapter owns: the only connections its planes may append to and wake."""
    module = _plane_module()
    if module is None:
        return ()
    ids = _call("trigger_source_ids", lambda: tuple(str(s) for s in module.trigger_source_ids))
    return ids


def office_plane_failure(data_dir: Any) -> Optional[str]:
    with _lock:
        return _failed.get(_key(data_dir))


def _mark_failed(data_dir: Any, error: OfficeSeamError) -> None:
    with _lock:
        _failed[_key(data_dir)] = str(error)
    logger.error("the office is off on plane %s: %s", _key(data_dir), error)


def _office_off(data_dir: Any, error: OfficeSeamError) -> None:
    """The office failed on this plane: switch it off there and go on, unless the operator required the office."""
    _mark_failed(data_dir, error)
    if office_required():
        raise error


def office_failure_warning(data_dir: Any) -> Optional[str]:
    """The boot-warning line for a plane whose office is off (None when it is on)."""
    failure = office_plane_failure(data_dir)
    return f"#FALLBACK office off on this account: {failure}" if failure else None


# --- routes --------------------------------------------------------------------------------------


def _refusing_router(reason_code: str, message: str) -> Any:
    from fastapi import APIRouter
    from fastapi.responses import JSONResponse

    router = APIRouter()

    @router.api_route("/office", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    @router.api_route("/office/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def office_refused(rest: str = "") -> Any:
        return JSONResponse(status_code=503, content={"detail": {"reason_code": reason_code, "message": message}})

    return router


def _office_guard(request: Request) -> None:
    """Every office route: 503 with the reason when the caller's plane has no working office."""
    from fastapi import HTTPException

    from .routes.gateway import _principal_from_request
    from .service import get_gateway_service_for_principal

    svc = get_gateway_service_for_principal(_principal_from_request(request))
    failure = office_plane_failure(svc.config.data_dir)
    if failure:
        raise HTTPException(status_code=503, detail={"reason_code": "office_unavailable", "message": failure})


def office_router() -> Optional[Any]:
    """What app.py mounts under `/api/gateway` (None: nothing). The adapter's router is mounted under `/office` by
    the gateway, behind `_office_guard`."""
    process = _role()
    if process == "api":
        # Never import the package here (its import could open what only the runner process may): whether it is
        # installed is read from the import system's metadata only.
        import importlib.util

        if not (importlib.util.find_spec("abstractoffice") is not None or office_required()):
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
    from fastapi import APIRouter, Depends

    mounted = APIRouter(prefix="/office", dependencies=[Depends(_office_guard)])
    try:
        mounted.include_router(module.router)
        # The write routes: each has a USER_LEVEL_WRITES row in the route-authorization contract test.
        mounted.include_router(module.write_router)
    except Exception as e:  # noqa: BLE001 - a router the gateway cannot mount refuses, by name
        logger.error("abstractoffice.gateway.router cannot be mounted: %s", e)
        return _refusing_router("office_unavailable", f"abstractoffice.gateway.router cannot be mounted: {type(e).__name__}: {e}")
    return mounted


# --- plane hooks ---------------------------------------------------------------------------------


def _guarded(key: str, name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
    """An office tool that refuses, with the reason, once the office is off on its plane (a `start` that failed after
    the tools were bound)."""

    def tool(**kwargs: Any) -> Any:
        with _lock:
            failure = _failed.get(key)
        if failure:
            raise RuntimeError(f"The office is off on this account: {failure}")
        return fn(**kwargs)

    tool.__name__ = name
    tool.__doc__ = getattr(fn, "__doc__", None)
    return tool


def office_tool_map(existing: Iterable[str], *, data_dir: Path, artifact_store: Any, tenant: str, user: str) -> Dict[str, Callable[..., Any]]:
    """The plane's office tools ({} without the adapter, in the API process, or when the office is off on this plane).
    A failing adapter, a name already taken by `existing`, or tools and schemas naming different tools switch the office
    off for this plane (OfficeSeamError only when the office is required)."""
    module = _plane_module()
    if module is None:
        return {}
    key = _key(data_dir)
    try:
        tools = dict(_call("tool_map", module.tool_map, data_dir=Path(data_dir), artifact_store=artifact_store,
                           tenant=str(tenant), user=str(user)))
        taken = sorted(set(tools) & set(existing))
        if taken:
            raise OfficeSeamError("office_tool_name_collision", f"office tools {taken} are already tools of this plane")
        schema_names = {str(s.get("name") or "") for s in _call("tool_schemas", module.tool_schemas)}
        if schema_names != set(tools):
            raise OfficeSeamError(
                "office_tool_schema_mismatch",
                f"tool_map names {sorted(tools)} and tool_schemas names {sorted(schema_names)} differ",
            )
    except OfficeSeamError as e:
        _office_off(data_dir, e)
        return {}
    with _lock:
        _plane_tools[key] = sorted(tools)
    return {name: _guarded(key, name, fn) for name, fn in tools.items()}


def office_tool_specs(existing: Iterable[str]) -> List[Dict[str, Any]]:
    """The office tools' schemas for the Agent node's registry ([] without the adapter, or in the API process). When the
    adapter fails or a name is already in the registry (`existing`) they are left out (OfficeSeamError only when the
    office is required); each plane's tool map then fails the same way and switches the office off there."""
    module = _plane_module()
    if module is None:
        return []
    try:
        specs = [dict(s) for s in _call("tool_schemas", module.tool_schemas)]
        taken = sorted({str(s.get("name") or "") for s in specs} & set(existing))
        if taken:
            raise OfficeSeamError("office_tool_name_collision", f"office tool schemas {taken} are already in the Agent tool registry")
    except OfficeSeamError as e:
        if office_required():
            raise
        logger.error("the office's tool schemas are left out of the Agent registry: %s", e)
        return []
    return specs


def office_bundle_paths(root_data_dir: Path, *, data_dir: Optional[Path] = None) -> List[Path]:
    """The adapter's workflow files ([] without it, in the API process, or when it fails: the office is then off for
    the plane `data_dir`; OfficeSeamError only when the office is required)."""
    module = _plane_module()
    if module is None:
        return []
    try:
        return [Path(p) for p in _call("bundle_paths", module.bundle_paths, Path(root_data_dir))]
    except OfficeSeamError as e:
        _office_off(data_dir if data_dir is not None else root_data_dir, e)
        return []


def record_office_bundles(data_dir: Any, refs: Mapping[str, str]) -> None:
    """The bundle refs (`id@version` -> the file) of the adapter's own files that this plane's registry serves."""
    with _lock:
        _office_bundles[_key(data_dir)] = dict(refs)


def office_bundle_ids() -> frozenset:
    """Every bundle id the adapter's `bundle_paths` brought onto any plane: an upload may not take one (any version)."""
    with _lock:
        return frozenset(ref.rsplit("@", 1)[0] for refs in _office_bundles.values() for ref in refs)


def is_office_target(data_dir: Any, definition_or_target: Mapping[str, Any]) -> bool:
    """Is this automation's target one of the adapter's own bundles on this plane, by origin: a ref this plane's registry
    serves FROM a file the adapter's `bundle_paths` returned (they load first; an upload may not take one of their ids).
    The one test the gateway and the adapter both use (`seam_api.GatewayPlane.is_office_target`)."""
    target = definition_or_target.get("target") if isinstance(definition_or_target.get("target"), Mapping) else definition_or_target
    workflow_id = str((target or {}).get("workflow_id") or "")
    ref = workflow_id.split(":", 1)[0] if ":" in workflow_id else str((target or {}).get("bundle_ref") or "")
    with _lock:
        return bool(ref) and ref in _office_bundles.get(_key(data_dir), {})


def office_occurrence_resolver(*, data_dir: Path, tenant: str, user: str) -> Optional[Tuple[Callable[..., Any], Callable[[Dict[str, Any]], bool]]]:
    """(resolver, applies) for the plane, or None without the adapter. `applies(definition)` is `is_office_target`: the
    resolver runs only for automations whose target is one of the adapter's own bundles. While the office is off on
    this plane, an office automation's occurrence fails its admission with the reason (it never runs without a seat)."""
    module = _plane_module()
    if module is None:
        return None
    key = _key(data_dir)
    try:
        resolver = _call("occurrence_resolver", module.occurrence_resolver, data_dir=Path(data_dir), tenant=str(tenant), user=str(user))
        if resolver is not None and not callable(resolver):
            raise OfficeSeamError("office_resolver_invalid", "occurrence_resolver returned something that is not callable")
    except OfficeSeamError as e:
        _office_off(data_dir, e)
        resolver = None

    def named(definition: Dict[str, Any], input_data: Dict[str, Any]) -> Dict[str, Any]:
        with _lock:
            failure = _failed.get(key)
        if failure:
            raise OfficeSeamError("office_unavailable", f"the office is off on this account, so this seat's turn cannot start: {failure}")
        if resolver is None:
            raise OfficeSeamError("office_unavailable", "the office gave no occurrence resolver, so this seat's turn cannot start")
        return _call("occurrence_resolver", resolver, definition, input_data)

    return named, (lambda definition: is_office_target(key, definition))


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
    """Before a plane's runner starts ticking: the adapter's `start(plane)` (it declares its tools there), then the
    stamp check. On failure `stop` is called and the office is switched off for this plane (its tools refuse, its seats
    fail their admission, its routes answer 503); OfficeSeamError is raised only when the office is required."""
    module = _plane_module()
    if module is None:
        return
    from .seam_api import plane_for_service

    data_dir = service.config.data_dir
    key = _key(data_dir)
    with _lock:
        if key in _started or key in _failed:
            return
    try:
        plane = plane_for_service(service, principal, source_ids=office_source_ids())
        with _lock:
            _started[key] = plane
        _call("start", module.start, plane)
        with _lock:
            names = list(_plane_tools.get(key, []))
        check_tools_stamped(names)
    except OfficeSeamError as e:
        office_stop(service)
        _office_off(data_dir, e)


def office_stop(service: Any) -> None:
    """At the plane's stop (and after a failed start): the adapter's `stop(plane)`. Never raises."""
    module = _plane_module()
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
        _office_bundles.clear()
        _started.clear()
        _failed.clear()


__all__ = [
    "ENV_REQUIRED",
    "OFFICE_SEAT_PREFIX",
    "OfficeSeamError",
    "check_tools_stamped",
    "is_office_target",
    "office_available",
    "office_boot_warning",
    "office_bundle_ids",
    "office_bundle_paths",
    "office_failure_warning",
    "office_occurrence_resolver",
    "office_plane_failure",
    "office_required",
    "office_router",
    "office_source_ids",
    "office_start",
    "office_stop",
    "office_tool_map",
    "office_tool_specs",
    "office_unavailable_reason",
    "record_office_bundles",
]
