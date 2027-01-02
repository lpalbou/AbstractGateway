"""THE CITY URL (backlog 1222): one read-only stream of the city.

    GET /api/gateway/city/snapshot            the present, seq-stamped (JSON)
    GET /api/gateway/city/feed?from=<seq>     the changes, as SSE

Contract: the design room's v1.3 + the producer-assertion addendum. Frames
carry the envelope `{seq, ts, kind, key, op, payload}` with `id: <seq>` and
`event: <kind>`; the six kinds are tree, seat, presence, power, run, delivery
(plus the typed `resync`). Cursor precedence is the contract's, NOT
`me_events`': a `Last-Event-ID` header (the browser's auto-reconnect, always
the later cursor) WINS over `?from`; neither names a cursor → the live tail.
A cursor older than the journal's coalesce floor gets the typed `resync`
frame — the client re-snapshots instead of trusting an incomplete replay.

v1 serves the OPERATOR only: the projection reads the hall with the
gateway's own visibility, so gating the door to the admin principal keeps
"the feed never widens a door-level read of the hall" true until per-account
narrowing exists.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Optional, Tuple

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from ..city_feed import CityFeedJournal, CityProjection, projection_for
from ..work_pools import off_loop

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gateway", tags=["city"])

# Cross-process fallback: an append by another process is seen by this
# stat-only poll; in-process appends wake the stream at once (same numbers
# as /me/events/stream).
POLL_S = 1.0
BATCH = 200


async def _city(request: Request) -> CityProjection:
    from ..service import get_gateway_service
    from .gateway import _require_admin_principal

    _require_admin_principal(request)
    # The accessor runs ON the loop (it is loop-safe by design — the service
    # cache test pins it; a worker thread loses the principal contextvar).
    cfg = get_gateway_service().config
    # ONE city per gateway: the projection keys on the ROOT data dir. In
    # accounts mode a principal's service carries its own plane as data_dir —
    # keying on that would hand every account a different, empty city.
    root = Path(getattr(cfg, "root_data_dir", None) or cfg.data_dir)
    # Off the loop: the first call per data dir CONSTRUCTS the projection,
    # which replays the whole journal — never the event loop's work.
    return await off_loop("light", projection_for, root)


def city_resolve_start(
    from_param: Optional[int], last_event_id: Optional[str], *, head: int, floor: int
) -> Tuple[int, bool]:
    """The contract's cursor rule (v1.3 §2): header > `from` > live tail.
    Returns (start, resync_needed); a start whose replay would cross pruned
    ground (start < floor - 1) needs the typed resync."""
    start: Optional[int] = None
    raw = str(last_event_id or "").strip()
    if raw:
        try:
            start = max(0, int(raw))
        except ValueError:
            start = None
    if start is None and from_param is not None:
        start = max(0, int(from_param))
    if start is None:
        return head, False
    if start < floor - 1:
        return head, True
    return start, False


def _frame(event: Dict[str, Any]) -> bytes:
    data = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    return f"id: {int(event['seq'])}\nevent: {event['kind']}\ndata: {data}\n\n".encode("utf-8")


def _resync_frame(*, floor: int, head: int) -> bytes:
    """Per-client, not journaled, no `id:` (the client's cursor is dead —
    it must re-snapshot, not resume from here)."""
    data = json.dumps(
        {"kind": "resync", "op": "update", "payload": {"reason": "cursor_past_window", "floor": int(floor), "head": int(head)}},
        ensure_ascii=False, separators=(",", ":"),
    )
    return f"event: resync\ndata: {data}\n\n".encode("utf-8")


async def city_frames(
    journal: CityFeedJournal,
    *,
    after: int,
    heartbeat_s: float,
    disconnected: Callable[[], Awaitable[bool]],
    resync_floor: Optional[int] = None,
    poll_s: float = POLL_S,
) -> AsyncIterator[bytes]:
    """Catch-up from `after`, then live events, `: keep-alive` comments every
    `heartbeat_s`. Never ends on its own (the client closes it)."""
    loop = asyncio.get_running_loop()
    dirty = asyncio.Event()
    dirty.set()  # the first pass is the catch-up

    def _on_append() -> None:  # writer thread: one flag on the loop, never a read
        try:
            loop.call_soon_threadsafe(dirty.set)
        except RuntimeError:
            pass

    off = journal.add_listener(_on_append)
    cursor = int(after)
    token: Optional[int] = None
    last_emit = loop.time()
    try:
        yield b": city feed\n\n"
        if resync_floor is not None:
            # The floor was read off-loop at the door; no sqlite touch here.
            yield _resync_frame(floor=resync_floor, head=cursor)
            last_emit = loop.time()
        while True:
            if await disconnected():
                return
            if dirty.is_set():
                dirty.clear()
                head_now = await off_loop("light", journal.head)
                token = head_now  # the timeout poll's change detector
                # A prune may have raised the floor past our cursor while we
                # streamed (prune wakes the listeners): replaying across
                # pruned ground would be silently incomplete — say so (the
                # typed resync) and ride from head.
                floor = await off_loop("light", journal.coalesce_floor)
                if cursor < floor - 1:
                    yield _resync_frame(floor=floor, head=int(head_now))
                    cursor = int(head_now)
                    last_emit = loop.time()
                    continue
                events = await off_loop("light", journal.read, after=cursor, limit=BATCH)
                if events:
                    cursor = int(events[-1]["seq"])
                    yield b"".join(_frame(e) for e in events)
                    last_emit = loop.time()
                    if len(events) >= BATCH:
                        dirty.set()
                        continue
            now = loop.time()
            if (now - last_emit) >= float(heartbeat_s):
                yield b": keep-alive\n\n"
                last_emit = now
            try:
                await asyncio.wait_for(dirty.wait(), timeout=min(float(poll_s), float(heartbeat_s)))
            except asyncio.TimeoutError:
                # Another process may have appended: the head decides whether to read.
                if await off_loop("light", journal.head) != token:
                    dirty.set()
    finally:
        off()


@router.get("/city/snapshot")
async def city_snapshot(request: Request) -> Dict[str, Any]:
    """The city's present, seq-stamped: the tree (hold-free baseline rows),
    the holds, the seats, presence and live runs. A client renders this, then
    follows `/city/feed?from=<seq>` for what changes after."""
    city = await _city(request)
    return await off_loop("light", city.snapshot)


# Hours-lived, one per open city page: a stream-pool slot, never a main-pool
# slot (the 2026-12-30 starvation incident's rule).
from ..security.gateway_security import register_stream_route  # noqa: E402

register_stream_route("/city/feed")


@router.get("/city/feed")
async def city_feed(
    request: Request,
    from_: Optional[int] = Query(
        None, alias="from", ge=0,
        description="The last seq already consumed. Absent (and no Last-Event-ID): the live tail.",
    ),
    heartbeat_s: float = Query(15.0, gt=0.1, le=60.0),
) -> StreamingResponse:
    """The city's changes as server-sent events: `id: <seq>`,
    `event: <kind>`, `data: <envelope JSON>`. A reconnecting client's
    `Last-Event-ID` wins over `?from`; a cursor older than the coalesce
    floor receives the typed `resync` frame and the live tail."""
    city = await _city(request)
    head = await off_loop("light", city.journal.head)
    floor = await off_loop("light", city.journal.coalesce_floor)
    start, resync = city_resolve_start(
        from_, request.headers.get("last-event-id"), head=head, floor=floor
    )
    return StreamingResponse(
        city_frames(
            city.journal, after=start, heartbeat_s=heartbeat_s,
            disconnected=request.is_disconnected,
            resync_floor=floor if resync else None,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


__all__ = ["city_feed", "city_frames", "city_resolve_start", "city_snapshot", "router"]
