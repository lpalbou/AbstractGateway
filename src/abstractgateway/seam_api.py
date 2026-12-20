"""The public names a seam package uses (contract `abstractoffice/untracked/contracts/gateway-seam.md` section 3).

A seam package (AbstractOffice's `abstractoffice.gateway`, through `abstractoffice_seam.py`) imports from
`abstractgateway` only the names in `__all__` here, never a private name of another gateway module: those
change without notice. Everything below re-uses the gateway's own code paths, with the same checks the HTTP
routes apply. Two facades:

- `GatewayPlane`, handed to the seam's `start` / `stop` (no person behind it): the account and its folders, reads
  of its connections and automations, the append to a trigger stream and the wake, both limited to connections of
  the seam's own trigger sources. It can create, revise or retire nothing.
- `RequestPlane`, from `request_plane(request)` (a signed-in person asked): the same, plus creating, revising,
  pausing, resuming, stopping and archiving automations, creating, changing and deleting trigger connections, and
  reading an attachment of the caller's own store that the caller handed in (`open_attachment`), and making a
  preview address of a fixed copy in the package's own storage for that caller (`open_preview`).

Neither hands over the host's `start_run`, the runtime, its stores or the runner: a seam schedules nothing itself
(every turn is an automation occurrence).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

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
        """A connection of this plane whose source is one of the seam's own (None otherwise)."""
        conn = self._own_connection(connection_id)
        return None if conn is None or str(conn.source_id) not in self._source_ids else self._row(conn)

    def list_connections(self, *, source_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """This plane's connections of the seam's own sources (of `source_id` when given)."""
        return [self._row(c) for c in self._store().list(principal=self._principal_key(), source_id=source_id)
                if str(c.source_id) in self._source_ids]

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
        _audit({"event": "office_trigger_event", "tenant": self.tenant, "user": self.user,
                "connection_id": str(conn.connection_id), "source_id": str(conn.source_id),
                "dedupe_key": str(dedupe_key), "appended": not duplicate})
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

        self.get_automation(automation_id)  # an office automation of this plane, 404 otherwise
        try:
            return _occurrences(self._service, self._principal, str(automation_id), cursor, max(1, min(int(limit), 200)))
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None

    def command_sandbox(self) -> Dict[str, Any]:
        """The host's command-sandbox state (`command_sandbox.state()`, the same dict the console's Security and Tools
        surfaces show): `{state, kind, kinds, line, sentence, unsandboxed_commands_allowed, configured, flag,
        network_gate, path_extra, allowed_only_note}`. `path_extra` is the folders the administrator appended to every
        command's PATH at this boot (`command_path_extra`); `allowed_only_note` says what a run confined under "Deny
        everything, allow listed workspaces" can do about a toolchain under /Users (nothing through PATH), for a seam
        package whose runs carry that posture to show before a command fails. Process-wide, no tenancy: no folder of
        anyone's is named but the administrator's appended ones."""
        from .command_sandbox import state as sandbox_state

        return sandbox_state()

    def is_paused(self) -> bool:
        """True while the gateway's execution is paused (the tray's or the console's Pause; `host_control`, process-wide,
        persisted across a restart). While it is true the runner ticks no run, so a seam package's own fixed code must
        act on nothing either: it may queue what arrives, and act again on resume (`on_resume`). A cheap read (one
        boolean): callable on every pass."""
        from . import host_control

        return bool(host_control.is_paused())

    def on_resume(self, callback: Callable[[], None]) -> None:
        """Call `callback()` (no arguments, on the resuming thread; it must not block) each time the gateway resumes from
        a pause. Held weakly, as the runner's own listener is (a bound method disappears with its object); an exception
        in it is logged and ignored."""
        from . import host_control

        if not callable(callback):
            raise SeamError(422, "invalid_request", "on_resume takes a callable")
        host_control.add_resume_listener(callback)

    @property
    def tick_workers(self) -> int:
        """The number of tick workers this plane's runner uses (the runs it ticks at once)."""
        return max(1, int(getattr(self._service.config, "tick_workers", 1) or 1))

    def admin_setting(self, name: str) -> Any:
        """The effective value of the administrator setting `office.<name>` (gateway-wide; `runtime_config`, written
        only through the admin route): the stored value when valid, else its default. SeamError `unknown_setting`,
        naming the known ones, for any other name (`office.<name>` included: the name is bare)."""
        from .runtime_config import OFFICE_SETTINGS, resolve_office_setting
        from .users import gateway_data_dir_from_env

        if str(name) not in OFFICE_SETTINGS:
            raise SeamError(404, "unknown_setting", f"{name!r} is not an office setting: ask for the bare name, one of "
                            + ", ".join(sorted(OFFICE_SETTINGS)) + " (for example admin_setting('max_rooms_per_account'))")
        return resolve_office_setting(gateway_data_dir_from_env(), str(name))

    def _require_office_run(self, run_id: str) -> None:
        """A run of this plane that belongs to an office automation: its chain of parents reaches an automation
        controller whose target is one of the office's own bundles (404 `run_not_found` otherwise)."""
        store = self._service.host.run_store
        run = store.load(run_id)
        for _ in range(64):
            if run is None:
                break
            meta = (run.vars or {}).get("_meta") if isinstance(getattr(run, "vars", None), dict) else None
            definition = meta.get("automation") if isinstance(meta, dict) else None
            if isinstance(definition, dict):
                if self.is_office_target(definition):
                    return
                break
            parent = str(getattr(run, "parent_run_id", "") or "")
            run = store.load(parent) if parent else None
        raise SeamError(404, "run_not_found", f"no run {run_id!r} of the office's automations on this plane")

    def run_live_text(self, run_id: str, *, max_chars: int = 600) -> Dict[str, Any]:
        """The text a model call of a run of one of the office's automations is writing NOW (contract `gateway-seam.md`
        section 3): the most recently opened call still open in `run_id`'s tree (the run or a run below it), from the
        gateway's in-memory live stream only (no ledger read): `{call_id, run_id, channel, text_tail, ended}`,
        `text_tail` the last `max_chars` (1 to 4,000) characters of its latest channel (`content` or `reasoning`).
        No call open: `{call_id: None, run_id: None, channel: None, text_tail: "", ended: True}` (the durable answer is
        in the run's record). 404 `run_not_found` for any other run. Cheap: meant for at most a few reads a second per
        seat while a page watches."""
        from .live_deltas import get_hub, resolve_chain_in_store, scope_key

        try:
            limit = int(max_chars)
        except (TypeError, ValueError):
            raise SeamError(422, "invalid_request", "max_chars must be a whole number") from None
        if not 1 <= limit <= 4000:
            raise SeamError(422, "invalid_request", "max_chars must be from 1 to 4000")
        rid = str(run_id or "")
        self._require_office_run(rid)
        store = self._service.host.run_store
        run = store.load(rid)
        chain = resolve_chain_in_store(store, run, run_id=rid)
        tail = get_hub().open_call_tail(scope_key(self._service.host.data_dir), chain[-1], rid, max_chars=limit)
        if tail is None:
            return {"call_id": None, "run_id": None, "channel": None, "text_tail": "", "ended": True}
        return {**tail, "ended": False}

    def model_services(self) -> List[Dict[str, Any]]:
        """The model endpoints this plane's office runs are parked on because they did not answer (contract
        `model-service-health.md`): one row per endpoint, `{wait_key, provider, base_url, models, reachable: False,
        since, cause, detail, errno, attempt, runs, probe}`, `since` the earliest park, `runs` the parked runs (each
        a run of one of the office's automations), `probe` what the gateway's endpoint prober knows (`probed`: the
        endpoint has an address it can try; `checked_at`, `answered`, `last_error`, `next_probe_at`). An endpoint
        that is absent is not known to be down; nothing here measures load (dim is not served yet)."""
        from .endpoint_prober import WAIT_PREFIX

        prober = getattr(getattr(self._service, "runner", None), "endpoint_prober", None)
        probe_state = prober.state() if prober is not None else {}
        rows: Dict[str, Dict[str, Any]] = {}
        from abstractruntime.core.models import RunStatus, WaitReason

        store = self._service.host.run_store
        for run in store.list_runs(status=RunStatus.WAITING, wait_reason=WaitReason.EVENT, limit=10_000) or []:
            waiting = getattr(run, "waiting", None)
            key = str(getattr(waiting, "wait_key", "") or "")
            if not key.startswith(WAIT_PREFIX):
                continue
            try:
                self._require_office_run(str(run.run_id))
            except SeamError:
                continue
            d = dict(getattr(waiting, "details", None) or {})
            row = rows.setdefault(key, {
                "wait_key": key, "provider": d.get("provider"), "base_url": d.get("base_url"), "models": [],
                "reachable": False, "since": d.get("since"), "cause": d.get("cause"), "detail": d.get("detail"),
                "errno": d.get("errno"), "attempt": d.get("attempt"), "runs": [],
                "probe": {k: (probe_state.get(key) or {}).get(k) for k in ("probed", "checked_at", "answered", "last_error", "next_probe_at")},
            })
            row["runs"].append(str(run.run_id))
            since = d.get("since")
            if isinstance(since, str) and (row["since"] is None or since < str(row["since"])):
                row["since"] = since
            if isinstance(d.get("attempt"), int) and d["attempt"] > int(row["attempt"] or 0):
                row.update(attempt=d["attempt"], cause=d.get("cause"), detail=d.get("detail"), errno=d.get("errno"))
            runtime_ns = (run.vars or {}).get("_runtime") if isinstance(getattr(run, "vars", None), dict) else None
            model = runtime_ns.get("model") if isinstance(runtime_ns, dict) else None
            if isinstance(model, str) and model and model not in row["models"]:
                row["models"].append(model)
        return sorted(rows.values(), key=lambda r: str(r["since"] or ""))

    def model_service_load(self, *, window_s: int = 900) -> List[Dict[str, Any]]:
        """What the model calls of this plane's OFFICE runs met over the last `window_s` seconds (60 to 86,400), per
        `(provider, model)` (contract `model-service-health.md` section 0b): `{provider, model, window_s, attempts,
        completed, failed, by_kind, parked, last_failure_at, last_failure_kind, last_retry_after_s, since, truncated}`.
        Counts only: the office names the threshold that means "too small". Bounded: the 500 most recently updated
        runs of the plane (the office's only), 2,000 ledger records each."""
        import datetime

        from abstractruntime.integrations.abstractcore.effect_handlers import LLM_FAILURE_KINDS

        try:
            window = int(window_s)
        except (TypeError, ValueError):
            raise SeamError(422, "invalid_request", "window_s must be a whole number of seconds") from None
        if not 60 <= window <= 86_400:
            raise SeamError(422, "invalid_request", "window_s must be from 60 to 86400 seconds")
        now = datetime.datetime.now(datetime.timezone.utc)
        since = (now - datetime.timedelta(seconds=window)).isoformat()
        host = self._service.host
        rows: Dict[tuple, Dict[str, Any]] = {}
        office_cache: Dict[str, bool] = {}

        def is_office(run_id: str) -> bool:
            if run_id not in office_cache:
                try:
                    self._require_office_run(run_id)
                    office_cache[run_id] = True
                except SeamError:
                    office_cache[run_id] = False
            return office_cache[run_id]

        def when(text: Any) -> str:
            try:
                t = datetime.datetime.fromisoformat(str(text))
                return (t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)).astimezone(datetime.timezone.utc).isoformat()
            except (TypeError, ValueError):
                return ""

        for run in host.run_store.list_runs(limit=500) or []:
            if when(getattr(run, "updated_at", "")) < since or not is_office(str(run.run_id)):
                continue
            records = host.ledger_store.list(str(run.run_id)) or []
            cut = len(records) > 2000
            for rec in records[-2000:]:
                effect = rec.get("effect") if isinstance(rec, dict) else None
                if not isinstance(effect, dict) or effect.get("type") != "llm_call":
                    continue
                ended = when(rec.get("ended_at"))
                if not ended or ended < since:
                    continue
                payload = effect.get("payload") if isinstance(effect.get("payload"), dict) else {}
                key = (str(payload.get("provider") or ""), str(payload.get("model") or ""))
                row = rows.setdefault(key, {
                    "provider": key[0] or None, "model": key[1] or None, "window_s": window, "attempts": 0, "completed": 0,
                    "failed": 0, "by_kind": {k: 0 for k in (*LLM_FAILURE_KINDS, "unknown")}, "parked": 0,
                    "last_failure_at": None, "last_failure_kind": None, "last_retry_after_s": None, "since": since,
                    "truncated": False,
                })
                row["truncated"] = row["truncated"] or cut
                row["attempts"] += 1
                status = str(rec.get("status") or "")
                if status == "completed":
                    row["completed"] += 1
                elif status == "waiting":
                    row["parked"] += 1
                elif status == "failed":
                    row["failed"] += 1
                    result = rec.get("result") if isinstance(rec.get("result"), dict) else {}
                    details = result.get("error_details") if isinstance(result.get("error_details"), dict) else {}
                    kind = str(details.get("failure_kind") or "unknown")
                    kind = kind if kind in row["by_kind"] else "unknown"
                    row["by_kind"][kind] += 1
                    if row["last_failure_at"] is None or ended > row["last_failure_at"]:
                        row["last_failure_at"], row["last_failure_kind"] = ended, kind
                    retry_after = details.get("retry_after_s")
                    if isinstance(retry_after, (int, float)) and not isinstance(retry_after, bool) and ended >= row.get("_retry_at", ""):
                        row["last_retry_after_s"], row["_retry_at"] = float(retry_after), ended
        for row in rows.values():
            row.pop("_retry_at", None)
        return sorted(rows.values(), key=lambda r: (str(r["provider"]), str(r["model"])))

    def run_warnings(self, run_id: str) -> List[str]:
        """The `flow_warnings` of a run of an office automation and of its sub-runs, as `GET /runs/{id}` shows each
        (non-empty strings, in order: the run first, then its sub-runs). This is where AbstractRuntime records
        `#LIMIT:` (a flow tried to raise or lift a host limit) and `#SEAT:` (a stored seat was removed) lines.
        404 `run_not_found` for any other run."""
        self._require_office_run(str(run_id))
        store = self._service.host.run_store
        list_children = getattr(store, "list_children", None)
        out: List[str] = []
        queue, seen = [str(run_id)], set()
        while queue and len(seen) < 500:
            rid = queue.pop(0)
            if rid in seen:
                continue
            seen.add(rid)
            run = store.load(rid)
            if run is None:
                continue
            raw = (run.vars or {}).get("_flow_warnings") if isinstance(getattr(run, "vars", None), dict) else None
            if isinstance(raw, list):
                out.extend(w.strip() for w in raw if isinstance(w, str) and w.strip())
            if callable(list_children):
                try:
                    children = list_children(parent_run_id=rid)
                except TypeError:
                    children = list_children(rid)
                queue.extend(str(getattr(c, "run_id", c)) for c in (children or []))
        return out

    def conclude_run(self, run_id: str, *, command_id: str, note: Optional[str] = None) -> Dict[str, Any]:
        """Ask a run of one of the office's automations (an occurrence, or a run below it) to CONCLUDE: the gateway's own
        `POST /commands {type: "conclude"}`, on the steer lane to the run's live descendants. An agent loop takes it at
        its next iteration, before that iteration's model call, and runs its tool-free conclusion: the turn ends with an
        answer and the stop reason `operator_conclude` (AbstractAgent `react_runtime.py`). Gentler than `stop_current`,
        which cancels the turn. `note` (at most 2,000 characters) is quoted to the model. Appended to the plane's
        command store as the caller's, idempotent on `command_id`. Refusals: 404 `run_not_found` (not a run of the
        office's automations), 409 (an automation's controller run: its stop is `stop_current`), 422 `invalid_request`.
        Answers `{accepted, duplicate, seq}`."""
        from datetime import datetime, timezone

        from fastapi import HTTPException

        from abstractruntime.storage.commands import CommandRecord

        from .routes.gateway import _refuse_run_command_on_automation_root

        rid, cid = str(run_id or ""), str(command_id or "")
        if not cid.strip():
            raise SeamError(422, "invalid_request", "command_id is required (the same id again concludes once)")
        if note is not None and (not isinstance(note, str) or len(note) > 2000):
            raise SeamError(422, "invalid_request", "note is a text of at most 2,000 characters")
        self._require_office_run(rid)
        try:
            _refuse_run_command_on_automation_root(self._service, run_id=rid, typ="conclude")
        except HTTPException as exc:
            raise _seam_error(exc) from None
        payload: Dict[str, Any] = {"note": note} if note else {}
        who = getattr(self._principal, "user_id", "") or "office"
        record = CommandRecord(command_id=cid, run_id=rid, type="conclude", payload=payload,
                               ts=datetime.now(timezone.utc).isoformat(), client_id=f"office:{who}", seq=0)
        res = self._service.runner.command_store.append(record)
        try:
            self._service.runner.nudge(rid)
        except Exception:  # noqa: BLE001 - the next pass applies it anyway
            pass
        return {"accepted": bool(res.accepted), "duplicate": bool(res.duplicate), "seq": int(res.seq)}

    def run_limits(self, run_id: str) -> Dict[str, Any]:
        """How full each model-calling run of an office run's tree is (contract `gateway-seam.md` section 3): `{runs:
        [{run_id, parent_run_id, provider, model, estimated_used, context_window, context_pct, max_input_tokens,
        max_tokens, budget_pct, current_iteration, max_iterations, warn_tokens_pct}]}`, the run first, then its sub-runs
        (at most 50), only runs that made a model call or carry a token count. `estimated_used` is the agent loop's own
        estimate of the context it sends (`_limits.estimated_tokens_used`); `context_window` is the model's window as
        AbstractCore's registry knows it, read through the runtime's discovery seam
        (`abstractruntime.integrations.abstractcore.lookup_registry_model_capabilities(model)["max_tokens"]`, the read
        `AbstractCoreDiscoveryFacade.lookup_registry_model_capabilities` is; it needs no runtime client, and a plane
        whose runtime has no AbstractCore LLM client has no facade to bind), null for a model the registry does not
        know (never a guessed default); `provider`/`model` are those of the run's latest model call. `budget_pct` is
        against the run's own input budget when one is set. 404 `run_not_found` for any other run."""
        self._require_office_run(str(run_id))
        from abstractruntime.integrations.abstractcore import lookup_registry_model_capabilities

        store = self._service.host.run_store
        ledger = self._service.host.ledger_store
        list_children = getattr(store, "list_children", None)

        def number(value: Any) -> Optional[int]:
            return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

        rows: List[Dict[str, Any]] = []
        queue, seen = [str(run_id)], set()
        while queue and len(seen) < 50:
            rid = queue.pop(0)
            if rid in seen:
                continue
            seen.add(rid)
            run = store.load(rid)
            if run is None:
                continue
            limits = (run.vars or {}).get("_limits") if isinstance(getattr(run, "vars", None), dict) else None
            limits = limits if isinstance(limits, dict) else {}
            provider = model = None
            for rec in reversed((ledger.list(rid) or [])[-200:]):
                effect = rec.get("effect") if isinstance(rec, dict) else None
                if isinstance(effect, dict) and effect.get("type") == "llm_call":
                    payload = effect.get("payload") if isinstance(effect.get("payload"), dict) else {}
                    provider, model = payload.get("provider"), payload.get("model")
                    break
            used = number(limits.get("estimated_tokens_used"))
            if model is not None or used is not None:
                caps = lookup_registry_model_capabilities(str(model)) if model else None
                window = number((caps or {}).get("max_tokens"))
                budget = number(limits.get("max_input_tokens")) or number(limits.get("max_tokens"))
                rows.append({
                    "run_id": rid, "parent_run_id": getattr(run, "parent_run_id", None), "provider": provider, "model": model,
                    "estimated_used": used, "context_window": window,
                    "context_pct": round(used / window, 4) if used is not None and window else None,
                    "max_input_tokens": number(limits.get("max_input_tokens")), "max_tokens": number(limits.get("max_tokens")),
                    "budget_pct": round(used / budget, 4) if used is not None and budget else None,
                    "current_iteration": number(limits.get("current_iteration")),
                    "max_iterations": number(limits.get("max_iterations")),
                    "warn_tokens_pct": limits.get("warn_tokens_pct"),
                })
            if callable(list_children):
                try:
                    children = list_children(parent_run_id=rid)
                except TypeError:
                    children = list_children(rid)
                queue.extend(str(getattr(c, "run_id", c)) for c in (children or []))
        return {"runs": rows}

    def run_message_stats(self, run_id: str) -> Dict[str, Any]:
        """`GET /runs/{run_id}/message-stats` for a run of THIS plane: `{wall_time_seconds, input_tokens,
        output_tokens, tool_calls}` summed over the run and its sub-runs (None where not yet known)."""
        from .message_stats import message_stats

        self._require_office_run(str(run_id))
        try:
            return message_stats(self._service.host.run_store, getattr(self._service.host, "ledger_store", None), str(run_id))
        except KeyError:
            raise SeamError(404, "run_not_found", f"no run {run_id!r} on this plane") from None
        except ValueError as e:
            raise SeamError(503, "stats_unavailable", str(e)) from None

    def run_view(self, run_id: str) -> Dict[str, Any]:
        """The body `GET /runs/{run_id}/view` serves for a run of an office automation of this plane (404
        `run_not_found` for any other run): AbstractRuntime's replay view of the run TREE (`replay_view_v1`:
        `version, root_run_id, session_id, workflow, status, display_status, interaction, open_waits, runs,
        messages, activities, artifacts, usage, warnings, cursor`). `runs` names every run of the tree with its
        parent, workflow and status, so a seat's turn (the flow's run, the seat flow's run, the agent's run) is
        known without listing children. Read as the route reads it: the cached fold of this plane's stores."""
        import json as _json

        from .replay_view import get_view_hub, read_view

        self._require_office_run(str(run_id))
        host = self._service.host
        entry = get_view_hub().entry(ledger_store=host.ledger_store, run_store=host.run_store, root_run_id=str(run_id))
        _token, body, _delta = read_view(entry)
        return _json.loads(body)

    def is_office_target(self, definition_or_target: Mapping[str, Any]) -> bool:
        """Is this automation's target one of the office's own bundles on this plane, by origin: a bundle ref this
        plane's registry serves from a file the package's `bundle_paths` returned? The same test the gateway applies
        before calling the occurrence resolver."""
        from .abstractoffice_seam import is_office_target

        return is_office_target(self.data_dir, definition_or_target)

    # --- automations ---------------------------------------------------------------------------

    def _automation_any(self, automation_id: str) -> Dict[str, Any]:
        from .routes.automations import _get

        try:
            return _get(self._service, self._principal, str(automation_id))
        except Exception as exc:  # noqa: BLE001
            raise _mapped(exc) from None

    def get_automation(self, automation_id: str) -> Dict[str, Any]:
        """`GET /automations/{id}` for an automation of this plane whose target is one of the office's own bundles
        (404 `automation_not_found` for any other automation, like an unknown one)."""
        out = self._automation_any(automation_id)
        if not self.is_office_target(out.get("definition") or {}):
            raise SeamError(404, "automation_not_found", f"Automation {automation_id} does not exist.")
        return out


class RequestPlane(GatewayPlane):
    """The plane of a signed-in caller (`request_plane`): the reads and feeder members, plus the writes the
    gateway's routes would let that caller make, with their checks."""

    def __init__(self, service: Any, principal: Any, *, source_ids: Any = (), request: Any = None) -> None:
        super().__init__(service, principal, source_ids=source_ids)
        self._request = request  # the caller's own request (start_try_run starts a run through /runs/start with it)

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
        return {**out, "workspace_root": self._automation_any(str(out["automation_id"]))["definition"]["workspace_root"]}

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

    def unarchive_automation(self, automation_id: str, *, command_id: str) -> Dict[str, Any]:
        """`automation.unarchive` for one of the CALLER's own automations: clears its archive and brings it back PAUSED
        (the runtime's own command, `automations/commands.py`); the caller then gives it a trigger again and resumes it.
        Idempotent on `command_id`; 404 for an automation that is not the caller's, 409 `invalid_state` for one that is
        not archived."""
        return self._command(automation_id, command_id, "automation.unarchive", {})

    # --- attachments the caller handed in (contract section 3b) ---------------------------------

    def open_preview(self, files: Any, *, entry: str, label: str = "", web: bool = False) -> Dict[str, Any]:
        """A preview address for the CALLER of a fixed copy in the package's own storage (`<data dir>/abstractoffice`):
        `files` are `{path, file, bytes, sha256}` (the served path, the stored file's absolute path, its size and
        checksum), `entry` the served path opened first, `web` True only when the person allowed this preview to reach
        the web by their own act (off by default: the page then loads and sends nothing outside the copy). Answers
        `{preview_id, path, entry_path, files, idle_seconds, web, expires_at}`; the page runs sandboxed in an opaque origin (`previews.py`, contract `product-preview.md`).
        SeamError `preview_invalid_path`, `preview_entry_missing` (400), `preview_outside_storage` (403),
        `preview_copy_changed` (409), `preview_too_large` (413). Blocking (it hashes the copy): call it from a sync
        route or a worker thread."""
        from .previews import PreviewRefused, open_preview

        try:
            return open_preview(self._principal, data_dir=self.data_dir, files=files, entry=entry, label=label,
                                web=web is True, max_files=int(self.admin_setting("snapshot_max_files")))
        except PreviewRefused as exc:
            raise SeamError(exc.status, exc.reason_code, exc.message) from None

    # --- a person's try of a room's result (contract product-preview.md section 6b) ----------------------------
    #
    # The seam still schedules nothing by itself. A command the person typed is not a scheduled turn: it is what
    # `POST /runs/start` already lets that person do in their own name, so only the request plane offers it.

    def _try_path(self, session_id: str) -> Path:
        import re

        from .run_retention import session_workspace_dirname

        sid = str(session_id or "")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", sid):
            raise SeamError(400, "invalid_session_id", "a try session id is 1 to 128 letters, digits, '.', '_' or '-', starting with a letter or digit")
        name = session_workspace_dirname(sid, tenant_id=str(self._principal.tenant_id or ""), user_id=str(self._principal.user_id or ""))
        return Path(self.data_dir) / "workspaces" / str(name)

    def try_folder(self, session_id: str) -> Path:
        """The gateway-owned folder every run of the try session `session_id` works in (the folder `/runs/start`
        derives from a session id), made here, real and EMPTY: the package's fixed code lays the fresh copy of the
        result into it. 409 `try_folder_exists` when the session already has one: a try session's folder is made once."""
        path = self._try_path(session_id)
        if path.exists() or path.is_symlink():
            raise SeamError(409, "try_folder_exists", f"the try session {session_id!r} already has its folder; start a new session")
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.mkdir()  # never exist_ok: a folder someone made in between is not this session's
        except FileExistsError:
            raise SeamError(409, "try_folder_exists", f"the try session {session_id!r} already has its folder; start a new session") from None
        return path

    def start_try_run(self, *, bundle_ref: str, flow_id: str, session_id: str, input_data: Mapping[str, Any],
                      network: Any = False) -> Dict[str, Any]:
        """One command the person typed, as one run of the CALLER's own account: `POST /runs/start` itself, with every
        check that route applies, for `bundle_ref` (`id@version`), which must be one of the office's own bundles (404
        `bundle_not_found` otherwise), in the session's folder (`try_folder`, which must exist and not be a link),
        with posture "Deny everything, allow listed workspaces" and no listed folder, `execute_command` as the run's
        only tool (`_runtime.allowed_tools`), the session kept out of the person's conversations (`kind: process`).
        Refused like a seat (409 `commands_not_confined`) where the host's sandbox cannot confine that posture. The
        person typing the command is its approval, written as the session's own tool policy
        (`PUT /sessions/{id}/tool-policy`: approve `execute_command` only, clamped to the caller's authorized tools;
        403 `command_tool_not_allowed` when the account may not run commands). The command gets no network
        (`_runtime.command_network: "none"`, refused where this host's sandbox cannot deny it) unless `network is True`
        (the person's grant for that room, passed by the package: the network open) or `network == "loopback"` (this
        host's loopback only, `_runtime.command_network: "loopback"`: a command binds a port on 127.0.0.1 and connects
        to it, a test suite starting its own server; nothing outside; AbstractCore's third mode). Any other value is
        "none". Answers `{run_id}`; the output is the run's own record
        (`GET /runs/{run_id}`). Blocking: call it from a sync route or a worker thread of the request."""
        from .routes.gateway import StartRunRequest, start_run

        if self._request is None:
            raise SeamError(500, "no_request", "start_try_run needs the plane of a request (request_plane(request))")
        ref = str(bundle_ref or "")
        bundle_id, _, version = ref.partition("@")
        if not bundle_id or not version or not self.is_office_target({"bundle_ref": ref}):
            raise SeamError(404, "bundle_not_found", f"{ref!r} is not one of the office's own bundles on this plane")
        folder = self._try_path(session_id)
        if folder.is_symlink() or not folder.is_dir():
            raise SeamError(409, "try_folder_missing", f"the try session {session_id!r} has no folder: lay the copy with try_folder first")
        data = dict(input_data or {})
        for key in ("workspace_root", "workspace", "workspace_allowed_paths", "workspace_access_mode"):
            data.pop(key, None)  # the folder and the posture are the gateway's, never the caller's
        data["workspace"] = {"posture": "allowed_only", "default_mode": "rw", "folders": []}
        runtime_ns = dict(data.get("_runtime") or {}) if isinstance(data.get("_runtime"), Mapping) else {}
        runtime_ns["allowed_tools"] = ["execute_command"]
        runtime_ns.pop("command_network", None)
        if network == "loopback":
            runtime_ns["command_network"] = "loopback"
        elif network is not True:
            runtime_ns["command_network"] = "none"
        data["_runtime"] = runtime_ns
        problem = workspace_outside_assigned_root({"workspace_root": str(folder)}, {
            "workspace_root": str(folder), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": [],
            "_runtime": {"allowed_tools": ["execute_command"]}})
        if problem:
            raise SeamError(409, "commands_not_confined", problem)
        req = StartRunRequest(bundle_id=bundle_id, bundle_version=version, flow_id=str(flow_id), session_id=str(session_id),
                              input_data=data, kind="process")
        principal = self._principal

        async def _start() -> Any:
            from .security.principal import reset_current_gateway_principal, set_current_gateway_principal

            from .routes.session_tool_policy import _write as write_session_tool_policy

            token = set_current_gateway_principal(principal)
            try:
                # The person typing the command is its approval, expressed with the framework's own per-session
                # decision: this session approves `execute_command` and nothing else, clamped to the tools the
                # gateway authorizes for the caller (`PUT /sessions/{id}/tool-policy`).
                written = await write_session_tool_policy(
                    self._request, str(session_id), {"approve": {"tools": ["execute_command"]}, "client": "abstractoffice-try"},
                    merge=False)
                if "execute_command" not in ((written.get("policy") or {}).get("approve") or {}):
                    raise SeamError(403, "command_tool_not_allowed",
                                    "this account may not run commands (execute_command is not one of its tools)")
                return await start_run(req, self._request)
            finally:
                reset_current_gateway_principal(token)

        import anyio.from_thread
        from fastapi import HTTPException

        try:
            answer = anyio.from_thread.run(_start)
        except HTTPException as exc:
            raise _seam_error(exc) from None
        return {"run_id": str(answer.run_id)}

    def end_try_folder(self, session_id: str) -> Dict[str, Any]:
        """Throw the try session's folder away (its runs and their records stay). `{"ended": bool}`: False when there
        was no folder. A folder that is a link is refused (409), never followed."""
        import shutil

        path = self._try_path(session_id)
        if path.is_symlink():
            raise SeamError(409, "try_folder_is_a_link", f"the try session's folder {str(path)!r} is a link: nothing is removed through a link")
        if not path.exists():
            return {"ended": False}
        shutil.rmtree(path)
        return {"ended": True}

    # --- answering a wait of an office run (contract approve-one-tool-call.md) ----------------------------------

    def answer_wait(self, run_id: str, wait_key: str, *, command_id: str, approved: Optional[bool] = None,
                    response: Optional[str] = None, tool_ids: Optional[List[str]] = None,
                    reason: Optional[str] = None) -> Dict[str, Any]:
        """The CALLER's answer to one open wait of a run of one of the office's automations: `approved` (True or
        False) for a tool approval, `response` (text) for a question, exactly one of them. It is the gateway's own
        `POST /commands` `resume`, with that route's checks (`_refuse_run_command_on_automation_root`,
        `_check_automation_wait_answer`), appended to the plane's command store as the caller's, idempotent on
        `command_id`. A tool approval answers its whole batch, unless `tool_ids` names the calls it approves (the ids
        `summary.attention.waits[*].details[*].id`; the calls that did not ask run too, the other asking calls are
        refused with `reason`). Refusals: 404
        `run_not_found` (not a run of the office's automations), 409 `wait_not_open` (the run does not wait on
        `wait_key` now), 409 `not_answerable` (a wait no person answers: an event, a signal), 422 `invalid_request`
        (the answer does not fit the wait). Answers `{accepted, duplicate, seq}`."""
        from fastapi import HTTPException

        from abstractruntime.automations.attention import wait_kind
        from abstractruntime.core.models import RunStatus
        from abstractruntime.storage.commands import CommandRecord

        from .routes.gateway import _check_automation_wait_answer, _refuse_run_command_on_automation_root

        rid, key, cid = str(run_id or ""), str(wait_key or ""), str(command_id or "")
        if not cid.strip():
            raise SeamError(422, "invalid_request", "command_id is required (the same id again answers once)")
        if (approved is None) == (response is None):
            raise SeamError(422, "invalid_request", "give exactly one of approved (a tool approval) or response (a question)")
        if approved is not None and not isinstance(approved, bool):
            raise SeamError(422, "invalid_request", "approved must be true or false")
        if response is not None and (not isinstance(response, str) or not response.strip()):
            raise SeamError(422, "invalid_request", "response must be non-empty text")
        self._require_office_run(rid)
        run = self._service.host.run_store.load(rid)
        if run is None or run.status != RunStatus.WAITING or run.waiting is None or str(run.waiting.wait_key or "") != key:
            raise SeamError(409, "wait_not_open", f"run {rid!r} does not wait on {key!r} now")
        kind = wait_kind(run)
        if kind not in ("tool_approval", "ask_user"):
            raise SeamError(409, "not_answerable", f"run {rid!r} waits on {kind or 'something'} no person answers")
        if (tool_ids is not None or reason is not None) and approved is None:
            raise SeamError(422, "invalid_request", "tool_ids and reason belong to a tool approval (approved=)")
        answer: Dict[str, Any] = {"approved": approved} if approved is not None else {"response": response}
        if tool_ids is not None:
            answer["tool_ids"] = list(tool_ids) if isinstance(tool_ids, (list, tuple)) else tool_ids
        if reason is not None:
            answer["reason"] = reason
        command_payload = {"wait_key": key, "payload": answer}
        try:
            _refuse_run_command_on_automation_root(self._service, run_id=rid, typ="resume")
            _check_automation_wait_answer(self._service, run_id=rid, command_payload=command_payload)
        except HTTPException as exc:
            raise _seam_error(exc) from None
        from datetime import datetime, timezone

        record = CommandRecord(command_id=cid, run_id=rid, type="resume", payload=command_payload,
                               ts=datetime.now(timezone.utc).isoformat(), client_id=f"person:{self._principal.user_id}", seq=0)
        res = self._service.runner.command_store.append(record)
        try:
            self._service.runner.nudge(rid)
        except Exception:  # noqa: BLE001 - the next pass applies it anyway
            pass
        return {"accepted": bool(res.accepted), "duplicate": bool(res.duplicate), "seq": int(res.seq)}

    def max_attachment_bytes(self) -> int:
        """The largest attachment `POST /attachments/upload` and `/attachments/ingest` accept, as configured."""
        from .routes.gateway import _max_attachment_bytes

        return int(_max_attachment_bytes())

    def open_attachment(self, reference: Mapping[str, Any], *, session_id: str) -> "AttachmentReader":
        """An attachment of the CALLER's own store, by its reference, with the checks a run start applies: the
        reference is an uploaded attachment's (the media allow-list) and is rebuilt from its id and descriptive keys,
        the attachment exists and is visible to `session_id`; 404 `attachment_not_found` otherwise. The size is
        known before any byte is read. Blocking file I/O: call it off the event loop."""
        from fastapi import HTTPException

        from .client_media import MEDIA_REFUSAL, _is_attachment_ref, rebuild_attachment_ref
        from .routes.gateway import _artifact_store_or_500, _artifact_visible_to_session, _record_artifact_access_best_effort

        if not _is_attachment_ref(reference):
            raise SeamError(400, "media_not_an_attachment", MEDIA_REFUSAL)
        ref = rebuild_attachment_ref(reference)
        artifact_id = ref["$artifact"]
        sid = str(session_id or "").strip()
        if not sid:
            raise SeamError(400, "session_required", "session_id is required: the session the attachment was uploaded in")
        try:
            store = _artifact_store_or_500(self._service)
        except HTTPException as exc:
            raise _seam_error(exc) from None
        try:
            meta = store.get_metadata(artifact_id)
        except Exception as exc:  # noqa: BLE001 - the store refuses an id it cannot parse
            raise SeamError(400, "invalid_artifact_id", f"Invalid artifact id: {exc}") from None
        not_found = SeamError(404, "attachment_not_found", f"Artifact '{artifact_id}' not found")
        if meta is None:
            raise not_found
        ref_run_id = str(ref.get("run_id") or ref.get("artifact_run_id") or "").strip()
        meta_run_id = str(getattr(meta, "run_id", "") or "").strip()
        if ref_run_id and meta_run_id and ref_run_id != meta_run_id:
            raise SeamError(400, "artifact_ref_mismatch", "Artifact ref has mismatched run_id")
        if not _artifact_visible_to_session(meta, sid, run_store=self._service.host.run_store):
            raise not_found
        path = None
        content_path = getattr(store, "content_path", None)
        if callable(content_path):
            try:
                path = content_path(artifact_id)
            except Exception:  # noqa: BLE001 - a store without a file falls back to its load
                path = None
        if path is not None:
            path = Path(path)
            if not path.is_file():
                raise not_found
            size = int(path.stat().st_size)
        else:
            size = int(getattr(meta, "size_bytes", -1) or 0)
        tags = getattr(meta, "tags", None) or {}
        _record_artifact_access_best_effort(store, artifact_id, action="read", run_id=meta_run_id, session_id=sid)
        return AttachmentReader(
            artifact_id=artifact_id, filename=str(tags.get("filename") or getattr(meta, "filename", "") or ""),
            content_type=str(getattr(meta, "content_type", "") or "application/octet-stream"), size=size,
            sha256=str(tags.get("sha256") or ""), session_id=sid, _path=path, _store=store)


class AttachmentReader:
    """An attachment `RequestPlane.open_attachment` checked: its descriptive values, its size before its bytes, and
    its content as a stream (`open()`, `chunks()`, or `with reader as fh:`)."""

    def __init__(self, *, artifact_id: str, filename: str, content_type: str, size: int, sha256: str, session_id: str,
                 _path: Optional[Path], _store: Any) -> None:
        self.artifact_id = artifact_id
        self.filename = filename
        self.content_type = content_type
        self.size = int(size)
        self.sha256 = sha256
        self.session_id = session_id
        self._path = _path
        self._store = _store
        self._fh: Any = None

    def __repr__(self) -> str:
        return f"AttachmentReader(artifact_id={self.artifact_id!r}, filename={self.filename!r}, size={self.size})"

    def open(self) -> Any:
        """A binary file on the stored content: a stream on a file-backed store (the gateway's), the loaded bytes
        otherwise."""
        import io

        if self._path is not None:
            return open(self._path, "rb")
        artifact = self._store.load(self.artifact_id)
        if artifact is None:
            raise SeamError(404, "attachment_not_found", f"Artifact '{self.artifact_id}' not found")
        return io.BytesIO(bytes(getattr(artifact, "content", b"") or b""))

    def chunks(self, size: int = 1024 * 1024) -> Any:
        with self.open() as fh:
            while True:
                chunk = fh.read(int(size))
                if not chunk:
                    return
                yield chunk

    def __enter__(self) -> Any:
        self._fh = self.open()
        return self._fh

    def __exit__(self, *exc: Any) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None




def workspace_outside_assigned_root(definition: Mapping[str, Any], input_data: Mapping[str, Any]) -> Optional[str]:
    """None when an occurrence's EFFECTIVE workspace is exactly its automation's assigned folder, else why not.

    For the occurrence resolver: `input_data` is what it receives (after the gateway's workspace resolver), parsed by
    AbstractRuntime's own `WorkspaceScope.from_input_data`, the reader the file and command tools use, so the answer
    is about what the tools will do, not about the request that produced it. Exactly the assigned folder means: the
    root is `definition["workspace_root"]`; the access mode is `workspace_only`, or `workspace_or_allowed` with no
    allowed folder but the root (`all_except_ignored` never); no read-only mount, and no allowed folder but the root,
    EXCEPT the administrator's `command_path_extra` folders, by real path, as read at this gateway's boot
    (`command_sandbox.path_extra_at_boot`: the folders on every command's PATH), each listed in both
    `workspace_allowed_paths` and `workspace_read_only_paths` (the runtime's stamp makes that an `ro` row: a toolchain
    a seat reads and runs, never writes; the admitted mounts are audited as `office_occurrence_mounts_admitted`); no
    writable exception or built-in
    allowance outside the root; the commands' home and temporary folder, when named, the gateway's own under
    `<plane>/sandbox/`; the assigned folder not reached through a link. Folders are compared by
    AbstractRuntime's `utils.workspace_paths.real_folder_inside` (links and `..` followed, identity on disk). Refused folders and the built-in denies
    only narrow, and the root may be read-only. And when the occurrence may use a command tool (its tool ceiling names
    one, or it has none), the host's command sandbox must confine this posture: on a gateway started with
    --unsandboxed-commands and no such sandbox, the answer is that reason."""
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
    from abstractruntime.utils.workspace_paths import real_folder_inside

    def same_folder(a: Any, b: Any) -> bool:
        return real_folder_inside(a, b) and real_folder_inside(b, a)

    literal = Path(assigned_raw).expanduser()
    if literal.is_symlink() or not real_folder_inside(literal, literal.parent):
        # The real folder must be where it is named: a link standing in for it would confine nothing.
        return f"the automation's assigned folder {str(literal)!r} is reached through a link, or does not exist"
    if not same_folder(scope.root, literal):
        return f"the occurrence works in {str(scope.root)!r}, not in the automation's assigned folder {str(literal)!r}"

    def outside(paths: Any) -> List[str]:
        return [str(p) for p in paths if not same_folder(p, literal)]

    if scope.access_mode == "all_except_ignored":
        return "the occurrence's access mode is all_except_ignored (every folder except the refused ones)"
    # The administrator's `command_path_extra` folders (as read at this boot) may be mounted read-only: the runtime's
    # stamp gives a folder outside the root a sandbox row only when it is an allowed path, with mode `ro` when it is
    # also a read-only root (`workspace_scoped_tools.sandbox_stamp`), so the folder stands in BOTH
    # `workspace_allowed_paths` and `workspace_read_only_paths`; a toolchain the seat reads and runs, never writes.
    from .command_sandbox import path_extra_at_boot

    toolchains = {os.path.realpath(f) for f in path_extra_at_boot()}
    read_only = {os.path.realpath(str(p)) for p in scope.read_only_paths}
    hint = "only the administrator's command_path_extra folders may be mounted read-only"

    def toolchain_mount(p: Any) -> bool:
        real = os.path.realpath(str(p))
        return real in toolchains and real in read_only

    if scope.access_mode == "workspace_or_allowed":
        beyond = [p for p in outside(scope.allowed_paths) if not toolchain_mount(p)]
        if beyond:
            return f"the occurrence may also reach {beyond} ({hint}, listed in workspace_allowed_paths and workspace_read_only_paths)"
    admitted: List[str] = []
    if scope.read_only_paths:
        admitted = sorted(read_only)
        if any(m not in toolchains for m in admitted):
            return f"the occurrence has read-only mounts {list(scope.read_only_paths)} ({hint})"
    if outside(scope.writable_paths):
        return f"the occurrence has writable folders outside its root {outside(scope.writable_paths)}"
    if outside(scope.builtin_allow):
        return f"the occurrence has built-in allowances outside its root {outside(scope.builtin_allow)}"
    # The commands' home and temporary folder: the gateway's own, under `<plane>/sandbox/` (command_folders.py).
    from .command_folders import KEYS as COMMAND_FOLDER_KEYS, SANDBOX_DIR

    sandbox_dir = Path(literal).resolve().parent.parent / SANDBOX_DIR
    from abstractruntime.utils.workspace_paths import command_folder_parent_refusal

    for key in COMMAND_FOLDER_KEYS:
        value = input_data.get(key)
        if value and (not (real_folder_inside(value, sandbox_dir) and not same_folder(value, sandbox_dir))
                      or command_folder_parent_refusal(str(value), key=key, parents=(str(sandbox_dir),))):
            return f"the occurrence's {key} {str(value)!r} is not the gateway's own folder under {str(sandbox_dir)!r}"
    # Commands: the folder confines a command only where the host's sandbox expresses this posture. On a gateway
    # started with --unsandboxed-commands and no such sandbox, a command runs with the gateway's own file access.
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import SANDBOXED_TOOL_NAMES

    runtime_ns = input_data.get("_runtime") if isinstance(input_data.get("_runtime"), Mapping) else {}
    allowed_tools = runtime_ns.get("allowed_tools")
    holds_commands = not isinstance(allowed_tools, list) or bool(set(map(str, allowed_tools)) & set(SANDBOXED_TOOL_NAMES))
    if holds_commands:
        from .command_sandbox import state as sandbox_state

        st = sandbox_state()
        from abstractruntime.integrations.abstractcore.command_sandbox_host import KIND_NONE

        if (st.get("kinds") or {}).get("allowed_only", KIND_NONE) == KIND_NONE and st.get("unsandboxed_commands_allowed"):
            return ("commands are not confined on this gateway (" + str(st.get("line") or "unsandboxed") + "): a seat "
                    "that holds a command tool would reach every folder the gateway can")
    if admitted:  # the check passed with the administrator's toolchain folders mounted read-only: on the record
        _audit({"event": "office_occurrence_mounts_admitted", "workspace_root": str(scope.root), "mounts": admitted})
    return None


def _audit(entry: Dict[str, Any]) -> None:
    """One line in the gateway's audit log (`<data dir>/audit_log.jsonl`), as the gateway's other background writers
    record theirs; never the event's body. Auditing never breaks the caller."""
    import datetime
    import json

    try:
        from .security.gateway_security import _AUDIT_LOCK, _audit_data_dir_from_env, _audit_log_enabled

        if not _audit_log_enabled(default=True):
            return
        line = json.dumps({"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(), "actor": "system:office", **entry},
                          ensure_ascii=False, separators=(",", ":")) + "\n"
        with _AUDIT_LOCK:
            path = (_audit_data_dir_from_env() / "audit_log.jsonl").resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "ab") as fh:
                fh.write(line.encode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001 - auditing never breaks the caller
        return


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
    return RequestPlane(get_gateway_service_for_principal(principal), principal, source_ids=office_source_ids(), request=request)


__all__ = ["AttachmentReader", "GatewayPlane", "MAX_EVENT_DATA_BYTES", "RequestPlane", "SeamError", "process_role", "request_plane", "workspace_outside_assigned_root"]
