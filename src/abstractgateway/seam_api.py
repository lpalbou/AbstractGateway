"""The public names a seam package uses (contract `abstractoffice/untracked/contracts/gateway-seam.md` section 3).

A seam package (AbstractOffice's `abstractoffice.gateway`, through `abstractoffice_seam.py`) imports from
`abstractgateway` only the names in `__all__` here, never a private name of another gateway module: those
change without notice. Everything below re-uses the gateway's own code paths, with the same checks the HTTP
routes apply:

- `request_plane(request)`: the caller's plane, for a seam's routes;
- `GatewayPlane`: one account's plane, handed to the seam's `start` / `stop`. It can create and revise the
  automations and trigger connections that are the seam's seats, append to a connection's trigger stream and
  wake the automations bound to it. It never hands over the host's `start_run`, the runtime, its stores or the
  runner: a seam schedules nothing itself (every turn is an automation occurrence).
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


class GatewayPlane:
    """One account's plane, as a seam package sees it (public members only)."""

    def __init__(self, service: Any, principal: Any) -> None:
        from .events_stream import plane_owner

        self._service = service
        self._principal = principal
        tenant, user = plane_owner(service.config)
        self.tenant: str = str(tenant)
        self.user: str = str(user)
        self.data_dir: Path = Path(service.config.data_dir)
        self.root_data_dir: Path = Path(getattr(service.config, "root_data_dir", None) or service.config.data_dir)

    def __repr__(self) -> str:
        return f"GatewayPlane(tenant={self.tenant!r}, user={self.user!r}, data_dir={str(self.data_dir)!r})"

    # --- trigger connections -------------------------------------------------------------------

    def _store(self) -> Any:
        from . import trigger_connections as tc

        return tc.store_for_service(self._service)

    def _principal_key(self) -> str:
        from . import trigger_connections as tc

        return tc.principal_key(self._principal)

    def _row(self, conn: Any) -> Dict[str, Any]:
        return conn.to_dict()

    def create_connection(self, *, source_id: str, source_version: int, config: Mapping[str, Any],
                          label: Optional[str] = None) -> Dict[str, Any]:
        from abstractruntime.triggers.connections import TriggerConnectionError

        try:
            conn = self._store().create(principal=self._principal_key(), source_id=str(source_id),
                                        source_version=int(source_version), config=dict(config or {}), label=label)
        except TriggerConnectionError as exc:
            raise _seam_error(exc) from None
        return self._row(conn)

    def _own_connection(self, connection_id: str) -> Any:
        return self._store().get(str(connection_id), principal=self._principal_key())

    def get_connection(self, connection_id: str) -> Optional[Dict[str, Any]]:
        conn = self._own_connection(connection_id)
        return None if conn is None else self._row(conn)

    def list_connections(self, *, source_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return [self._row(c) for c in self._store().list(principal=self._principal_key(), source_id=source_id)]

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

    def append_trigger_event(self, connection_id: str, *, event_id: str, data: Mapping[str, Any], dedupe_key: str,
                             subject: Optional[str] = None) -> Dict[str, bool]:
        """One event on the connection's stream, deduplicated on `dedupe_key`. The trust mark comes from
        the connection's trigger source declaration (`capabilities.content_trust`), never from the caller."""
        from abstractruntime.automations.controller import adapter_delivers_untrusted
        from abstractruntime.triggers.connections import append_connection_event
        from abstractruntime.triggers.registry import get_trigger_adapter

        if not str(dedupe_key or "").strip():
            raise SeamError(422, "invalid_event", "dedupe_key is required")
        conn = self._own_connection(connection_id)
        if conn is None:
            raise SeamError(404, "connection_not_found", f"no trigger connection {connection_id!r} on this plane")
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

        conn = self._own_connection(connection_id)
        if conn is None:
            raise SeamError(404, "connection_not_found", f"no trigger connection {connection_id!r} on this plane")
        woken = [str(a) for a in wake_stream_consumers(self._service.host.runtime, conn.stream)]
        for automation_id in woken:
            try:
                self._service.runner.nudge(automation_id)
            except Exception:  # noqa: BLE001 - the runner's poll ticks it anyway
                pass
        return woken

    # --- automations ---------------------------------------------------------------------------

    def create_automation(self, body: Mapping[str, Any]) -> Dict[str, Any]:
        """`POST /automations`, with every check that route applies."""
        from pydantic import ValidationError

        from .routes.automations import CreateAutomationBody, _create

        try:
            parsed = CreateAutomationBody(**dict(body))
        except ValidationError as exc:
            raise SeamError(422, "invalid_request", str(exc)) from None
        try:
            return _create(self._service, self._principal, parsed)
        except Exception as exc:  # noqa: BLE001 - mapped to the route's answer
            raise _mapped(exc) from None

    def get_automation(self, automation_id: str) -> Dict[str, Any]:
        from .routes.automations import _get

        try:
            return _get(self._service, self._principal, str(automation_id))
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None

    def _command(self, automation_id: str, command_id: str, type_: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        from .routes.automations import _command

        try:
            return _command(self._service, self._principal, str(automation_id), str(command_id), type_, payload)
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None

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


def _mapped(exc: BaseException) -> BaseException:
    from fastapi import HTTPException

    return _seam_error(exc) if isinstance(exc, HTTPException) else exc


def plane_for_service(service: Any, principal: Any) -> GatewayPlane:
    """The plane facade of a service built for `principal` (the seam's start and stop)."""
    return GatewayPlane(service, principal)


def request_plane(request: Any) -> GatewayPlane:
    """The plane of the signed-in caller of `request` (401 without one: the gateway's own rule)."""
    from .routes.gateway import _principal_from_request
    from .service import get_gateway_service_for_principal

    principal = _principal_from_request(request)
    return GatewayPlane(get_gateway_service_for_principal(principal), principal)


__all__ = ["GatewayPlane", "SeamError", "process_role", "request_plane"]
