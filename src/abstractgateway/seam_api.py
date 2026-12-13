"""The public names a seam package uses (contract `abstractoffice/untracked/contracts/gateway-seam.md` section 3).

A seam package (AbstractOffice's `abstractoffice.gateway`, through `abstractoffice_seam.py`) imports from
`abstractgateway` only the names in `__all__` here, never a private name of another gateway module: those
change without notice. Everything below re-uses the gateway's own code paths, with the same checks the HTTP
routes apply. Two facades:

- `GatewayPlane`, handed to the seam's `start` / `stop` (no person behind it): the account and its folders, reads
  of its connections and automations, the append to a trigger stream and the wake, both limited to connections of
  the seam's own trigger sources. It can create, revise or retire nothing.
- `RequestPlane`, from `request_plane(request)` (a signed-in person asked): the same, plus creating, revising,
  pausing, resuming, stopping and archiving automations and creating, changing and deleting trigger connections.

Neither hands over the host's `start_run`, the runtime, its stores or the runner: a seam schedules nothing itself
(every turn is an automation occurrence).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)


class SeamError(Exception):
    """A refusal, with the status and reason code the matching HTTP route would answer."""

    def __init__(self, status: int, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.status = int(status)
        self.reason_code = str(reason_code)
        self.message = str(message)

    def to_detail(self) -> Dict[str, Any]:
        return {"reason_code": self.reason_code, "message": self.message}


def process_role() -> str:
    """`combined` (one `serve`), `api` (`serve --no-runner`) or `runner` (`abstractgateway runner`)."""
    from .split_mode import role

    return role()


def _seam_error(exc: BaseException) -> SeamError:
    """A route refusal (`HTTPException`, `AutomationError`) or a connection store refusal as a SeamError."""
    from fastapi import HTTPException

    if isinstance(exc, HTTPException):
        d = exc.detail
        if isinstance(d, dict):
            return SeamError(exc.status_code, str(d.get("reason_code") or "refused"), str(d.get("message") or d))
        return SeamError(exc.status_code, "refused", str(d))
    detail = exc.to_error() if hasattr(exc, "to_error") else {"reason_code": "invalid_connection", "message": str(exc)}
    return SeamError(422, str(detail.get("reason_code") or "invalid_connection"), str(detail.get("message") or exc))


#: The largest `data` one trigger event may carry (JSON bytes); the webhook door caps its bodies the same way.
MAX_EVENT_DATA_BYTES = 65536


class GatewayPlane:
    """One account's plane, as a seam package sees it without a person behind it (public members only)."""

    def __init__(self, service: Any, principal: Any, *, source_ids: Any = ()) -> None:
        from .events_stream import plane_owner

        self._service = service
        self._principal = principal
        self._source_ids = frozenset(str(s) for s in source_ids)
        tenant, user = plane_owner(service.config)
        self.tenant: str = str(tenant)
        self.user: str = str(user)
        self.data_dir: Path = Path(service.config.data_dir)
        self.root_data_dir: Path = Path(getattr(service.config, "root_data_dir", None) or service.config.data_dir)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(tenant={self.tenant!r}, user={self.user!r}, data_dir={str(self.data_dir)!r})"

    # --- trigger connections -------------------------------------------------------------------

    def _store(self) -> Any:
        from . import trigger_connections as tc

        return tc.store_for_service(self._service)

    def _principal_key(self) -> str:
        from . import trigger_connections as tc

        return tc.principal_key(self._principal)

    def _row(self, conn: Any) -> Dict[str, Any]:
        return conn.to_dict()

    def _own_connection(self, connection_id: str) -> Any:
        return self._store().get(str(connection_id), principal=self._principal_key())

    def _seam_connection(self, connection_id: str) -> Any:
        """A connection of this plane whose trigger source is one of the seam's own (404 otherwise)."""
        conn = self._own_connection(connection_id)
        if conn is None or str(conn.source_id) not in self._source_ids:
            raise SeamError(404, "connection_not_found", f"no trigger connection {connection_id!r} of this seam's sources on this plane")
        return conn

    def get_connection(self, connection_id: str) -> Optional[Dict[str, Any]]:
        conn = self._own_connection(connection_id)
        return None if conn is None else self._row(conn)

    def list_connections(self, *, source_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return [self._row(c) for c in self._store().list(principal=self._principal_key(), source_id=source_id)]

    def append_trigger_event(self, connection_id: str, *, event_id: str, data: Mapping[str, Any], dedupe_key: str,
                             subject: Optional[str] = None) -> Dict[str, bool]:
        """One event on the connection's stream, deduplicated on `dedupe_key`. The trust mark comes from
        the connection's trigger source declaration (`capabilities.content_trust`), never from the caller."""
        from abstractruntime.automations.controller import adapter_delivers_untrusted
        from abstractruntime.triggers.connections import append_connection_event
        from abstractruntime.triggers.registry import get_trigger_adapter

        if not str(dedupe_key or "").strip():
            raise SeamError(422, "invalid_event", "dedupe_key is required")
        conn = self._seam_connection(connection_id)
        if getattr(conn, "status", "active") != "active":
            raise SeamError(409, "connection_disabled", f"trigger connection {connection_id!r} is {conn.status}; nothing appended")
        import json

        size = len(json.dumps(dict(data), ensure_ascii=False).encode("utf-8"))
        if size > MAX_EVENT_DATA_BYTES:
            raise SeamError(413, "event_too_large", f"event data is {size} bytes; the limit is {MAX_EVENT_DATA_BYTES}")
        inbox = self._service.host.runtime.event_inbox
        if inbox is None:
            raise SeamError(503, "no_event_inbox", "this plane's runtime has no event inbox")
        try:
            untrusted = adapter_delivers_untrusted(get_trigger_adapter(conn.source_id, conn.source_version))
        except Exception:  # noqa: BLE001 - an unknown source is untrusted (the controller's own rule)
            untrusted = True
        result = append_connection_event(
            inbox, conn, event_id=str(event_id), data=dict(data), subject=subject, dedupekey=str(dedupe_key),
            trust="untrusted" if untrusted else "trusted", store=self._store(),
        )
        duplicate = result is None or bool(getattr(result, "duplicate", False))
        return {"appended": not duplicate, "duplicate": duplicate}

    def wake_connection(self, connection_id: str) -> List[str]:
        """Resume the idle automations bound to the connection and nudge the runner (the webhook route's
        wake). Call it from the seam's own worker, never from inside a tool call."""
        from abstractruntime.email import wake_stream_consumers

        conn = self._seam_connection(connection_id)
        woken = [str(a) for a in wake_stream_consumers(self._service.host.runtime, conn.stream)]
        for automation_id in woken:
            try:
                self._service.runner.nudge(automation_id)
            except Exception:  # noqa: BLE001 - the runner's poll ticks it anyway
                pass
        return woken

    def list_occurrences(self, automation_id: str, *, cursor: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
        """`GET /automations/{id}/occurrences` for an automation of this plane: `{items: [{index, run_id, status,
        ...}], next_cursor}`, newest first, every occurrence (page with `next_cursor`)."""
        from .routes.automations import _occurrences

        try:
            return _occurrences(self._service, self._principal, str(automation_id), cursor, max(1, min(int(limit), 200)))
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None

    @property
    def tick_workers(self) -> int:
        """The number of tick workers this plane's runner uses (the runs it ticks at once)."""
        return max(1, int(getattr(self._service.config, "tick_workers", 1) or 1))

    def admin_setting(self, name: str) -> Any:
        """The effective value of the administrator setting `office.<name>` (gateway-wide; `runtime_config`, written
        only through the admin route): the stored value when valid, else its default. KeyError for an unknown name."""
        from .runtime_config import resolve_office_setting
        from .users import gateway_data_dir_from_env

        return resolve_office_setting(gateway_data_dir_from_env(), str(name))

    def run_message_stats(self, run_id: str) -> Dict[str, Any]:
        """`GET /runs/{run_id}/message-stats` for a run of THIS plane: `{wall_time_seconds, input_tokens,
        output_tokens, tool_calls}` summed over the run and its sub-runs (None where not yet known)."""
        from .message_stats import message_stats

        try:
            return message_stats(self._service.host.run_store, getattr(self._service.host, "ledger_store", None), str(run_id))
        except KeyError:
            raise SeamError(404, "run_not_found", f"no run {run_id!r} on this plane") from None
        except ValueError as e:
            raise SeamError(503, "stats_unavailable", str(e)) from None

    def is_office_target(self, definition_or_target: Mapping[str, Any]) -> bool:
        """Is this automation's target one of the office's own bundles on this plane (identity and content hash,
        as the gateway loaded them)? The same test the gateway applies before calling the occurrence resolver."""
        from .abstractoffice_seam import is_office_target

        return is_office_target(self.data_dir, definition_or_target)

    # --- automations ---------------------------------------------------------------------------

    def get_automation(self, automation_id: str) -> Dict[str, Any]:
        from .routes.automations import _get

        try:
            return _get(self._service, self._principal, str(automation_id))
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None


class RequestPlane(GatewayPlane):
    """The plane of a signed-in caller (`request_plane`): the reads and feeder members, plus the writes the
    gateway's routes would let that caller make, with their checks."""

    def _command(self, automation_id: str, command_id: str, type_: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        from .routes.automations import _command

        try:
            return _command(self._service, self._principal, str(automation_id), str(command_id), type_, payload)
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None

    def create_connection(self, *, source_id: str, source_version: int, config: Mapping[str, Any],
                          label: Optional[str] = None) -> Dict[str, Any]:
        from abstractruntime.triggers.connections import TriggerConnectionError

        try:
            conn = self._store().create(principal=self._principal_key(), source_id=str(source_id),
                                        source_version=int(source_version), config=dict(config or {}), label=label)
        except TriggerConnectionError as exc:
            raise _seam_error(exc) from None
        return self._row(conn)

    def update_connection(self, connection_id: str, *, config: Optional[Mapping[str, Any]] = None,
                          label: Optional[str] = None, status: Optional[str] = None) -> Dict[str, Any]:
        from abstractruntime.triggers.connections import TriggerConnectionError

        conn = self._own_connection(connection_id)
        if conn is None:
            raise SeamError(404, "connection_not_found", f"no trigger connection {connection_id!r} on this plane")
        if status is not None and status not in ("active", "disabled"):
            raise SeamError(422, "invalid_connection", "status must be active or disabled")
        try:
            conn = self._store().update(conn.connection_id, principal=conn.principal,
                                        config=dict(config) if config is not None else None, label=label, status=status)
        except TriggerConnectionError as exc:
            raise _seam_error(exc) from None
        return self._row(conn)

    def delete_connection(self, connection_id: str) -> Dict[str, Any]:
        """`DELETE /triggers/connections/{id}`: this plane's own connection only (its past events stay until
        retention)."""
        from abstractruntime.triggers.connections import TriggerConnectionError

        conn = self._own_connection(connection_id)
        if conn is None:
            raise SeamError(404, "connection_not_found", f"no trigger connection {connection_id!r} on this plane")
        try:
            self._store().delete(conn.connection_id, principal=conn.principal)
        except TriggerConnectionError as exc:
            raise _seam_error(exc) from None
        return {"deleted": True, "connection_id": conn.connection_id}

    def create_automation(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /automations`, with every check that route applies."""
        from pydantic import ValidationError

        from .routes.automations import CreateAutomationBody, _create

        try:
            parsed = CreateAutomationBody(**dict(body))
        except ValidationError as exc:
            raise SeamError(422, "invalid_request", str(exc)) from None
        try:
            out = _create(self._service, self._principal, parsed)
        except Exception as exc:  # noqa: BLE001 - mapped to the route's answer
            raise _mapped(exc) from None
        # The folder the gateway assigned to the automation (its occurrences' workspace root).
        return {**out, "workspace_root": self.get_automation(str(out["automation_id"]))["definition"]["workspace_root"]}

    def revise_automation(self, automation_id: str, *, command_id: str, changes: Mapping[str, Any],
                          expected_revision: Optional[int] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"changes": dict(changes)}
        if expected_revision is not None:
            payload["expected_revision"] = int(expected_revision)
        return self._command(automation_id, command_id, "automation.revise", payload)

    def pause_automation(self, automation_id: str, *, command_id: str) -> Dict[str, Any]:
        return self._command(automation_id, command_id, "automation.pause", {})

    def resume_automation(self, automation_id: str, *, command_id: str) -> Dict[str, Any]:
        return self._command(automation_id, command_id, "automation.resume", {})

    def stop_current(self, automation_id: str, *, command_id: str) -> Dict[str, Any]:
        """`automation.stop_current`: stop the occurrence in flight (the automation stays as it is)."""
        return self._command(automation_id, command_id, "automation.stop_current", {})

    def archive_automation(self, automation_id: str, *, command_id: str) -> Dict[str, Any]:
        """`automation.archive`: the framework's way to retire an automation (there is no delete; an archived
        automation keeps its history and can be unarchived)."""
        return self._command(automation_id, command_id, "automation.archive", {})




def workspace_outside_assigned_root(definition: Mapping[str, Any], input_data: Mapping[str, Any]) -> Optional[str]:
    """None when an occurrence's EFFECTIVE workspace is exactly its automation's assigned folder, else why not.

    For the occurrence resolver: `input_data` is what it receives (after the gateway's workspace resolver), parsed by
    AbstractRuntime's own `WorkspaceScope.from_input_data`, the reader the file and command tools use, so the answer
    is about what the tools will do, not about the request that produced it. Exactly the assigned folder means: the
    root is `definition["workspace_root"]`; the access mode is `workspace_only`, or `workspace_or_allowed` with no
    allowed folder but the root (`all_except_ignored` never); no read-only mount; no writable exception or built-in
    allowance outside the root. Refused folders and the built-in denies only narrow, and the root may be read-only."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope

    assigned_raw = str(definition.get("workspace_root") or "").strip()
    if not assigned_raw:
        return "the automation has no assigned workspace_root"
    try:
        scope = WorkspaceScope.from_input_data(dict(input_data))
    except ValueError as e:
        return f"the occurrence's workspace cannot be read: {e}"
    if scope is None:
        return "the occurrence has no workspace_root"
    assigned = Path(assigned_raw).expanduser().resolve()
    root = Path(scope.root).resolve()
    if root != assigned:
        return f"the occurrence works in {str(root)!r}, not in the automation's assigned folder {str(assigned)!r}"

    def outside(paths: Any) -> List[str]:
        return [str(p) for p in paths if Path(str(p)).resolve() != assigned]

    if scope.access_mode == "all_except_ignored":
        return "the occurrence's access mode is all_except_ignored (every folder except the refused ones)"
    if scope.access_mode == "workspace_or_allowed" and outside(scope.allowed_paths):
        return f"the occurrence may also reach {outside(scope.allowed_paths)}"
    if scope.read_only_paths:
        return f"the occurrence has read-only mounts {list(scope.read_only_paths)}"
    if outside(scope.writable_paths):
        return f"the occurrence has writable folders outside its root {outside(scope.writable_paths)}"
    if outside(scope.builtin_allow):
        return f"the occurrence has built-in allowances outside its root {outside(scope.builtin_allow)}"
    return None


def _mapped(exc: BaseException) -> BaseException:
    from fastapi import HTTPException

    return _seam_error(exc) if isinstance(exc, HTTPException) else exc


def plane_for_service(service: Any, principal: Any, *, source_ids: Any = ()) -> GatewayPlane:
    """The background plane of a service built for `principal` (the seam's start and stop)."""
    return GatewayPlane(service, principal, source_ids=source_ids)


def request_plane(request: Any) -> RequestPlane:
    """The plane of the signed-in caller of `request` (401 without one: the gateway's own rule)."""
    from .abstractoffice_seam import office_source_ids
    from .routes.gateway import _principal_from_request
    from .service import get_gateway_service_for_principal

    principal = _principal_from_request(request)
    return RequestPlane(get_gateway_service_for_principal(principal), principal, source_ids=office_source_ids())


__all__ = ["GatewayPlane", "MAX_EVENT_DATA_BYTES", "RequestPlane", "SeamError", "process_role", "request_plane", "workspace_outside_assigned_root"]
