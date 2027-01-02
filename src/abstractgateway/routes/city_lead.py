"""The swarm-lead doors (backlog 1223): the operator's write hand on the
city, behind the gateway.

Five doors, all operator-only, all identifier-free on refusal (the 1225 law:
no door echoes a wire-supplied identifier back — a missing and a foreign
resource answer identically):

- ``POST   /gateway/city/rungs``                create a ladder rung
- ``DELETE /gateway/city/rungs/{key}``          teardown = hall archive (tombstone)
- ``POST   /gateway/city/rungs/{key}/charter``  purpose + charter post
- ``POST   /gateway/city/rungs/{key}/asks``     the first asks
- ``POST   /gateway/city/seats``                mint + seat a role seat
- ``POST   /gateway/city/projects``             give a project (1226 vocabulary)

The console speaks ONLY to these; the hub credential stays the gateway's
(H8). A minted seat's key lands at ``<root data dir>/city/seats/<agent>.json``
(0600) with its room and invite token — joining is the seat's own act — and
the door answers the PATH; the key never rides a response body. Every hall
write runs on the HEAVY pool (a mint is several hub round-trips; the light
pool's charter is auth and must never wait behind one)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..city_lead import (
    EFFORT_CLASSES,
    EFFORT_SENTENCES,
    HallConflict,
    HallLead,
    RUNGS,
    lead_configured,
)
from ..work_pools import off_loop

logger = logging.getLogger("abstractgateway.city_lead")

router = APIRouter(prefix="/gateway", tags=["city-lead"])

_LEAD_NOT_CONFIGURED = (
    "The city lead is not configured on this gateway "
    "(serve --city-lead-agent <alias>, key in AGORA_API_KEY__<ALIAS>)."
)
# Identifier-free by law: the same sentence for missing, foreign and refused.
_RUNG_UNREACHABLE = "No such rung is reachable from this account."
_ALREADY_STANDS = "A rung or seat with that name already stands."


def _lead(request: Request) -> HallLead:
    from .gateway import _require_admin_principal

    _require_admin_principal(request)
    cfg = lead_configured()
    if cfg is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail=_LEAD_NOT_CONFIGURED)
    return HallLead(cfg.agent_alias)


def _root_data_dir(request: Request) -> Path:
    from ..service import get_gateway_service

    cfg = get_gateway_service().config
    return Path(getattr(cfg, "root_data_dir", None) or cfg.data_dir)


def _hall_refusal(e: Exception, conflict: str = _ALREADY_STANDS) -> JSONResponse:
    """A hall write that the hub refused. The hub's own detail may carry the
    wire identifier, so it never passes through — the law's one sentence
    does; the full cause goes to the log, where identifiers belong. The one
    distinction kept: a duplicate name answers 409 with OUR static conflict
    sentence (a HallConflict carries its own), everything else 404."""
    logger.warning("city lead hall write refused: %s", e)
    if isinstance(e, HallConflict):
        return JSONResponse(status_code=409, content={"detail": str(e)})
    if "HTTP 409" in str(e):
        return JSONResponse(status_code=409, content={"detail": conflict})
    return JSONResponse(status_code=404, content={"detail": _RUNG_UNREACHABLE})


class CreateRung(BaseModel):
    key: str
    rung: str
    parent: Optional[str] = None


class SetCharter(BaseModel):
    purpose: str = ""
    charter: str = ""


class PostAsks(BaseModel):
    posts: List[Dict[str, Any]] = Field(default_factory=list)


class SeatRequest(BaseModel):
    agent: str
    room: str
    role: str = "member"
    # Admission class is DATA on the row (root ADR 0062's pending one-door
    # merge) — v1 mints role seats; the field keeps the door re-foldable.
    seat_class: str = Field(default="role", alias="class")

    model_config = {"populate_by_name": True}


class GiveProject(BaseModel):
    name: str
    room: str
    effort: str
    deadline_hours: Optional[float] = Field(default=None, gt=0)
    token_cap: Optional[int] = Field(default=None, gt=0)


@router.post("/city/rungs")
async def create_rung(body: CreateRung, request: Request) -> Dict[str, Any]:
    lead = _lead(request)
    if body.rung not in RUNGS:
        return JSONResponse(  # type: ignore[return-value]
            status_code=400,
            content={"detail": f"A rung is one of: {', '.join(RUNGS)}."},
        )
    try:
        return await off_loop("heavy", lead.create_rung, body.key, body.rung, body.parent)
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})  # type: ignore[return-value]
    except RuntimeError as e:
        return _hall_refusal(e, "A rung with that key already stands.")  # type: ignore[return-value]


@router.delete("/city/rungs/{key}")
async def teardown_rung(key: str, request: Request) -> Dict[str, Any]:
    lead = _lead(request)
    try:
        return await off_loop("heavy", lead.teardown_rung, key)
    except RuntimeError as e:
        return _hall_refusal(e)  # type: ignore[return-value]


@router.post("/city/rungs/{key}/charter")
async def set_charter(key: str, body: SetCharter, request: Request) -> Dict[str, Any]:
    lead = _lead(request)
    try:
        return await off_loop(
            "heavy", lambda: lead.set_charter(key, purpose=body.purpose, charter=body.charter)
        )
    except RuntimeError as e:
        # A charter 409 is the CAS refusal (expect_version), not a name
        # collision — the sentence names the race, still identifier-free.
        return _hall_refusal(  # type: ignore[return-value]
            e, "The rung's charter changed underneath this write; retry."
        )


@router.post("/city/rungs/{key}/asks")
async def post_asks(key: str, body: PostAsks, request: Request) -> Dict[str, Any]:
    lead = _lead(request)
    try:
        sent = await off_loop("heavy", lead.post_asks, key, body.posts)
        return {"key": key, "posted": sent}
    except RuntimeError as e:
        return _hall_refusal(e)  # type: ignore[return-value]


@router.post("/city/seats")
async def seat(body: SeatRequest, request: Request) -> Dict[str, Any]:
    lead = _lead(request)
    root = _root_data_dir(request)
    # The text rides ``about`` — a mint-delegate may not set a mission (the
    # hub refuses: a mission is the operator's standing charge).
    about = f"{body.role} seat in {body.room} (class {body.seat_class})"
    try:
        return await off_loop(
            "heavy",
            lambda: lead.mint_seat(
                agent_id=body.agent,
                room=body.room,
                role=body.role,
                seat_class=body.seat_class,
                about=about,
                root_data_dir=root,
            ),
        )
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})  # type: ignore[return-value]
    except RuntimeError as e:
        return _hall_refusal(e, "A seat with that id already stands.")  # type: ignore[return-value]


@router.post("/city/projects")
async def give_project(body: GiveProject, request: Request) -> Dict[str, Any]:
    lead = _lead(request)
    if body.effort not in EFFORT_CLASSES:
        return JSONResponse(  # type: ignore[return-value]
            status_code=400,
            content={"detail": f"An effort class is one of: {', '.join(EFFORT_CLASSES)}."},
        )
    try:
        return await off_loop(
            "heavy",
            lambda: lead.give_project(
                name=body.name,
                room=body.room,
                effort=body.effort,
                deadline_hours=body.deadline_hours,
                token_cap=body.token_cap,
            ),
        )
    except ValueError as e:
        return JSONResponse(status_code=400, content={"detail": str(e)})  # type: ignore[return-value]
    except RuntimeError as e:
        return _hall_refusal(e)  # type: ignore[return-value]


@router.get("/city/effort-classes")
async def effort_classes(request: Request) -> Dict[str, Any]:
    """The vocabulary, for the form: each class with its derived-knobs
    sentence (the quick/standard/thorough precedent). Read-only; operator
    door like the rest."""
    from .gateway import _require_admin_principal

    _require_admin_principal(request)
    return {
        "classes": [
            {"effort": c, "means": EFFORT_SENTENCES[c]} for c in EFFORT_CLASSES
        ],
        "tokens_default": "uncapped",
    }
