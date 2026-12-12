"""Automations v1 HTTP façade (contract F), under `/api/gateway`.

The gateway PROJECTS runtime truth: an automation is a durable runtime root
run (`automation_id == run_id`) driven by the shipped controller bundle; its
occurrences are child runs. Nothing here schedules or executes work.

Every non-2xx answer on these paths carries
`{"detail": {"reason_code", "message", "field"?, "command_id"?}}`
(`automation_errors.py`).
"""

from __future__ import annotations

import asyncio
import copy
import datetime
import logging
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

# Runtime seams (automations contracts A-E): imported directly, so a runtime
# without them fails at import, never silently.
from abstractruntime.automation_queries import ChangedSinceUnsupported, automation_summary
from abstractruntime.automations.attention import (
    attention_page_by_rows,
    list_attention,
    normalize_occurrence_output,
    pending_waits,
    pending_waits_by_automation,
)
from abstractruntime.automations.commands import STOPPED_CAUSE_FLOW_NOT_INSTALLED, command_digest, stopped_facts
from abstractruntime.automations.commands import resumable as runtime_resumable
from abstractruntime.automations.consumers import automation_generation, store_key
from abstractruntime.automations.ledger import automation_records, find_by_idempotency_key, record_key, record_payload
from abstractruntime.automations.models import (
    AUTOMATION_STATUSES,
    AutomationError as RuntimeAutomationError,
    automation_id_for,
    discussion_ids,
    automation_session_id,
    automation_status,
    revise_definition,
)
from abstractruntime.automations.service import (
    adopt_legacy_schedule_projection,
    create_automation,
    get_automation,
    NOT_RECORDED,
    latest_occurrence,
    recorded_latest_occurrence,
    list_occurrences,
    start_discussion,
)
from abstractruntime.core.models import RunStatus
from abstractruntime.core.run_attribution import filter_values
from abstractruntime.session_history import SessionHistoryError
from abstractruntime.session_turns import OccurrenceNotInSession
from abstractruntime.storage.commands import CommandRecord

from ..automation_attention import (
    AttentionCursorError,
    attention_store_for,
    format_attention_cursor,
    parse_attention_cursor,
)
from ..automation_command_types import AUTOMATION_COMMAND_TYPES, AUTOMATION_SUMMARY_CAPABILITIES
from ..automation_defaults import (
    AutomationDefaultsError,
    fold_connection_id,
    manifest_automation_defaults,
    strip_server_owned_input,
    validate_flow_automation_defaults,
)
from ..automation_errors import AutomationError
from ..automation_order import InvalidOrderCursor, automation_section
from ..automation_order import decode_cursor as decode_order_cursor
from ..automation_order import order_key as automation_order_key
from ..automation_order import ordered as ordered_automations
from ..automation_order import page as order_page
from ..automation_order import section_counts as automation_section_counts
from ..automation_pause_reasons import clear_pause_reason, pause_reason
from ..automation_schedule import first_run_sentence, is_schedule_v2, owner_time_zone, schedule_fields, trigger_time_zone, with_time_zone
from ..run_retention import resolve_gateway_run_workspace, write_gateway_workspace_marker
from ..run_workspace_guard import guard_run_vars
from ..service import get_gateway_service
from ..work_pools import off_loop
from .gateway import (
    DEFAULT_AGENT_SENTINEL,
    _off_the_event_loop,
    _parse_any_string_list,
    _principal_from_request,
    _require_bundle_host,
    _resolve_bundle_from_host,
    _resolve_default_agent_or_409,
    _sanitize_run_workspace_policy,
    _split_bundle_ref,
    _strip_client_workflow_policy,
    _workflow_gate,
)

router = APIRouter(prefix="/gateway", tags=["automations"])
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def load_automation_controller(svc: Any, automation_id: str) -> Any:
    """The controller run of `automation_id` in THIS principal's store, or 404.

    Another principal's automation is absent from this store (the plane is
    selected per principal), so it reads as `automation_not_found`.
    """
    run = svc.runner.run_store.load(str(automation_id))
    meta = (run.vars or {}).get("_meta") if run is not None and isinstance(run.vars, dict) else None
    if not (isinstance(meta, dict) and isinstance(meta.get("automation"), dict)):
        raise AutomationError(404, "automation_not_found", f"Automation {automation_id} does not exist.")
    return run


def automation_attention_seq(controller: Any) -> int:
    """The latest attention seq the controller allocated (`_runtime.automation.attention_seq`, contract A)."""
    runtime_ns = (controller.vars or {}).get("_runtime")
    state = runtime_ns.get("automation") if isinstance(runtime_ns, dict) else None
    seq = state.get("attention_seq", 0) if isinstance(state, dict) else 0
    return int(seq) if isinstance(seq, int) and not isinstance(seq, bool) else 0


# ---------------------------------------------------------------------------
# Trigger sources
# ---------------------------------------------------------------------------


@router.get("/trigger-sources")
async def list_trigger_sources() -> Dict[str, Any]:
    """Every trigger source the runtime registry knows (contract C/F).

    Built-ins missing or broken raise (a required seam: 500 `internal_error`);
    a broken third-party source is listed `available: false` with a reason.
    """
    from abstractruntime.triggers.registry import trigger_sources

    items: List[Dict[str, Any]] = []
    for row in trigger_sources():
        descriptor = row.get("descriptor")
        if isinstance(descriptor, dict):
            item = {**descriptor, "available": bool(row.get("available"))}
        else:
            item = {"id": str(row.get("name") or ""), "available": False}
        if row.get("unavailable_reason"):
            item["unavailable_reason"] = str(row["unavailable_reason"])
        items.append(item)
    return {"items": items}


# ---------------------------------------------------------------------------
# Attention: per-principal seen cursor
# ---------------------------------------------------------------------------


class SeenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attention_cursor: str


@router.post("/automations/{automation_id}/seen")
async def mark_automation_seen(request: Request, automation_id: str, req: SeenRequest) -> Dict[str, Any]:
    """Record that this principal has seen attention items up to `attention_cursor`.

    Monotonic: an older cursor is ignored and the stored (newer) one returned.
    Clients send the cursor of the last item they DISPLAYED, never the
    summary's latest, so items they did not show stay unseen. A cursor beyond
    the automation's latest attention item is refused (422 invalid_request).
    Pending human waits are not cleared by `/seen`.
    """
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    controller = load_automation_controller(svc, automation_id)
    try:
        seq = parse_attention_cursor(req.attention_cursor)
    except AttentionCursorError as e:
        raise AutomationError(422, "invalid_request", str(e), field="attention_cursor")
    latest = automation_attention_seq(controller)
    if seq > latest:
        raise AutomationError(
            422,
            "invalid_request",
            f"attention_cursor {req.attention_cursor} is beyond the automation's latest attention item ({format_attention_cursor(latest)}).",
            field="attention_cursor",
        )
    stored, _changed = attention_store_for(svc, principal).mark_seen(str(controller.run_id), seq)
    invalidate_automations_listing(svc)
    return {"attention_cursor": format_attention_cursor(stored)}




# ---------------------------------------------------------------------------
# PART 2: the façade over abstractruntime.automations
# ---------------------------------------------------------------------------

_STATUS_BY_REASON = {
    "automation_not_found": 404,
    "occurrence_not_found": 404,
    "revision_conflict": 409,
    "automation_busy": 409,
    "invalid_state": 409,
    "identity_conflict": 409,
    "cursor_expired": 409,
    "history_unavailable": 409,
}
_ITEMS_MAX = 20
_EXCERPT_MAX = 280


def _domain_error(exc: RuntimeAutomationError, *, command_id: Optional[str] = None) -> AutomationError:
    reason = str(getattr(exc, "reason_code", "") or "invalid_definition")
    return AutomationError(_STATUS_BY_REASON.get(reason, 422), reason, str(exc), field=getattr(exc, "field", None), command_id=command_id)


def _principal_tuple(principal: Any) -> tuple[str, str]:
    """The (tenant, user) an automation id is derived from (same tuple as the seen store)."""
    return str(getattr(principal, "tenant_id", None) or "default"), str(getattr(principal, "user_id", None) or "")


def _nudge(svc: Any, run_id: str) -> None:
    svc.runner.start()
    svc.runner.nudge(str(run_id))


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------- summaries


def _trigger_summary(envelope: Dict[str, Any], definition_trigger: Dict[str, Any]) -> str:
    source_id = str(envelope.get("source_id") or "")
    payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}
    if source_id == "manual":
        return f"manual: run now ({payload.get('command_id')})"
    if source_id == "schedule":
        # The summary's own rule sentence (one wording, one casing); a schedule@1 binding has no
        # zone of its own, so its times read in UTC here.
        from ..automation_schedule import rule_text

        zone = trigger_time_zone(definition_trigger, "UTC")
        return f"schedule: {rule_text(definition_trigger, zone)}, tick {payload.get('tick')}"
    return f"{source_id}@{envelope.get('source_version')}"


def _live_status(status: str, has_human_wait: bool) -> str:
    """The ledger status; a running occurrence reads `waiting` only while it
    (or a run below it) waits on a PERSON (a typed `pending_waits` entry:
    ask_user, tool_approval, event). An occurrence root parked on its agent
    subworkflow is still running."""
    if status == "running" and has_human_wait:
        return "waiting"
    return status


def _triggers_by_revision(ledger_store: Any, automation_id: str) -> Dict[int, Dict[str, Any]]:
    """{revision: the trigger binding in force at that revision}, from the
    automation's `created` / `revised` ledger records (the definition each
    one committed)."""
    out: Dict[int, Dict[str, Any]] = {}
    for rec in automation_records(ledger_store, str(automation_id), "automation.created", "automation.revised"):
        definition = rec["payload"]["definition"]
        out[int(definition["revision"])] = definition["trigger"]
    return out


def _occurrence_answer(child: Any, artifact_store: Any) -> Dict[str, Any]:
    if child is None or child.status not in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED):
        return {"answer": "", "error": None}
    # `lazy`: only the answer/notify/success/error values are resolved, never the rest of an
    # agent's output (2026-10-26: one excerpt resolved 1,705 artifacts).
    return normalize_occurrence_output(child, artifact_store=artifact_store, lazy=True)


def context_used_tokens(child: Any) -> Optional[int]:
    """The token size of the automation session's history as last replayed: the
    `replayed_tokens` of the history-window receipt the controller froze with the
    occurrence's inputs (`vars._runtime.session_history`, ADR-0026 — "newest whole
    turns up to the budget, recorded"; runtime automations/controller.py
    `prepare_context`). READ, never computed: an occurrence without a receipt
    (independent context, a run older than the receipt, a legacy wrapper) is None."""
    vars_ = getattr(child, "vars", None)
    runtime_ns = vars_.get("_runtime") if isinstance(vars_, dict) else None
    note = runtime_ns.get("session_history") if isinstance(runtime_ns, dict) else None
    n = note.get("replayed_tokens") if isinstance(note, dict) else None
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return None
    return n


def _attention_block(svc: Any, principal: Any, controller: Any, waits: List[Dict[str, Any]],
                     seen_by_automation: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    latest = automation_attention_seq(controller)
    if seen_by_automation is not None:
        # The listing's one read of the principal's cursors (`seen_seqs`); 0 = never seen.
        seen = int(seen_by_automation.get(str(controller.run_id), 0))
    else:
        seen = attention_store_for(svc, principal).seen_seq(str(controller.run_id))
    items: List[Dict[str, Any]] = []
    if latest > seen:
        # Nothing unseen (the usual case): the ledger is not read at all. Otherwise
        # `list_attention` reads back from the ledger's end to the seen floor, once: the items
        # with seq in (seen, latest] are append-only ledger facts, so that pair names them.
        state = ((getattr(controller, "vars", None) or {}).get("_runtime") or {}).get("automation") or {}
        items = _unseen_items(svc, str(controller.run_id), seen, latest, state.get("attention_rows"))
    unseen = max(latest - seen, len(items), 0)
    return {
        "pending_waits": len(waits),
        "unread": unseen > 0,
        "unseen_count": unseen,
        "cursor": format_attention_cursor(latest),
        "items": items,
        # Typed waits (decision D1): {run_id, wait_key, kind, reason, index,
        # prompt?, choices?, details?} exactly as the runtime types them.
        "waits": [dict(w) for w in waits[:_ITEMS_MAX]],
    }


_UNSEEN_LOCK = threading.Lock()
_UNSEEN_ITEMS: "OrderedDict[Any, List[Dict[str, Any]]]" = OrderedDict()
_UNSEEN_MAX = 2048


def _unseen_items(svc: Any, automation_id: str, seen: int, latest: int, rows: Any = None) -> List[Dict[str, Any]]:
    """The oldest `_ITEMS_MAX` attention items above `seen`, kept per (plane, automation, seen,
    latest): attention records are append-only and numbered, so a new item moves `latest`
    (a new key) and nothing else can change the answer."""
    key = (store_key(svc.host.run_store), automation_id, int(seen), int(latest))
    with _UNSEEN_LOCK:
        hit = _UNSEEN_ITEMS.get(key)
        if hit is not None:
            _UNSEEN_ITEMS.move_to_end(key)
            return copy.deepcopy(hit)
    # The controller's `attention_rows`: each item's record read by its ledger seq. The ledger is
    # read only when a row is missing or malformed (an item from before the rows were kept and not
    # backfilled, or a crash between a record and its save).
    page = attention_page_by_rows(svc.host.ledger_store, automation_id, rows, after_seq=seen, latest_seq=latest, limit=_ITEMS_MAX)
    if page is None:
        page = list_attention(svc.host.ledger_store, automation_id, after_seq=seen, limit=_ITEMS_MAX, latest_seq=int(latest))
    items = [_attention_item(i) for i in page["items"]]
    with _UNSEEN_LOCK:
        _UNSEEN_ITEMS[key] = items
        while len(_UNSEEN_ITEMS) > _UNSEEN_MAX:
            _UNSEEN_ITEMS.popitem(last=False)
    return copy.deepcopy(items)


def _attention_item(raw: Dict[str, Any]) -> Dict[str, Any]:
    return {k: raw[k] for k in ("kind", "automation_id", "run_id", "index", "at", "title", "body", "cursor") if raw.get(k) is not None}


# What a stopped automation accepts (`_refuse_at_the_door` lets exactly these through): a failed
# one can be edited, turned back on (the runtime revives its controller) and archived; a
# completed one only archived.
_FAILED_CAPABILITIES = ("revise", "resume", "archive", "discuss")
_COMPLETED_CAPABILITIES = ("archive", "discuss")


def _capabilities(status: str, *, resumable: bool = True) -> List[str]:
    """What the automation accepts. `resumable` (a failed one only): False when it has nothing
    left to run (an exhausted one-shot schedule), so `resume` is not listed."""
    if status == "archived":
        return ["unarchive", "discuss"]
    if status == "failed":
        return [c for c in AUTOMATION_SUMMARY_CAPABILITIES if c in _FAILED_CAPABILITIES and (resumable or c != "resume")]
    if status == "completed":
        return [c for c in AUTOMATION_SUMMARY_CAPABILITIES if c in _COMPLETED_CAPABILITIES]
    return [c for c in AUTOMATION_SUMMARY_CAPABILITIES if c != "unarchive"]


def stopped_sentence(facts: Dict[str, Any], zone: str, *, now: Optional[datetime.datetime] = None) -> str:
    """`failed_reason`: ONE plain sentence, what happened and when, from the runtime's typed facts
    (`stopped_facts`): "It stopped on 7 Nov while starting run #38." / "It stopped on 7 Nov."
    (+ " because its flow is not installed" for that typed cause). The day is in the owner's
    zone, the year only when it is not the current one. No error text (that is
    `failed_detail`), no instruction (the clients put their Restart control beside it)."""
    when = ""
    try:
        from zoneinfo import ZoneInfo

        at = datetime.datetime.fromisoformat(str(facts.get("at")).replace("Z", "+00:00")).astimezone(ZoneInfo(zone))
        current = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(ZoneInfo(zone)).year
        month = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[at.month - 1]
        when = f" on {at.day} {month}" + (f" {at.year}" if at.year != current else "")
    except Exception:  # noqa: BLE001 - no readable time: the sentence without it
        when = ""
    index = facts.get("run_index")
    during = ""
    if index is not None:
        during = f" during run #{index}" if facts.get("run_started") else f" while starting run #{index}"
    cause = " because its flow is not installed" if facts.get("cause") == STOPPED_CAUSE_FLOW_NOT_INSTALLED else ""
    return f"It stopped{when}{during}{cause}."


def principal_time_zone(svc: Any, principal: Any) -> str:
    """The automation owner's (= this principal's) time zone: the account preference, else this
    host's zone (R16.1)."""
    tenant, user = _principal_tuple(principal)
    root_data_dir = getattr(svc.config, "root_data_dir", None) or svc.config.data_dir
    return owner_time_zone(root_data_dir, tenant_id=tenant, user_id=user or "admin")


def _trigger_text(svc: Any, principal: Any, trigger: Any, rule: str) -> str:
    """`automation_schedule.trigger_text` with the owner's names looked up: the connection's label
    (trigger connections), the watched mailbox's address (several mailboxes), the source's label."""
    from ..automation_schedule import trigger_text

    if not isinstance(trigger, dict):
        return rule
    source = str(trigger.get("source_id") or "")
    config = trigger.get("config") if isinstance(trigger.get("config"), dict) else {}
    connection_label = mailbox_address = source_label = None
    try:
        if source in ("feed.item", "webhook.received") or config.get("connection_id"):
            from abstractruntime.triggers.connections import connection_principal

            store = getattr(svc.host.runtime, "trigger_connection_store", None)
            cid = config.get("connection_id")
            if store is not None and isinstance(cid, str) and cid:
                tenant, user = _principal_tuple(principal)
                conn = store.get(cid, principal=connection_principal(tenant, user))
                connection_label = str(getattr(conn, "label", "") or "").strip() or None
        elif source == "email.received":
            from ..mail.accounts import account_store, mailbox_ids, plane_for_service_config

            plane = plane_for_service_config(svc.config)
            account = str(config.get("account") or "").strip()
            mailbox = plane.primary if account in ("", "self", "default") else (plane.for_account(account) if account in mailbox_ids(plane) else None)
            if mailbox is not None:
                mailbox_address = str(account_store(mailbox).public().get("address") or "").strip() or None
        elif source not in ("schedule", "manual"):
            from abstractruntime.triggers.registry import get_trigger_adapter

            source_label = str((get_trigger_adapter(source, trigger.get("source_version")).descriptor or {}).get("label") or "") or None
    except Exception:  # noqa: BLE001 - a missing name falls back to the generic sentence, never a broken row
        logger.debug("trigger_text lookup failed", exc_info=True)
    return trigger_text(trigger, rule=rule, connection_label=connection_label, mailbox_address=mailbox_address, source_label=source_label)


def _target_projection(target: Any) -> Optional[Dict[str, str]]:
    """`{workflow_id, bundle_ref, flow_id}` of a definition's target (its `input_data` stays in the
    definition: GET /automations/{id})."""
    if not isinstance(target, dict):
        return None
    return {k: str(target.get(k) or "") for k in ("workflow_id", "bundle_ref", "flow_id")}


def _flow_name(svc: Any, target: Any) -> Optional[str]:
    """The entrypoint's `name` in the bundle version the automation runs (None when that bundle
    is not loaded here or names no entrypoint `flow_id`)."""
    if not isinstance(target, dict):
        return None
    bundle_id, version = _split_bundle_ref(str(target.get("bundle_ref") or ""))
    flow_id = str(target.get("flow_id") or "")
    bundles = getattr(getattr(svc, "host", None), "bundles", None)
    versions = bundles.get(bundle_id) if isinstance(bundles, dict) else None
    bundle = versions.get(version) if isinstance(versions, dict) and version else None
    for ep in list(getattr(getattr(bundle, "manifest", None), "entrypoints", None) or []):
        if str(getattr(ep, "flow_id", "") or "") == flow_id:
            name = str(getattr(ep, "name", "") or "").strip()
            return name or None
    return None


def automation_summary_row(
    svc: Any,
    principal: Any,
    controller: Any,
    *,
    owner_zone: Optional[str] = None,
    waits: Optional[List[Dict[str, Any]]] = None,
    notifications: Optional[Dict[str, Optional[Dict[str, Any]]]] = None,
    seen_by_automation: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Contract F `AutomationSummary` of one controller run. `notifications`: the page's
    `_last_notifications` (one outbox read for the whole page), else read for this row.

    O(1) in the automation's history (2026-10-26, gateway load investigation): the waits come
    from the run index's WAITING rows (`waits`, when the caller read them once for a whole
    page, else `pending_waits`), the last occurrence from the tail of the controller's ledger
    (`latest_occurrence`) and its one run; the attention items are read only when something
    is unseen."""
    runtime = svc.host.runtime
    base = automation_summary(controller)
    status = automation_status(controller)
    if waits is None:
        waits = pending_waits(svc.host.run_store, str(controller.run_id), limit=_ITEMS_MAX)
    out: Dict[str, Any] = {
        "automation_id": str(controller.run_id),
        "title": base["title"],
        "status": status,
        "trigger": base["trigger"],
        # The workflow it runs (never its inputs) and that entrypoint's name, so a list can say
        # "<automation> · <flow>" without one read per automation (Triggers page: Handled by).
        "target": _target_projection(base.get("target")),
        "flow_name": _flow_name(svc, base.get("target")),
        # What it is for (`GET /automations?kind=`): `notes` for AbstractNote's own processing.
        "kind": automation_kind_of_target(base.get("target")),
        "context_mode": base["context_mode"],
        "growing_max_tokens": base["growing_max_tokens"],
        # The automation's folder (= definition.workspace_root): apps open it
        # from the row without fetching the definition.
        "workspace_root": base["workspace_root"],
        # The runtime's one projection: the next scheduled fire time of an
        # active scheduled automation (also while an occurrence runs), and the
        # occurrence in progress `{index, run_id, attempt, status}` or null.
        "next_fire_at": base["next_fire_at"],
        "current_occurrence": base["current_occurrence"],
        "occurrence_count": base["occurrence_count"],
        "attention": _attention_block(svc, principal, controller, waits, seen_by_automation),
        "legacy": False,
        "revision": base["revision"],
        "updated_at": controller.updated_at,
        # ADR 0048: the list section the row is drawn in and the instant the listing orders by.
        "section": automation_section(status),
        "last_activity_at": controller.updated_at,
        "capabilities": _capabilities(status, resumable=status != "failed" or runtime_resumable(controller)),
        "session_kind": "automation",
    }
    registry = getattr(getattr(svc, "host", None), "workflow_registry", None)
    target_id = str((base.get("target") or {}).get("workflow_id") or "")
    if registry is not None and target_id:
        # The pinned flow is not loaded here (its bundle version was uninstalled): the next
        # run cannot start until the automation is edited to choose another one.
        out["flow_missing"] = registry.get(target_id) is None
    if status == "failed":
        facts = stopped_facts(controller, workflow_registry=registry, run_store=svc.host.run_store)
        if facts is not None:
            out["failed_reason"] = stopped_sentence(facts, owner_zone or principal_time_zone(svc, principal))
            if facts.get("detail"):
                out["failed_detail"] = facts["detail"]
    if controller.status in (RunStatus.FAILED, RunStatus.CANCELLED):
        # A controller that ended (failed, cancelled; archived or not) supervises nothing: no run is
        # "running" for it (clients re-read every 3 s while `current_occurrence` is set).
        out["current_occurrence"] = None
    if out["next_fire_at"] is None:
        del out["next_fire_at"]
    # R16.1 A4: the served next run + THE sentence every client shows (never computed client-side).
    out.update(schedule_fields(base["trigger"], out.get("next_fire_at"), owner_zone or principal_time_zone(svc, principal)))
    # The trigger in words for EVERY automation (UX review #2): the schedule sentence, "By hand",
    # "When mail arrives in <address>", "When <feed> has a new item", "When <webhook> is called".
    out["trigger_text"] = _trigger_text(svc, principal, base["trigger"], str(out.get("schedule_rule_text") or ""))
    if status == "paused":
        # Why the GATEWAY paused it (e.g. its workflow was made unavailable, DESIGN-v3 §13.4). A
        # failure never pauses an automation (only a person or an administrator does).
        reason = pause_reason(svc.config.data_dir, str(controller.run_id))
        if reason:
            out["paused_reason"] = reason
    occ, facts = _latest_occurrence_of(runtime, controller)
    if occ is not None:
        if facts is not None and str(occ.get("status")) in _TERMINAL_OCCURRENCE:
            # What the decision that completed it read from its run (kept with the controller's
            # summary): no ledger read, no run load.
            answer = {"answer": str(facts.get("answer") or "")}
            used_tokens = facts.get("context_used_tokens")
        else:
            child = svc.host.run_store.load(str(occ["run_id"]))
            answer = _occurrence_answer(child, svc.host.artifact_store)
            used_tokens = context_used_tokens(child)
        last = {
            "run_id": occ["run_id"],
            "index": occ["index"],
            "status": _live_status(str(occ["status"]), any(w.get("index") == occ["index"] for w in waits)),
            "attempts": occ["attempts"],
            "fired_at": occ["fired_at"],
            "excerpt": (answer.get("answer") or "")[:_EXCERPT_MAX],
            "notify": occ.get("notify"),
        }
        if occ.get("finished_at"):
            last["finished_at"] = occ["finished_at"]
        if occ.get("not_started"):
            last["not_started"] = True  # no run exists for it: clients never read its run routes
        out["last_occurrence"] = last
        # Observer board (2026-10-15): the context bar's `used` — the history the
        # last occurrence was handed, as its own run recorded it; null when unrecorded.
        out["context_used_tokens"] = used_tokens
    else:
        out["context_used_tokens"] = None
    aid = str(controller.run_id)
    out["last_notification"] = notifications.get(aid) if notifications is not None and aid in notifications else _last_notification(svc, aid)
    return out


_TERMINAL_OCCURRENCE = ("completed", "failed", "cancelled")


def _latest_occurrence_of(runtime: Any, controller: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """`(row, facts)` of the newest occurrence, from the controller's own state (`occurrence_summary`,
    kept by every occurrence decision; `facts` = what the completing decision read from the
    occurrence's run, or None: the caller then reads the run). The one fallback, for a state
    without a valid record (an automation from before it, until the runner's start records it):
    the ledger's tail (`latest_occurrence`)."""
    recorded = recorded_latest_occurrence(runtime, controller)
    if recorded is not NOT_RECORDED:
        return (None, None) if recorded is None else recorded
    return latest_occurrence(runtime, str(controller.run_id), user_turn=False), None


def _last_notifications(svc: Any, automation_ids: List[str]) -> Optional[Dict[str, Optional[Dict[str, Any]]]]:
    """`_last_notification` of a page's automations through one outbox connection; None when
    the outbox cannot be read (each row then reads, and fails, on its own)."""
    try:
        from ..mail.accounts import plane_for_service_config
        from ..mail.notifications import last_automation_notifications

        return last_automation_notifications(plane_for_service_config(svc.config), automation_ids)
    except Exception:  # noqa: BLE001 - a summary never fails on the outbox
        return None


def _last_notification(svc: Any, automation_id: str) -> Optional[Dict[str, Any]]:
    """The newest "Email result" notice of this automation from the owner's outbox (round 16):
    `{channel, status, at, sent_at, code, sentence, text}`, `text` = THE line clients show
    ("Email result failed — <sentence>"); null when it never asked for an email."""
    try:
        from ..mail.accounts import plane_for_service_config
        from ..mail.notifications import last_automation_notification

        return last_automation_notification(plane_for_service_config(svc.config), automation_id)
    except Exception:  # noqa: BLE001 - a summary never fails on the outbox
        return None


def legacy_summary_row(run: Any, run_store: Any, *, owner_zone: Optional[str] = None) -> Dict[str, Any]:
    """A legacy `scheduled:*` wrapper root, projected read-only (`legacy: true`)."""
    legacy = adopt_legacy_schedule_projection(run)
    config = dict(legacy["trigger"].get("config") or {})
    children = sorted(
        list(run_store.list_children(parent_run_id=str(run.run_id)) or []),
        key=lambda c: (str(c.created_at or ""), str(c.run_id)),
    )
    out: Dict[str, Any] = {
        "automation_id": legacy["automation_id"],
        "title": legacy["title"],
        "status": legacy["status"],
        "kind": "user",  # a person's own schedule, from before automations (`GET /automations?kind=`)
        # No binding exists for a legacy schedule: its root run id stands in.
        "trigger": {"binding_id": str(run.run_id), "source_id": "schedule", "source_version": 1, "config": config},
        "context_mode": legacy["context_mode"],
        # A legacy wrapper's children record no history-window receipt.
        "context_used_tokens": None,
        "occurrence_count": len(children),
        "attention": {"pending_waits": 0, "unread": False, "unseen_count": 0, "cursor": format_attention_cursor(0), "items": [], "waits": []},
        "legacy": True,
        "revision": None,
        "updated_at": legacy["updated_at"],
        "section": automation_section(legacy["status"]),
        "last_activity_at": legacy["updated_at"],
        "capabilities": ["legacy"],
        "session_kind": "automation",
    }
    legacy_ws = (run.vars or {}).get("workspace_root") if isinstance(run.vars, dict) else None
    if isinstance(legacy_ws, str) and legacy_ws.strip():
        out["workspace_root"] = legacy_ws
    if run.status == RunStatus.WAITING and run.waiting is not None and run.waiting.until:
        out["next_fire_at"] = run.waiting.until
    if owner_zone is None:
        from ..automation_schedule import host_time_zone

        owner_zone = host_time_zone()
    out.update(schedule_fields(out["trigger"], out.get("next_fire_at"), owner_zone))
    out["trigger_text"] = out.get("schedule_rule_text") or ""
    if children:
        # The wrapper's latest child is its last occurrence (index = ordinal).
        child = children[-1]
        terminal = child.status in (RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED)
        answer = normalize_occurrence_output(child) if terminal else {"answer": ""}
        last: Dict[str, Any] = {
            "run_id": str(child.run_id),
            "index": len(children),
            "status": child.status.value,
            "attempts": 1,
            "fired_at": child.created_at,
            "excerpt": (answer.get("answer") or "")[:_EXCERPT_MAX],
            "notify": None,
        }
        if terminal:
            last["finished_at"] = child.updated_at
        out["last_occurrence"] = last
    return out


# ------------------------------------------------------------------ targets


def _resolve_target(svc: Any, principal: Any, target: Any, *, field: str = "target") -> Dict[str, Any]:
    """`{bundle_ref, flow_id, input_data?}` or `{flow_id:"@default", interface, input_data?}`
    -> the concrete `{workflow_id, bundle_ref, flow_id, input_data}` this host serves."""
    if not isinstance(target, dict):
        raise AutomationError(422, "invalid_definition", f"{field} must be an object", field=field)
    allowed = {"bundle_ref", "flow_id", "interface", "input_data"}
    unknown = sorted(k for k in target if k not in allowed)
    if unknown:
        raise AutomationError(422, "invalid_definition", f"unknown {field} field(s) {unknown}", field=f"{field}.{unknown[0]}")
    input_data = target.get("input_data", {})
    if not isinstance(input_data, dict):
        raise AutomationError(422, "invalid_definition", f"{field}.input_data must be an object", field=f"{field}.input_data")
    host = _require_bundle_host(svc)
    flow_id = str(target.get("flow_id") or "").strip()
    try:
        if flow_id == DEFAULT_AGENT_SENTINEL:
            if target.get("bundle_ref"):
                raise AutomationError(422, "invalid_definition", "flow_id '@default' chooses the workflow itself; do not send bundle_ref", field=f"{field}.bundle_ref")
            resolved = _resolve_default_agent_or_409(svc, principal, target.get("interface"))
            if resolved.registry_scope != "private":
                raise AutomationError(
                    422,
                    "unsupported_feature",
                    f"the default {resolved.interface} workflow is a shared-catalog workflow; automations v1 run workflows of this gateway's own registry",
                    field=f"{field}.flow_id",
                )
            bundle_id, bundle_version, flow_id = resolved.bundle_id, resolved.bundle_version, resolved.flow_id
        else:
            if "interface" in target:
                raise AutomationError(422, "invalid_definition", "interface is only used with flow_id '@default'", field=f"{field}.interface")
            if not flow_id:
                raise AutomationError(422, "invalid_definition", f"{field}.flow_id is required", field=f"{field}.flow_id")
            bundle_id, bundle_version = _split_bundle_ref(str(target.get("bundle_ref") or ""))
            if not bundle_id:
                raise AutomationError(422, "invalid_definition", f"{field}.bundle_ref is required", field=f"{field}.bundle_ref")
        selected_version, bundle = _resolve_bundle_from_host(host=host, bundle_id=bundle_id, bundle_version=bundle_version)
    except AutomationError:
        raise
    except HTTPException as e:
        raise AutomationError(422, "invalid_definition", str(e.detail if not isinstance(e.detail, dict) else e.detail.get("message") or e.detail), field=field)
    # Governance (DESIGN-v3 §5): an automation on an unavailable or archived workflow would
    # be a run start by other means (the per-app default stays exempt).
    try:
        _workflow_gate(svc, host, principal, bundle_id, selected_version, start=True, agent_default=str(target.get("flow_id") or "").strip() == DEFAULT_AGENT_SENTINEL)
    except HTTPException as e:
        detail = e.detail if isinstance(e.detail, dict) else {"reason_code": "workflow_refused", "message": str(e.detail)}
        raise AutomationError(int(e.status_code), str(detail.get("reason_code")), str(detail.get("message")), field=field)
    entry_ids = {str(getattr(ep, "flow_id", "") or "") for ep in list(bundle.manifest.entrypoints or [])}
    if flow_id not in entry_ids:
        raise AutomationError(422, "invalid_definition", f"'{bundle_id}@{selected_version}' has no entrypoint '{flow_id}'", field=f"{field}.flow_id")
    workflow_id = f"{bundle_id}@{selected_version}:{flow_id}"
    if workflow_id not in host.specs:
        raise AutomationError(422, "invalid_definition", f"workflow {workflow_id} is not loaded on this gateway", field=field)
    return {
        "workflow_id": workflow_id,
        "bundle_ref": f"{bundle_id}@{selected_version}",
        "flow_id": flow_id,
        "input_data": dict(input_data),
        "_bundle": bundle,
    }


def _guarded_input_data(svc: Any, principal: Any, input_data: Dict[str, Any], *, automation_id: str) -> Dict[str, Any]:
    """The target's input data under the gateway's run protections, frozen into
    the definition: client workspace knobs clamped to the operator policy, the
    automation's gateway-owned workspace, and the built-in tool deny rule
    (occurrences and discussions are started by the runtime, so they carry
    the protection in their inputs rather than through `host.start_run`)."""
    from ..automation_workspace_resolver import FOLLOW_DEFAULT, follows_default, strip_derived

    raw_input = dict(input_data)
    # "Use my default" (round 13): no payload and no narrowing from the client, `workspace:
    # {"configured": false}`, or a pre-rule definition echoed back with the gateway's derived keys.
    # The automation then FOLLOWS its owner's default at each run (automation_workspace_resolver);
    # the derived keys a client echoes (an old snapshot) are ignored, never a narrowing.
    following = follows_default(raw_input) or (
        raw_input.get("workspace") is None
        and raw_input.get("workspace_allowed_paths") is None
        and raw_input.get("workspaceAllowedPaths") is None
        and str(raw_input.get("workspace_access_mode") or "").strip().lower() != "workspace_only"
    )
    data = _strip_client_workflow_policy(copy.deepcopy(raw_input))
    if following:
        strip_derived(data)
    # Server-owned keys never come from a client (reviews 47 P2-1, 52 R52-1):
    # `_meta.*`, the read-only mount, and every `_runtime` key outside the
    # client allowlist (`CLIENT_RUNTIME_KEYS`).
    dropped = strip_server_owned_input(data)
    if dropped:
        logger.warning("automation %s: dropped server-owned input keys %s from the client's target input", automation_id, dropped)
    session_id = automation_session_id(automation_id)
    try:
        data = _sanitize_run_workspace_policy(data, principal=principal, session_id=session_id)
    except HTTPException as e:
        message = e.detail.get("message") if isinstance(e.detail, dict) else e.detail
        raise AutomationError(422, "invalid_definition", str(message), field="target.input_data")
    tenant, user = _principal_tuple(principal)
    root_data_dir = getattr(svc.config, "root_data_dir", None) or svc.config.data_dir
    # Round 11: the automation's workspaces are ONE object, `input_data.workspace` {posture,
    # default_mode, folders} (absent = the account default, frozen at creation like every protected
    # input). A round-9 definition's `workspace_allowed_paths` list (already checked above) becomes
    # "Deny everything, allow listed workspaces" with each workspace at its gateway cap.
    if not following and not isinstance(data.get("workspace"), dict) and isinstance(dict(input_data).get("workspace_allowed_paths"), (list, str)):
        from ..workspace_policy import caps_for, legacy_paths_to_layer

        data["workspace"] = legacy_paths_to_layer(
            caps_for(Path(str(root_data_dir)), tenant_id=tenant or "default", user_id=user or "admin"),
            _parse_any_string_list(dict(input_data).get("workspace_allowed_paths")),
        )
    chosen_workspace = copy.deepcopy(data.get("workspace")) if isinstance(data.get("workspace"), dict) else None
    # The automation's context mode is the ONE history control (operator
    # 2026-09-28): the runtime replays prior occurrences into
    # `context.messages` for "growing" and none for "independent"; the flow
    # always reads what it is given. A client `use_context` (the flow pin,
    # default False on basic-agent) silently dropped a growing automation's
    # history and a discussion's seed, so it is server-owned here.
    data["use_context"] = True
    # The registered user's email, the one address the send_email recipient
    # refiner treats as "self" (framework backlog 0992 WP0). The automation
    # grant never pre-approves send_email, so without this value an
    # occurrence's mail to its own owner would wait for approval. Chat runs
    # get it from `host.start_run`; occurrences are started by the runtime,
    # so it is frozen here with the rest of the protected inputs (a client
    # value was dropped above; a revision of the target refreshes it). No
    # registered email = key absent = every send asks.
    # Same value as the user's email settings (registered email, else the connected mailbox's
    # own address: mail/accounts.py `self_address`, 0.7.0 E2E F1a).
    from ..mail.accounts import plane_for_service_config, self_address

    runtime_ns = data.get("_runtime") if isinstance(data.get("_runtime"), dict) else {}
    try:
        operator_email = self_address(plane_for_service_config(svc.config))
    except Exception:  # noqa: BLE001 - no plane: no "self" (every send asks)
        operator_email = ""
    if isinstance(operator_email, str) and operator_email:
        runtime_ns["operator_email"] = operator_email
    if runtime_ns:
        data["_runtime"] = runtime_ns
    guard_run_vars(
        data,
        data_dir=svc.config.data_dir,
        root_data_dir=root_data_dir,
        session_id=session_id,
        tenant_id=tenant,
        user_id=user,
    )
    if following:
        # No snapshot of the default in the definition: the runtime resolves it at each
        # occurrence's admission. What stays is FAIL-CLOSED (the built-in deny rule and the
        # automation's own workspace only), for a runtime that would run it without the resolver.
        for key in ("workspace_allowed_paths", "workspace_read_only_paths", "workspace_ignored_paths", "_gateway_workspace"):
            data.pop(key, None)
        from abstractruntime.utils.workspace_paths import WRITABLE_PATHS_KEY

        data.pop(WRITABLE_PATHS_KEY, None)
        data["workspace_access_mode"] = "workspace_only"
        data["workspace"] = dict(FOLLOW_DEFAULT)
    elif chosen_workspace is not None:
        # Kept in the definition (clients show and edit it); the guard above applied it, clamped.
        data["workspace"] = chosen_workspace
    return data


# ------------------------------------------------------------------- routes


class CreateAutomationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    title: Optional[str] = None
    target: Dict[str, Any]
    trigger: Optional[Dict[str, Any]] = None
    context: Optional[Dict[str, Any]] = None
    policy: Optional[Dict[str, Any]] = None
    # Where attention items are delivered (definition schema v2): {"channels": ["console"] |
    # ["console", "email"]} — validated by the runtime like an edit's `notify`.
    notify: Optional[Dict[str, Any]] = None


def _check_email_account(svc: Any, trigger: Any, *, field: str, command_id: Optional[str] = None) -> None:
    """Host check of an `email.received@1` binding's mailbox (framework backlog 1044): its
    `config.account` must name one of the OWNER's connected mailboxes that can read (`self`,
    `default` and no value are the primary mailbox). The runtime adapter stays pure; 422
    `email_account_not_found` / `email_account_cannot_read` otherwise."""
    from ..mail.accounts import plane_for_service_config, validate_trigger_account
    from ..mail.core_mail import EmailError

    try:
        validate_trigger_account(plane_for_service_config(svc.config), trigger)
    except EmailError as e:
        raise AutomationError(422, e.code, e.message, field=field, command_id=command_id)


def _check_trigger_connection(svc: Any, principal: Any, trigger: Any, *, from_defaults: bool, field: str, command_id: Optional[str] = None) -> Any:
    """`trigger.connection_id` folded into `config.connection_id`; a connection the owner does not
    have is refused here with a sentence that says what to do. From a workflow's published
    defaults it is the AUTHOR's connection (`connection_not_yours`: pick one of your own); in a
    request, `connection_not_found` (the runtime re-checks owner, source and status at create)."""
    from abstractruntime.triggers.connections import binding_connection_id

    from ..trigger_connections import principal_key, store_for_service

    try:
        trigger = fold_connection_id(trigger)
    except AutomationDefaultsError as e:
        raise AutomationError(422, e.reason_code, str(e), field=field, command_id=command_id)
    cid = binding_connection_id(trigger) if isinstance(trigger, dict) else None
    if not cid:
        return trigger
    if store_for_service(svc).get(str(cid), principal=principal_key(principal)) is None:
        if from_defaults:
            raise AutomationError(
                422, "connection_not_yours",
                f"This workflow's default trigger listens to connection {cid!r}, which is not yours. "
                "Choose one of your own connections (trigger.connection_id), or create one on the Triggers page.",
                field=field, command_id=command_id,
            )
        raise AutomationError(404, "connection_not_found", f"No trigger connection {cid!r} for this account.", field=field, command_id=command_id)
    return trigger


def _create(svc: Any, principal: Any, body: CreateAutomationBody) -> Dict[str, Any]:
    tenant, user = _principal_tuple(principal)
    target = _resolve_target(svc, principal, body.target)
    bundle = target.pop("_bundle")
    title, trigger, context = body.title, body.trigger, body.context
    trigger_from_defaults = trigger is None
    if trigger is None or title is None:
        # A request may lean on the target's published defaults (contract C6),
        # re-checked by the same validator that checked them at save time.
        raw_defaults = manifest_automation_defaults(bundle.manifest).get(target["flow_id"])
        if raw_defaults is None:
            missing = "trigger" if trigger is None else "title"
            raise AutomationError(422, "invalid_request", f"{missing} is required (the target publishes no automation_defaults)", field=missing)
        try:
            defaults = validate_flow_automation_defaults(raw_defaults)
        except AutomationDefaultsError as e:
            raise AutomationError(422, e.reason_code, f"the target's published automation_defaults are invalid: {e}", field=e.field)
        trigger = trigger if trigger is not None else defaults["trigger"]
        context = context if context is not None else defaults["context"]
        target["input_data"] = {**defaults["input_data"], **target["input_data"]}
        title = title if title is not None else defaults.get("title")
        if not title:
            raise AutomationError(422, "invalid_request", "title is required", field="title")
    automation_id = automation_id_for(tenant=tenant, user=user, request_id=str(body.request_id))
    # R16.1 A2: a schedule@2 rule without a time zone runs on the OWNER's account time zone.
    owner_zone = principal_time_zone(svc, principal)
    trigger = with_time_zone(trigger, owner_zone)
    _check_email_account(svc, trigger, field="trigger.config.account")
    trigger = _check_trigger_connection(svc, principal, trigger, from_defaults=trigger_from_defaults, field="trigger.connection_id")
    target["input_data"] = _guarded_input_data(svc, principal, target["input_data"], automation_id=automation_id)
    request: Dict[str, Any] = {
        "request_id": body.request_id,
        "tenant": tenant,
        "user": user,
        "title": title,
        "target": target,
        "trigger": trigger,
        "workspace_root": target["input_data"]["workspace_root"],
    }
    if context is not None:
        request["context"] = context
    if body.policy is not None:
        request["policy"] = body.policy
    if body.notify is not None:
        request["notify"] = body.notify
    runtime = svc.host.runtime
    try:
        # Gateway-owned from its creation: the runner ticks only actor
        # "gateway" runs, and children inherit the actor (review 47 P2-3).
        created_id, revision = create_automation(runtime, request, actor_id="gateway")
    except RuntimeAutomationError as e:
        raise _domain_error(e)
    invalidate_automations_listing(svc)
    _nudge(svc, created_id)
    if str((trigger or {}).get("source_id") or "") == "email.received":
        # The mail watcher reads nothing until an email automation exists and its first read is a
        # baseline (mail already there is history): take it now, not at the next 15 s tick.
        worker = getattr(svc, "email_worker", None)
        if worker is not None:
            worker.nudge()
    controller = load_automation_controller(svc, created_id)
    return {"automation_id": created_id, "revision": revision, "summary": automation_summary_row(svc, principal, controller, owner_zone=owner_zone)}


@router.post("/automations")
async def create_automation_route(request: Request, body: CreateAutomationBody) -> Dict[str, Any]:
    """Create an automation (same `request_id` + same request -> the same automation)."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    out = await _off_the_event_loop(_create, svc, principal, body)
    _audit_automation(request, automation_id=str((out or {}).get("automation_id") or ""), command="automation.create")
    return out


class SchedulePreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trigger: Dict[str, Any]


def _schedule_preview(svc: Any, principal: Any, body: SchedulePreviewBody, now_iso: Optional[str] = None) -> Dict[str, Any]:
    """What a trigger WOULD do if saved now: the normalized binding (time zone filled exactly as a
    create fills it), the sentences and the first run — computed by the runtime adapter, never by
    the dialog. Refusals are the create's 422 shape (same validator)."""
    from abstractruntime.automations.models import validate_trigger_request
    from abstractruntime.automations.controller import adapter_kind
    from abstractruntime.triggers.registry import get_trigger_adapter

    now_iso = now_iso or _now_iso()
    owner_zone = principal_time_zone(svc, principal)
    trigger = with_time_zone(body.trigger, owner_zone)
    try:
        binding = validate_trigger_request(trigger, now=now_iso, binding_id="preview")
    except RuntimeAutomationError as e:
        raise _domain_error(e)
    adapter = get_trigger_adapter(binding["source_id"], binding["source_version"])
    next_run_at: Optional[str] = None
    if adapter_kind(adapter) == "time":
        wait = adapter.prepare(binding, state=adapter.initial_state(binding["config"]), now=now_iso)
        if wait.get("kind") == "until":
            next_run_at = str(wait["until"])
    fields = schedule_fields(binding, next_run_at, owner_zone)
    now_dt = datetime.datetime.fromisoformat(now_iso)
    zone = fields["time_zone"]
    return {
        "trigger": {k: binding[k] for k in ("source_id", "source_version", "config")},
        "time_zone": zone,
        "schedule_rule_text": fields["schedule_rule_text"],
        "schedule_text": fields["schedule_text"],
        "next_run_at": fields.get("next_run_at"),
        "next_run_local": fields.get("next_run_local"),
        "first_run_sentence": first_run_sentence(binding, zone, next_run_at, now=now_dt),
    }


@router.post("/automations/schedule-preview")
async def schedule_preview_route(request: Request, body: SchedulePreviewBody) -> Dict[str, Any]:
    """Preview a trigger before saving it (R16.1): `{trigger, time_zone, schedule_rule_text,
    schedule_text, next_run_at, next_run_local, first_run_sentence}`. Nothing is stored."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    return await _off_the_event_loop(_schedule_preview, svc, principal, body)


def _audit_automation(request: Request, *, automation_id: str, command: str) -> None:
    """Name the automation and command on this request's audit line (`automation`
    {automation_id, command}): the account Logs read it (account_activity.py)."""
    try:
        detail = getattr(request.state, "audit_detail", None)
        detail = dict(detail) if isinstance(detail, dict) else {}
        detail["automation"] = {"automation_id": automation_id, "command": command}
        request.state.audit_detail = detail
    except Exception:  # noqa: BLE001 - auditing never breaks the request
        pass


# ---------------------------------------------------------------- the listing
#
# 2026-10-26 (gateway load investigation, untracked/gateway-load-2026-10-26.md): the listing
# re-read every automation's whole history per row (942 runs, 192 MB, every past prompt),
# ran four run-index scans (one stat per run file each), and the tray retried it after its
# 10 s timeout while the abandoned computations kept running: 14 copies at once, minutes per
# answer. Now:
#
# - rows are O(1) in history (`automation_summary_row`), the WAITING index is read once per
#   page (`pending_waits_by_automation`), and the controller / legacy index rows are kept per
#   plane (`_index_rows`): one full index listing per `_INDEX_FULL_S`, refreshed in between
#   from the store's active index (live runs only);
# - identical concurrent requests share ONE computation (single flight), and its answer is
#   kept `_LIST_TTL_S` seconds, dropped at once by anything that changes a row this process
#   sees: a ledger append on the plane (every occurrence step, wait and controller decision
#   writes one), an automation command, create or seen cursor of this module, a change of
#   the automation generation. Another process's writes show within `_LIST_TTL_S`.
# - a computation abandoned by its client (the tray's 10 s timeout) cannot be stopped (it
#   runs in a worker thread), but it is cheap now and its answer is what the client's retry
#   gets: a retry never starts a second one. The tray backs off on timeouts (tray/sampler.py).

_INDEX_TTL_S = 30.0
_INDEX_FULL_S = 600.0
_LIST_TTL_S = 3.0


class _ListMemo:
    """Single flight + a short answer cache for `GET /automations`, per plane and principal."""

    def __init__(self, *, ttl_s: float = _LIST_TTL_S, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl_s = float(ttl_s)
        self._clock = clock
        self._lock = threading.Lock()
        self._bumps: Dict[Any, int] = {}
        self._subscribed: Dict[Any, Any] = {}
        self._answers: Dict[Any, Tuple[float, Any, Dict[str, Any]]] = {}
        self._inflight: Dict[Any, "_Flight"] = {}
        self.computations = 0  # how many listings were computed (tests, diagnostics)

    # -- change signal ------------------------------------------------------------------

    def plane_key(self, svc: Any) -> Any:
        return store_key(svc.host.run_store)

    def bump(self, plane: Any) -> None:
        with self._lock:
            self._bumps[plane] = self._bumps.get(plane, 0) + 1

    def bump_service(self, svc: Any) -> None:
        try:
            self.bump(self.plane_key(svc))
        except Exception:  # noqa: BLE001 - a missed bump is stale for _LIST_TTL_S at most
            logger.debug("automations listing: bump failed", exc_info=True)

    def _watch_ledger(self, svc: Any, plane: Any) -> None:
        """Subscribe once per plane ledger: any append moves the plane's stamp."""
        from ..ledger_tail import find_observable

        ledger = getattr(svc.host, "ledger_store", None)
        observable = find_observable(ledger) if ledger is not None else None
        if observable is None:
            return
        with self._lock:
            if self._subscribed.get(plane) is observable:
                return
            self._subscribed[plane] = observable

        def _on_append(_record: Any) -> None:
            self.bump(plane)

        try:
            observable.subscribe(_on_append)
        except Exception:  # noqa: BLE001 - without it the answer lives _LIST_TTL_S
            logger.debug("automations listing: ledger subscription failed", exc_info=True)

    def stamp(self, svc: Any, plane: Any) -> Tuple[int, int]:
        with self._lock:
            local = self._bumps.get(plane, 0)
        return local, automation_generation(svc.host.run_store)

    # -- answers ------------------------------------------------------------------------

    def cached(self, key: Any, stamp: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            hit = self._answers.get(key)
        if hit is None:
            return None
        at, hit_stamp, answer = hit
        if hit_stamp != stamp or (self._clock() - at) > self.ttl_s:
            return None
        return copy.deepcopy(answer)

    def flight(self, key: Any) -> Tuple["_Flight", bool]:
        """The computation in progress for `key` and whether the caller leads it."""
        with self._lock:
            f = self._inflight.get(key)
            if f is not None:
                return f, False
            f = _Flight()
            self._inflight[key] = f
            return f, True

    def land(self, key: Any, flight: "_Flight", stamp: Any, answer: Optional[Dict[str, Any]], error: Optional[BaseException]) -> None:
        with self._lock:
            if self._inflight.get(key) is flight:
                del self._inflight[key]
            if error is None and answer is not None:
                # Kept under the stamp read BEFORE computing: a change during the computation
                # makes the answer stale at once.
                self._answers[key] = (self._clock(), stamp, answer)
        flight.finish(answer, error)

    def get(self, svc: Any, key: Any, compute: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
        """Thread-side entry: the cached answer, the in-progress one, or compute it (blocking)."""
        plane = self.plane_key(svc)
        self._watch_ledger(svc, plane)
        stamp = self.stamp(svc, plane)
        hit = self.cached(key, stamp)
        if hit is not None:
            return hit
        flight, leader = self.flight(key)
        if not leader:
            return copy.deepcopy(flight.wait())
        self._compute(key, flight, stamp, compute)
        return copy.deepcopy(flight.wait())

    def _compute(self, key: Any, flight: "_Flight", stamp: Any, compute: Callable[[], Dict[str, Any]]) -> None:
        answer: Optional[Dict[str, Any]] = None
        error: Optional[BaseException] = None
        with self._lock:
            self.computations += 1
        try:
            answer = compute()
        except BaseException as exc:  # noqa: BLE001 - handed to every waiter
            error = exc
        self.land(key, flight, stamp, answer, error)

    def clear(self) -> None:
        with self._lock:
            self._answers.clear()


class _Flight:
    """One computation's outcome, awaited by threads (`wait`) or the event loop (`event`)."""

    def __init__(self) -> None:
        self._done = threading.Event()
        self.answer: Optional[Dict[str, Any]] = None
        self.error: Optional[BaseException] = None
        self._loop_waiters: List[Tuple[Any, Any]] = []
        self._lock = threading.Lock()

    def finish(self, answer: Optional[Dict[str, Any]], error: Optional[BaseException]) -> None:
        with self._lock:
            self.answer, self.error = answer, error
            self._done.set()
            waiters, self._loop_waiters = self._loop_waiters, []
        for loop, fut in waiters:
            try:
                loop.call_soon_threadsafe(lambda f=fut: f.done() or f.set_result(None))
            except RuntimeError:
                pass  # that loop is closed: its request is gone

    def wait(self) -> Dict[str, Any]:
        self._done.wait()
        if self.error is not None:
            raise self.error
        assert self.answer is not None
        return self.answer

    def event(self, loop: Any) -> Any:
        """An asyncio future of `loop`, resolved when the computation ends."""
        fut = loop.create_future()
        with self._lock:
            if self._done.is_set():
                fut.set_result(None)
            else:
                self._loop_waiters.append((loop, fut))
        return fut


_LIST_MEMO = _ListMemo()
_LIST_TASKS: "set[Any]" = set()  # leader tasks, referenced until done (asyncio keeps weak refs)
_INDEX_LOCK = threading.Lock()
_INDEX_ROLES = ("controller", "legacy_schedule")


class _IndexRows:
    """The controller and legacy-schedule index rows of one plane, by run id."""

    def __init__(self, rows: List[Dict[str, Any]], *, gen: int, now: float) -> None:
        self.by_id: Dict[str, Dict[str, Any]] = {str(r["run_id"]): r for r in rows if r.get("run_id")}
        self.gen = gen
        self.refreshed_at = now
        self.scanned_at = now

    def merge(self, rows: List[Dict[str, Any]], *, gen: int, now: float) -> None:
        for r in rows:
            if r.get("run_id"):
                self.by_id[str(r["run_id"])] = r
        self.gen = gen
        self.refreshed_at = now

    def split(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        rows = list(self.by_id.values())
        controllers = [r for r in rows if r.get("role") == "controller"]
        legacy = [r for r in rows if r.get("role") == "legacy_schedule" and not str(r.get("parent_run_id") or "").strip()]
        return controllers, legacy


_INDEX_ROWS: Dict[Any, _IndexRows] = {}


def _index_rows(run_store: Any) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """`(controller rows, top-level legacy schedule rows)` of the run index.

    One FULL listing (a JSON-file store stats every run file) per plane, the first time and
    then at most every `_INDEX_FULL_S`. In between, a change of the store's automation
    generation (a controller created, paused, archived... in this process) or `_INDEX_TTL_S`
    (what this process cannot see) refreshes it from the RUNNING and WAITING rows only (the
    store's active index: one stat per live run). That is enough: a new controller or legacy
    root starts live, a run never changes role, and a controller that ended stays known from
    an earlier read (each listed row's run is loaded; a deleted one is skipped and dropped).
    """
    plane = store_key(run_store)
    gen = automation_generation(run_store)
    now = time.monotonic()
    with _INDEX_LOCK:
        hit = _INDEX_ROWS.get(plane)
    if hit is None or (now - hit.scanned_at) > _INDEX_FULL_S:
        hit = _IndexRows(run_store.list_run_index(role=_INDEX_ROLES, limit=1_000_000), gen=gen, now=now)
    elif hit.gen != gen or (now - hit.refreshed_at) > _INDEX_TTL_S:
        live: List[Dict[str, Any]] = []
        for st in (RunStatus.RUNNING, RunStatus.WAITING):
            live.extend(run_store.list_run_index(status=st, role=_INDEX_ROLES, limit=1_000_000))
        hit.merge(live, gen=gen, now=now)
    with _INDEX_LOCK:
        _INDEX_ROWS[plane] = hit
    return hit.split()


def _forget_index_row(run_store: Any, run_id: str) -> None:
    with _INDEX_LOCK:
        hit = _INDEX_ROWS.get(store_key(run_store))
        if hit is not None:
            hit.by_id.pop(str(run_id), None)


def invalidate_automations_listing(svc: Any) -> None:
    """Drop the cached `GET /automations` answers of this plane (an automation write)."""
    _LIST_MEMO.bump_service(svc)


#: What an automation is FOR (`GET /automations?kind=`): `user` (the default: the automations a
#: person creates and manages in the apps) or `notes` (AbstractNote's own processor, reflect and
#: consolidate automations, whose target is an `abstractnote` workflow), or `all`. A purpose,
#: never the creating client (operator ruling 2026-09-27); like the session kinds
#: (session_kinds.py), it follows the target workflow's bundle id, never text.
AUTOMATION_KINDS = ("user", "notes")
AUTOMATION_KIND_FILTERS = AUTOMATION_KINDS + ("all",)


def automation_kind_of_target(target: Any) -> str:
    """`notes` when the automation's target runs an AbstractNote workflow, else `user`."""
    from ..session_kinds import NOTES_BUNDLE_ID, bundle_base_id, is_notes_workflow

    if not isinstance(target, dict):
        return "user"
    if is_notes_workflow(target.get("workflow_id")) or bundle_base_id(target.get("bundle_ref")) == NOTES_BUNDLE_ID:
        return "notes"
    return "user"


def automation_kind(controller: Any) -> str:
    """The purpose of one controller run (`automation_kind_of_target` of its definition)."""
    meta = (getattr(controller, "vars", None) or {}).get("_meta") or {}
    definition = meta.get("automation") if isinstance(meta, dict) else None
    return automation_kind_of_target(definition.get("target") if isinstance(definition, dict) else None)


def _parse_automation_kind(kind: Optional[str]) -> str:
    want = str(kind).strip().lower() if isinstance(kind, str) and kind.strip() else "user"
    if want not in AUTOMATION_KIND_FILTERS:
        raise AutomationError(422, "invalid_request", f"unknown kind {kind!r} (expected {'|'.join(AUTOMATION_KIND_FILTERS)})", field="kind")
    return want


def _list(svc: Any, principal: Any, status: Optional[str], cursor: Optional[str], limit: int, archived_only: bool = False, kind: str = "user") -> Dict[str, Any]:
    """One page of this principal's automations in the listing order (`automation_order`, ADR
    0048): active, failed, then paused ones, each by last activity, newest first. Every
    controller is loaded once per computation: its status and `updated_at` place it, and only the
    rows of the page are projected into summaries. `kind` (AUTOMATION_KINDS, or `all`) keeps the
    automations of that purpose; the counts count them only."""
    kind = _parse_automation_kind(kind)
    if archived_only and status:
        raise AutomationError(422, "invalid_request", "archived_only and status cannot be combined", field="archived_only")
    wanted = filter_values(status) if status else None
    if wanted is not None:
        unknown = sorted(s for s in wanted if s not in AUTOMATION_STATUSES)
        if unknown or not wanted:
            raise AutomationError(422, "invalid_request", f"unknown status {unknown or status!r} (expected {'|'.join(AUTOMATION_STATUSES)})", field="status")
    elif archived_only:
        wanted = ["archived"]
    else:
        # Archived automations leave the default listing (archived_only=true lists them).
        wanted = [s for s in AUTOMATION_STATUSES if s != "archived"]
    if cursor:
        try:
            decode_order_cursor(cursor)
        except InvalidOrderCursor as e:
            raise AutomationError(422, "invalid_request", str(e), field="cursor")
    run_store = svc.host.run_store
    owner_zone = principal_time_zone(svc, principal)
    controller_rows, legacy_rows = _index_rows(run_store)
    statuses: List[str] = []
    entries: List[Tuple[Any, Tuple[str, Any]]] = []
    for row in controller_rows:
        controller = run_store.load(str(row["run_id"]))
        if controller is None:
            _forget_index_row(run_store, str(row["run_id"]))
            continue
        try:
            st = automation_status(controller)
        except (RuntimeAutomationError, LookupError, ValueError, KeyError, TypeError, AttributeError) as e:
            logger.warning("automations list: skipping malformed automation %s: %s", row.get("run_id"), e)
            continue
        if kind != "all" and automation_kind(controller) != kind:
            continue
        statuses.append(st)
        if st in wanted:
            key = automation_order_key(status=st, last_activity_at=controller.updated_at, automation_id=str(controller.run_id))
            entries.append((key, ("controller", controller)))
    # Legacy scheduled roots: projected read-only, placed by the same rule.
    for row in legacy_rows:
        run = run_store.load(str(row["run_id"]))
        if run is None:
            _forget_index_row(run_store, str(row["run_id"]))
            continue
        if kind not in ("all", "user"):
            continue  # a pre-automation scheduled root is a person's own (it names no target bundle)
        summary = legacy_summary_row(run, run_store, owner_zone=owner_zone)
        statuses.append(summary["status"])
        if summary["status"] in wanted:
            key = automation_order_key(status=summary["status"], last_activity_at=summary.get("updated_at"), automation_id=str(summary["automation_id"]))
            entries.append((key, ("legacy", summary)))
    # Every run waiting on a person, from ONE read of the WAITING index, for the whole page.
    rows, next_cursor = order_page(ordered_automations(entries), cursor=cursor, limit=limit)
    waits_by_automation = pending_waits_by_automation(run_store, limit=_ITEMS_MAX) if any(k == "controller" for _key, (k, _o) in rows) else {}
    notifications = _last_notifications(svc, [str(o.run_id) for _k, (k, o) in rows if k == "controller"]) if any(k == "controller" for _key, (k, _o) in rows) else None
    # The principal's seen cursors: one read of their file for the page, not one per row.
    seen_by_automation: Optional[Dict[str, int]] = None
    if any(k == "controller" for _key, (k, _o) in rows):
        try:
            seen_by_automation = attention_store_for(svc, principal).seen_seqs()
        except Exception:  # noqa: BLE001 - each row reads it again and fails as it always did
            seen_by_automation = None
    items: List[Dict[str, Any]] = []
    for _key, (row_kind, obj) in rows:
        if row_kind == "controller":
            try:
                summary = automation_summary_row(
                    svc, principal, obj, owner_zone=owner_zone, waits=waits_by_automation.get(str(obj.run_id), []),
                    notifications=notifications, seen_by_automation=seen_by_automation,
                )
            except (RuntimeAutomationError, LookupError, ValueError, KeyError, TypeError) as e:
                # One malformed row must never take the whole list down (review 47 P2-1).
                logger.warning("automations list: skipping malformed automation %s: %s", obj.run_id, e)
                continue
        else:
            summary = obj
        items.append(summary)
    counts = automation_section_counts(statuses)
    return {
        "items": items,
        "next_cursor": next_cursor,
        # Counts, named `*_count` (a bundle route's `paused_automations` is a list of ids);
        # `archived_automations` is the same count, kept for the clients that read it.
        "paused_automations_count": counts["paused"],
        "failed_automations_count": counts["failed"],
        "archived_automations_count": counts["archived"],
        "archived_automations": counts["archived"],
    }


def _principal_list_key(svc: Any, principal: Any, status: Optional[str], cursor: Optional[str], limit: int, archived_only: bool, kind: str = "user") -> Any:
    return (_LIST_MEMO.plane_key(svc), _principal_tuple(principal), status, cursor, int(limit), bool(archived_only), kind)


def list_automations_shared(svc: Any, principal: Any, status: Optional[str], cursor: Optional[str], limit: int, archived_only: bool = False, kind: str = "user") -> Dict[str, Any]:
    """`_list` through the single flight and the answer cache (thread side)."""
    key = _principal_list_key(svc, principal, status, cursor, limit, archived_only, kind)
    return _LIST_MEMO.get(svc, key, lambda: _list(svc, principal, status, cursor, limit, archived_only, kind))


async def _list_shared_async(request: Request, svc: Any, principal: Any, status: Optional[str], cursor: Optional[str], limit: int, archived_only: bool, kind: str = "user") -> Dict[str, Any]:
    """Event-loop side: a cached answer is returned without a thread; a request joining a
    computation in progress waits on the loop (no worker thread held); the leader's
    computation runs in a worker thread as a task of its own, to its end, even when every
    request waiting for it is gone."""
    memo = _LIST_MEMO
    key = _principal_list_key(svc, principal, status, cursor, limit, archived_only, kind)
    plane = memo.plane_key(svc)
    memo._watch_ledger(svc, plane)
    stamp = memo.stamp(svc, plane)
    hit = memo.cached(key, stamp)
    if hit is not None:
        return hit
    flight, leader = memo.flight(key)
    if leader:
        # A task of its own (the request's context copied into the worker thread): it runs to
        # its end even when this request is abandoned, and lands the answer for every waiter.
        # The listings pool (work_pools.py): never queued in front of a page load's other reads;
        # the boot's index build is awaited on the loop first, never in a pool thread.
        from .gateway import await_run_index

        async def _leader() -> Any:
            await await_run_index(svc.host.run_store)
            return await off_loop("listings", memo._compute, key, flight, stamp, lambda: _list(svc, principal, status, cursor, limit, archived_only, kind))

        task = asyncio.ensure_future(_leader())
        _LIST_TASKS.add(task)
        task.add_done_callback(_LIST_TASKS.discard)
    await flight.event(asyncio.get_running_loop())
    return copy.deepcopy(flight.wait())


@router.get("/automations")
async def list_automations_route(
    request: Request,
    status: Optional[str] = Query(None, description="Comma-separated statuses: active|paused|completed|failed|archived."),
    cursor: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    changed_since: Optional[str] = Query(None, description="Not supported in v1 (422 unsupported_feature): poll full pages."),
    archived_only: bool = Query(False, description="If true, list only archived automations. Without it (and without `status`), archived automations are left out. The response carries `paused_automations_count`, `failed_automations_count` and `archived_automations_count` (how many this principal has paused, failed and archived; `archived_automations` is the same count as the archived one)."),
    kind: Optional[str] = Query(None, description="What the listed automations are for: `user` (the default: the ones a person creates and manages), `notes` (AbstractNote's own processing, whose target is an `abstractnote` workflow) or `all`. The counts count the listed kind."),
) -> Dict[str, Any]:
    """Every automation of this principal as full pages, in the listing order
    (ADR 0048, `automation_order`): active ones first, then failed ones (the
    automation itself stopped), then paused ones, each by `last_activity_at`,
    newest first; every row carries its `section`. Legacy
    `scheduled:*` roots are placed by the same rule (`legacy: true`). Archived
    automations are listed only with `archived_only=true` (or an explicit
    `status` naming `archived`). The answer counts this principal's paused
    (`paused_automations_count`), failed (`failed_automations_count`) and archived
    (`archived_automations_count`) automations on every page. Identical concurrent requests share one
    computation; its answer is kept a few seconds, dropped by any change this
    gateway records (see `_ListMemo`)."""
    principal = _principal_from_request(request)
    if changed_since is not None:
        raise AutomationError(422, "unsupported_feature", str(ChangedSinceUnsupported()), field="changed_since")
    want_kind = _parse_automation_kind(kind)
    svc = get_gateway_service()
    return await _list_shared_async(request, svc, principal, status, cursor, limit, bool(archived_only), want_kind)


def _get(svc: Any, principal: Any, automation_id: str) -> Dict[str, Any]:
    controller = load_automation_controller(svc, automation_id)
    detail = get_automation(svc.host.run_store, str(controller.run_id))
    summary = automation_summary_row(svc, principal, controller)
    if isinstance(summary.get("current_occurrence"), dict):
        # Spec C: the live line of the run in progress, on the detail read only (never the list).
        from ..automation_live import live_for

        live = live_for(svc, summary["current_occurrence"])
        if live is not None:
            summary["current_occurrence"] = {**summary["current_occurrence"], "live": live}
    return {
        "definition": detail["definition"],
        "active_revision": detail["active_revision"],
        "summary": summary,
    }


@router.get("/automations/{automation_id}")
async def get_automation_route(request: Request, automation_id: str) -> Dict[str, Any]:
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    return await _off_the_event_loop(_get, svc, principal, automation_id)


def _append_command(svc: Any, *, automation_id: str, command_id: str, type_: str, payload: Dict[str, Any], client_id: Optional[str]) -> Dict[str, Any]:
    record = CommandRecord(
        command_id=str(command_id),
        run_id=str(automation_id),
        type=type_,
        payload=dict(payload),
        ts=_now_iso(),
        client_id=client_id,
        seq=0,
    )
    res = svc.runner.command_store.append(record)
    invalidate_automations_listing(svc)
    try:
        svc.runner.nudge(str(automation_id))
    except Exception:  # noqa: BLE001 - the runner's poll applies it anyway
        pass
    return {"command_id": str(command_id), "accepted": bool(res.accepted), "duplicate": bool(res.duplicate), "seq": int(res.seq)}


def _check_revise(svc: Any, principal: Any, controller: Any, payload: Dict[str, Any], *, command_id: str, decided: bool = False) -> Dict[str, Any]:
    """Door checks for a revise: stale `expected_revision` (409) and invalid
    changes (422) are refused before the command is queued; the runtime
    re-checks both when it applies the command. A `target` change is resolved
    to a concrete, protected target here, like at creation. `decided`: this
    command_id was already applied, so the retry is answered as a duplicate
    and the revision it moved past is not a conflict."""
    definition = (controller.vars.get("_meta") or {})["automation"]
    expected = payload.get("expected_revision")
    if expected is not None and (isinstance(expected, bool) or not isinstance(expected, int)):
        raise AutomationError(422, "invalid_request", "expected_revision must be an integer", field="expected_revision", command_id=command_id)
    if not decided and expected is not None and int(expected) != int(definition["revision"]):
        raise AutomationError(409, "revision_conflict", f"Automation is at revision {definition['revision']}, not {expected}.", field="expected_revision", command_id=command_id)
    changes = payload.get("changes")
    if not isinstance(changes, dict) or not changes:
        raise AutomationError(422, "invalid_request", "changes must be a non-empty object", field="changes", command_id=command_id)
    changes = dict(changes)
    if "trigger" in changes and is_schedule_v2(changes["trigger"]):
        # R16.1 A2: a revised schedule@2 rule without a time zone keeps the binding's zone (an
        # older binding without one: the owner's account time zone).
        old = definition.get("trigger") if isinstance(definition.get("trigger"), dict) else {}
        keep = (old.get("config") or {}).get("time_zone") if is_schedule_v2(old) else None
        changes["trigger"] = with_time_zone(changes["trigger"], keep or principal_time_zone(svc, principal))
    if "trigger" in changes:
        _check_email_account(svc, changes["trigger"], field="changes.trigger.config.account", command_id=command_id)
        changes["trigger"] = _check_trigger_connection(svc, principal, changes["trigger"], from_defaults=False,
                                                       field="changes.trigger.connection_id", command_id=command_id)
    if "target" in changes:
        target = _resolve_target(svc, principal, changes["target"], field="changes.target")
        target.pop("_bundle")
        target["input_data"] = _guarded_input_data(svc, principal, target["input_data"], automation_id=str(controller.run_id))
        changes["target"] = target
    try:
        revise_definition(definition, changes, automation_id=str(controller.run_id), now=_now_iso())
    except RuntimeAutomationError as e:
        raise _domain_error(e, command_id=command_id)
    out = {"changes": changes}
    if expected is not None:
        out["expected_revision"] = int(expected)
    return out


class PatchAutomationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str
    expected_revision: Optional[int] = None
    changes: Dict[str, Any]


class AutomationCommandBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str
    type: str
    payload: Dict[str, Any] = {}


def _refuse_at_the_door(controller: Any, type_: str, *, command_id: str) -> None:
    """Refuse synchronously (409) what the persisted state already rules out,
    instead of a 200 receipt whose rejection only reaches the ledger. The
    runtime re-checks at application (the state may move in between)."""
    state = (controller.vars.get("_runtime") or {})["automation"]
    status = automation_status(controller)
    if type_ == "automation.unarchive":
        # Back to paused, history kept (the runtime revives a controller that ended when archived).
        if status != "archived":
            raise AutomationError(409, "invalid_state", "Automation is not archived.", command_id=command_id)
        return
    if status == "archived":
        if type_ != "automation.archive":
            raise AutomationError(409, "invalid_state", "Automation is archived; only unarchive is possible.", command_id=command_id)
        return
    if status in ("completed", "failed"):
        allowed = _FAILED_CAPABILITIES if status == "failed" else _COMPLETED_CAPABILITIES
        if type_.split(".", 1)[1] not in allowed:
            words = "it can be edited, turned back on or archived" if status == "failed" else "only archive is possible"
            raise AutomationError(409, "invalid_state", f"Automation is {status}; {words}.", command_id=command_id)
        if type_ == "automation.resume" and not runtime_resumable(controller):
            raise AutomationError(409, "invalid_state", "Automation has nothing left to run; it cannot be turned back on.", command_id=command_id)
        return
    if type_ == "automation.run_now":
        if state.get("pending_occurrence") is not None or state.get("manual_pending") is not None:
            raise AutomationError(409, "automation_busy", "An occurrence is already running or waiting to run.", command_id=command_id)
        if state.get("exhausted"):
            raise AutomationError(409, "invalid_state", "The automation's trigger is exhausted.", command_id=command_id)
    elif type_ == "automation.pause" and state.get("paused"):
        raise AutomationError(409, "invalid_state", "Automation is already paused.", command_id=command_id)
    elif type_ == "automation.resume" and not state.get("paused"):
        raise AutomationError(409, "invalid_state", "Automation is not paused.", command_id=command_id)
    elif type_ == "automation.stop_current" and state.get("pending_occurrence") is None:
        raise AutomationError(409, "invalid_state", "No occurrence is running.", command_id=command_id)



def _command(svc: Any, principal: Any, automation_id: str, command_id: str, type_: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    if type_ not in AUTOMATION_COMMAND_TYPES:
        raise AutomationError(422, "invalid_request", "type must be one of " + "|".join(AUTOMATION_COMMAND_TYPES), field="type", command_id=command_id)
    if not str(command_id or "").strip():
        raise AutomationError(422, "invalid_request", "command_id is required", field="command_id")
    controller = load_automation_controller(svc, automation_id)
    payload = dict(payload or {})
    # A retried command_id that the runtime already decided is answered by the
    # command store as a duplicate. Look it up FIRST: a decided revise moved the
    # revision past its own expected_revision, and a retry of it (a client that
    # lost the first receipt) must get the duplicate receipt, not a 409.
    decided = find_by_idempotency_key(
        svc.host.ledger_store, str(controller.run_id), record_key("automation.command_result", str(controller.run_id), command_id)
    )
    if type_ == "automation.revise":
        payload = _check_revise(svc, principal, controller, payload, command_id=command_id, decided=decided is not None)
    elif decided is None:
        expected = payload.get("expected_revision")
        definition = (controller.vars.get("_meta") or {})["automation"]
        if expected is not None and expected != definition["revision"]:
            raise AutomationError(409, "revision_conflict", f"Automation is at revision {definition['revision']}, not {expected}.", field="expected_revision", command_id=command_id)
    if decided is None:
        _refuse_at_the_door(controller, type_, command_id=command_id)
    else:
        # The same id for a DIFFERENT command (same digest rule as the runtime,
        # over what the runner will hand it: payload without expected_revision).
        body = dict(payload)
        expected = body.pop("expected_revision", None)
        if record_payload(decided).get("command_digest") != command_digest(type_, body, expected):
            raise AutomationError(
                409, "identity_conflict", f"command_id {command_id!r} was already used for a different command.",
                field="command_id", command_id=command_id,
            )
    receipt = _append_command(
        svc,
        automation_id=str(controller.run_id),
        command_id=command_id,
        type_=type_,
        payload=payload,
        client_id=str(getattr(principal, "user_id", "") or "") or None,
    )
    if type_ == "automation.resume":
        clear_pause_reason(svc.config.data_dir, str(controller.run_id))
    return receipt


@router.patch("/automations/{automation_id}")
async def patch_automation_route(request: Request, automation_id: str, body: PatchAutomationBody) -> Dict[str, Any]:
    """Revise (= an `automation.revise` command through the durable command store)."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    payload: Dict[str, Any] = {"changes": body.changes}
    if body.expected_revision is not None:
        payload["expected_revision"] = body.expected_revision
    _audit_automation(request, automation_id=automation_id, command="automation.revise")
    return await _off_the_event_loop(_command, svc, principal, automation_id, body.command_id, "automation.revise", payload)


@router.post("/automations/{automation_id}/commands")
async def automation_command_route(request: Request, automation_id: str, body: AutomationCommandBody) -> Dict[str, Any]:
    """Queue one `automation.*` command; the receipt says it was ACCEPTED (queued),
    the automation's ledger records whether it was applied or rejected."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    _audit_automation(request, automation_id=automation_id, command=str(body.type))
    return await _off_the_event_loop(_command, svc, principal, automation_id, body.command_id, body.type, body.payload)


def _artifacts(svc: Any, child: Any) -> List[Dict[str, Any]]:
    """The person's files of one occurrence run (spec F): its input's and output's files at a
    display path, never storage offloads (`automation_files.person_files`)."""
    from ..automation_files import person_files

    return person_files(child, svc.host.artifact_store)


def _occurrences(svc: Any, principal: Any, automation_id: str, cursor: Optional[str], limit: int) -> Dict[str, Any]:
    controller = load_automation_controller(svc, automation_id)
    runtime = svc.host.runtime
    triggers = _triggers_by_revision(svc.host.ledger_store, str(controller.run_id))
    try:
        page = list_occurrences(runtime, str(controller.run_id), cursor=cursor, limit=limit)
    except RuntimeAutomationError as e:
        raise _domain_error(e)
    waits_by_index: Dict[Any, List[Dict[str, Any]]] = {}
    for w in pending_waits(svc.host.run_store, str(controller.run_id), limit=1000):
        waits_by_index.setdefault(w.get("index"), []).append({k: v for k, v in w.items() if k != "index"})
    items: List[Dict[str, Any]] = []
    for occ in page["items"]:
        run_id = str(occ["run_id"])
        child = svc.host.run_store.load(run_id)
        occ_meta = ((child.vars or {}).get("_meta") or {}).get("occurrence") if child is not None else None
        envelope = (occ_meta or {}).get("trigger_envelope") if isinstance(occ_meta, dict) else None
        envelope = envelope if isinstance(envelope, dict) else {"source_id": (occ.get("trigger") or {}).get("source_id")}
        answer = _occurrence_answer(child, svc.host.artifact_store)
        status = _live_status(str(occ["status"]), bool(waits_by_index.get(occ["index"])))
        row: Dict[str, Any] = {
            "run_id": run_id,
            "index": occ["index"],
            "attempts": occ["attempts"],
            "fired_at": occ["fired_at"],
            "status": status,
            "trigger": {"source_id": envelope.get("source_id"), "summary": _trigger_summary(envelope, triggers[int(occ["revision"])])},
            "user_turn": occ.get("user_turn") or "",
            # The task as the person wrote it for THIS run (no trigger line): the run's message.
            "task": occ.get("task") or "",
            "answer": answer.get("answer") or "",
            "notify": occ.get("notify"),
            "artifacts": _artifacts(svc, child) if child is not None else [],
            "waits": waits_by_index.get(occ["index"], []),
        }
        if occ.get("not_started"):
            # The run a stopped automation died on was never created: no run URL points at it
            # (its run routes answer 404); `not_started` says so on the row itself.
            row["not_started"] = True
            row["failure"] = {"reason_code": "occurrence_not_started", "message": str(occ.get("error") or ""),
                              "attempts": occ["attempts"]}
            if occ.get("error_detail"):
                row["failure"]["detail"] = str(occ["error_detail"])
        else:
            row["ledger_url"] = f"/api/gateway/runs/{run_id}/ledger"
        if occ.get("finished_at"):
            row["finished_at"] = occ["finished_at"]
        if status == "failed" and "failure" not in row:
            row["failure"] = {
                "reason_code": "occurrence_failed",
                # An attempt that never started has no run: its reason is the one the controller
                # recorded with the failure ("its workflow ... is no longer installed. Edit ...").
                "message": str(answer.get("error") or (child.error if child is not None else "")
                               or occ.get("error") or "failed"),
                "attempts": occ["attempts"],
            }
            if occ.get("error_detail"):
                row["failure"]["detail"] = str(occ["error_detail"])  # the technical text (Details)
        if child is not None and isinstance((child.vars or {}).get("workspace_root"), str):
            row["workspace_url"] = f"/api/gateway/runs/{run_id}/workspace"
        items.append(row)
    return {"items": items, "next_cursor": page["next_cursor"]}


@router.get("/automations/{automation_id}/occurrences")
async def list_occurrences_route(
    request: Request,
    automation_id: str,
    cursor: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
) -> Dict[str, Any]:
    """Occurrences, newest first by index (one row per logical occurrence; its latest attempt)."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    return await _off_the_event_loop(_occurrences, svc, principal, automation_id, cursor, limit)


def _attention(svc: Any, principal: Any, automation_id: str, cursor: Optional[str], limit: int) -> Dict[str, Any]:
    controller = load_automation_controller(svc, automation_id)
    seen = attention_store_for(svc, principal).seen_seq(str(controller.run_id))
    try:
        page = list_attention(svc.host.ledger_store, str(controller.run_id), after_seq=seen, cursor=cursor, limit=limit)
    except ValueError as e:
        raise AutomationError(422, "invalid_request", str(e), field="cursor")
    return {"items": [_attention_item(i) for i in page["items"]], "next_cursor": page["next_cursor"]}


@router.get("/automations/{automation_id}/attention")
async def list_attention_route(
    request: Request,
    automation_id: str,
    cursor: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
) -> Dict[str, Any]:
    """This principal's UNSEEN attention items, oldest first, paged."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    return await _off_the_event_loop(_attention, svc, principal, automation_id, cursor, limit)


class DiscussBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    occurrence_index: int
    prompt: str


def _discuss(svc: Any, principal: Any, automation_id: str, body: DiscussBody) -> Dict[str, Any]:
    controller = load_automation_controller(svc, automation_id)
    runtime = svc.host.runtime
    # The discussion's OWN writable workspace (operator ruling 2026-09-27):
    # the gateway-owned folder of its session, where every chat session's
    # folder lives; the automation's workspace is mounted read-only by the
    # runtime.
    session_id = discussion_ids(str(controller.run_id), str(body.request_id))["session_id"]
    tenant, user = _principal_tuple(principal)
    own_workspace, _scoped = resolve_gateway_run_workspace(svc.config.data_dir, session_id=session_id, tenant_id=tenant, user_id=user)
    try:
        out = start_discussion(
            runtime,
            automation_id=str(controller.run_id),
            occurrence_index=int(body.occurrence_index),
            request_id=str(body.request_id),
            prompt=str(body.prompt),
            workspace_root=str(own_workspace),
            actor_id="gateway",
        )
    except RuntimeAutomationError as e:
        raise _domain_error(e)
    except OccurrenceNotInSession as e:
        raise AutomationError(404, "occurrence_not_found", str(e), field="occurrence_index")
    except SessionHistoryError as e:
        raise AutomationError(409, str(getattr(e, "reason_code", "history_unavailable")), str(e))
    write_gateway_workspace_marker(own_workspace, run_id=out["run_id"], session_id=out["session_id"], session_scoped=True)
    _nudge(svc, out["run_id"])
    root = svc.host.run_store.load(out["run_id"])
    mounted = ((root.vars or {}).get("_meta") or {})["discussion"]["mounted_workspace"]
    return {
        "session_id": out["session_id"],
        "run_id": out["run_id"],
        "session_kind": "discussion",
        "workspace_root": str(own_workspace),
        "mounted_workspace": mounted,
    }


@router.post("/automations/{automation_id}/discuss")
async def discuss_route(request: Request, automation_id: str, body: DiscussBody) -> Dict[str, Any]:
    """Fork a discussion from occurrence N: a new root run in its own session,
    seeded with the automation's conversation 1..N, working in its OWN
    writable folder with the automation's folder mounted read-only. Later
    turns go through `POST /runs/start` with that `session_id` (the gateway
    re-stamps the own folder and the mount on each)."""
    principal = _principal_from_request(request)
    svc = get_gateway_service()
    return await _off_the_event_loop(_discuss, svc, principal, automation_id, body)


__all__ = ["automation_attention_seq", "automation_summary_row", "legacy_summary_row", "load_automation_controller", "router"]
