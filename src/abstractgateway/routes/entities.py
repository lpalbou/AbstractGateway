"""Entity lifecycle HTTP surface (a2a 0004: the gateway owns entity lifecycle).

Routes ride the `/api/gateway/...` prefix so the gateway security middleware
protects them exactly like every other control-plane endpoint (writes require
auth when auth is enabled). Multi-user gateways resolve a per-principal data
dir through `get_gateway_service()`, so entity homes are principal-scoped for
free.

STRUCTURAL: there is no DELETE route in this router and no purge parameter on
any request model. The book cannot be deleted because nothing here (or below
here) knows how.
"""

from __future__ import annotations

import datetime as _datetime
import json
import logging
import secrets
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from ..work_pools import off_loop
from ..config import entity_iterations_ceiling
from ..entities import EntityRegistry, entity_slug
from ..entity_access import (
    creator_of,
    entity_name_guard,
    entity_plane_resolver,
    entity_visible_to,
    name_taken_detail,
    require_entity_visible,
)
from ..entity_settings_access import entity_settings_guard
from ..entity_session_tools import SessionToolPolicy, managed_visit_http_guard
from ..entity_seat import (
    cancel_run_tree,
    door_decision,
    normalize_caller_kind,
    record_seat,
    seat_occupancy,
)
from ..service import get_gateway_service

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return _datetime.datetime.now(_datetime.timezone.utc).isoformat()

# The entity TTS twins reuse the generic route's request model so the two
# lanes cannot drift (module-level import is safe: gateway.py's entities
# imports are all function-level, so no import cycle forms).
from .gateway import VoiceTTSRequest as GatewayVoiceTTSRequest

# RBAC (operator ruling 2026-10-01, entity_access.py): every `{name}` route checks that the
# caller may see that entity BEFORE its handler runs (hidden answers like missing: 404).
# R16.5 (entity_settings_access.py): a settings route (mind, voice, tools, instructions, skills)
# runs only for an admin or the entity's creator, decided once here for every such route.
router = APIRouter(
    prefix="/gateway/entities",
    tags=["entities"],
    dependencies=[Depends(entity_plane_resolver), Depends(entity_name_guard), Depends(entity_settings_guard), Depends(managed_visit_http_guard)],
)


def refuse_while_gateway_paused(request: Request) -> None:
    """Route dependency of every door that starts an entity's cognition (a visit, a chat turn, a
    summon, a meet, speech, a re-embed). The gateway pause is a kill switch (host_control): the
    request is refused before anything is written or sent to a model (`GatewayPaused`, 409
    `gateway_paused`); the same request works after Resume. Closing a visit or a chat, stopping
    an entity and every read stay open."""
    from .. import host_control

    host_control.refuse_if_paused(f"{request.method} {request.url.path}")


_PAUSE_GATED = [Depends(refuse_while_gateway_paused)]


def _registry() -> EntityRegistry:
    svc = get_gateway_service()
    registry = getattr(svc, "entity_registry", None)
    if isinstance(registry, EntityRegistry):
        return registry
    return EntityRegistry(data_dir=svc.config.data_dir)


def _visit_refused_response(e: Any):
    """VisitRefused -> the ADDITIVE structured error shape (coder-tui c4307
    ask 3): `detail` stays the human STRING it always was (existing
    consumers byte-unaffected — a dict detail would change its type under
    them), and the stable machine `code` rides as a SIBLING body key plus
    an X-Gateway-Error-Code header. Codes are a closed vocabulary owned by
    entity_visits.VisitRefused raise sites; absent code = plain shape."""
    from fastapi.responses import JSONResponse

    status = int(getattr(e, "status", 500))
    detail = str(getattr(e, "detail", e))
    code = str(getattr(e, "code", "") or "").strip()
    body: Dict[str, Any] = {"detail": detail}
    headers = None
    if code:
        body["code"] = code
        headers = {"X-Gateway-Error-Code": code}
    return JSONResponse(status_code=status, content=body, headers=headers)


@router.post("/auth/probe")
async def probe_operator_auth() -> Dict[str, Any]:
    """The observer's control-strip gate (a2a 0007/0008: "controls appear
    only when the gateway confirms operator auth — the view never offers
    what the door would refuse").

    Deliberately a POST: the dev posture (`ABSTRACTGATEWAY_DEV_READ_NO_AUTH`)
    can exempt loopback GETs from auth, so only a WRITE-classed probe
    answers the question the control strip is actually asking — "would the
    state/chat/diary doors accept me?". Reaching this handler at all means
    the write middleware accepted the caller; the body just names who.
    """
    from ..security.principal import current_gateway_principal, local_admin_principal

    principal = current_gateway_principal()
    if principal is None:
        # Auth disabled entirely (dev gateway): the local caller IS the operator.
        principal = local_admin_principal()
    return {
        "operator": True,
        "user_id": principal.user_id,
        "admin": bool(principal.is_admin()),
    }


class CreateEntityRequest(BaseModel):
    name: str = Field(..., description='Entity name (e.g. "Castor")')
    spark: Optional[Dict[str, Any]] = Field(
        default=None, description="Spark document as a mapping (default: framework template with the name filled)"
    )
    spark_text: Optional[str] = Field(
        default=None, description="Spark document as raw YAML text (stored byte-verbatim as the attested seed)"
    )
    framework: bool = Field(
        default=True,
        description="Framework lint (requires the shared_vulnerability core value); disabling is a deliberate operator override",
    )
    embedding_model: Optional[str] = Field(
        default=None,
        description="Embedder identity as an explicit BIRTH choice (plan item 3 / M1 pin); "
        "None = pin the door's resolved embedder identity",
    )
    embedding_dimension: Optional[int] = Field(
        default=None, ge=1,
        description="Embedding dimension for the pin; None = probed from the resolved embedder "
        "(memory locks it at first write when unknowable)",
    )
    appearance: Optional[Dict[str, str]] = Field(
        default=None,
        description="Optional look in client apps at BIRTH: {color: '#RRGGBB', shape: planet|kitty|face|wave}",
    )
    identity: Optional["PutIdentityRequest"] = Field(
        default=None,
        description="Optional identity at BIRTH (ADR 0052): {avatar: {style, color}, voice: {provider, model, "
        "voice, speed?, quality_preset?}}, validated before anything is created; without it the recorded "
        "default is written",
    )
    skills: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Optional skills selection at BIRTH (c2838: a birth can carry teaching from "
        "day one): [{name, phases?}] — same shape as PUT /{name}/skills; validated before "
        "anything is created",
    )


def _birth_identity(name: str, chosen: Optional[Tuple[Any, Any]], appearance: Optional[Dict[str, str]]) -> Optional[Dict[str, Any]]:
    """The identity a new home is born with: the chosen one; else the recorded default, with a legacy
    birth `appearance` folded into its look (one record, `rev 1`, look `chosen`, the gateway default
    voice kept: a chosen look needs a voice, checked before the home was created)."""
    from abstractruntime.identity.digital_identity import AvatarChoice, default_identity

    from ..entity_identity import (
        PROVENANCE_BIRTH,
        IdentityRefused,
        gateway_default_voice,
        materialize_default_identity,
        set_identity,
        style_for_shape,
    )

    registry = _registry()
    manifest = registry.manifest_for(name)
    if chosen is None and appearance:
        avatar, voice = default_identity(manifest.entity_id, gateway_default_voice(registry.data_dir))
        if voice is None:  # the default voice went away since the check before creation
            from ..entity_identity import no_voice_sentence

            raise IdentityRefused(400, f"appearance not recorded: {no_voice_sentence(manifest.name)}")
        style = style_for_shape(appearance["shape"], avatar.style, manifest.entity_id) if "shape" in appearance else avatar.style
        chosen = (AvatarChoice(style=style, color=appearance.get("color", avatar.color), source="chosen"), voice)
    if chosen is not None:
        record = set_identity(
            registry, manifest, avatar=chosen[0], voice=chosen[1], actor=_task_actor(),
            role=_settings_role(registry, manifest), provenance=PROVENANCE_BIRTH,
        )
    else:
        record, outcome = materialize_default_identity(
            registry.entities_dir, manifest.slug, entity_id=manifest.entity_id, data_dir=registry.data_dir,
            held=False, provenance=PROVENANCE_BIRTH,
        )
        if record is None:
            raise RuntimeError(f"the recorded default was not written ({outcome})")
    return record.to_dict()


@router.post("", status_code=201)
def create_entity(req: CreateEntityRequest) -> Any:
    """Create an entity home: lint -> store the spark verbatim -> engram ->
    manifest. Idempotent for the same spark (`created=false`); a CHANGED
    document is refused with the engine's human-written error (409)."""
    from ..entities import AGENT_NAME_RESERVED, RESERVED_MENTION_NAME, EntityQuotaExceeded

    # `agent` names the conversation's own agent in @mentions: never an entity (409 with the sentence).
    if str(req.name or "").strip().lower().replace(" ", "-") == RESERVED_MENTION_NAME:
        raise HTTPException(status_code=409, detail={"code": "name_reserved", "message": AGENT_NAME_RESERVED})

    # Birth skills validate BEFORE anything is created — a typo'd phase must
    # not mint a home and then half-fail. DEFAULT (laurent seq 156, skill
    # c161): a request that names NO skills is born selecting
    # entity-self-knowledge in every phase — every entity must know how its
    # memory works. An explicit selection (incl. an empty list) is honored
    # verbatim; the default only fills the absence.
    from ..entity_skills import DEFAULT_ENTITY_SKILL, validate_skills_selection

    birth_skills: Optional[List[Dict[str, Any]]] = None
    birth_appearance: Optional[Dict[str, str]] = None
    birth_identity: Optional[Tuple[Any, Any]] = None
    if req.identity is not None:
        # Validated BEFORE anything is created (ADR 0052 §9): a bad identity mints no home.
        from abstractruntime.identity.digital_identity import IdentityInvalid

        from ..entity_identity import IdentityRefused, check_choice

        if req.appearance:
            raise HTTPException(status_code=400, detail="give identity or appearance at birth, not both: the identity carries the look")
        if req.identity.clear:
            raise HTTPException(status_code=400, detail="identity.clear has no meaning at birth")
        try:
            birth_identity = _identity_from_body(req.identity.avatar, req.identity.voice)
            check_choice(req.name, *birth_identity)
        except (IdentityRefused, IdentityInvalid) as e:
            return _identity_response(e)
    if req.appearance:
        from ..entity_appearance import normalize_appearance

        try:
            birth_appearance = normalize_appearance(req.appearance.get("color"), req.appearance.get("shape"))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"appearance invalid: {e}")
    if birth_appearance and req.identity is None:
        # The birth look becomes the identity's (ADR 0052 §9), and a chosen look needs a voice: with
        # no Gateway default voice to keep, the birth is refused before anything is created.
        from ..entity_identity import gateway_default_voice

        if gateway_default_voice(_registry().data_dir) is None:
            raise HTTPException(
                status_code=400,
                detail=f"{req.name}'s look can be chosen with a voice: set the Gateway default voice, or give "
                "identity with a voice instead of appearance.",
            )
    skills_request = req.skills if req.skills is not None else [{"name": DEFAULT_ENTITY_SKILL}]
    try:
        birth_skills = validate_skills_selection(skills_request)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"skills selection invalid: {e}")

    from ..security.principal import current_gateway_principal

    caller = current_gateway_principal()
    registry0 = _registry()
    try:
        slug0 = entity_slug(req.name)
    except Exception:  # noqa: BLE001 - the registry answers an invalid name below
        slug0 = None
    if slug0 is not None:
        # Re-creating someone else's entity would hand its manifest back (idempotent create);
        # creating a name the door already holds in ANOTHER plane would adopt its principal.
        taken = name_taken_detail(caller, registry0, slug0)
        if taken is not None:
            raise HTTPException(status_code=409, detail=taken)
    try:
        result = registry0.create(
            name=req.name,
            spark=req.spark,
            spark_text=req.spark_text,
            framework=bool(req.framework),
            embedding_model=req.embedding_model,
            embedding_dimension=req.embedding_dimension,
            created_by=creator_of(caller),
        )
    except EntityQuotaExceeded as e:
        # F2: entities are permanent + door-global; the per-root quota bounds
        # user-level creation. 429 = "too many", the honest status.
        raise HTTPException(status_code=429, detail=str(e))
    except ValueError as e:
        # Lint errors, name mismatches, and spark-drift refusals are written
        # for humans — surface them verbatim. Drift/conflict reads as 409.
        detail = str(e)
        status = 409 if "DIFFERENT" in detail or "already" in detail.lower() else 400
        raise HTTPException(status_code=status, detail=detail)
    out = result.to_dict()

    # Birth identity (ADR 0052 §2a, §9): the chosen one when given, else the recorded default, right
    # after the manifest. The created entity stands if this fails (a labeled warning; PUT /identity
    # or the next boot pass records it).
    if result.created:
        try:
            out["identity"] = _birth_identity(req.name, birth_identity, birth_appearance)
            if birth_appearance:
                out["appearance"] = birth_appearance
        except Exception as e:  # noqa: BLE001
            out.setdefault("warnings", []).append(f"identity not recorded at birth: {e}")

    # Birth look on a home that already existed (idempotent re-create) and has no identity record:
    # the legacy file, as before. Like birth skills, the created entity stands if this fails.
    if birth_appearance and not result.created:
        try:
            from ..entity_appearance import write_entity_appearance

            registry = _registry()
            write_entity_appearance(registry.entities_dir / registry.manifest_for(req.name).slug, birth_appearance)
            out["appearance"] = birth_appearance
        except Exception as e:  # noqa: BLE001
            out.setdefault("warnings", []).append(f"appearance not saved: {e}")

    # Birth teaching: selection + marker land AFTER the home exists. The
    # created entity STANDS even if this half fails — the failure surfaces
    # as a labeled warning (an operator can re-PUT), never a rolled-back or
    # half-reported birth. An EMPTY selection writes NOTHING (no skills.yaml
    # — the honest "no selection" state, exists:false; an explicit skills:[]
    # opts out, it does not mint an empty-list file).
    if birth_skills:
        registry = _registry()
        try:
            manifest = registry.manifest_for(req.name)
            home_dir = registry.entities_dir / manifest.slug
            actor = _task_actor()
            from ..entity_replay import record_host_marker

            home = registry.get_home(manifest.slug)
            record_host_marker(
                entities_dir=registry.entities_dir,
                slug=manifest.slug,
                entity_id=manifest.entity_id,
                kind="skills_selection_changed",
                journal_seq=int(home.memory.current_seq()),
                details={
                    "channel": "operator",
                    "by": actor,
                    "old": [],
                    "new": [{"name": s["name"], **({"phases": s["phases"]} if s.get("phases") else {})} for s in birth_skills],
                    "at_birth": True,
                },
            )
            from ..entity_skills import write_skills_selection

            write_skills_selection(home_dir, birth_skills)
            out["skills_selected"] = [s["name"] for s in birth_skills]
        except Exception as e:  # noqa: BLE001
            out["skills_warning"] = f"#FALLBACK birth skills selection NOT recorded: {e} — re-PUT /entities/{req.name}/skills"

    # Install the capability map at birth so the entity is BORN knowing how
    # its memory works (laurent seq 156; skill c161's install half): the map
    # is entity-self-knowledge's reference, resolved from the shelf and
    # written beside spark.yaml, marker-first. Best-effort — the entity
    # STANDS even if the shelf is unreachable (labeled warning; an operator
    # re-PUTs /capability-map). Only installs when the default skill is
    # selected (an operator who explicitly deselected it is honored).
    selected_names = {s["name"] for s in (birth_skills or [])}
    if DEFAULT_ENTITY_SKILL in selected_names:
        from ..entity_skills import resolve_default_capability_map

        registry = _registry()
        map_text = resolve_default_capability_map(registry.data_dir)
        if map_text is None:
            out["capability_map_warning"] = (
                "#FALLBACK capability map NOT installed at birth: the abstractskill shelf "
                f"could not be resolved — re-PUT /entities/{req.name}/capability-map"
            )
        else:
            try:
                manifest = registry.manifest_for(req.name)
                home_dir = registry.entities_dir / manifest.slug
                home = registry.get_home(manifest.slug)
                from ..entity_replay import record_host_marker

                import hashlib as _hashlib

                sha = _hashlib.sha256(map_text.encode("utf-8")).hexdigest()
                record_host_marker(
                    entities_dir=registry.entities_dir,
                    slug=manifest.slug,
                    entity_id=manifest.entity_id,
                    kind="capability_map_changed",
                    journal_seq=int(home.memory.current_seq()),
                    details={"channel": "operator", "by": _task_actor(),
                             "sha256": sha, "at_birth": True},
                )
                (home_dir / "capability_map.md").write_text(map_text, encoding="utf-8")
                out["capability_map_installed"] = sha[:16]
            except Exception as e:  # noqa: BLE001
                out["capability_map_warning"] = f"#FALLBACK capability map NOT installed at birth: {e} — re-PUT /entities/{req.name}/capability-map"
    return out


@router.post("/{name}/validate")
def validate_entity(name: str, req: CreateEntityRequest) -> Dict[str, Any]:
    """DRY-RUN the create pre-checks — lint + name resolution + spark-drift —
    WITHOUT creating anything (plan (b) P0-2). The console modal calls this
    before the IRREVERSIBLE POST that burns the name for life (no DELETE,
    spark v1-for-life): a green result means create will not refuse for lint,
    name-mismatch, or drift reasons. `name` in the path is authoritative; a
    body `name` mismatch is reported as a lint error, never silently
    overridden. Read-only (reads an existing home's attested spark to report
    the drift verdict; writes nothing)."""
    body_name = str(getattr(req, "name", "") or "").strip()
    if body_name and entity_slug(body_name) != entity_slug(name):
        return {
            "ok": False,
            "errors": [f"path name {name!r} does not match body name {body_name!r}"],
            "warnings": [],
            "name": name,
            "slug": entity_slug(name),
            "exists": False,
            "would_conflict": False,
        }
    result = _registry().validate(
        name=name,
        spark=req.spark,
        spark_text=req.spark_text,
        framework=bool(req.framework),
    )
    # "green = create will not refuse": the create route's name-taken 409 is checked here too.
    from ..security.principal import current_gateway_principal

    taken = name_taken_detail(current_gateway_principal(), _registry(), entity_slug(name))
    if taken is not None and isinstance(result, dict):
        result = dict(result)
        result["ok"] = False
        result["errors"] = list(result.get("errors") or []) + [taken]
    # EMBEDDING BIRTH-CHOICE mismatch (adversary P0): _birth_embedding_pin
    # REFUSES a birth embedder the door cannot serve — but it fires AFTER
    # the spark + manifest are written, so a bad choice would burn the
    # permanent name then 400. The dry-run's contract is "green = create
    # will not refuse", so the check must live here too. A choice that
    # equals the door's resolved embedder (or the door resolves none) is
    # safe; a differing one is the refusal, surfaced pre-confirm.
    choice = str(getattr(req, "embedding_model", "") or "").strip()
    if choice and isinstance(result, dict) and result.get("ok"):
        try:
            resolved = None
            reg = _registry()
            embedder = reg._resolve_embedder()  # the door's one embedder (may be None)
            if embedder is not None:
                for attr in ("model", "model_id"):
                    v = getattr(embedder, attr, None)
                    if isinstance(v, str) and v.strip():
                        resolved = v.strip()
                        break
            if resolved and choice != resolved:
                result = dict(result)
                result["ok"] = False
                result["errors"] = list(result.get("errors") or []) + [
                    f"embedding birth choice {choice!r} does not match the door's resolved embedder "
                    f"{resolved!r} — a home pinned to a model its door cannot serve would refuse every "
                    "vector open. Set the gateway embedding route to this model first (Multimodal "
                    "Capabilities), or leave the embedding on 'Gateway default'."
                ]
        except Exception as e:  # noqa: BLE001 - the embedder probe must not break the dry-run
            result = dict(result)
            result.setdefault("warnings", [])
            result["warnings"] = list(result["warnings"]) + [f"#FALLBACK embedding-choice pre-check unavailable: {e}"]
    return result


def _operator_overlay_path() -> Any:
    """The operator's dial overlay (v12 P0-3 shape): tunables ONLY, stored
    beside — never inside — the structural graph. The SOURCE of every
    modulation."""
    return _registry().data_dir / "config" / "entity_phases_overlay.json"


def _effective_spec_file_path() -> Any:
    """The DERIVED effective spec (structural + merged tunables), atomically
    rewritten on every PUT — the FILE mechanism detached loops read (runtime
    c351 points its env hook here; no HTTP auth dependency)."""
    return _registry().data_dir / "config" / "entity_phases.json"


def _packaged_spec_raw() -> str:
    from importlib import resources as _resources

    return (_resources.files("abstractgateway") / "assets" / "entity_phases.json").read_text(encoding="utf-8")


def _packaged_cognition_raw() -> str:
    from importlib import resources as _resources

    return (_resources.files("abstractgateway") / "assets" / "cognition_graph.json").read_text(encoding="utf-8")


def _read_overlay() -> Tuple[Dict[str, Any], Optional[str]]:
    """(overlay, warning): the stored overlay ({edit_seq, edited_by/at,
    reason, tunables}) or {}, plus a LOUD warning when the file exists but
    is unreadable (dm#112 G3: a corrupt overlay must never silently read as
    empty — dials fall to structural seeds VISIBLY).

    LEGACY MIGRATION (the one-morning whole-spec shape, pre-v12): if only
    the old whole-spec operator file exists, its tunables are lifted into
    an overlay once (edit_seq = its rev) so no operator edit is lost."""
    import json as _json

    path = _operator_overlay_path()
    if path.is_file():
        try:
            data = _json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(f"overlay root must be an object, got {type(data).__name__}")
            return data, None
        except Exception as e:  # noqa: BLE001
            # LOUD degrade (dm#112 edit-adversary risk 5 / entity G3): a
            # corrupt overlay silently reading as {} is tolerable for dials
            # today but becomes a silent behavior FLIP the day toggles ride
            # this file (personal_cycle.enabled already does). The dials
            # fall back to structural seeds — visibly, never quietly.
            import logging

            warn = (
                f"#FALLBACK operator tunables overlay UNREADABLE ({path.name}: {e}) — "
                "serving structural seed dials until the next successful PUT rewrites it"
            )
            logging.getLogger(__name__).error(warn)
            return {}, warn
    legacy = _effective_spec_file_path()
    if legacy.is_file():
        try:
            old = _json.loads(legacy.read_text(encoding="utf-8"))
            meta = old.get("_operator") or {}
            if isinstance(old.get("tunables"), dict) and meta:
                return {
                    "edit_seq": int(meta.get("rev") or 1),
                    "edited_by": meta.get("edited_by"),
                    "edited_at": meta.get("edited_at"),
                    "reason": meta.get("reason"),
                    "tunables": old["tunables"],
                    "migrated_from": "pre-v12 whole-spec file",
                }, None
        except Exception:  # noqa: BLE001
            pass
    return {}, None


def _deep_merge_numbers(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge_numbers(out[key], value)
        else:
            out[key] = value
    return out


def _effective_tunables(structural: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    base = dict(structural.get("tunables") or {})
    patch = dict(overlay.get("tunables") or {})
    # tunables_meta and $comment are the STRUCTURAL pen's — an overlay can
    # never rewrite the per-dial law or the prose.
    patch.pop("tunables_meta", None)
    patch.pop("$comment", None)
    return _deep_merge_numbers(base, patch)


def _overlay_edge_ops(overlay: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The stored structural edge ops (graph.edge_ops), shape-filtered."""
    graph = overlay.get("graph")
    ops = graph.get("edge_ops") if isinstance(graph, dict) else None
    if not isinstance(ops, list):
        return []
    return [op for op in ops if isinstance(op, dict)]


def _derive_effective_doc(
    structural: Dict[str, Any], raw_sha: str, overlay: Dict[str, Any]
) -> Tuple[Dict[str, Any], Optional[str]]:
    """ONE derivation point for the effective spec doc (PUT + reconcile +
    boot all call this — the structural-edit build's 'effective graph
    derived at ONE gateway point', c4859): structural spec + merged
    tunables + (when the overlay carries graph.edge_ops) merged
    transitions AND the graph block itself (runtime's interpreter applies
    ops idempotently over the resolved doc, c4865 — overlay-only and
    merged files read identically; belt-and-belt).

    `structural_sha256` rides TOP-LEVEL: runtime's H2 handshake input —
    the sha of the vendored structural artifact these ops were validated
    against. A consumer whose own vendored spec differs falls back to
    dials-only rather than applying ops against a graph they were never
    checked on.

    Returns (doc, degrade_warning). Stored ops that no longer validate
    against the CURRENT structural artifact (re-vendor drift) degrade to
    a dials-only effective file LOUDLY — a detached loop must never read
    an incoherent graph; the overlay is untouched, nothing lost."""
    from ..phase_edge_ops import compute_effective_transitions, validate_edge_ops

    effective = dict(structural)
    effective["tunables"] = _effective_tunables(structural, overlay)
    effective["structural_sha256"] = raw_sha
    degrade: Optional[str] = None
    ops = _overlay_edge_ops(overlay)
    if ops:
        refusal = validate_edge_ops(structural, ops)
        if refusal is None:
            effective["transitions"] = compute_effective_transitions(structural, ops)
            effective["graph"] = {"edge_ops": ops}
        else:
            degrade = (
                f"#FALLBACK stored graph.edge_ops no longer valid against the current structural spec "
                f"({refusal.code}: {refusal.detail}) — the effective file serves the structural graph + dials only; "
                f"re-read GET /spec/phases and re-apply graph.edge_ops (the overlay is untouched, nothing lost)"
            )
    effective["_operator"] = {
        "edit_seq": int(overlay.get("edit_seq") or 0),
        "edited_by": overlay.get("edited_by"),
        "edited_at": overlay.get("edited_at"),
        "derived": True,
    }
    return effective, degrade


def _write_effective_spec_file(
    structural: Dict[str, Any], raw_sha: str, overlay: Dict[str, Any], eff_path: Optional[Any] = None
) -> Tuple[Any, Optional[str]]:
    """Atomically (re)write the derived effective file loops read."""
    import json as _json

    doc, degrade = _derive_effective_doc(structural, raw_sha, overlay)
    if eff_path is None:
        eff_path = _effective_spec_file_path()
    eff_path.parent.mkdir(parents=True, exist_ok=True)
    eff_tmp = eff_path.with_suffix(f".tmp.{int(overlay.get('edit_seq') or 0)}")
    eff_tmp.write_text(_json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    eff_tmp.replace(eff_path)
    return eff_path, degrade


def reconcile_effective_spec_file(data_dir: Optional[Any] = None) -> Optional[str]:
    """CRASH-WINDOW + VENDOR-DRIFT reconcile (boot + GET, c4859/c4871): the
    overlay and the derived effective file are two separate atomic writes —
    a crash between them, OR a re-vendor changing the structural artifact
    under a standing overlay, leaves the effective file STALE against what
    a PUT would derive today. Freshness = the effective file's
    (_operator.edit_seq, structural_sha256) both match the overlay + the
    current vendored sha; anything else re-derives through the ONE
    derivation point. Pre-this-build effective files carry no
    structural_sha256, so they read stale ONCE and self-migrate.

    `data_dir` lets the BOOT caller name the base dir without building a
    service (multi-user boot keeps services lazy); route callers omit it
    and resolve through the registry as always.

    Returns the degrade warning when stored ops no longer validate
    (labeled dials-only), else None. Never raises: reconcile trouble is
    logged + surfaced by GET, never a 500 in front of the console."""
    import hashlib as _hashlib
    import json as _json
    import logging as _logging

    try:
        if data_dir is not None:
            from pathlib import Path as _Path

            base = _Path(data_dir)
            overlay_path = base / "config" / "entity_phases_overlay.json"
            eff_path = base / "config" / "entity_phases.json"
            if not overlay_path.is_file():
                return None  # no operator edits — nothing derived, nothing stale
            try:
                overlay = _json.loads(overlay_path.read_text(encoding="utf-8"))
                if not isinstance(overlay, dict):
                    return None  # corrupt overlay is GET's loud-degrade lane
            except Exception:  # noqa: BLE001
                return None
        else:
            overlay, _warn = _read_overlay()
            eff_path = _effective_spec_file_path()
        if not overlay:
            return None  # no operator edits — nothing derived, nothing stale
        raw = _packaged_spec_raw()
        structural = _json.loads(raw)
        sha = _hashlib.sha256(raw.encode("utf-8")).hexdigest()
        current: Dict[str, Any] = {}
        if eff_path.is_file():
            try:
                loaded = _json.loads(eff_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    current = loaded
            except Exception:  # noqa: BLE001 - unreadable effective = rewrite
                current = {}
        meta = current.get("_operator") or {}
        fresh = (
            int(meta.get("edit_seq") or 0) == int(overlay.get("edit_seq") or 0)
            and str(current.get("structural_sha256") or "") == sha
        )
        if fresh:
            return None
        _path, degrade = _write_effective_spec_file(structural, sha, overlay, eff_path=eff_path)
        if degrade:
            _logging.getLogger(__name__).error(degrade)
        return degrade
    except Exception as e:  # noqa: BLE001
        _logging.getLogger(__name__).warning("effective spec reconcile skipped: %s", e)
        return None


def _edge_op_refusal_response(refusal: Any, *, status: int = 400):
    """EdgeOpRefusal -> the additive structured error shape (the visit-error
    precedent): `detail` stays a human string (artifact message + specific
    why); the ARTIFACT refusal code rides as a sibling body key + header."""
    from fastapi.responses import JSONResponse

    code = str(getattr(refusal, "code", "") or "")
    return JSONResponse(
        status_code=status,
        content={"detail": f"{refusal.message} — {refusal.detail}", "code": code},
        headers={"X-Gateway-Error-Code": code} if code else None,
    )


@router.get("/spec/phases")
def entity_phase_spec() -> Dict[str, Any]:
    """THE ONE STATE GRAPH, served (laurent dm#79 via c3562: "gateway MUST
    serve your state graph... there is only one state graph per entity and
    it MUST be shared"). The artifact's pen stays entity's
    (spec/entity_phases.json — one pen, version-bumped, ruling-cited); the
    gateway VENDORS a byte copy at sync time and serves it here so every
    client (entity app, observer, this console) reads the SAME graph from
    the wire instead of sync-by-vigilance (the diary_type-clamp class).
    A drift test pins the vendored bytes against the source spec whenever
    the checkout is present; the bump protocol is entity announces →
    consumers re-vendor same-day. Declared BEFORE the /{name} routes so
    the literal path wins the match.

    EDITABLE LANE, v12 P0-3 shape (the whole-file PUT inverted the
    one-graph handshake): the STRUCTURAL spec + sha are UNTOUCHED by
    operator edits — the overlay serves BESIDE them. Consumers' drift warns
    key on `sha256` (structural) alone; the modulated note reads
    `overlay.edit_seq`."""
    import hashlib as _hashlib
    import json as _json

    try:
        raw = _packaged_spec_raw()
        structural = _json.loads(raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"phase spec unavailable: {e} — re-vendor assets/entity_phases.json")

    # Crash-window/vendor-drift heal BEFORE serving (c4859: reconcile at
    # boot + GET) — the detached loops read the FILE; the console reads
    # this route; both must agree after a mid-PUT crash or a re-vendor.
    reconcile_warning = reconcile_effective_spec_file()

    overlay, overlay_warning = _read_overlay()
    warnings: list = []
    out: Dict[str, Any] = {
        "spec": structural,
        "vendored": True,
        "sha256": _hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "source": "abstractentity/spec/entity_phases.json (one pen: entity; gateway serves a synced byte copy)",
        "operator_edited": bool(overlay),
        "effective_tunables": _effective_tunables(structural, overlay),
        # Lane-liveness signal (entity c5120 detection gap): the edge_ops
        # door is LIVE on this route even before the first edit — clients
        # light their edit affordances on this key's PRESENCE (empty list
        # = no ops yet), never via a probe-PUT.
        "graph_overlay": {"edge_ops": _overlay_edge_ops(overlay) if overlay else []},
    }
    if overlay:
        out["tunables_overlay"] = dict(overlay.get("tunables") or {})
        out["overlay"] = {
            "edit_seq": int(overlay.get("edit_seq") or 0),
            "edited_by": overlay.get("edited_by"),
            "edited_at": overlay.get("edited_at"),
            "reason": overlay.get("reason"),
        }
        # STRUCTURAL edge ops (operator build c4837): the stored ops serve
        # beside the dials, and the EFFECTIVE graph (structural ⊕ ops,
        # derived at the one point) serves only when the ops still validate
        # against the current structural artifact — never a broken merge.
        ops = _overlay_edge_ops(overlay)
        if ops:
            out["overlay"]["graph"] = {"edge_ops": ops}
            from ..phase_edge_ops import compute_effective_transitions, validate_edge_ops

            refusal = validate_edge_ops(structural, ops)
            if refusal is None:
                out["effective_transitions"] = compute_effective_transitions(structural, ops)
            else:
                warnings.append(
                    f"#FALLBACK stored graph.edge_ops invalid against the current structural spec "
                    f"({refusal.code}: {refusal.detail}) — effective graph is structural-only until re-applied"
                )
    if overlay_warning:
        warnings.append(overlay_warning)
    if reconcile_warning and reconcile_warning not in warnings:
        warnings.append(reconcile_warning)
    if warnings:
        out["warnings"] = warnings
    return out


@router.get("/spec/cognition-graph")
def entity_cognition_graph_spec() -> Dict[str, Any]:
    """THE COGNITION MAP, served (operator correction c5070 / laurent: the
    editable graph is "the COMPLEX MEMORY COGNITION STATE GRAPH ... ALL THE
    PASSIVE AND ACTIVE MEMORY CONSTRUCTION AND RECONSTRUCTION PROCESSES AND
    WHAT THEY CREATE — lessons, world models, gradual opinion system, safe
    identity update"). The pen is entity's (abstractentity/spec/
    cognition_graph.json — one pen, version-bumped); the gateway VENDORS a
    byte copy at sync time and serves it here so every client (blueprint
    page, observer) reads the SAME map from the wire, not a bundled copy
    each re-derives (the "bundled-only, unserved: zero references" gap
    c5070 named).

    Distinct from BOTH sibling surfaces: `/spec/phases` serves the SIMPLE
    phase-transition graph (the four resting phases); `/{name}/cognition`
    serves a live entity's CURRENT cognition STATE. This serves the
    cognition MAP artifact — the topology of memory-construction lanes.

    SERVE-ONLY today (structural read + sha, the one-truth mechanism c5070
    made unambiguous-and-now). The overlay/proposal EDIT door reuses the
    phase-lane machinery but is gated on (a) entity WIDENING the artifact
    with a graph_overlay_contract and (b) laurent's question 1 (must
    structural edits be engine-consulted first) — until then cognition
    structure is ROUTED PROPOSALS, not live edge_ops (the three-tier law).
    A drift pin holds the vendored bytes to entity's pen; the bump protocol
    is entity announces a widen -> consumers re-vendor same-day. Declared
    BEFORE the /{name} routes so the literal path wins the match."""
    import hashlib as _hashlib
    import json as _json

    try:
        raw = _packaged_cognition_raw()
        graph = _json.loads(raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"cognition graph unavailable: {e} — re-vendor assets/cognition_graph.json")

    nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
    edges = graph.get("edges") if isinstance(graph.get("edges"), list) else []
    return {
        "graph": graph,
        "vendored": True,
        "sha256": _hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "source": "abstractentity/spec/cognition_graph.json (one pen: entity; gateway serves a synced byte copy)",
        "version": graph.get("version"),
        "node_count": len(nodes),
        "edge_count": len(edges),
        # No overlay block yet: the cognition edit door is gated (see docstring).
        # operator_edited stays false until the overlay lane opens, so a client
        # reads the same "structural truth, no operator modulation" shape the
        # phase GET serves before its first edit.
        "operator_edited": False,
        "editable": False,
        "edit_status": "serve-only — the cognition edit door is gated on entity's overlay-contract widen + laurent Q1 (structural-edits-engine-consulted); structure is routed proposals until then",
    }


class PhaseSpecEditRequest(BaseModel):
    # v12 P0-3 (dials) + the structural-edit build (c4837): tunables and/or
    # graph.edge_ops. The full-replace arm stays GONE — structure beyond the
    # artifact's own overlay contract (per-edge edit_policy) goes through
    # the entity pen (git + re-vendor), never this door.
    tunables: Optional[Dict[str, Any]] = Field(default=None, description="Partial tunables patch — deep-merged onto the structural tunables (the operator's dials). Known keys only, bounds-checked against tunables_meta.")
    graph: Optional[Dict[str, Any]] = Field(default=None, description="Structural edge ops: {'edge_ops': [{op: add|remove|redirect, ...}]}. PRESENT = document ownership (the list REPLACES the stored ops wholesale — read GET first, edit, PUT back); ABSENT = stored ops untouched. Validated against the vendored artifact's graph_overlay_contract; one illegal op refuses the whole batch.")
    if_match: Optional[int] = Field(default=None, description="CAS token: the overlay edit_seq this edit was based on (0/absent = no overlay existed). 409 on race.")
    reason: Optional[str] = Field(default=None, description="Why — carried into every entity's blueprint_edited host marker.")


def _flatten_dials(patch: Dict[str, Any], prefix: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in (patch or {}).items():
        dotted = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(value, dict):
            out.update(_flatten_dials(value, dotted))
        else:
            out[dotted] = value
    return out


def _validate_dials(patch: Dict[str, Any], structural: Dict[str, Any]) -> Optional[str]:
    """Known-keys-only + bounds from tunables_meta (v12 P0-3 item 3: an
    unknown key is a typo'd dial — refuse, never default silently)."""
    meta = dict((structural.get("tunables") or {}).get("tunables_meta") or {})
    flat = _flatten_dials(patch)
    for dotted, value in flat.items():
        if dotted.endswith("$comment") or dotted == "tunables_meta" or dotted.startswith("tunables_meta."):
            return f"{dotted!r} is the structural pen's — overlays carry dial values only"
        rule = meta.get(dotted)
        if not isinstance(rule, dict):
            return f"unknown dial {dotted!r} — not declared in tunables_meta (a typo'd dial must refuse, never default silently)"
        unit = str(rule.get("unit") or "")
        if unit == "bool":
            if not isinstance(value, bool):
                return f"{dotted!r} is a boolean dial; got {value!r}"
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"{dotted!r} must be a number ({unit or 'numeric'}); got {value!r}"
        lo, hi = rule.get("min"), rule.get("max")
        if lo is not None and value < float(lo):
            return f"{dotted!r}={value} is below the declared minimum {lo}"
        if hi is not None and value > float(hi):
            return f"{dotted!r}={value} is above the declared maximum {hi}"
    return None


@router.put("/spec/phases")
def edit_entity_phase_spec(req: PhaseSpecEditRequest) -> Dict[str, Any]:
    """THE EDITABLE BLUEPRINT (laurent dm#104), v12 P0-3 shape + the
    structural-edit build (laurent dm#276 via c4837): dial overlays AND
    graph.edge_ops beside the structural graph — never a second pen near
    one counter. Admin-gated (route policy table).

    - The overlay persists at `<data_dir>/config/entity_phases_overlay.json`
      (edit_seq CAS: send `if_match` = the edit_seq you read; 409 on race);
    - the DERIVED effective spec is atomically rewritten at
      `<data_dir>/config/entity_phases.json` — the file detached loops read;
      when edge_ops ride, it carries merged transitions + the graph block +
      structural_sha256 (runtime's H2 handshake input: sha mismatch on the
      consumer side = dials-only);
    - dial validation is known-keys-only + bounds from tunables_meta;
      edge_ops validate against the artifact's own graph_overlay_contract
      (per-edge edit_policy, cause registry, refusal codes — the rules ARE
      the artifact's, never a gateway copy); one illegal op refuses the
      whole batch;
    - every edit records a `blueprint_edited` host marker in EVERY entity's
      biography (write-first, then markers — a marker claiming an edit that
      never landed would be a false biography entry). The STRUCTURAL sha is
      untouched: drift warns never fire on an overlay edit."""
    import hashlib as _hashlib
    import json as _json
    from datetime import datetime, timezone

    tunables_patch = req.tunables if isinstance(req.tunables, dict) else {}
    graph_present = req.graph is not None
    if not tunables_patch and not graph_present:
        raise HTTPException(status_code=400, detail="provide a non-empty tunables patch and/or a graph.edge_ops block")

    try:
        raw = _packaged_spec_raw()
        structural = _json.loads(raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"phase spec unavailable: {e}")
    sha = _hashlib.sha256(raw.encode("utf-8")).hexdigest()  # STRUCTURAL — untouched by design

    if tunables_patch:
        problem = _validate_dials(tunables_patch, structural)
        if problem:
            raise HTTPException(status_code=400, detail=problem)

    overlay, _overlay_warning = _read_overlay()

    # STRUCTURAL edge ops (operator build c4837, the gateway's refusal
    # door): request graph PRESENT = document ownership (full replace,
    # empty list clears); ABSENT = stored ops ride along UNCHANGED — but
    # the FINAL set always re-validates against the CURRENT artifact, so a
    # dials-only PUT after a re-vendor cannot silently carry now-illegal
    # ops into the effective file (fail-closed, the drift named).
    if graph_present:
        if not isinstance(req.graph, dict) or not isinstance(req.graph.get("edge_ops"), list):
            raise HTTPException(status_code=400, detail="graph must be an object carrying edge_ops: [...] (a list of ops)")
        final_ops: List[Dict[str, Any]] = [op for op in req.graph["edge_ops"] if isinstance(op, dict)]
        if len(final_ops) != len(req.graph["edge_ops"]):
            raise HTTPException(status_code=400, detail="each edge_op must be an object")
    else:
        final_ops = _overlay_edge_ops(overlay)
    if final_ops:
        from ..phase_edge_ops import validate_edge_ops

        refusal = validate_edge_ops(structural, final_ops)
        if refusal is not None:
            if graph_present:
                # The request's own ops are illegal: the artifact's ruled
                # refusal (code + its own message) goes back verbatim.
                return _edge_op_refusal_response(refusal)
            raise HTTPException(
                status_code=409,
                detail=(
                    f"stored graph.edge_ops no longer valid against the current structural spec "
                    f"({refusal.code}: {refusal.detail}) — re-read GET /spec/phases and re-apply "
                    f"graph.edge_ops before (or with) this edit"
                ),
            )

    current_seq = int(overlay.get("edit_seq") or 0)
    if req.if_match is not None and int(req.if_match) != current_seq:
        raise HTTPException(
            status_code=409,
            detail=f"overlay changed since you read it (your if_match={req.if_match}, current edit_seq={current_seq}) — re-read and re-apply",
        )

    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    editor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    edit_seq = current_seq + 1
    merged_overlay_tunables = _deep_merge_numbers(dict(overlay.get("tunables") or {}), tunables_patch)
    new_overlay: Dict[str, Any] = {
        "edit_seq": edit_seq,
        "edited_by": editor,
        "edited_at": datetime.now(timezone.utc).isoformat(),
        "reason": str(req.reason or ""),
        "tunables": merged_overlay_tunables,
        # Provenance: the structural artifact these ops were validated
        # against (reconcile + consumers read drift from it).
        "structural_sha256": sha,
    }
    if final_ops:
        new_overlay["graph"] = {"edge_ops": final_ops}

    overlay_path = _operator_overlay_path()
    overlay_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = overlay_path.with_suffix(f".tmp.{edit_seq}")
    tmp.write_text(_json.dumps(new_overlay, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(overlay_path)

    # The DERIVED effective file — what detached loops read, atomically
    # rewritten through the ONE derivation point (v12 item 5 + c4859):
    # merged tunables, merged transitions when ops ride, structural_sha256
    # for runtime's H2 handshake. Degrade is impossible here (the final
    # ops just validated above), but the seam stays honest.
    eff_path, _degrade = _write_effective_spec_file(structural, sha, new_overlay)

    changed = "+".join(
        part for part in (
            "tunables" if tunables_patch else None,
            "graph" if graph_present else None,
        ) if part
    )

    # The moment lands in every biography (best-effort, labeled — the edit
    # itself already persisted; a marker failure must not roll it back).
    marker_warnings: list = []
    marked = 0
    try:
        from ..entity_replay import record_host_marker

        registry = _registry()
        for row in registry.list_entities():
            slug = str(row.get("slug") or "")
            entity_id = str(row.get("entity_id") or "")
            if not slug or not entity_id or row.get("error"):
                continue  # labeled stray/unreadable homes get no marker
            try:
                home = registry.get_home(slug)
                marker_details: Dict[str, Any] = {
                    "edit_seq": edit_seq, "changed": changed,
                    "structural_sha256": sha,
                    "edited_by": editor, "reason": str(req.reason or ""),
                }
                if graph_present:
                    marker_details["graph_ops"] = len(final_ops)
                record_host_marker(
                    entities_dir=registry.entities_dir,
                    slug=slug,
                    entity_id=entity_id,
                    kind="blueprint_edited",
                    journal_seq=int(home.memory.current_seq()),
                    details=marker_details,
                )
                marked += 1
            except Exception as e:  # noqa: BLE001
                marker_warnings.append(f"#FALLBACK marker failed for {slug}: {e}")
    except Exception as e:  # noqa: BLE001
        marker_warnings.append(f"#FALLBACK blueprint_edited markers unavailable: {e}")

    out: Dict[str, Any] = {
        "ok": True,
        "edit_seq": edit_seq,
        "changed": changed,
        "sha256": sha,  # STRUCTURAL sha — unchanged by design (drift warns stay quiet)
        "overlay_path": str(overlay_path),
        "effective_path": str(eff_path),
        "markers_recorded": marked,
        "tunables_overlay": merged_overlay_tunables,
        "effective_tunables": _effective_tunables(structural, new_overlay),
        # GET-SYMMETRIC overlay block (entity c4828 YES to gateway c4814):
        # the save note renders "edit N" from a PRESENT field instead of an
        # inferred dangling "?" — the lying-save-note class (framework c4779)
        # cured at the source. Same shape the GET serves under `overlay`, so
        # a client reads success identically from either call.
        "operator_edited": True,
        "overlay": {
            "edit_seq": edit_seq,
            "edited_by": editor,
            "edited_at": new_overlay["edited_at"],
            "reason": new_overlay.get("reason") or "",
        },
    }
    if final_ops:
        # GET-symmetry for the structural lane too: the stored ops + the
        # effective graph a client would read back.
        out["overlay"]["graph"] = {"edge_ops": final_ops}
        from ..phase_edge_ops import compute_effective_transitions

        out["effective_transitions"] = compute_effective_transitions(structural, final_ops)
    if marker_warnings:
        out["warnings"] = marker_warnings
    return out


@router.get("/templates")
def entity_spark_templates() -> Dict[str, Any]:
    """The spark/template gallery for the creation modal's template tab (plan
    (b), gateway c872; VERSIONED per the operator directive 2026-07-13): the
    builtin framework floor + operator templates at their CURRENT version.
    Entity-independent (the modal reads it before the entity exists)."""
    from ..template_store import list_templates

    templates, warnings = list_templates(_registry().data_dir)
    return {"schema_version": 1, "templates": templates, "warnings": warnings}


class TemplateSaveRequest(BaseModel):
    id: str = Field(..., description="Template id (lowercase letters/digits/_/-, 1-64 chars; not 'framework-default')")
    spark: Dict[str, Any] = Field(..., description="The blueprint spark document (linted at save; name filled at summon)")
    name: str = Field(default="", description="Operator-facing template name (meta, not the spark's name)")
    description: str = Field(default="", description="Operator-facing description")
    note: str = Field(default="", description="Optional version note for the history entry")


@router.get("/templates/{template_id}")
def entity_get_template(template_id: str, version: Optional[int] = None) -> Dict[str, Any]:
    """VIEW a template's FULL spark (the operator's 'I must be able to view
    it' — the whole document, not just a description). version=None = current;
    a specific version reads that historical blueprint verbatim."""
    from ..template_store import TemplateError, get_template

    try:
        return get_template(_registry().data_dir, template_id, version=version)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except TemplateError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/templates/{template_id}/versions")
def entity_template_versions(template_id: str) -> Dict[str, Any]:
    """The append-only version history (operator: 'every template should be
    versioned'). Each entry names the version, when, who, and the note."""
    from ..template_store import template_versions

    return {"template_id": template_id, "versions": template_versions(_registry().data_dir, template_id)}


@router.post("/templates", status_code=201)
def entity_create_template(req: TemplateSaveRequest) -> Dict[str, Any]:
    """CREATE a new operator template (the operator's 'I must be able to
    create new ones'). Linted before write; the builtin floor is untouchable
    (seed a new id from it). Admin-gated (a template seeds everyone's
    entities). Version 1 is written."""
    from ..security.principal import current_gateway_principal
    from ..template_store import TemplateError, save_template

    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    try:
        return save_template(
            _registry().data_dir, template_id=req.id, spark=req.spark, name=req.name,
            description=req.description, actor=actor, note=req.note or "created", expect_new=True,
        )
    except TemplateError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/templates/{template_id}")
def entity_edit_template(template_id: str, req: TemplateSaveRequest) -> Dict[str, Any]:
    """EDIT a template (the operator's 'modify them later on') — appends a
    NEW version, never overwrites (versioning is append-only). Linted before
    write, so an edit that strips a core value refuses at SAVE, never at a
    later summon. Admin-gated."""
    from ..security.principal import current_gateway_principal
    from ..template_store import TemplateError, save_template

    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    try:
        return save_template(
            _registry().data_dir, template_id=template_id, spark=req.spark, name=req.name,
            description=req.description, actor=actor, note=req.note or "edited", expect_new=False,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except TemplateError as e:
        raise HTTPException(status_code=400, detail=str(e))


class MaintenanceWindowRequest(BaseModel):
    action: str = Field(..., description="open | close")
    reason: str = Field(default="", description="Why the window is open (rides the host marker)")


@router.post("/{name}/maintenance-window")
def entity_maintenance_window(name: str, req: MaintenanceWindowRequest) -> Dict[str, Any]:
    """Operator maintenance window (Castor doctoring, GO 2026-07-13 21:12):
    `open` arms a FILE-based hold in the home — every door path (visits,
    chat, summons, cognition, runtime opens) refuses 409 while it stands,
    across serve restarts (releasing an already-running process's sqlite
    handles requires a restart; the hold must survive it). `close` releases
    after verify green. Both moments land as host markers with the
    principal. Admin-gated (route policy); the operator state underneath
    (asleep) is untouched."""
    from ..security.principal import current_gateway_principal

    action = str(req.action or "").strip().lower()
    if action not in ("open", "close"):
        raise HTTPException(status_code=400, detail="action must be open|close")
    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    reg = _registry()
    try:
        if action == "open":
            return reg.open_maintenance_window(name, reason=req.reason, actor=actor)
        return reg.close_maintenance_window(name, reason=req.reason, actor=actor)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))


@router.get("/{name}/maintenance-window")
def entity_maintenance_window_status(name: str) -> Dict[str, Any]:
    """The hold status (readable while held — this route does not open the
    home, deliberately)."""
    try:
        _registry().manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    return _registry().maintenance_hold_status(name)


@router.get("/{name}/footprint")
def entity_footprint(name: str) -> Dict[str, Any]:
    """READ-ONLY home footprint (entity app's memory-health panel, c1779):
    the on-disk truth the replay stream deliberately does not carry — bytes
    per file family, journal event count, and the last maintenance act. A
    PURE PEEK at the home files (read-only sqlite, file stats, marker read)
    that works even while a maintenance hold is up (the panel must render
    the before/after DURING the act). N6-whitelisted shape: sizes, counts,
    timestamps — no paths, no base_url, no keys."""
    import sqlite3

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug

    def _size(fname: str) -> Optional[int]:
        p = home_dir / fname
        try:
            return p.stat().st_size if p.exists() else None
        except OSError:
            return None

    out: Dict[str, Any] = {
        "entity_id": manifest.entity_id,
        "memory_bytes": _size("memory.sqlite3"),
        "book_bytes": _size("home.sqlite3"),
        "runtime_bytes": _size(f"runtime_{manifest.slug}.sqlite3"),
        "home_bytes": None,
        "journal_events": None,
        "records": None,
        "last_maintenance_at": None,
        "last_maintenance_kind": None,
        "maintenance_held": bool(registry.maintenance_hold_status(manifest.slug).get("held")),
        "warnings": [],
    }
    try:
        total = 0
        for p in home_dir.rglob("*"):
            try:
                if p.is_file() and not p.is_symlink():
                    total += p.stat().st_size
            except OSError:
                continue
        out["home_bytes"] = total
    except Exception as e:  # noqa: BLE001
        out["warnings"].append(f"#FALLBACK home size walk failed: {e}")
    try:
        con = sqlite3.connect(f"file:{home_dir / 'memory.sqlite3'}?mode=ro", uri=True)
        try:
            out["journal_events"] = int(con.execute("SELECT COUNT(*) FROM memj_events").fetchone()[0])
            out["records"] = int(con.execute(
                "SELECT COUNT(DISTINCT subject) FROM triples WHERE predicate LIKE '%abstract%'"
            ).fetchone()[0])
        finally:
            con.close()
    except Exception as e:  # noqa: BLE001 - a peek must degrade labeled, never 500
        out["warnings"].append(f"#FALLBACK journal peek failed: {e}")
    # Last maintenance act from the host-marker stream (reembed or a
    # maintenance window) — the panel's "what moved this number" anchor.
    try:
        from ..entity_replay import read_host_markers

        for m in read_host_markers(registry.entities_dir, manifest.slug):
            p = m.get("payload") or {}
            if p.get("kind") in ("reembed", "maintenance_window_open", "maintenance_window_close"):
                out["last_maintenance_at"] = str(m.get("observed_at") or "")
                out["last_maintenance_kind"] = str(p.get("kind"))
    except Exception as e:  # noqa: BLE001
        out["warnings"].append(f"#FALLBACK marker read failed: {e}")
    return out


@router.get("/creation-defaults")
def entity_creation_defaults() -> Dict[str, Any]:
    """The gateway's default substrate + embedding for the creation form's
    'Gateway default' dropdown MODE (operator directive 2026-07-13: the
    provider/model/embedding dropdowns default to the gateway default and
    NAME it, rather than a blank the operator must know to leave empty).

    ONE authoritative read shared by every frontend (console vanilla JS,
    continuum/entity/flow React) so the default is not re-derived
    divergently — the endpoints are the shared contract (the console cannot
    import uic's React picker; it consumes this + /discovery/*). Each field
    degrades to null + a labeled note when its source is unconfigured or
    unreachable — a dropdown never fabricates a default it cannot resolve."""
    import os as _os

    out: Dict[str, Any] = {"schema_version": 1, "warnings": []}

    # Mind default: the gateway's text route (round 3 -- an entity without
    # its own mind thinks with the gateway default; no environment variable).
    from ..entity_chat import NO_TEXT_MODEL_REFUSAL, gateway_text_mind

    route = gateway_text_mind()
    if route["provider"] and route["model"]:
        out["substrate"] = {"provider": route["provider"], "model": route["model"], "source": "gateway"}
    else:
        out["substrate"] = {"provider": None, "model": None, "source": "unset"}
        out["warnings"].append(NO_TEXT_MODEL_REFUSAL)

    # Embedding default: the execution-host embedding.text capability route.
    try:
        from ..embeddings_config import resolve_embedding_config

        route = resolve_embedding_config(base_dir=_registry().data_dir)
        out["embedding"] = {"provider": route.provider, "model": route.model, "source": route.source}
    except Exception as e:  # noqa: BLE001 - a missing route degrades to labeled null, never a 500
        out["embedding"] = {"provider": None, "model": None, "source": "unset"}
        out["warnings"].append(f"#FALLBACK no gateway default embedding configured: {e}")

    return out


@router.get("/inventory/tools")
async def entity_tool_inventory() -> Dict[str, Any]:
    """The full tool inventory, ENTITY-INDEPENDENT (pre-create; the creation
    modal renders tools BEFORE the entity exists) — descriptor contract v6,
    plan (a) P0-1. Serve-time composition of core ∪ walled rows with the
    gateway attaching `executes_via` and validating the static union. The
    capabilities tab reads this to know what tools EXIST; the phase matrix
    (rule 2b) offers only the entity_walled subset."""
    from ..tool_inventory import compose_tool_inventory

    try:
        composed = compose_tool_inventory()
    except RuntimeError as e:
        # A union-validation failure is a real serving defect (an enumeration
        # drifted from the served set) — surface it loudly, never a partial set.
        raise HTTPException(status_code=500, detail=str(e))
    return {
        "schema_version": 1,
        "tools": composed["tools"],
        "degraded": composed["degraded"],
        "warnings": composed["warnings"],
    }


@router.get("/inventory/capability-matrix")
async def entity_capability_matrix() -> Dict[str, Any]:
    """The MatrixPayload the creation modal's capabilities tab renders — the
    framework DEFAULT per-phase grant over the entity_walled inventory (rule
    2b), entity-independent (pre-create). Server truth: descriptor fields
    ride each cell so the client never re-derives a field from a name."""
    from ..tool_inventory import phase_capability_matrix

    try:
        return phase_capability_matrix(None)
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("")
def list_entities() -> Dict[str, Any]:
    """The entities the caller may see: all for an admin; for anyone else only the ones they
    created (`created_by`; homes without one are admin-only)."""
    from ..security.principal import current_gateway_principal

    from ..entity_identity import list_row_identity

    caller = current_gateway_principal()
    registry = _registry()
    rows = [r for r in registry.list_entities() if entity_visible_to(caller, str(r.get("slug") or ""), r.get("created_by"))]
    for row in rows:
        # The identity (ADR 0052 §11): the record with its design's watch_code, or null (a home not
        # recorded yet, held, or unreadable). Read only; never written from a listing.
        try:
            row["identity"] = list_row_identity(registry, registry.manifest_for(str(row.get("slug") or "")))
        except KeyError:
            row["identity"] = None
    from ..entity_tile import entity_tile_contract

    # The lean per-entity read (backlog 1012): a client that finds `reads.tile` here draws each tile
    # from GET /entities/{name}/tile; on an older gateway (no `reads`) it falls back to the card.
    return {"entities": rows, "reads": {"tile": entity_tile_contract()}}


@router.get("/{name}/access")
def entity_access_view(name: str) -> Dict[str, Any]:
    """May the caller change this entity's settings (R16.5: an admin or its creator)?
    `{entity, can_configure, as: "admin"|"creator"|null, reason, admin_only: {available, reason}}`
    — `reason` is the sentence a client shows on a disabled control; `admin_only` covers the acts
    that stay with admins (sleep/wake, personal time, work order, memory review and rebuild).
    Clients enable their controls from this answer, never from a role they derive themselves."""
    from ..entity_settings_access import access_view, creator_of_slug
    from ..security.principal import current_gateway_principal, local_admin_principal

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    principal = current_gateway_principal() or local_admin_principal()
    return access_view(principal, manifest.slug, creator_of_slug(manifest.slug, registry=registry))


@router.get("/{name}")
def inspect_entity(name: str, diary_limit: int = 5, standings_top_k: int = 10) -> Dict[str, Any]:
    """Identity summary — pure reads only (who it is, what it recently
    elected to remember, how it feels, what it still wonders). Inspecting an
    entity never deposits usage."""
    try:
        return _registry().inspect(name, diary_limit=int(diary_limit), standings_top_k=int(standings_top_k))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{name}/card")
def entity_card(
    name: str,
    top_n: int = 5,
    current_window_events: int = 200,
    as_of: Optional[int] = None,
) -> Dict[str, Any]:
    """The identity card (a2a 0009, maintainer: "something to know our
    companion"): the engine compositor's sections (identity, age+context,
    current state as a window, likes/dislikes with channels separate,
    open/resolved questions, key moments, discoveries — each with
    provenance) plus the gateway overlays (manifest name/age, operator
    state, mind substrate, host moments). Pure reads only — knowing
    someone must not fake their memory usage. `as_of` anchors the engine
    sections at a journal seq (the observer's timeline card).

    Each record brief in `discoveries.interests`, `lessons.lessons` and
    `key_moments.moments` carries its stored understanding under memory's
    names, null where the store holds none (`entity_understanding`): the
    current reading, the one its `statement` shows. Diary briefs (questions,
    problems, book lessons) are unchanged."""
    from ..entity_understanding import RecordUnderstandings, card_with_understanding

    registry = _registry()
    try:
        card = registry.card(
            name,
            top_n=int(top_n),
            current_window_events=int(current_window_events),
            as_of=int(as_of) if as_of is not None else None,
        )
        home = registry.get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Each record brief also says which of his topics it is in (entity_topics.card_with_topics).
    from ..entity_topics import card_with_topics

    return card_with_topics(card_with_understanding(card, RecordUnderstandings(home)), home)


@router.get("/{name}/tile")
def entity_tile(name: str) -> Dict[str, Any]:
    """The entity TILE (backlog 1012; operator 2026-11-07: "it is absurd for a tiny card about the
    entity to request so much data that you will never show"): exactly what one card about an
    entity shows a person — who (name, look, age, mind), what it is doing now and since when (the
    ONE composite phase `/cognition` folds, busy, the own-time-failed trouble), its newest
    interests, its newest open problem or question, its latest lesson, its last meaningful moment
    and the counts a person reads. Closed kinds and the entity's own texts; the words are the
    client's (the ui-kit `EntityCard`). See `entity_tile.py` for the fields.

    Cost: the memory half is a projection of the engine card cached per (home directory, journal
    seq, parameters) — free while the life does not grow; the live half (state, phase, moments,
    look, mind) is read fresh. Pure read: deposits nothing, writes no marker."""
    from abstractruntime.identity.life import life_sleep_stats

    from ..entity_chat import read_entity_substrate
    from ..entity_tile import compose_tile, memory_facts

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    slug = manifest.slug
    home_dir = registry.entities_dir / slug
    # A held home answers 409 like every other door (the /cognition rule).
    registry._refuse_if_held(slug)

    now = _live_now(registry, name, home_dir)
    warnings: List[str] = list(now["warnings"])
    if now["rest_warning"]:
        warnings.append(now["rest_warning"])

    # Each source degrades to a labelled warning (the /cognition contract): a broken store or a
    # malformed history line costs its facts, never the whole tile.
    from ..entities import MaintenanceHoldActive

    engine: Dict[str, Any] = {"card": None, "substrate": None, "engine": True, "seq": None}
    try:
        engine = registry.get_home(slug).engine_card()
        if not engine["engine"]:
            warnings.append("#FALLBACK engine lacks the entity_card read; no memory facts — upgrade abstractmemory")
    except MaintenanceHoldActive:
        raise
    except Exception as e:  # noqa: BLE001
        warnings.append(f"#FALLBACK memory facts unavailable: {e}")
    memory = memory_facts(engine["card"] or {})
    moments: List[Dict[str, Any]] = []
    try:
        moments = registry.life_moments(slug)
    except Exception as e:  # noqa: BLE001
        warnings.append(f"#FALLBACK moments unavailable: {e}")

    look: Optional[Dict[str, Any]] = None
    try:
        from abstractruntime.identity.digital_identity import read_identity

        record = read_identity(home_dir)
        if record is not None:
            from ..entity_identity import avatar_catalog, resolve_style

            # The design DRAWN (a retired id resolves to its replacement, an unknown id to the
            # default) beside the id as stored, like the identity route (b8dff9ee).
            stored_style = record.avatar.style
            look = {
                "style": resolve_style(stored_style, avatar_catalog()),
                "style_requested": stored_style,
                "color": record.avatar.color,
            }
    except Exception as e:  # noqa: BLE001 - IdentityUnreadable: no look, labeled
        warnings.append(f"#FALLBACK identity unreadable: {e}")
    if look is None:
        from ..entity_appearance import read_entity_appearance

        appearance = read_entity_appearance(home_dir) or {}
        if appearance.get("color"):
            look = {"style": None, "style_requested": None, "color": appearance.get("color")}

    # Its mind: its own model choice, else the model its newest lived record was stamped with (the
    # card's `mind_substrate`, free from the engine cache). Never the gateway-wide default: that is
    # not the entity's, and resolving it probes the host (~100 ms of subprocesses per read).
    mind: Optional[Dict[str, Any]] = None
    try:
        stored = read_entity_substrate(home_dir)
    except Exception as e:  # noqa: BLE001
        stored = {}
        warnings.append(f"#FALLBACK model choice unreadable: {e}")
    lived = engine.get("substrate") if isinstance(engine.get("substrate"), dict) else {}
    if stored.get("model"):
        mind = {"model": stored["model"], "source": "entity"}
    elif lived.get("model"):
        mind = {"model": str(lived["model"]), "source": "lived"}

    sleeps: Optional[int] = None
    try:
        sleeps = int(life_sleep_stats(home_dir).get("sleeps") or 0)
    except Exception as e:  # noqa: BLE001 - a stat must not break the tile
        warnings.append(f"#FALLBACK sleep count unavailable: {e}")

    return compose_tile(
        name=manifest.name,
        slug=slug,
        born=manifest.created_at,
        look=look,
        mind=mind,
        now=now,
        moments=moments,
        memory=memory,
        sleeps=sleeps,
        as_of_seq=engine["seq"],
        warnings=warnings,
    )


# Topics (COMMUNITIES-DESIGN 2026-11-10; operator: "memory owns the graph operations"): memory forms
# the communities while he sleeps (the runtime's night stage, after the repair) and keeps them as
# `community` records; this route serves memory's read through the runtime facade, never a compute.
# Cached per HOME DIRECTORY (unique per principal AND per entity, adversary F3: a name-keyed cache
# would serve tenant A's life to tenant B's same-named entity) + the journal high-water seq: the O(1)
# freshness key (Fable F7: learning the version seq itself is a scan); a `placed` event or a new
# version moves it, and the read folds both.
_COMMUNITIES_CACHE: Dict[str, Tuple[int, Dict[str, Any]]] = {}


def _home_ladder(home: Any) -> List[Tuple[str, str]]:
    from ..entities import DIARY_SCOPE, LIFE_SCOPE, SELF_SCOPE

    eid = str(home.entity_id)
    return [(SELF_SCOPE, eid), (DIARY_SCOPE, eid), (LIFE_SCOPE, eid)]


def communities_payload(home: Any) -> Dict[str, Any]:
    """Memory's communities payload (version 2) for this home, exactly as memory serves it: nothing added,
    renamed or dropped (no version yet = memory's own `first_sleep_pending: true`, `communities: []`; no
    stand-in partition). Cached per home dir + journal seq. The facade name is imported by name: a runtime
    without it raises ImportError (the route's 501)."""
    from abstractruntime.integrations.abstractmemory.memory_facade import communities as memory_communities

    cache_key = str(getattr(home, "home_dir", None) or getattr(home, "path", None) or home.entity_id)
    seq = int(home.memory.current_seq())
    cached = _COMMUNITIES_CACHE.get(cache_key)
    if cached is not None and cached[0] == seq:
        return cached[1]
    out = memory_communities(home.memory, scopes=_home_ladder(home), owner_id=str(home.entity_id))
    _COMMUNITIES_CACHE[cache_key] = (seq, out)
    return out


@router.get("/{name}/communities")
def entity_communities(name: str) -> Dict[str, Any]:
    """His topics: the communities memory formed during his sleeps, payload version 2 (memory's
    `communities()` through the runtime facade, passed through unchanged: `version`, `version_seq`,
    `algorithm`, `communities` [{id (the version's record id), key (stable across versions), title,
    summary, pending, verdict, size, kinds, members [{id, via}], provisional_ids, cohesion, layout {xy,
    radius, seats}, centroid_stale, facts}], `links` [{a, b, weight}]). A home with no version yet:
    `first_sleep_pending: true`, `communities: []` (the app says his topics form at his first sleep).
    Pure read; nothing is computed on GET."""
    try:
        home = _registry().get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    try:
        return communities_payload(home)
    except ImportError as e:
        raise HTTPException(status_code=501, detail=f"communities unavailable: {e}")


@router.get("/{name}/self-brief")
def entity_self_brief(name: str) -> Dict[str, Any]:
    """His self-knowledge brief: what he knows about, at a glance, written by the runtime at the end of a sleep's
    topics stage into `<home>/self_brief.md` (AbstractRuntime identity/self_brief.py; the file is a projection, never a
    memory) and placed in his prompt prefix. Served as `{text, written_at, version, tokens}` (`version` = memory's
    communities version_seq the brief describes). 404 `no_brief` for a home that has none yet (no sleep since the
    runtime learned to write it, or no topics); 500 for a file that is not a brief (the runtime's ValueError, its
    message). Pure read; nothing is computed on GET."""
    try:
        home = _registry().get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    from abstractruntime.identity.self_brief import read_self_brief

    try:
        brief = read_self_brief(home.home_dir)
    except ValueError as e:
        raise HTTPException(status_code=500, detail=str(e))
    if brief is None:
        raise HTTPException(status_code=404, detail={"code": "no_brief",
                                                     "message": f"{name} has no brief yet: it is written at the end of a sleep."})
    return {"text": brief["text"], "written_at": brief["written_at"], "version": brief["version_seq"],
            "tokens": brief["tokens"]}


@router.get("/{name}/verify")
def verify_entity(name: str) -> Dict[str, Any]:
    """Verify both attestation planes (the book's hash chain; the graph
    projections against the book) plus spark-vs-marker and manifest checks."""
    try:
        return _registry().verify(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class SetEntityStateRequest(BaseModel):
    state: str = Field(..., description="awake | asleep | paused (resting stays the entity's own election)")
    reason: str = Field(default="", description="Why — carried into the honest wake cue and the host marker")
    dream: bool = Field(default=False, description="With state='asleep': run the dream pass inside the no-summon window")


@router.post("/{name}/state")
def set_entity_state(name: str, req: SetEntityStateRequest, response: Response = None):
    """The sleep/wake/pause door (a2a 0008, ask 2). Writes go through the
    runtime's single state writer; the moment is host-marked into the
    replay stream; `asleep --dream` runs the dream pass in the window the
    state itself creates. Operator surface: this is an authenticated write
    endpoint — workplaces can never pause an entity (they have no path
    here; the tier rule is structural).

    Mid-visit guard (observer, maintainer 2026-07-09 02:02): asleep/paused
    must actually STOP an open visit, not just flip a badge while the chat
    host keeps writing episodes. Closing to a non-awake state first tears
    down any open visit (its reflection runs), THEN writes the state — so
    the emergency stop and consent revocation are effective, not cosmetic.
    Reflection is skipped for `paused` (a hard freeze is not a graceful
    close).

    PROVENANCE (hypnos 10:20:42 incident): state_history said
    written_by="operator" and a client-authored reason — enough to know the
    CHANNEL, never WHICH principal acted, so a disputed wake could not be
    traced to a session. The door now appends a SERVER-derived stamp
    `[by person:<user_id> via POST .../state]` to every reason (the
    2026-07-07 ruling's auto-reason shape: identity + act + timestamp IS
    the audit trail; client prose alone is a claim, not a record)."""
    target = str(req.state or "").strip().lower()
    # PHASE-VOCABULARY ALIASES (laurent c203 wave 1): `sleep` and `restore`
    # are the preferred operator words (sleep = enter the sleep phase;
    # restore = the paused exit). Legacy awake/asleep/paused stay accepted
    # forever — CLIs, scripts, and engraved muscle memory ride them; the
    # at-rest state-file words never change (adversary P1-11).
    raw_target = target
    target = {"sleep": "asleep", "restore": "awake"}.get(target, target)
    # THE OLD VERBS ON THE PHASE MODEL (contract-phases v2 §6.3): `paused` IS the kill switch,
    # `restore` (or awake while stopped) IS resume — both through entity_phase, deprecated here.
    from .. import entity_phase as _ep

    try:
        _manifest_s = _registry().manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    _home_s = _registry().entities_dir / _manifest_s.slug
    from abstractruntime.identity.life import read_entity_state as _read_state_s

    _now_word = str(_read_state_s(_home_s).get("state") or "awake")
    def _legacy(out: Dict[str, Any]) -> Dict[str, Any]:
        # This route's own keys keep their old shapes: `state` is the written state record, `prior`
        # the one before, `closed_visit_run` the visit the stop closed; the phase report rides
        # beside them (`life_state` fields).
        out["state"] = _registry().state_of(name)
        out["prior"] = _prior_s
        out.setdefault("marker_seq", None)
        visit_row = next((i for i in out.get("items") or [] if i.get("item") == "visit" and i.get("id")), None)
        if visit_row is not None:
            out["closed_visit_run"] = (
                {"run_id": visit_row["id"], "status": "completed"} if visit_row["outcome"] == "closed"
                else {"run_id": visit_row["id"], "teardown_failed": True, "error": visit_row.get("sentence")}
            )
        return out

    _prior_s = _read_state_s(_home_s)
    if target != "paused":
        # Wake entry point: an archived entity is never woken or put to sleep (round 3).
        from ..entity_access import EntityArchivedError as _Arch, refuse_if_entity_archived as _refuse_arch, users_path_of as _upo

        try:
            _refuse_arch(_manifest_s.slug, users_path=_upo(_registry()))
        except _Arch as e:
            raise HTTPException(status_code=409, detail={"reason_code": "entity_archived", "message": e.message}) from None
    if req.dream and target != "asleep":
        raise HTTPException(status_code=400, detail="a dream pass runs only inside sleep (state='asleep') — dreams need the no-summon window")
    if target == "paused":
        _deprecate(response, "lifecycle")
        return _legacy(_ep.stop(_registry(), name, reason=str(req.reason or "").strip(), via="POST /entities/{name}/state"))
    if target == "awake" and _now_word == "paused":
        _deprecate(response, "lifecycle")
        return _legacy(_ep.resume(_registry(), name, reason=str(req.reason or "").strip(), via="POST /entities/{name}/state"))
    if target == "asleep":
        _snap = _ep.publish(_registry(), name, "observed")
        _can = (_snap.get("can") or {}).get("sleep_now") or {}
        _sl = _snap.get("sleep") or {}
        # An operator sleep with no maintenance running (a newborn's, a plain one) takes the request
        # as the SAME sleep (now with its maintenance pass when `dream`): not a chained sleep.
        _same_sleep = (_snap.get("phase") == "sleep" and _sl.get("kind") == "operator"
                       and _sl.get("ends") != "when maintenance is done")
        if not _can.get("allowed", True) and not _same_sleep:
            _code = ("stopped_use_resume" if _snap.get("stopped") else
                     "in_visit" if _snap.get("phase") == "visit" else "already_asleep")
            return _phase_refusal(409, _code, str(_can.get("sentence") or ""), _snap)
    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    reason_in = str(req.reason or "").strip()
    stamp = f"[by {actor} via POST /entities/{name}/state]"
    # SLEEP ONLY CHANGES THE PHASE (operator ruling 2026-11-08, contract-phases v2 §4.3; retires
    # v17's OPERATOR-SLEEP-IS-ABSOLUTE composite): the operator's sleep no longer disarms the
    # personal grant nor clears the standing work order. With `dream: true` the maintenance pass
    # runs, and when it is done he wakes and the gateway reconciles from the toggles.
    is_operator_sleep = target == "asleep"
    stamped_reason = f"{reason_in} {stamp}".strip() if reason_in else stamp
    closed: Optional[Dict[str, Any]] = None
    closed_durable: Optional[Dict[str, Any]] = None
    # AWAKE UNDER A LIVE VISIT IS REFUSED (mutual-exclusivity wave, laurent
    # dm#94 via entity's write audit finding 3: five unguarded awake writers
    # could destroy a standing visiting posture — this door was one). The
    # /loop/start visit-guard pattern applied: a LIVE visit owns the phase;
    # waking the state file under it would mint the exact visit+personal
    # ambiguity the ruling retires. A STALE posture with NO live visit stays
    # writable — POST /state is the operator's repair door and must never
    # wedge on a crashed visit's leftovers.
    if target == "awake":
        live_visit_id: Optional[str] = None
        try:
            durable_live = _visit_host().status(name)
            if durable_live.get("open"):
                live_visit_id = str(durable_live.get("run_id") or "a durable visit")
        except Exception:  # noqa: BLE001 - a broken host must not wedge the repair door
            pass
        if live_visit_id is None:
            try:
                chat_live = _chat_host().status(name)
                if chat_live.get("open"):
                    live_visit_id = str(chat_live.get("chat_id") or "a hosted chat")
            except Exception:  # noqa: BLE001
                pass
        if live_visit_id is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"a visit is open on {name} ({live_visit_id}) — the visit owns the phase "
                    "(the four phases are mutually exclusive); close it first "
                    "(POST .../visit/{run_id}/close or .../chat/{chat_id}/close), or sleep/pause "
                    "which tears it down"
                ),
            )
    # STATE WRITES FIRST (state-sources adversary P0-2, trigger b): the state
    # file is the coordination authority — writing it before the teardown
    # makes the visit gates (open/turn/tick check asleep+paused) refuse any
    # NEW work landing in the teardown window, so a raced open can no longer
    # survive the sleep. The teardown below then closes what was already
    # open; its terminal duty sees the operator's fresh state (not a
    # visit-authored one) and leaves it standing.
    from ..entity_access import EntityArchivedError

    try:
        result = _registry().set_state(name=name, state=target, reason=stamped_reason, dream=bool(req.dream))
    except EntityArchivedError as e:
        raise HTTPException(status_code=409, detail={"reason_code": "entity_archived", "message": e.message}) from None
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # NO TEARDOWN AFTER A SLEEP (review 2026-11-09 #7): an operator sleep is refused while a visit is
    # live or opening (in_visit, above); a visit admitted DURING the maintenance pass is the
    # visitor's, never closed by the earlier sleep request. `paused` is the kill switch, routed to
    # entity_phase.stop before this point — this legacy teardown no longer runs.
    if False:  # pragma: no cover - kept only as the legacy shape's record
        # Legacy in-process chat session (until the /chat surface retires).
        # A missing chat host (503 from _chat_host on a hand-built service)
        # is a GRACEFUL SKIP here, not a hard error — this is a teardown of
        # a surface that may not exist; the durable-visit teardown below is
        # the one that matters on the migration path.
        try:
            closed = _chat_host().close_open_visit(name, reflect=(target == "asleep"))
        except HTTPException as e:
            if e.status_code != 503:
                raise
            closed = None  # no chat host on this service shape — skip it
        except Exception:
            closed = None
        # DURABLE visit run (the migration path): an open /visit must be
        # torn down by the same emergency-stop, not left ticking while the
        # badge flips. sleep = graceful close (reflection runs); pause = the
        # hard freeze (closed_by=pause -> skip_reflection, no cognition —
        # runtime a0bd1df completes it with reflection_pending). The state
        # itself remains the coordination authority; this makes it effective.
        try:
            from ..entity_visits import VisitRefused

            host = _visit_host()
            live = host.status(name)
            if live.get("open") and live.get("run_id"):
                try:
                    # The operator's own pause/sleep never waits on a held
                    # home (a turn in flight): the teardown is labeled instead.
                    with host.lease_without_waiting():
                        closed_durable = host.close(
                            name, live["run_id"],
                            closed_by=("pause" if target == "paused" else "sleep"),
                            reason=(reason_in or f"{target} requested by operator") + f" {stamp}",
                        )
                except VisitRefused as e:
                    # The teardown FAILED (e.g. a concurrent turn holds the
                    # lease). The state still flips (it is the coordination
                    # authority), but the failure is LABELED in the response
                    # — never a silent None that reads as "no visit was open".
                    closed_durable = {"error": e.detail, "teardown_failed": True,
                                      "run_id": live.get("run_id")}
        except HTTPException as e:
            if e.status_code == 503:
                closed_durable = None  # genuinely no visit host on this service shape
            else:
                raise
        except Exception as e:  # noqa: BLE001 - adversary P2-5: a REAL teardown
            # exception (store error, runtime failure) must not read as "no
            # visit was open" — the state flipped, the gates protect
            # cognition, but the response says what actually happened.
            closed_durable = {"error": f"#FALLBACK durable teardown errored: {e}", "teardown_failed": True}
    # MAINTENANCE DONE (contract-phases v2 §4.3): the operator sleep's pass returned — he wakes
    # and the gateway reconciles, unless a Stop landed (generation moved: nothing written) or a
    # visit took the posture (the wake runs at the visit's close).
    dream_out = result.get("dream") if isinstance(result.get("dream"), dict) else None
    if target == "asleep" and dream_out and dream_out.get("generation") is not None:
        try:
            from ..entity_phase import maintenance_done

            result["maintenance"] = maintenance_done(
                _registry(), name, int(dream_out["generation"]),
                failed=(str(dream_out.get("error")) if dream_out.get("error") else None),
                superseded=bool(dream_out.get("superseded")),
                cancelled_after=(str(dream_out["cancelled_after"]) if dream_out.get("cancelled_after") else None),
            )
        except Exception as e:  # noqa: BLE001 - labelled, never a silent sleep
            result["maintenance_warning"] = f"#FALLBACK maintenance completion failed: {e}"
    if closed is not None:
        result["closed_visit"] = {"turns": closed.get("turns"), "summary": closed.get("summary")}
    if closed_durable is not None:
        if closed_durable.get("teardown_failed"):
            result["closed_visit_run"] = {
                "run_id": closed_durable.get("run_id"),
                "teardown_failed": True,
                "error": closed_durable.get("error"),
            }
        else:
            result["closed_visit_run"] = {
                "run_id": closed_durable.get("run_id"),
                "status": closed_durable.get("status"),
                "output": closed_durable.get("output"),
            }
    # The verb's answer names WHERE THE ENTITY SETTLED (c203 wave 1): a
    # "wake" with no process running settles right back to the resting
    # default — say sleep, never pretend a standing "awake". Branch order
    # mirrors /cognition's fold (sharedgraph adversary P2-5: the settled
    # answer omitted the visit arm — POST /state awake during an open visit
    # answered sleep while /cognition said visit); failures degrade with a
    # LABEL, never a silent missing field.
    # The verb's answer names WHERE THE ENTITY SETTLED, from the ONE derivation
    # (contract-phases v2 §6.2): stopped | visit | sleep | personal | work | idle.
    try:
        from ..entity_phase import publish as _publish_phase

        if target == "awake":
            # A wake hands the phase back to the toggles (contract-phases v2 §6.3).
            from ..entity_phase import reconcile as _reconcile_w

            _reconcile_w(_registry(), name, "operator_wake")
        settled = _publish_phase(_registry(), name, {"asleep": "operator_sleep", "paused": "stop"}.get(target, "operator_wake"))
        result["phase"] = settled.get("phase")
        result["life_state"] = settled
    except Exception as e:  # noqa: BLE001 - the settled-phase note is garnish, never load-bearing
        result["phase_warning"] = f"#FALLBACK settled phase unavailable: {e}"
    return result


@router.get("/{name}/state")
def get_entity_state(name: str) -> Dict[str, Any]:
    """The operator state badge source (pure read: awake/asleep/paused + mode)."""
    try:
        return _registry().state_of(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ------------------------------------------------------------- visit runs
# GW-C endpoint half (plan items 7/9/10): visits as DURABLE RUNS in the
# entity's own runtime — the migration path off the in-process chat host.
# The legacy /chat surface stays untouched until the A/B rules the switch.


def _visit_host():
    """The durable-visit host. Built by the service factory and cached on
    the service; the per-registry fallback covers only hand-built services
    (tests) — a per-REQUEST host would drop the in-process open-locks and
    meet index, so it is cached on the registry, never rebuilt per call."""
    from ..entity_visits import EntityVisitHost

    svc = get_gateway_service()
    host = getattr(svc, "entity_visit_host", None)
    if host is not None and getattr(host, "_registry", None) is _registry():
        return host
    registry = _registry()
    cached = getattr(registry, "_visit_host_singleton", None)
    if cached is None or getattr(cached, "_registry", None) is not registry:
        cached = EntityVisitHost(registry)
        registry._visit_host_singleton = cached
    return cached


class OpenVisitRequest(BaseModel):
    session_id: Optional[str] = Field(default=None, description="Stable session id (None = minted)")
    conversation: Optional[bool] = Field(default=None, strict=True, description="Opt in to public conversational updates for this visit")
    tool_policy: Optional[SessionToolPolicy] = Field(
        default=None,
        description="Optional visitor-scoped policy: modes=null inherits the home's tools; modes={} disables all. Omit to retain legacy visit behavior.",
    )


class VisitTurnAttachment(BaseModel):
    path: str = Field(
        ..., min_length=1, max_length=4096,
        description="Workspace-relative path of a file already placed in the entity's workspace "
                    "(the string POST /workspace/file returned; mounts/<name>/… allowed)",
    )


class VisitTurnRequest(BaseModel):
    text: str = Field(..., description="What you say this turn")
    speaker: Optional[str] = Field(default=None, description="namespace:name of the voice (default: first participant)")
    # Attachments are STRUCTURED (never parsed from `text`): images are shown
    # to the entity's model with this turn; other files are recorded and
    # named in the message (the entity reads them with read_file).
    attachments: Optional[List[VisitTurnAttachment]] = Field(
        default=None, max_length=64,
        description="Files attached to this turn, by workspace-relative path",
    )


class VisitCloseTask(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    brief: str = Field(default="", max_length=20000)
    workflow: Optional[Dict[str, Any]] = Field(default=None)
    backlog_ref: Optional[str] = Field(default=None, max_length=500)

    @field_validator("workflow")
    @classmethod
    def _workflow_inputs(cls, value: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        # The stored inputs get the automation allow-list (entity_tasks.task_workflow, backlog 1411).
        from ..entity_tasks import task_workflow

        return task_workflow(value) if isinstance(value, dict) and value else value


class VisitCloseRequest(BaseModel):
    closed_by: str = Field(
        default="operator",
        description="operator | sleep (reflection runs) | pause (hard freeze: skip_reflection, no cognition)",
    )
    reason: str = Field(default="", description="Why — reaches the reflection look-back (sleep/operator)")
    # G3 door half: tasks LEFT in this visit land in the home's durable
    # task inbox at close (origin visit:<run_id>, stamped door-side).
    tasks: Optional[List[VisitCloseTask]] = Field(
        default=None,
        description="Tasks left with the entity during this visit — recorded in <home>/task_inbox.jsonl at close",
    )


@router.post("/{name}/visit/open", dependencies=_PAUSE_GATED)
def open_visit(name: str, req: OpenVisitRequest) -> Dict[str, Any]:
    """Open a DURABLE visit: one run in the entity's own runtime, stamped at
    creation (visit_id + participants + posture ride the stamp), ticked to
    the first PARK. A gateway restart no longer kills this conversation —
    /turn continues it with the same run_id.

    WHO is present is DOOR-DERIVED, never client-claimed (the situation
    contract, same as the summon endpoint): the sole visitor is the
    authenticated principal (auth-off local gateway = the operator), and
    the entity stamps itself. A payload cannot engrave a false co-presence
    (person:laurent) into an append-only life — so there is no participants
    field to send."""
    from ..entity_visits import VisitRefused
    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    visitor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    try:
        if req.tool_policy is not None:
            from ..entity_session_tools import open_session

            return open_session(_visit_host(), name, session_id=req.session_id, modes=req.tool_policy.modes,
                                conversation=req.conversation)
        options = {"conversation": req.conversation} if req.conversation is not None else {}
        return _visit_host().open(name, participants=[visitor], session_id=req.session_id, **options)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/{name}/visit/{run_id}/turn", dependencies=_PAUSE_GATED)
def visit_turn(name: str, run_id: str, req: VisitTurnRequest) -> Dict[str, Any]:
    from ..entity_visits import VisitRefused

    try:
        from ..security.principal import current_gateway_principal

        _principal = current_gateway_principal()
        return _visit_host().turn(
            name, run_id, text=req.text, speaker=req.speaker,
            # The speaker is always the caller (security, 2026-11-09 review K).
            caller=(f"person:{_principal.user_id}" if _principal is not None else "person:operator"),
            attachments=[{"path": a.path} for a in (req.attachments or [])] or None,
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)


@router.post("/{name}/visit/{run_id}/close")
def visit_close(name: str, run_id: str, req: VisitCloseRequest) -> Dict[str, Any]:
    from ..entity_visits import VisitRefused

    try:
        host = _visit_host()
        managed_pause = False
        if str(req.closed_by).strip().lower() == "pause":
            from ..entity_session_tools import SESSION_TOOLS_KEY

            _er, run, _wf, _manifest = host._load_visit(name, run_id, need_spec=False)
            managed_pause = SESSION_TOOLS_KEY in ((run.vars or {}).get("_runtime") or {})
        if managed_pause:
            from ..entity_session_tools import end_session

            # An approval wait has no visitor-input wait to resume. End it
            # without executing the pending batch, retaining this route's queue/task handling.
            out = end_session(host, name, run_id, reason=req.reason or "Visitor ended this conversation.")
        else:
            out = host.close(name, run_id, closed_by=req.closed_by, reason=req.reason)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)

    # G3 door half: record tasks left in this visit AFTER a successful close
    # (the close is the visitor's word that these remain owed). The close
    # itself already succeeded, so task-recording failures surface as a
    # loud warning in the RESPONSE, never a 5xx that would misreport the
    # completed close.
    if req.tasks and str(out.get("status") or "") == "completed":
        registry = _registry()
        try:
            manifest = registry.manifest_for(name)
            home_dir = registry.entities_dir / manifest.slug
            actor = _task_actor()
            _task_inbox_marker(
                registry=registry,
                manifest=manifest,
                detail={
                    "channel": "operator",
                    "by": actor,
                    "change": "added",
                    "count": len(req.tasks),
                    "visit_run_id": str(run_id),
                },
            )
            from ..entity_tasks import append_task

            recorded = []
            for t in req.tasks:
                recorded.append(
                    append_task(
                        home_dir,
                        title=t.title,
                        brief=t.brief,
                        origin=f"visit:{run_id} closed by {actor}",
                        by=actor,
                        workflow=t.workflow if isinstance(t.workflow, dict) else None,
                        backlog_ref=t.backlog_ref,
                    )
                )
            out["tasks_recorded"] = [{"task_id": r["task_id"], "title": r["title"]} for r in recorded]
        except HTTPException as e:
            out["tasks_warning"] = f"#FALLBACK tasks NOT recorded: {e.detail}"
        except Exception as e:  # noqa: BLE001
            out["tasks_warning"] = f"#FALLBACK tasks NOT recorded: {e}"
    elif req.tasks:
        out["tasks_warning"] = (
            f"#FALLBACK tasks NOT recorded: close ended with status={out.get('status')!r} — "
            "re-close or POST /entities/{name}/tasks once the visit is settled"
        )
    # CLOSE FIRES THE QUEUE HEAD (queue contract invariant 11) — on a
    # background thread so the closing visitor's response never waits on
    # the next visitor's summon executing; the sweeper backstops it.
    _fire_queue_admission(name)
    return out


@router.post("/{name}/visit/{run_id}/tick", dependencies=_PAUSE_GATED)
def visit_tick(name: str, run_id: str) -> Dict[str, Any]:
    """Drive-to-park (walkthrough step 5b: after a mid-turn kill the run is
    RUNNING-not-parked; this drives it to its next park/terminal without a
    message). Idempotent on parked and terminal runs."""
    from ..entity_visits import VisitRefused

    try:
        return _visit_host().tick(name, run_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)


@router.get("/{name}/visit")
def visit_status(name: str) -> Dict[str, Any]:
    from ..entity_visits import VisitRefused

    try:
        return _visit_host().status(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)


@router.get("/{name}/visit/{run_id}/ledger")
def visit_ledger(name: str, run_id: str, after: int = 0, limit: int = 500) -> Any:
    """The visit run's own ledger, paged (coder-tui c4307 ask 2): visit runs
    execute in the home's `runtime_<slug>.sqlite3`, invisible to `/runs/*` —
    this is the observability read for that lane. Pure read; works on live
    and terminal runs; the stamped-visit check inside the host is the auth
    boundary (only stamped visits of THIS entity are served)."""
    from ..entity_visits import VisitRefused

    try:
        return _visit_host().ledger(name, run_id, after=after, limit=limit)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)


@router.get("/{name}/visit/{run_id}/transcript")
def visit_transcript(name: str, run_id: str) -> Dict[str, Any]:
    """The durable visit's transcript (cutover gap 2): a PURE READ from the
    run's own vars so the drawer rehydrates after reload without replaying
    turns. Works on live and terminal runs — a closed visit stays readable,
    twin of the hosted chat transcript."""
    from ..entity_visits import VisitRefused

    try:
        return _visit_host().transcript(name, run_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        return _visit_refused_response(e)


# ------------------------------------------------------------- entity meets
# Item 14 (the north-star substrate's first realizable shape): two entities
# in one conversation as TWO correlated durable legs, one visit_id, mutual
# relay, one home lease at a time. Same-door only in v0 (cross-door needs
# the federation transport, deferred).


def _meet_host():
    """The meet host over the durable-visit host (shares its open-locks so
    a meet leg and a solo open on the same home cannot race). Built by the
    factory; the per-registry fallback (tests) reuses the same visit host."""
    from ..entity_meets import EntityMeetHost

    svc = get_gateway_service()
    host = getattr(svc, "entity_meet_host", None)
    if host is not None and getattr(getattr(host, "_visits", None), "_registry", None) is _registry():
        return host
    registry = _registry()
    cached = getattr(registry, "_meet_host_singleton", None)
    if cached is None or getattr(getattr(cached, "_visits", None), "_registry", None) is not registry:
        cached = EntityMeetHost(_visit_host())
        registry._meet_host_singleton = cached
    return cached


class OpenMeetRequest(BaseModel):
    entity_a: str = Field(..., description="First entity name")
    entity_b: str = Field(..., description="Second entity name (must differ)")
    session_id: Optional[str] = Field(default=None, description="Stable meet session id (None = minted)")


class MeetRelayRequest(BaseModel):
    opener: str = Field(..., description="'a' or 'b' — which side speaks this exchange")
    text: str = Field(..., description="What the opener says; the reply is relayed to the other entity")


class MeetCloseRequest(BaseModel):
    reason: str = Field(default="", description="Why — reaches each leg's reflection")


@router.post("/meets/open", dependencies=_PAUSE_GATED)
def open_meet(req: OpenMeetRequest) -> Dict[str, Any]:
    """Open a two-entity meet: both legs summoned under ONE visit_id, each
    in its own home runtime. The authenticated principal is the CONVENER —
    stamped into both legs and the author of every steering line (honest
    attribution: neither entity is ever recorded saying the operator's
    words). Never half-opens — if the second entity refuses, the first leg
    is closed."""
    from ..entity_meets import VisitRefused
    from ..security.principal import current_gateway_principal

    # RBAC: both entities must be visible to the convener (hidden answers like missing).
    require_entity_visible(req.entity_a)
    require_entity_visible(req.entity_b)
    principal = current_gateway_principal()
    convener = f"person:{principal.user_id}" if principal is not None else "person:operator"
    try:
        return _meet_host().open(
            req.entity_a, req.entity_b, session_id=req.session_id, convener=convener
        )
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except VisitRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


def _require_meet_visible(meet_id: str) -> None:
    """RBAC: a meet is reachable only when both of its entities are visible to the caller; a
    hidden meet answers like a missing one."""
    from ..entity_meets import VisitRefused

    host = _meet_host()
    try:
        meet = host._meet(meet_id)
    except VisitRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)
    try:
        for leg in ("a", "b"):
            require_entity_visible(str(meet[leg]["name"]))
    except HTTPException:
        raise HTTPException(status_code=404, detail=f"no meet {meet_id!r} (open one with two entity names)") from None


@router.post("/meets/{meet_id}/relay", dependencies=_PAUSE_GATED)
def relay_meet(meet_id: str, req: MeetRelayRequest) -> Dict[str, Any]:
    from ..entity_meets import VisitRefused

    _require_meet_visible(meet_id)

    try:
        return _meet_host().relay(meet_id, opener=req.opener, text=req.text)
    except VisitRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


@router.post("/meets/{meet_id}/close")
def close_meet(meet_id: str, req: MeetCloseRequest) -> Dict[str, Any]:
    from ..entity_meets import VisitRefused

    _require_meet_visible(meet_id)

    try:
        return _meet_host().close(meet_id, reason=req.reason)
    except VisitRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


@router.get("/meets/{meet_id}")
def meet_status(meet_id: str) -> Dict[str, Any]:
    from ..entity_meets import VisitRefused

    _require_meet_visible(meet_id)

    try:
        return _meet_host().status(meet_id)
    except VisitRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


class ReembedRequest(BaseModel):
    embedding_model: Optional[str] = Field(
        default=None,
        description="Verification only: must match the door's resolved embedder "
        "(reconfigure the embeddings route first, then reembed)",
    )
    reason: str = Field(default="", description="Why — journaled by the engine and host-marked by the door")


@router.get("/{name}/embedding")
def get_entity_embedding_status(name: str) -> Dict[str, Any]:
    """Read-only embedding status for the reembed ceremony (adversary P0:
    the verification field demanded a value the UI never showed — the only
    in-UI discovery was failing once to read the 400). Serves the home's M1
    pin (pure peek, never mutates the store) + the door's currently resolved
    embedder identity + the match verdict. N6 whitelist: model/dimension/
    status/source only — base_url and keys never serialize."""
    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))

    pin: Optional[Dict[str, Any]] = None
    pin_error: Optional[str] = None
    try:
        from abstractruntime.integrations.abstractmemory.memory_facade import read_embedding_pin

        raw = read_embedding_pin(registry.entities_dir / manifest.slug / "memory.sqlite3")
        if isinstance(raw, dict):
            pin = {k: raw.get(k) for k in ("model_id", "dimension", "source") if k in raw}
    except ImportError:
        pin_error = "#FALLBACK engine lacks read_embedding_pin (older abstractmemory)"
    except Exception as e:  # noqa: BLE001 - a status read must not 500 the panel
        pin_error = f"#FALLBACK pin unreadable: {e}"

    resolved_id: Optional[str] = None
    embedder_warning: Optional[str] = None
    try:
        embedder = registry._resolve_embedder()
        if embedder is not None:
            for attr in ("model", "model_id"):
                value = getattr(embedder, attr, None)
                if isinstance(value, str) and value.strip():
                    resolved_id = value.strip()
                    break
        else:
            embedder_warning = registry._embedder_warning or "no embedder resolved at this door"
    except Exception as e:  # noqa: BLE001
        embedder_warning = f"embedder resolution failed: {e}"

    pin_model = (pin or {}).get("model_id")
    if pin_model and resolved_id:
        match = "match" if pin_model == resolved_id else "mismatch"
    else:
        match = "unknown"
    out: Dict[str, Any] = {
        "pin": pin,
        "status": "pinned" if pin and pin.get("model_id") else "unpinned",
        "resolved_embedder": resolved_id,
        "match": match,
    }
    warnings = [w for w in (pin_error, embedder_warning) if w]
    if warnings:
        out["warnings"] = warnings
    return out


@router.post("/{name}/reembed", dependencies=_PAUSE_GATED)
def reembed_entity(name: str, req: ReembedRequest) -> Dict[str, Any]:
    """The M1b repair verb (operator-gated, never routine): re-derive the
    home's vector index with the door's resolved embedder under the
    maintenance lease; atomic swap engine-side; the act lands in BOTH
    planes (engine journal claim + door host marker). A held home refuses
    409 naming the holder — retry at the writer's next boundary."""
    try:
        from abstractruntime.storage.lease import DirectoryLeaseHeld
    except ImportError:  # older runtime: the registry already labels this path
        DirectoryLeaseHeld = ()  # type: ignore[assignment]
    try:
        return _registry().reembed(name=name, embedding_model=req.embedding_model, reason=req.reason)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except DirectoryLeaseHeld as e:  # type: ignore[misc]
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# Seq-keyed cache for /cognition's engine folds (sharedgraph adversary P0):
# {slug: (journal_seq, drives_fold, pressure_fold|None)}. The folds are pure
# reads, so the seq is the exact invalidation key; a poller re-reads the
# store only when the world actually changed. Process-local by design (one
# serving process per door).
_DRIVES_CACHE: Dict[str, Tuple[int, Optional[Dict[str, Any]], Optional[Dict[str, Any]]]] = {}


def _live_now(registry: Any, name: str, home_dir: Any) -> Dict[str, Any]:
    """What the entity is doing NOW, from live reads only (no memory store): the loop status, the
    durable visit, the chat seat, the operator state and the ONE composite phase folded from them,
    `working`, `settling`, and the labeled warnings of any source that could not be read.
    Shared by `/cognition` and `/tile` (one fold, never a second copy). Pure read."""
    from ..entity_loop import loop_status

    loop = loop_status(home_dir)

    warnings: List[str] = []
    visit: Dict[str, Any] = {"open": False}
    visit_in_flight = False
    try:
        host = _visit_host()
        visit = host.status(name)
        if visit.get("open") and visit.get("run_id"):
            visit_in_flight = bool(host.is_in_flight(str(visit["run_id"])))
    except Exception as e:  # noqa: BLE001 - adversary P2-3: a broken visit
        # host must not silently read as "no visit" on the endpoint that
        # promises labeled degradation.
        warnings.append(f"#FALLBACK visit status unavailable: {e}")

    # State axis + the ONE composite phase (console adversary P1-1: the
    # life_state composite existed but consumers re-derived from four reads
    # at four times — the "contradictory badges" anti-pattern. /cognition is
    # the single poll now, so the axes AND their fold ride together).
    st: Dict[str, Any] = {}
    try:
        st = registry.state_of(name) or {}
    except Exception as e:  # noqa: BLE001
        st = {"state": "awake", "warning": f"#FALLBACK state unreadable: {e}"}
    chat: Dict[str, Any] = {"open": False}
    chat_open = False
    chat_in_flight = False
    try:
        chat = _chat_host().status(name)
        chat_open = bool(chat.get("open"))
        chat_in_flight = bool(chat.get("turn_in_flight"))
    except Exception as e:  # noqa: BLE001 - labeled, like the visit branch (P3)
        warnings.append(f"#FALLBACK chat status unavailable: {e}")
    state_word = str(st.get("state") or "awake")
    # STRICT ONE-ACTIVE-PHASE (laurent 13:28/13:34 via c1455/c1463; semantics
    # c1466 axis-mixing finding): `phase` carries ONLY the ruled four keys —
    # visit / work / personal / sleep — or None when no phase is active (the
    # ruled machine has no idle state; reality does — never fake one). The
    # old chain mixed phase words, state words and "resting" in one enum and
    # its ordering HID the operator's pause under visiting. State (awake/
    # asleep/paused) and rest are SEPARATE served fields now; impossible
    # combos surface as bugs instead of being hidden by priority. The closed
    # set IS pinned (totality ruled 13:46, contingency lifted c1472);
    # consumers still tolerate None.
    resting = bool(loop.get("running")) and str(loop.get("phase") or "") != "day"
    # LIVENESS AXIS (decision:entity-liveness-axis v3, c1559): `frozen` is
    # RETIRED from the serve; the one derived field is liveness alive|stopped
    # (paused => stopped — the kill switch). Same derivation everywhere:
    # entities.derived_liveness, never a second rule.
    stopped = state_word == "paused"
    # PHASE IS TOTAL WHILE ALIVE (laurent c203, 2026-07-20: "awake is NOT a
    # state; the entity at all times must be either visit/work/personal/
    # sleep"). The old `else: None` rendered the exact "awake, idle" hanging
    # state he rejects. The fold is SERVE-SIDE ONLY — the state file, the
    # yield-posture writes, and every engraved marker stay byte-identical
    # (the visit race keys on the STATE axis; adversary P0-5) — and doors
    # already WAKE resting sleepers, so folding idle to sleep changes zero
    # gate behavior. `phase_source` labels the one approximation: a running
    # loop day with a standing work order reads as work (loop_status cannot
    # tell day kinds apart — runtime's day_kind is the exact fix).
    # ONE DERIVATION (contract-phases v2 §6.2): the phase comes from entity_phase — the same
    # snapshot /life_state serves, so /cognition, the tile and the phase bar never disagree.
    # `stopped` (the kill switch) and `idle` (awake, nothing of its own running) are served words
    # now; the old IDLE-IS-SLEEP fold painted an awake, visitable entity as asleep.
    phase_source = "actual"
    sleep_detail: Optional[str] = None
    phase: Optional[str]
    try:
        from ..entity_phase import publish as _publish_phase

        snap = _publish_phase(registry, name, "observed")
        phase = str(snap.get("phase") or "") or None
        if phase == "work" and (((snap.get("work") or {}).get("current")) or {}).get("kind") == "work_order" and not loop.get("day_kind"):
            phase_source = "derived"
        if phase == "sleep":
            ends = (snap.get("sleep") or {}).get("ends")
            mode_word = str(st.get("mode") or "")
            sleep_detail = "dreaming" if mode_word == "dreaming" else ("bounded" if ends and ends != "when maintenance is done" else "resting")
    except Exception as e:  # noqa: BLE001 - labeled, never a silent phase
        warnings.append(f"#FALLBACK phase derivation unavailable: {e}")
        phase = "stopped" if stopped else None
    # SETTLING (adversary P2-1): the state file is intent/authority; the loop
    # honors it at tick boundaries only — a fresh state write beside an older
    # loop heartbeat is "settling", not a contradiction. Lexicographic ISO
    # compare (both aware-UTC by the writers).
    settling = False
    try:
        changed_at = str(st.get("changed_at") or "")
        loop_at = str(loop.get("updated_at") or "")
        if changed_at and loop_at and bool(loop.get("running")) and changed_at > loop_at:
            settling = True
    except Exception:
        pass

    # WORKING = executing right now (adversary P1-2/P1-5): loop mid-day, a
    # visit turn IN FLIGHT (the stored run status is a last-write claim — a
    # host crash mid-drive leaves status="running" at rest forever), or a
    # chat turn in flight. A parked/orphaned run is present, not working.
    working = bool(loop.get("running") and loop.get("phase") == "day") or visit_in_flight or chat_in_flight
    # Kept apart from `warnings` so /cognition serves its warnings in their historical order.
    rest_warning: Optional[str] = None
    if (
        bool(visit.get("open"))
        and str(visit.get("status") or "") == "running"
        and not visit_in_flight
    ):
        rest_warning = (
            "#FALLBACK visit run rests at status=running with no drive in flight "
            "(interrupted mid-turn?) — resume it with POST /visit/{run_id}/tick"
        )
    return {
        "loop": loop,
        "visit": visit,
        "visit_in_flight": visit_in_flight,
        "st": st,
        "chat": chat,
        "chat_open": chat_open,
        "chat_in_flight": chat_in_flight,
        "state_word": state_word,
        "stopped": stopped,
        "phase": phase,
        "phase_source": phase_source,
        "sleep_detail": sleep_detail,
        "resting": resting,
        "settling": settling,
        "working": working,
        "warnings": warnings,
        "rest_warning": rest_warning,
    }


@router.get("/{name}/cognition")
def entity_cognition(name: str) -> Dict[str, Any]:
    """The B3 spend wire (operator: "unclear when it's working and
    consuming credits"; dispatch c1340 2c — observer's board tile and the
    entity app's meter both consume this): ONE read serving working-now +
    tick phase + real token spend.

    - working: loop mid-day OR a live visit run executing (never fabricated
      — both inputs are pid-checked/store-read state).
    - loop: the pid-cross-checked loop status verbatim (phase/running/
      stop_requested/stopped_by ride through).
    - visit: the durable visit status (open/run_id/status/turn_n).
    - spend: BILLED usage folded from the per-home run ledger's completed
      llm_call records (result.usage.total_tokens — the entity LLM handler
      records it on every call), lifetime across the home store + the live
      visit run tree. HONEST GAP: the own-time loop runs home-direct
      (ChatSession, no run ledger), so loop cognition is NOT in these
      numbers yet — labeled #FALLBACK, never estimated here (the entity
      app's input-side estimate remains its own labeled surface until
      runtime's loop-usage half lands).
    - drives: the cognition-health ratios (questions open/resolved,
      problems open/repaired, interests open/explored) from memory's
      cognition_health — the same ladder + diary convention the card
      compositor reads. Render-when-present: absent (with a labeled
      warning) when the engine predates the read OR the read fails."""
    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug

    # Maintenance window: refuse UP FRONT (this endpoint folds per-source
    # failures into labeled warnings by design — a held home would degrade
    # into a half-truthful 200 instead of the honest 409 every other door
    # answers; the hold outranks the degradation contract).
    registry._refuse_if_held(manifest.slug)

    from ..entities import derived_liveness

    now = _live_now(registry, name, home_dir)
    loop = now["loop"]
    visit = now["visit"]
    st = now["st"]
    chat_open = now["chat_open"]
    state_word = now["state_word"]
    phase = now["phase"]
    phase_source = now["phase_source"]
    sleep_detail = now["sleep_detail"]
    resting = now["resting"]
    settling = now["settling"]
    warnings: List[str] = list(now["warnings"])

    lifetime = {"llm_calls": 0, "tool_calls": 0, "tokens_total": 0, "runs": 0}
    live_visit: Optional[Dict[str, Any]] = None
    try:
        er = registry.get_entity_runtime(manifest.slug)
        runs = er.run_store.list_runs(limit=500) or []
        if len(runs) >= 500:
            warnings.append("#TRUNCATION lifetime spend folds the newest 500 runs — older runs uncounted")
        ids = [str(getattr(r, "run_id", "") or "") for r in runs if getattr(r, "run_id", None)]
        metrics = er.ledger_store.metrics_many(ids) if ids else {}
        for rid in ids:
            m = metrics.get(rid) or {}
            lifetime["llm_calls"] += int(m.get("llm_calls") or 0)
            lifetime["tool_calls"] += int(m.get("tool_calls") or 0)
            lifetime["tokens_total"] += int(m.get("tokens_total") or 0)
        lifetime["runs"] = len(ids)
        live_run_id = str(visit.get("run_id") or "") if visit.get("open") else ""
        if live_run_id:
            tree = [live_run_id] + [
                rid for rid, r in zip(ids, runs)
                if str(getattr(r, "parent_run_id", "") or "") == live_run_id
            ]
            lv = {"run_id": live_run_id, "llm_calls": 0, "tool_calls": 0, "tokens_total": 0}
            for rid in tree:
                m = metrics.get(rid) or {}
                lv["llm_calls"] += int(m.get("llm_calls") or 0)
                lv["tool_calls"] += int(m.get("tool_calls") or 0)
                lv["tokens_total"] += int(m.get("tokens_total") or 0)
            live_visit = lv
    except Exception as e:  # noqa: BLE001 - a spend read must not 500 the indicator
        warnings.append(f"#FALLBACK spend fold unavailable: {e}")

    # Loop spend (runtime 1154194): the loop records cumulative usage into
    # <home>/loop_spend.json after every tick — fold it in and the honest
    # #FALLBACK drops. Counters start at zero for pre-upgrade homes (the
    # ledger-less past is honestly unknowable — labeled, not estimated).
    loop_spend: Optional[Dict[str, Any]] = None
    try:
        from abstractruntime.identity.life import read_loop_spend

        ls = read_loop_spend(home_dir) or {}
        loop_spend = {
            "llm_calls": int(ls.get("llm_calls") or 0),
            "tool_calls": int(ls.get("tool_calls") or 0),
            "tokens_total": int(ls.get("tokens_total") or 0),
            "ticks": int(ls.get("ticks") or 0),
            "updated_at": ls.get("updated_at"),
        }
        lifetime["llm_calls"] += loop_spend["llm_calls"]
        lifetime["tool_calls"] += loop_spend["tool_calls"]
        lifetime["tokens_total"] += loop_spend["tokens_total"]
    except ImportError:
        if bool(loop.get("running")):
            warnings.append(
                "#FALLBACK loop cognition spend not included: this runtime predates "
                "read_loop_spend — upgrade abstractruntime to fold loop usage"
            )
    except Exception as e:  # noqa: BLE001
        warnings.append(f"#FALLBACK loop spend unreadable: {e}")

    working = now["working"]
    if now["rest_warning"]:
        warnings.append(now["rest_warning"])
    # Drive ratios (G1, cognition-health directive 2026-07-18): memory's
    # cognition_health fold over the home's full ladder — the same ladder,
    # diary convention, and ref-attr set the card compositor reads (the
    # cross-key divergence was fixed engine-side same-day), so this wire,
    # the card, and any bar agree by construction. RENDER-WHEN-PRESENT:
    # version skew or a read failure drops the key with a labeled warning —
    # absent until the source exists, never derived (the c2801 contract).
    #
    # SEQ-KEYED CACHE (sharedgraph adversary P0: these engine folds measured
    # ~90s on a 216-drive live home, and /cognition is POLLED — uncached,
    # one 5s poller stacks 90s reads into the shared sync threadpool until
    # every route stalls). The folds are PURE reads of the store, so the
    # journal seq IS the invalidation key: same seq = identical result by
    # construction; serve the cached fold and never touch the store twice
    # for one state of the world.
    drives: Optional[Dict[str, Any]] = None
    cached_pressure: Optional[Dict[str, Any]] = None
    try:
        from ..entities import MaintenanceHoldActive

        home = registry.get_home(name)
        seq_now = int(home.memory.current_seq())
        cache_hit = _DRIVES_CACHE.get(manifest.slug)
        if cache_hit is not None and cache_hit[0] == seq_now:
            drives = cache_hit[1]
            cached_pressure = cache_hit[2]
        else:
            drives = home.cognition_drives()
            cached_pressure = None  # recomputed below when drives exist
        if drives is None:
            warnings.append(
                "#FALLBACK drive ratios unavailable: this engine predates "
                "cognition_health — upgrade abstractmemory"
            )
    except MaintenanceHoldActive:
        # A hold armed mid-request outranks the degradation contract (the
        # route's own up-front rule) — refuse as every other door does.
        raise
    except Exception as e:  # noqa: BLE001 - a drives read must not 500 the indicator
        warnings.append(f"#FALLBACK drive ratios unreadable: {e}")

    out: Dict[str, Any] = {
        "working": working,
        "phase": phase,
        # phase_source: "actual" or "derived" (work approximated from the
        # standing work order until loop_status carries day_kind).
        "phase_source": phase_source,
        # sleep_detail: resting | dreaming | bounded — a resting default
        # never overclaims consolidation (c203 wave-1 honesty).
        **({"sleep_detail": sleep_detail} if sleep_detail else {}),
        "resting": resting,
        # paused => stopped; everything else => alive (documented mapping,
        # binary by construction — c1559 spelling point 2).
        "liveness": derived_liveness(state_word),
        # AUTHORITY RULE (adversary P2-1, served not commented): the state
        # file is the operator's INTENT and the coordination authority; the
        # loop honors it at tick boundaries — `settling` marks that window.
        "settling": settling,
        "authority": "state=intent (authoritative); loop/visit=actuality; settling=true while actuality catches up",
        "state": {
            "state": state_word,
            "liveness": derived_liveness(state_word),
            "mode": st.get("mode"),
            "reason": st.get("reason"),
            "changed_at": st.get("changed_at"),
            **({"warning": st.get("warning")} if st.get("warning") else {}),
        },
        "loop": loop,
        "visit": visit,
        "chat_open": chat_open,
        # ARMED ≠ IN-PHASE (semantics c1436): this is the GRANT axis —
        # phases.personal activation from <home>/phases.yaml (runtime
        # read_personal_grant, fail-closed). The current phase is the
        # separate fact above.
        "personal": _personal_grant_block(home_dir, registry=registry, manifest=manifest),
        "spend": {
            "lifetime": lifetime,
            "live_visit": live_visit,
            "loop": loop_spend,
            "source": "home-run-ledger+loop-spend" if loop_spend is not None else "home-run-ledger",
        },
    }
    if drives is not None:
        out["drives"] = drives
        # DRIVE PRESSURE (laurent c203: >20 standing drives must never just
        # "hang there"). SURFACED SIGNAL ONLY — never an auto-action (the
        # own-time cost ruling stands until the operator answers the fork).
        # The counts come from MEMORY'S ENGINE READ (drive_pressure — one
        # deterministic composition of every standing drive set, exact
        # counts, believed-rows both sides; their c215 ship) and the ruled
        # threshold is IMPORTED (DRIVE_PRESSURE_BOUND — one source, never a
        # second copy of the 20; the SELF_FRACTION_FLOOR law). The engine
        # deliberately takes no position on which phase answers pressure —
        # `should`/`idle` are the gateway's serve-side gate semantics:
        # tasks/work order => work, else personal; idle = pressure while
        # resting with no process. wake_reasons is limit-clipped at 20 and
        # structurally cannot see ">20" — never a threshold source.
        try:
            from abstractruntime.integrations.abstractmemory.memory_facade import DRIVE_PRESSURE_BOUND, drive_pressure as _engine_pressure

            import os as _os_dp

            env_t = (_os_dp.getenv("ABSTRACTGATEWAY_DRIVE_PRESSURE_THRESHOLD") or "").strip()
            threshold = int(env_t) if env_t else int(DRIVE_PRESSURE_BOUND)

            if cached_pressure is not None:
                pressure = cached_pressure
            else:
                from ..entities import DIARY_SCOPE, LIFE_SCOPE, SELF_SCOPE

                eid = home.entity_id
                pressure = _engine_pressure(
                    home.store, home.journal,
                    scopes=[(SELF_SCOPE, eid), (DIARY_SCOPE, eid), (LIFE_SCOPE, eid)],
                )
                # Both folds computed for THIS seq — cache them together.
                _DRIVES_CACHE[manifest.slug] = (seq_now, drives, pressure)
            counts = {
                k: int(v) for k, v in pressure.items()
                if isinstance(v, (int, float)) and k != "total_open"
            }
            over = sorted(k for k, n in counts.items() if n > threshold)
            if over:
                has_tasks = False
                try:
                    from ..entity_tasks import count_pending

                    has_tasks = count_pending(home_dir) > 0
                except Exception:  # noqa: BLE001
                    pass
                has_order = False
                try:
                    from abstractruntime.identity.life import read_work_order

                    has_order = bool(read_work_order(home_dir))
                except Exception:  # noqa: BLE001
                    pass
                dp: Dict[str, Any] = {
                    "over": over,
                    "counts": counts,
                    "total_open": int(pressure.get("total_open") or 0),
                    "threshold": threshold,
                    "should": "work" if (has_tasks or has_order) else "personal",
                    "idle": bool(phase == "sleep" and sleep_detail == "resting"),
                    "note": pressure.get("note"),
                }
                # COUNT-WEIGHTED GROUPS (laurent 277; memory c296 fold key):
                # drive_pressure()['groups'] clusters similar drives so a
                # family of 12 similar questions surges above a lone one.
                # Render-when-present passthrough — a group is a VIEW over
                # the open drives (counts byte-unchanged), largest-first,
                # computed by the same clustering the sleep miner runs.
                groups = pressure.get("groups")
                if isinstance(groups, list) and groups:
                    dp["groups"] = groups
                out["drive_pressure"] = dp
        except ImportError:
            warnings.append(
                "#FALLBACK drive pressure unavailable: this engine predates "
                "drive_pressure — upgrade abstractmemory"
            )
            _DRIVES_CACHE[manifest.slug] = (seq_now, drives, None)
        except Exception as e:  # noqa: BLE001 - pressure is a signal, never a 500
            warnings.append(f"#FALLBACK drive pressure unreadable: {e}")
    if warnings:
        out["warnings"] = warnings
    return out


def _personal_grant_block(home_dir: Any, *, registry: Any = None, manifest: Any = None) -> Dict[str, Any]:
    try:
        from abstractruntime.identity.life import personal_grant_refusal, read_personal_grant
    except ImportError:
        return {"mode": None, "source": "not-recorded",
                "note": "#FALLBACK this runtime predates phases.yaml — grant axis unavailable"}
    grant = read_personal_grant(home_dir)
    refusal = personal_grant_refusal(grant)
    armed = refusal is None
    if registry is not None and manifest is not None and not armed:
        _maybe_mark_grant_expired(registry, manifest, grant)
    return {**grant, "armed": armed, "refusal": refusal, "source": "phases.yaml"}


def _maybe_mark_grant_expired(registry: Any, manifest: Any, grant: Dict[str, Any]) -> None:
    """The timer's own act, recorded (conformance adversary P2: the kind was
    declared with no writer — a lapsing grant was biographically invisible).
    Per semantics c1443: recorded by whichever process DETECTS expiry at a
    read boundary, payload carrying the lapsed expires_at; detectors dedup
    on (entity, expires_at)."""
    if str(grant.get("mode") or "") != "timer":
        return
    expires_at = str(grant.get("expires_at") or "").strip()
    if not expires_at:
        return
    from datetime import datetime, timezone

    try:
        deadline = datetime.fromisoformat(expires_at)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) < deadline:
            return  # timer still live — the refusal came from something else
    except ValueError:
        return  # unreadable expiry is a config problem, not a timer act
    try:
        from ..entity_replay import record_host_marker

        # Dedup on (entity, expires_at) INSIDE the marker lock (adversary
        # P2-1: a route-side scan-then-append raced concurrent reads and
        # cross-process writers into double markers).
        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="personal_grant_expired",
            journal_seq=int(home.memory.current_seq()),
            details={"channel": "timer", "expires_at": expires_at, "granted_by": grant.get("granted_by")},
            dedup_field="expires_at",
        )
    except Exception:
        pass  # detection is observability — a marker failure never blocks a read


@router.get("/{name}/life_state")
def get_entity_life_state(name: str):
    """The phase bar's one read (contract-phases v2 §1; operator ruling 2026-11-08).

    `phase` is exactly one of visit | work | personal | sleep | stopped | idle, derived in ONE
    place (`entity_phase.derive`, shared with /cognition and the tile); `toggles` are the work and
    personal permissions; `stopped` is the kill switch; `since` is the phase's entry; `sentence`
    one plain line (no clock time); `next`, `blocked` (with a `retry` action), `can` (what a person
    may ask for now, each with its sentence when not allowed) and the `visit`/`work`/`sleep`
    sub-objects. `rev` versions the whole snapshot (monotonic per home, across restarts); a new
    rev is announced once as a `phase_changed` host marker on the replay stream. The existing
    fields (posture, chat_open, chat_id, state_mode, state_reason, own_time_running,
    own_time_phase, visit_run_id) keep their meaning; posture gains "idle". `state` follows the
    phase: `paused` while stopped, `asleep` in a sleep, `awake` otherwise (a visit's posture and a
    gate sleep are not sleeps; GET /state serves the written record).

    A read is also the observation point: a change made inside the own-time loop (or a timer
    expiry, a crashed loop) is versioned and announced by the read that finds it."""
    if _phase_manifest_or_none(name) is None:
        return _not_found(name)
    return _life_state_body(name)


# ------------------------------------------------------------ phases (contract-phases v2)
# The phase bar's routes (operator ruling 2026-11-08; root untracked/entity-phases-2026-11-08/
# CONTRACT-phases.md): POST /lifecycle (the kill switch: stop | resume | retry) and
# PUT /life_state/toggles. Both are admin-only (security/authorization.py) and read their raw
# body themselves, so a malformed body answers the contract's 422, never FastAPI's list shape.

_PHASE_SENTENCES = {
    "invalid_body": "The request body is not valid JSON.",
    "invalid_toggles": "Say whether he may have his own time: personal, true or false.",
    "unknown_field_work": "There is no work switch: work starts when a job is queued.",
    "invalid_action": "The action is stop, resume or retry.",
    "stopped_use_resume": "Stopped. Resume him first, then choose what he may do.",
}


def _phase_refusal(status: int, code: str, message: str, life_state: Optional[Dict[str, Any]]):
    """Every new-route refusal: `{code, detail: {reason_code, message, life_state}}` plus the
    X-Gateway-Error-Code header (contract-phases §7)."""
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=status,
        content={"code": code, "detail": {"reason_code": code, "message": message, "life_state": life_state}},
        headers={"X-Gateway-Error-Code": code},
    )


def _deprecate(response: Optional[Response], successor: str) -> None:
    """A deprecated lifecycle route names its successor (contract-phases v2 §6.3)."""
    if response is not None:
        response.headers["Deprecation"] = "true"
        response.headers["Link"] = f'</api/gateway/entities/{{name}}/{successor}>; rel="successor-version"'


def _phase_manifest_or_none(name: str) -> Any:
    try:
        return _registry().manifest_for(name)
    except (KeyError, ValueError):
        return None


def _not_found(name: str):
    return _phase_refusal(404, "entity_not_found", f"There is no entity named {name}.", None)


async def _json_object(request: Request) -> Optional[Dict[str, Any]]:
    try:
        raw = await request.body()
        data = json.loads(raw.decode("utf-8") if raw else "")
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _life_state_body(name: str, cause: str = "observed") -> Dict[str, Any]:
    from ..entity_phase import publish

    return publish(_registry(), name, cause)


@router.put("/{name}/life_state/toggles")
async def put_entity_life_state_toggles(name: str, request: Request):
    """The phase bar's one permission (contract-phases v3 D1): `{personal: bool}` — there is no
    work switch (`work` → 422 unknown_field).
    A toggle ALLOWS a phase, it never forces one: personal on starts own time when nothing else
    holds the phase (else when it frees); personal off ends own time at the loop's next boundary
    and never puts him to sleep. Same values again = a no-op."""
    from .. import entity_phase

    manifest = _phase_manifest_or_none(name)
    if manifest is None:
        return _not_found(name)
    body = await _json_object(request)
    if body is None:
        return _phase_refusal(422, "invalid_body", _PHASE_SENTENCES["invalid_body"],
                              await off_loop("light", _life_state_body, name))
    if "work" in body:
        # There is no work switch (contract v3 D1): work starts when a job is queued.
        return _phase_refusal(422, "unknown_field", _PHASE_SENTENCES["unknown_field_work"],
                              await off_loop("light", _life_state_body, name))
    if not body or set(body) - {"personal"} or any(type(v) is not bool for v in body.values()):
        return _phase_refusal(422, "invalid_toggles", _PHASE_SENTENCES["invalid_toggles"],
                              await off_loop("light", _life_state_body, name))
    registry = _registry()
    try:
        return await off_loop("heavy", lambda: entity_phase.set_toggles(
            registry, name, personal=body.get("personal")))
    except entity_phase.ToggleRefused as e:
        if e.code == "entity_archived":
            from ..entity_access import EntityArchivedError

            message = EntityArchivedError(manifest.slug).message
        else:
            message = _PHASE_SENTENCES["stopped_use_resume"]
        return _phase_refusal(409, e.code, message, await off_loop("light", _life_state_body, name))


@router.post("/{name}/lifecycle")
async def post_entity_lifecycle(name: str, request: Request):
    """The kill switch (contract-phases §3): `stop` is instant and unconditional (fence first,
    cancellation signalled at once, each teardown on its own, a per-item report); `resume`
    clears stopped and re-derives from the toggles (never restores a sleep); `retry` re-runs the
    gateway's reconcile after a crash or a failed start."""
    from ..entity_access import EntityArchivedError, refuse_if_entity_archived, users_path_of
    from .. import entity_phase

    manifest = _phase_manifest_or_none(name)
    if manifest is None:
        return _not_found(name)
    body = await _json_object(request)
    if body is None:
        return _phase_refusal(422, "invalid_body", _PHASE_SENTENCES["invalid_body"],
                              await off_loop("light", _life_state_body, name))
    action = body.get("action")
    reason = body.get("reason")
    if action not in ("stop", "resume", "retry") or set(body) - {"action", "reason"} or (
        reason is not None and not isinstance(reason, str)
    ):
        return _phase_refusal(422, "invalid_action", _PHASE_SENTENCES["invalid_action"],
                              await off_loop("light", _life_state_body, name))
    registry = _registry()
    if action in ("resume", "retry"):
        try:
            refuse_if_entity_archived(manifest.slug, users_path=users_path_of(registry))
        except EntityArchivedError as e:
            return _phase_refusal(409, "entity_archived", e.message, await off_loop("light", _life_state_body, name))
    if action == "stop":
        return await off_loop("heavy", lambda: entity_phase.stop(registry, name, reason=str(reason or "")))
    if action == "resume":
        return await off_loop("heavy", lambda: entity_phase.resume(registry, name, reason=str(reason or "")))
    return await off_loop("heavy", lambda: entity_phase.retry(registry, name))



# Track record, reputation, acquaintances (ADR 0052 sections 5, 6 and 11; framework backlog 1119):
# derived by the runtime from the home's own records, passed through unchanged
# (entity_record.py). Reads: anyone who may see the entity (the router's visibility guard).


@router.get("/{name}/track-record")
async def get_entity_track_record(name: str, since: Optional[str] = None) -> Dict[str, Any]:
    """The entity's track record (`TrackRecord`): sessions, runs, successes, failures, cancelled,
    in progress, tokens, per task kind, the last outcomes, `basis`. `since` (ISO-8601) keeps what
    started at or after it."""
    from ..entity_record import entity_track_record_answer, parse_since

    after = parse_since(since)
    registry = _registry()
    return await off_loop("heavy", entity_track_record_answer, registry, name, since=after)


@router.get("/{name}/reputation")
async def get_entity_reputation(name: str) -> Dict[str, Any]:
    """The entity's reputation (`Reputation`): trust per task kind with its support, the overall
    cell, the evidence (last outcomes), `basis`."""
    from ..entity_record import entity_reputation_answer

    registry = _registry()
    return await off_loop("heavy", entity_reputation_answer, registry, name)


@router.get("/{name}/acquaintances")
async def get_entity_acquaintances(name: str) -> Dict[str, Any]:
    """The entities and humans the entity interacted with (`Acquaintances`), with `not_counted`."""
    from ..entity_record import entity_acquaintances_answer

    registry = _registry()
    return await off_loop("heavy", entity_acquaintances_answer, registry, name)


def _chat_host():
    from ..entity_chat import EntityChatHost

    svc = get_gateway_service()
    host = getattr(svc, "entity_chat_host", None)
    if isinstance(host, EntityChatHost):
        return host
    # GatewayService is a frozen dataclass — the host is constructed by the
    # service factory; this fallback covers only hand-built services and is
    # per-request (sessions would not survive across requests), so refuse
    # loudly rather than serving an amnesiac chat surface.
    raise HTTPException(
        status_code=503,
        detail="entity chat host not initialized on this gateway service (factory wiring missing)",
    )


class OpenChatRequest(BaseModel):
    # None = the entity's own mind (substrate.yaml in its home), then the
    # gateway's text route (round 3); refusal only without any text model.
    provider: Optional[str] = Field(default=None, description="abstractcore provider (None = the entity's own mind, else the gateway's text route)")
    model: Optional[str] = Field(default=None, description="Chat model (None = the entity's own mind, else the gateway's text route)")
    base_url: Optional[str] = Field(default=None, description="Endpoint override (None = the text route's own endpoint for its provider, else the provider's address)")
    participants: Optional[List[str]] = Field(default=None, description='Who is present, e.g. ["person:laurent"]; default person:operator')
    context_window: Optional[int] = Field(
        default=None,
        description="Declared window (None = the wide default 65536)",
    )
    shelf_size: Optional[int] = Field(
        default=None,
        description="Recall shelf seats (None = the wide default 50 — "
        "maintainer 2026-07-09: widened so the entity retrieves enough memories to function)",
    )
    max_output_tokens: Optional[Any] = Field(
        default=None,
        deprecated=True,
        description="REMOVED in 0.11.1 and ignored: the gateway never caps an entity's output "
        "(the model works at its full capacity). A request still sending it opens normally and the "
        "response carries a one-line `deprecation`.",
    )
    enable_tools: bool = Field(default=True, description="Entity tools per the home's tool_policy.yaml (ruled defaults: the full set)")
    enable_workspace: bool = Field(
        default=False,
        description="Deprecated no-op (2026-07-11 ruling: workspace tools are in the default grant; narrow via tool_policy.yaml)",
    )


class ChatTurnRequest(BaseModel):
    text: str = Field(..., description="What you say to the entity this turn")
    speaker: Optional[str] = Field(
        default=None,
        description="Shared-room voice attribution (namespace:name, e.g. agent:ariadne). "
        "The speaker joins the session's participants and the turn is stamped to their "
        "voice; omitted = the session opener's voice.",
    )


class CloseChatRequest(BaseModel):
    reflect: bool = Field(default=True, description="Run the session-end reflection (feelings move there)")


@router.post("/{name}/chat/open", dependencies=_PAUSE_GATED)
async def open_entity_chat(name: str, req: OpenChatRequest) -> Dict[str, Any]:
    """Open a hosted chat session (the web chat's backend — a2a 0007, the
    maintainer's chat drawer). Hosts the SAME ChatSession the `entity chat`
    CLI runs: auto-yield of the own-time loop (bounded wait; 409 on
    timeout), prelude refusal aborts verbatim, one live session per home.
    Operator-authed like every entity write surface."""
    from ..entity_chat import ChatOpenRefused
    from fastapi.concurrency import run_in_threadpool

    # One life, one summon — BOTH lanes (conformance adversary): a parked
    # durable visit holds no lease between requests, so a chat open used to
    # succeed beside it and the durable visit's turns then 409'd on the
    # chat's held lease. The mirror of loop/start's durable check.
    try:
        durable = _visit_host().status(name)
        if durable.get("open"):
            raise HTTPException(
                status_code=409,
                detail=f"a durable visit is open on this entity (run {durable.get('run_id')!r}) — "
                "continue it with /visit/{run_id}/turn or close it first; one life, one summon",
            )
    except HTTPException:
        raise
    except Exception:
        pass  # no visit host on this service shape

    try:
        out = await off_loop("heavy",
            _chat_host().open,
            name,
            provider=req.provider,
            model=req.model,
            base_url=req.base_url,
            participants=req.participants,
            context_window=req.context_window,
            shelf_size=req.shelf_size,
            enable_tools=req.enable_tools,
            enable_workspace=req.enable_workspace,
        )
    except ChatOpenRefused as e:
        if e.code:
            return _visit_refused_response(e)
        raise HTTPException(status_code=e.status, detail=e.detail)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        kind = _provider_error_name(e)
        if kind is None:
            raise
        raise HTTPException(
            status_code=502,
            detail=f"the mind's provider refused the open ({kind}: {e}) — nothing was opened; "
            "check the provider/model (substrate) is loaded and retry, or swap the substrate",
        )
    if req.max_output_tokens is not None and isinstance(out, dict):
        out["deprecation"] = (
            "max_output_tokens is ignored (removed in 0.11.1): the gateway never caps an entity's output"
        )
    return out


def _provider_error_name(e: BaseException) -> Optional[str]:
    """Boundary-safe provider-error detection (0059: no abstractcore import;
    the MRO NAMES are the duck type). Production finding from the live
    drive: a refused provider call (model unloaded, upstream 400) rendered
    as "Internal error" 500 — dishonest for the operator; the refusal must
    name WHICH side refused and the next act (the refusal-string rule)."""
    for cls in type(e).__mro__:
        if cls.__name__ in ("ProviderError", "ProviderAPIError", "InvalidRequestError", "AbstractCoreError", "ModelNotFoundError"):
            return cls.__name__
    return None


@router.post("/{name}/chat/{chat_id}/turn", dependencies=_PAUSE_GATED)
async def entity_chat_turn(name: str, chat_id: str, req: ChatTurnRequest) -> Dict[str, Any]:
    """One honest turn. The response's `tools_ran` is DRIVER-AUTHORED
    (the marker-imitation lesson: what actually executed is a data field,
    never derived from the reply prose)."""
    del name  # the chat_id is the session key; the path keeps URLs readable
    from ..entity_chat import ChatOpenRefused
    from fastapi.concurrency import run_in_threadpool

    try:
        return await off_loop("watchers",
            lambda: _chat_host().turn(chat_id, req.text, speaker=req.speaker)
        )
    except ChatOpenRefused as e:
        if e.code:
            return _visit_refused_response(e)
        raise HTTPException(status_code=e.status, detail=e.detail)
    except RuntimeError as e:
        # The driver's memory-failure posture: the failed turn formed
        # nothing; the session should close so nothing corrupts.
        raise HTTPException(status_code=500, detail=f"memory failed this turn: {e} — close the session; his memory is intact")
    except Exception as e:  # noqa: BLE001
        kind = _provider_error_name(e)
        if kind is None:
            raise
        raise HTTPException(
            status_code=502,
            detail=f"the mind's provider refused this turn ({kind}: {e}) — the turn formed nothing; "
            "check the provider/model (substrate) is loaded and retry, or swap the substrate",
        )


@router.get("/{name}/chat/{chat_id}/transcript")
def entity_chat_transcript(name: str, chat_id: str) -> Dict[str, Any]:
    """The shared room's common view: every voice's turns, in order (pure
    read; any participant or UI can poll it to render the whole room)."""
    del name
    from ..entity_chat import ChatOpenRefused

    try:
        return _chat_host().transcript(chat_id)
    except ChatOpenRefused as e:
        if e.code:
            return _visit_refused_response(e)
        raise HTTPException(status_code=e.status, detail=e.detail)


@router.post("/{name}/chat/{chat_id}/close")
async def close_entity_chat(name: str, chat_id: str, req: Optional[CloseChatRequest] = None) -> Dict[str, Any]:
    """End the visit: reflection pass (feelings move), close summary, home
    closed, the own-time loop woken if the open yielded it."""
    from ..entity_chat import ChatOpenRefused
    from fastapi.concurrency import run_in_threadpool

    try:
        out = await off_loop("heavy",
            _chat_host().close, chat_id, reflect=bool(req.reflect) if req is not None else True
        )
    except ChatOpenRefused as e:
        if e.code:
            return _visit_refused_response(e)
        raise HTTPException(status_code=e.status, detail=e.detail)
    # CLOSE FIRES THE QUEUE HEAD (queue contract invariant 11) — background
    # thread: the closing response never waits on the next summon executing.
    _fire_queue_admission(name)
    return out


@router.get("/{name}/chat")
def entity_chat_status(name: str) -> Dict[str, Any]:
    """Is a visit open on this home right now? (one life, one summon)"""
    try:
        return _chat_host().status(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))


@router.get("/{name}/seat")
def entity_seat(name: str) -> Dict[str, Any]:
    """The held conversation seat, or {held: false} (conversation-seat plan,
    item 6). A read surface for the drawer's start-screen occupancy line — a
    human sees whether someone is already talking to this entity before
    summoning. Pure read; never mutates the seat."""
    svc = get_gateway_service()
    registry = _registry()
    try:
        home = registry.get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    view = _seat_view(svc, registry, name, home.manifest.slug)
    view["entity_id"] = home.entity_id
    return view


class SummonEntityRequest(BaseModel):
    conversation: Optional[bool] = Field(default=None, strict=True, description="Opt in to public conversational updates")
    # Boundary validation (flow c5253 P1-3): an empty prompt used to be
    # accepted here and die 2.5s later inside the run as "MEMORY_PROBE
    # op=probe requires payload.cue" — engine jargon for an input the door
    # can check. min_length rejects ""; the route additionally strip-checks
    # (whitespace-only passes min_length but is the same empty stimulus).
    prompt: str = Field(..., min_length=1, description="The work brief for this session")
    flow_id: Optional[str] = Field(default=None, description="Target flow (default: the gateway's default bundle entrypoint)")
    bundle_id: Optional[str] = Field(default=None)
    bundle_version: Optional[str] = Field(default=None)
    session_id: Optional[str] = Field(default=None, description="Durable session id (default: a fresh entity-scoped session)")
    input_data: Optional[Dict[str, Any]] = Field(default=None, description="Extra flow input pins")
    prelude_budget: int = Field(default=1600, description="Token budget for the identity prelude render")
    diary_tail: int = Field(default=3, description="Diary entries offered to the prelude")
    gradation_top_k: int = Field(default=5, description="Standing entries offered to the prelude")
    context_window_tokens: Optional[int] = Field(
        default=None,
        description=(
            "Declared model context window; 50k is the RECOMMENDED working size and "
            "200k the soft ACCEPTABLE ceiling (operator 2026-08-01: 'it is acceptable "
            "to go to 200k context, but ideally, let's have a (soft) recommended "
            "target of 50k tokens' — recommendations, not walls: smaller and larger "
            "windows are accepted with a labeled warning, growth is never blocked)"
        ),
    )
    # Conversation-seat plan item 2: the caller's DECLARED kind drives the
    # priority matrix (human preempts agent holders; agents never displace).
    # Absent = agent — an undeclared caller never preempts (fails toward the
    # human). The declaration is etiquette-bound + audit-trailed (markers
    # carry principal + kind) until GW-H per-agent principals make it
    # structural. Human surfaces (the drawer, the TUI) declare "human".
    caller_kind: Optional[str] = Field(
        default=None,
        pattern="^(human|agent)$",
        description='Who is summoning: "human" (may preempt an agent-held seat) or "agent" (default; waits)',
    )
    # decision:summon-queue-v1 (contract §1/§5): queueing is EXPLICIT opt-in —
    # without queue=true, a held seat answers today's 409 + retry_after_s
    # byte-unchanged (agent probes that should fail fast keep failing fast;
    # silent queueing would time-shift agent traffic into a human's session).
    # park=true is the "leave it with her" posture: the entry persists without
    # a polling client (it IS the mailbox drop) and the answer lands in the
    # durable session.
    queue: bool = Field(default=False, description="If the seat is held, wait in the door queue (202 + poll) instead of a 409")
    mentions: Optional[List[str]] = Field(
        default=None,
        description=(
            "The other entities this message mentions: the composer's chips (names or slugs, as sent to POST "
            "/sessions/{id}/mentions), never parsed from the text, the same as POST /runs/start. The summoned "
            "entity is told, last before the person's words, that they answer this message themselves and that, "
            "unless the user addressed it directly, it replies with an empty message. Naming the summoned entity "
            "itself mentions nobody else. A name that is not a "
            "visible entity is 404 `entity_not_found`."
        ),
    )
    park: bool = Field(default=False, description="With queue=true: leave the message with the entity (no polling client expected; exempt from poll-silence reaping)")


# ------------------------------------------------------- one life, one summon
# flow c5260 P1-B foundation + conversation-seat plan slice 2 + the queue
# (decision:summon-queue-v1): the seat record, TTL liveness, the priority
# matrix, and the per-slug guard RLock live in `entity_seat.py`; the queue
# store lives in `entity_queue.py`. This file owns the HTTP shapes, the
# markers, and the admission executor (which re-runs the whole summon path
# for a stored payload). Seat + queue files stay gateway bookkeeping
# OUTSIDE the home (door-local facts, like .host_stream; they must not
# travel on directory copy).
from ..entity_seat import summon_guard_lock as _summon_guard_lock


def _cross_lane_occupancy(name: str) -> Optional[Dict[str, Any]]:
    """A live visit/chat holding this one life, for the /seat READ surface.

    Source: the VISITING POSTURE (asleep + mode=visiting — the one write
    every visit/chat open lands unconditionally, laurent dm#94), the same
    restart-surviving signal the summon door's own gate refuses on. ONE
    cheap file read — deliberately NOT the visit-host status probe: that
    builds the per-entity runtime on first touch (measured ~15s cold),
    which no read surface may cost. The chat host's in-memory status
    refines the lane label when it is live; otherwise the posture reads as
    the durable-visit lane."""
    registry = _registry()
    try:
        from abstractruntime.identity.life import read_entity_state

        manifest = registry.manifest_for(name)
        state = read_entity_state(registry.entities_dir / manifest.slug)
        if str(state.get("state") or "") != "asleep" or str(state.get("mode") or "") != "visiting":
            return None
    except Exception:
        return None  # a broken read must not break the read surface
    try:
        svc = get_gateway_service()
        chat_host = getattr(svc, "entity_chat_host", None)
        if chat_host is not None:
            st = chat_host.status(name)
            if bool(st.get("open")):
                return {
                    "lane": "chat",
                    "run_id": str(st.get("chat_id") or ""),
                    "session_id": str(st.get("session_id") or ""),
                }
    except Exception:
        pass
    return {"lane": "visit", "run_id": "", "session_id": "", "reason": str(state.get("reason") or "")}


def _seat_view(svc: Any, registry: Any, name: str, slug: str) -> Dict[str, Any]:
    """The GET /seat read surface (conversation-seat plan, item 6): the held
    seat block, or {held: false}. Feeds the drawer's start-screen occupancy
    line so a human sees 'someone is talking to <entity>' before summoning.
    Pure read. Folds all three lanes: an open visit/chat renders held with
    its lane; the summon seat renders with the full record (TTL included) —
    the same occupancy the guard consults, so read and door never disagree."""
    from ..entity_queue import queue_depth as _queue_depth

    # The roster's "someone waits at the door" fact (queue contract §20) —
    # served on every seat read, held or free.
    depth = _queue_depth(registry.entities_dir, slug)
    cross = _cross_lane_occupancy(name)
    if cross is not None:
        return {
            "held": True,
            "lane": cross["lane"],
            "run_id": cross["run_id"],
            "session_id": cross["session_id"],
            "status": "open",
            "queue_depth": depth,
        }
    seat = seat_occupancy(svc.host.run_store, registry.entities_dir, slug)
    if seat is None:
        return {"held": False, "queue_depth": depth}
    return {
        "held": True,
        "lane": "summon",
        "run_id": seat["run_id"],
        "session_id": seat["session_id"],
        "status": seat["status"],
        "run_live": seat["run_live"],
        "holder": seat["holder"],
        "holder_kind": seat["holder_kind"],
        "held_since": seat["held_since"],
        "renewed_at": seat["renewed_at"],
        "idle_ttl_s": seat["idle_ttl_s"],
        "ttl_remaining_s": seat["ttl_remaining_s"],
        "current_idle_deadline": _seat_idle_deadline(seat),
        "queue_depth": depth,
    }


def _declared_context_window(req: "SummonEntityRequest", input_data: Dict[str, Any]) -> Optional[int]:
    """The context window as DECLARED by the caller (explicit field, the
    flow's max_in_tokens pin, or _limits) — the gateway checks what it can
    see and never guesses what it cannot."""
    candidates = [req.context_window_tokens, input_data.get("max_in_tokens")]
    limits = input_data.get("_limits")
    if isinstance(limits, dict):
        candidates.extend([limits.get("max_input_tokens"), limits.get("max_tokens")])
    declared = [int(c) for c in candidates if isinstance(c, (int, float)) and not isinstance(c, bool) and int(c) > 0]
    return min(declared) if declared else None


@router.post("/{name}/summon", dependencies=_PAUSE_GATED)
def summon_entity(name: str, req: SummonEntityRequest):
    """Summon the entity into a work session (thin wrapper: identity comes
    from the authenticated principal here; `_summon_core` carries the whole
    door so the QUEUE ADMISSION executor can re-run it for a stored payload
    under the enqueuer's identity — decision:summon-queue-v1 §4)."""
    from fastapi.responses import JSONResponse

    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    caller_id = principal.user_id if principal is not None else "operator"
    from ..entity_settings_access import _is_entity_principal

    out = _summon_core(
        name,
        req,
        caller_id=caller_id,
        caller_kind=normalize_caller_kind(req.caller_kind),
        caller_is_person=principal is None or not _is_entity_principal(principal),
    )
    if isinstance(out, Response):
        return out  # a refusal already shaped (an unknown mentioned entity: 404 entity_not_found)
    if out.get("queued"):
        # Queued admission is 202 (contract §2): accepted for processing,
        # not yet a run. The body carries queue_id/position/poll.
        return JSONResponse(status_code=202, content=out)
    return out


def _summon_core(
    name: str,
    req: SummonEntityRequest,
    *,
    caller_id: str,
    caller_kind: str,
    from_queue_id: Optional[str] = None,
    svc: Any = None,
    registry: Any = None,
    caller_is_person: bool = False,
) -> Dict[str, Any]:
    """The whole summon door, identity-explicit.

    Order matters and is non-negotiable (a2a 0004 constraints):
    1. Render the identity prelude (a PURE read over the home).
    2. A REFUSED prelude aborts the summon — 409 with the reasons verbatim,
       no run started, no fallback to a truncated identity header.
    3. Start the run with the reserved-seats posture stamped host-side
       (`self_fraction > 0` — identity is always present; the deposit gate
       enforces it on every recall) and the channel-derived actor. The run
       is parked outside the tick loop until the SIGNED stamp (bound to the
       run id) is persisted, so no effect can ever execute against the home
       without a verified stamp.

    `caller_id`/`caller_kind` are EXPLICIT (never read from request context)
    so queue admission runs under the ENQUEUER's identity, not whoever's
    request happened to tick the queue. `from_queue_id` marks a queued
    attempt: it must never re-enqueue itself (its seat refusal propagates to
    the admission executor, which keeps the entry queued).
    """
    from abstractruntime.identity import render_summon_prelude

    from ..entity_chat import entity_recall_shelf_size
    from ..entity_gate import (
        CHANNEL_WORKPLACE,
        finalize_summon_stamp,
        mint_summon_stamp,
        summon_budget_profile,
    )

    # Whitespace-only prompts are the empty stimulus min_length can't catch
    # (P1-3, boundary validation belongs to the boundary).
    if not str(req.prompt or "").strip():
        raise HTTPException(status_code=422, detail="summon prompt must not be empty or whitespace-only")

    # svc/registry may be threaded in by queue admission (a background
    # thread has no request context — re-resolving there would swap a
    # per-principal home for the base service's, the multi-user hole).
    svc = svc if svc is not None else get_gateway_service()
    registry = registry if registry is not None else _registry()

    try:
        home = registry.get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # MENTIONS ROUTING IS STRUCTURAL (operator 2026-11-10; /runs/start's rule): the summoned entity answers when
    # the chips name it, name `agent`, or name nobody; chips that name only OTHER entities start no summon run (no
    # seat, no wake, no prelude): the person's turn is recorded on the session and those entities answer through
    # the mention door.
    if req.mentions:
        from ..entity_mentions import agent_mention_context, split_mentions

        def _names_this_entity(chip: Any) -> bool:
            try:
                return entity_slug(str(chip)) == home.manifest.slug
            except Exception:  # noqa: BLE001 - an invalid name is no self-mention (the resolver 404s it)
                return False

        _agent_named, _chips = split_mentions(req.mentions)
        _others_only = [c for c in _chips if not _names_this_entity(c)]
        if _others_only and not _agent_named and len(_others_only) == len(_chips):
            from fastapi.responses import JSONResponse as _JSONResponse

            try:
                agent_mention_context(registry, list(_others_only))
            except KeyError as e:
                from .session_mentions import _not_found as _mention_not_found

                return _mention_not_found(str(e.args[0]) if e.args else "")
            _sid = str(getattr(req, "session_id", "") or "").strip()
            if not _sid:
                return _JSONResponse(status_code=400, content={"detail": (
                    "A message addressed only to other entities needs a session_id: their answers are turns of that "
                    "conversation.")})
            from abstractruntime.core.run_origin import ORIGIN_KEY as _ORIGIN_KEY
            from abstractruntime.core.turn_author import PROMPT_AUTHOR_KEY as _PROMPT_AUTHOR_KEY

            from ..entity_mentions import person_author, record_person_turn
            from ..entity_visits import person_origin
            from ..security.principal import current_gateway_principal as _current_principal

            _turn = record_person_turn(svc, session_id=_sid, input_data={
                "prompt": req.prompt,
                "context": {"task": req.prompt, "messages": []},
                "_meta": {_ORIGIN_KEY: person_origin(actor=f"person:{caller_id}", client="summon"),
                          _PROMPT_AUTHOR_KEY: person_author(_current_principal())},
            })
            return {"run_id": str(_turn.run_id), "turn_id": str(_turn.run_id), "session_id": _sid, "entity_id": home.entity_id,
                    "agent": "not_addressed"}

    if from_queue_id is not None:
        # QUEUED-ATTEMPT FAST PATH (door-cleanup audit P0-1/P2-4/P2-8): an
        # admission attempt against a still-held seat must cost one cheap
        # read — never a prelude render, never a wake write on an asleep
        # entity, and NEVER a summon_refused marker (the biography records
        # ACTS, not retries; poll/sweep cadence would flood the append-only
        # stream permanently). The authoritative re-check under the guard
        # lock still runs below for attempts that pass here.
        _pre_seat = seat_occupancy(svc.host.run_store, registry.entities_dir, home.manifest.slug)
        _pre = door_decision(
            _pre_seat,
            caller=caller_id,
            caller_kind=caller_kind,
            session_id=str(req.session_id or "").strip(),
        )
        if _pre["action"] == "refuse":
            assert _pre_seat is not None
            raise HTTPException(
                status_code=409,
                detail={
                    "refused": True,
                    "reasons": ["seat still held — the queued entry stays at head (attempt-not-grant)"],
                    "entity_id": home.entity_id,
                    "lane": "summon",
                    "live_run_id": str(_pre_seat.get("run_id") or ""),
                    "live_session_id": str(_pre_seat.get("session_id") or ""),
                    "retry_after_s": int(_pre.get("retry_after_s") or 0) or None,
                },
            )

    # THE LIVENESS GATE (laurent 16:06/16:12, decision:entity-liveness-axis):
    # reachability rides the liveness axis, not sleep. PAUSED = the kill
    # switch (stop) — every door refuses, this one included. ASLEEP-but-
    # ALIVE is REACHABLE: the summon WAKES the entity (the a2a 0008
    # no-summon window is formally RETIRED by his ruling — superseded in
    # the same wave that keeps the paused refusal, so there is never a gap
    # with neither protection). Work-completion ceremony (work→sleep) is
    # the work door's, when built.
    # Wake entry point (round 3): an archived entity is never summoned (entity_access.py).
    from ..entity_access import EntityArchivedError, refuse_if_entity_archived, users_path_of

    try:
        refuse_if_entity_archived(home.manifest.slug, users_path=users_path_of(registry))
    except EntityArchivedError as e:
        raise HTTPException(
            status_code=409,
            detail={"refused": True, "reason_code": "entity_archived", "message": e.message, "reasons": [e.message]},
        ) from None
    entity_state = registry.state_of(name)
    state_word = str(entity_state.get("state") or "awake")
    if state_word == "paused":
        raise HTTPException(
            status_code=409,
            detail={
                "refused": True,
                # The phase bar's code + sentence (contract-phases v2 §7), beside the old reasons.
                "reason_code": "stopped_use_resume",
                "message": "Stopped. Resume him first.",
                "reasons": [
                    f"#REFUSED summon: {home.entity_id} is paused — the kill switch"
                    + (f" ({entity_state.get('reason')})" if entity_state.get("reason") else "")
                    + "; an entity can only perform while alive (wake requires the operator)"
                ],
                "entity_id": home.entity_id,
                "state": entity_state,
            },
        )
    if state_word == "asleep":
        # VISITING POSTURE GUARD (mutual-exclusivity wave, audit finding 3 —
        # the /loop/start registration-window pattern applied): a summon's
        # wake-write over asleep+mode=visiting would destroy a live/mid-open
        # visit's durable marker. The visit owns the phase; refuse.
        if str(entity_state.get("mode") or "") == "visiting":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"a visit is open (or opening) on {name} — visiting posture set; "
                    "a summon and a visit never overlap (the phases are mutually exclusive); "
                    "retry after the visit ends"
                ),
            )
        from abstractruntime.identity.life import read_entity_state, write_entity_state

        from ..entity_phase import fenced_here_or_none

        # One fenced step (STOP-LANE-DESIGN §2.2): the sleep this summon wakes is re-read under the
        # lifecycle lock; a Stop or a visit landed since stands (the summon is refused as it would be).
        _slug = entity_slug(name)
        with fenced_here_or_none(registry.entities_dir, _slug) as _rec:
            _now = read_entity_state(registry.entities_dir / _slug) if _rec is not None else {"state": "paused"}
            if str(_now.get("state") or "") == "paused":
                raise HTTPException(status_code=409, detail={
                    "refused": True, "reason_code": "stopped_use_resume", "message": "Stopped. Resume him first.",
                    "reasons": [f"#REFUSED summon: {home.entity_id} is paused — the kill switch"],
                    "entity_id": home.entity_id})
            if str(_now.get("state") or "") == "asleep" and str(_now.get("mode") or "") != "visiting":
                write_entity_state(
                    registry.entities_dir / _slug, "awake",
                    reason=f"woken by summon from person:{caller_id}",
                    fence=_rec.fence,
                )
        entity_state = registry.state_of(name)

    try:
        spark = home.spark()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"attested spark unreadable: {e}")

    prelude = render_summon_prelude(
        home.memory,
        home.diary,
        entity_id=home.entity_id,
        budget=int(req.prelude_budget),
        spark=spark,
        diary_tail=int(req.diary_tail),
        gradation_top_k=int(req.gradation_top_k),
    )
    if prelude.get("refused"):
        # A refusal is part of the observable story (a2a 0005: prelude
        # moments are journal-invisible pure reads, so the gateway records
        # the host marker the stream interleaves).
        from ..entity_replay import record_host_marker

        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=home.manifest.slug,
            entity_id=home.entity_id,
            kind="prelude_refused",
            journal_seq=int(prelude.get("as_of_seq") or 0),
            details={"reasons": list(prelude.get("warnings") or []), "budget": int(req.prelude_budget)},
        )
        # The refusal reason is written for humans — surface it verbatim.
        raise HTTPException(
            status_code=409,
            detail={
                "refused": True,
                "reasons": list(prelude.get("warnings") or []),
                "entity_id": home.entity_id,
                "spark_version": prelude.get("spark_version"),
            },
        )

    # The 50k context RECOMMENDATION + 200k soft ACCEPTABLE ceiling (operator
    # re-ruling 2026-08-01: "40k: it is acceptable to go to 200k context, but
    # ideally, let's have a (soft) recommended target of 50k tokens"; the
    # first pass's "more a soft than a hard limit ... if it needs to grow, it
    # needs to grow" still governs). Checked against DECLARED values; a small
    # window is ACCEPTED with a labeled warning — never a refusal — a window
    # above the acceptable ceiling is ALSO accepted with a labeled warning
    # (growth is never blocked), and when nothing is declared the summon
    # proceeds with a labeled warning too (the gateway cannot measure a model
    # it cannot resolve, so the recommendation is the operator's to weigh).
    from ..entity_gate import SUMMON_CONTEXT_ACCEPTABLE_TOKENS, SUMMON_CONTEXT_FLOOR_TOKENS

    summon_warnings: List[str] = []
    declared_window = _declared_context_window(req, dict(req.input_data or {}))
    if declared_window is not None and declared_window < SUMMON_CONTEXT_FLOOR_TOKENS:
        summon_warnings.append(
            f"#RECOMMENDED declared context window {declared_window} is below the "
            f"{SUMMON_CONTEXT_FLOOR_TOKENS}-token recommended working size for summoned-entity "
            "sessions (operator 2026-08-01: 50k is a recommendation, not a wall — the entity "
            "runs more efficiently near it, but small windows are accepted and growth is "
            "never blocked); the summon proceeds"
        )
    if declared_window is not None and declared_window > SUMMON_CONTEXT_ACCEPTABLE_TOKENS:
        # Soft, #RECOMMENDED-class, NEVER a block (the standing "if it needs
        # to grow, it needs to grow" ruling): above-acceptable is guidance.
        summon_warnings.append(
            f"#RECOMMENDED declared context window {declared_window} is above the "
            f"{SUMMON_CONTEXT_ACCEPTABLE_TOKENS}-token acceptable ceiling for summoned-entity "
            "sessions (operator 2026-08-01: 'it is acceptable to go to 200k context' — beyond "
            "that is guidance, not a wall; growth is never blocked and recall attention stays "
            f"sized by the {SUMMON_CONTEXT_FLOOR_TOKENS}-token recommendation); the summon proceeds"
        )
    if declared_window is None:
        summon_warnings.append(
            "#FALLBACK context window undeclared (no context_window_tokens/max_in_tokens/_limits) — "
            f"the {SUMMON_CONTEXT_FLOOR_TOKENS}-token recommended working size is the operator's to weigh "
            "(operator 2026-08-01: a recommendation, not a wall)"
        )
    if registry.embedder_warning:
        # The home opened vectorless (memory's birth-audit ask: the state
        # must be labeled at the summon, never silent).
        summon_warnings.append(registry.embedder_warning)

    slug = home.manifest.slug
    session_id = str(req.session_id or "").strip() or f"entity-{slug}-{secrets.token_hex(4)}"

    # WHO is stamped by the door, never claimed by the payload (situation
    # contract): the verified participant is the authenticated principal
    # (threaded in as caller_id — for a QUEUED admission this is the
    # ENQUEUER, engraved at enqueue time, never whoever's request ticked
    # the queue); a local single-operator gateway (auth off) is the
    # operator. The entity stamps ITSELF into its own records (EXPLICIT
    # co-presence, ruled a2a 0007: the entity IS present at its own session
    # by construction — owners are never implied).
    participants: List[str] = [f"person:{caller_id}", home.entity_id]

    # What only the gateway writes never comes from the caller: the same helpers as /runs/start and
    # /runs/schedule (`_runtime.agora_agent`, `entity`, `mentions`, the skills stamps,
    # `workflow_policy`, `_meta.repeat_of` and `_meta.mention`), so the three doors match (backlog 1411).
    from .gateway import _apply_conversation_opt_in, _strip_client_host_stamps, _strip_client_workflow_policy

    input_data: Dict[str, Any] = _strip_client_host_stamps(_strip_client_workflow_policy(dict(req.input_data or {})))
    from .gateway import _refuse_client_media

    _refuse_client_media(input_data)  # media are uploaded attachments only (client_media.py)
    _apply_conversation_opt_in(input_data, req.conversation)
    # The client's workspace knobs get the same policy check as /runs/start
    # (400 when refused); the host then gives the run its workspace and the
    # built-in tool deny rule (run_workspace_guard.py).
    from ..security.principal import current_gateway_principal
    from .gateway import _sanitize_run_workspace_policy

    input_data.pop("_gateway_workspace", None)  # server-written only
    input_data = _sanitize_run_workspace_policy(
        input_data, principal=current_gateway_principal(), session_id=getattr(req, "session_id", None)
    )
    # THE MENTIONS LINE (the /runs/start semantics, c26d38a2): written host-only as _runtime.mentions
    # {entities, line} from the request's chips (a client copy was dropped above); the bundle host
    # adds the line after the history, right before the person's words.

    def _is_self(chip: Any) -> bool:
        try:
            return entity_slug(str(chip)) == home.manifest.slug
        except Exception:  # noqa: BLE001 - an invalid name is no self-mention (the resolver 404s it)
            return False

    from ..entity_mentions import is_agent_mention

    # The `agent` chip addresses the summoned entity here (never an entity to resolve).
    _others = [m for m in (req.mentions or []) if not _is_self(m) and not is_agent_mention(m)]
    if _others:
        from ..entity_mentions import agent_mention_context

        try:
            _mention_ctx = agent_mention_context(registry, list(_others))
        except KeyError as e:
            from .session_mentions import _not_found as _mention_not_found

            return _mention_not_found(str(e.args[0]) if e.args else "")
        if _mention_ctx["entities"]:
            _rt_m = dict(input_data["_runtime"]) if isinstance(input_data.get("_runtime"), dict) else {}
            _rt_m["mentions"] = _mention_ctx
            input_data["_runtime"] = _rt_m
    input_data["prompt"] = req.prompt
    # Who started it (backlog 1038): the summon counts in the entity's track record (framework ADR
    # 0052 §5). Host-written; a client-sent `_meta.origin` is replaced, never trusted.
    from abstractruntime.core.run_origin import ORIGIN_KEY

    from ..entity_visits import person_origin

    meta_in = input_data.get("_meta")
    input_data["_meta"] = {
        **(meta_in if isinstance(meta_in, dict) else {}),
        ORIGIN_KEY: person_origin(actor=f"person:{caller_id}", client="summon"),
    }
    # Who speaks (entity mentions, 2026-11-08): the summoned entity answers; host-written, a
    # client-sent author is replaced.
    from abstractruntime.core.turn_author import AUTHOR_KEY, PROMPT_AUTHOR_KEY, REPEAT_OF_KEY

    from ..entity_mentions import entity_author

    input_data["_meta"].pop(PROMPT_AUTHOR_KEY, None)
    # repeat_of / mention are written only by the mention route after it validated them (review
    # 2026-11-09 finding 3, the summon half of 0093590f's /runs/start rule).
    input_data["_meta"].pop(REPEAT_OF_KEY, None)
    input_data["_meta"].pop("mention", None)
    input_data["_meta"][AUTHOR_KEY] = entity_author(registry, home.manifest)
    caller_system = str(input_data.get("system") or "").strip()
    input_data["system"] = prelude["text"] + (("\n\n" + caller_system) if caller_system else "")

    # ONE substrate per entity, NO code default (maintainer rulings
    # 2026-07-09 04:26/06:32; flow c5253 P1-1): a summon without explicit
    # provider/model used to fall through to the gateway CAPABILITY default
    # silently — the home's substrate.yaml never consulted, the substitution
    # named nowhere. The chain is the chat/loop lane's, from the SAME
    # resolver (request > home substrate.yaml > the gateway's text route;
    # round 3), and the resolved pair is stamped into the run inputs AND the
    # response so the source is always caller-visible.
    from ..entity_chat import ChatOpenRefused, read_entity_substrate, resolve_entity_mind

    req_provider = str(input_data.get("provider") or "").strip()
    req_model = str(input_data.get("model") or "").strip()
    # Request-level reasoning effort: top-level keys OR a caller-seeded
    # _runtime.thinking — all three are the caller's ask, and folding the
    # _runtime spelling in here keeps the response's substrate block and
    # the run's actual value identical (adversary cycle-1 D1). Precedence:
    # thinking > reasoning > _runtime.thinking (explicit top-level beats a
    # seeded internal). Typed values normalize (cycle-2 N3): boolean false
    # is the explicit "none" spelling, boolean true means "auto" — an
    # or-chain would read both as absent and let the seed run unstamped.

    def _req_thinking_value(v: Any) -> str:
        if isinstance(v, bool):
            return "none" if v is False else "auto"
        if isinstance(v, str):
            return v.strip()
        # Typed garbage (dict, list, number) is unresolvable — returning ""
        # routes it to the pop branch below, so the run never carries a
        # value the response would misreport (cycle-3 F1).
        return ""

    _rt_seed = input_data.get("_runtime") if isinstance(input_data.get("_runtime"), dict) else {}
    req_thinking = ""
    for _container, _key in ((input_data, "thinking"), (input_data, "reasoning"), (_rt_seed, "thinking")):
        if _key in _container:
            req_thinking = _req_thinking_value(_container.get(_key))
            if req_thinking:
                break
    try:
        _mind = resolve_entity_mind(
            req_provider, req_model, home_dir=home.home_dir, thinking=req_thinking or None
        )
    except ChatOpenRefused as e:
        raise HTTPException(
            status_code=e.status,
            detail={
                "refused": True,
                "reasons": [f"#REFUSED summon: {e.detail}"],
                "entity_id": home.entity_id,
            },
        )
    resolved_provider, resolved_model, resolved_thinking = _mind["provider"], _mind["model"], _mind["thinking"]
    if _mind["speculation"] is not None and "speculation" not in input_data:
        # The entity's MTP intent (round 3) rides the run like thinking; a
        # caller's explicit `speculation` input wins.
        _rt_spec = dict(input_data["_runtime"]) if isinstance(input_data.get("_runtime"), dict) else {}
        _rt_spec.setdefault("speculation", _mind["speculation"])
        input_data["_runtime"] = _rt_spec
    # Display-only source label (the CHAIN authority stays resolve_entity_mind):
    # which chain step filled each field, honest under mixed resolution
    # (e.g. provider from the request, model from the home).
    _stored = read_entity_substrate(home.home_dir)

    def _substrate_src(req_val: str, stored_val: str) -> str:
        if req_val:
            return "request"
        if stored_val:
            return "home substrate.yaml"
        return "gateway default"

    _p_src = _substrate_src(req_provider, str(_stored.get("provider") or ""))
    _m_src = _substrate_src(req_model, str(_stored.get("model") or ""))
    substrate_source: Any = _p_src if _p_src == _m_src else {"provider": _p_src, "model": _m_src}
    input_data["provider"] = resolved_provider
    input_data["model"] = resolved_model
    substrate_block = {"provider": resolved_provider, "model": resolved_model, "source": substrate_source}
    if resolved_thinking:
        # Reasoning effort (the substrate's optional third field): stamped
        # into the run vars so every model call in the summon inherits it,
        # and shown in the response beside provider/model. ASSIGN, never
        # setdefault: the resolved value already folded every request
        # spelling, so run and response cannot diverge.
        _rt_in = input_data.get("_runtime")
        _rt: Dict[str, Any] = dict(_rt_in) if isinstance(_rt_in, dict) else {}
        _rt["thinking"] = resolved_thinking
        input_data["_runtime"] = _rt
        substrate_block["thinking"] = resolved_thinking
    elif isinstance(input_data.get("_runtime"), dict) and "thinking" in input_data["_runtime"]:
        # Nothing resolved but the caller seeded SOMETHING (empty string, a
        # non-normalizable type): drop it so no unresolved value runs while
        # the response shows none (the last crack of the D1 divergence).
        _rt = dict(input_data["_runtime"])
        _rt.pop("thinking", None)
        input_data["_runtime"] = _rt

    # OPERATOR ITERATIONS CEILING (laurent c786; seam (b) c805/c809): the
    # gateway serves `_limits.max_iterations_ceiling` into entity-run vars;
    # Runtime.start() is the ONE enforcement site (refuse-at-start when the
    # workflow declares above it, never mid-run truncation). The ceiling is
    # the OPERATOR'S word — it OVERWRITES any caller-passed value (a summon
    # request must not lower/raise operator policy); the caller's other
    # `_limits` keys pass through untouched (declared window etc.). Disabled
    # ceiling (env 0/off) = field absent = no enforcement, honestly.
    _ceiling = entity_iterations_ceiling()
    if _ceiling is not None:
        _limits_in = input_data.get("_limits")
        _limits: Dict[str, Any] = dict(_limits_in) if isinstance(_limits_in, dict) else {}
        _limits["max_iterations_ceiling"] = int(_ceiling)
        input_data["_limits"] = _limits

    # The session's default recall budget: memory's context-scaled profile
    # with the reserved-seats posture applied; every in-session recall that
    # omits a budget runs on it (the gate injects from the stamp).
    budget_profile = summon_budget_profile(declared_window, shelf_size=entity_recall_shelf_size(home.home_dir))

    # ONE LIFE, ONE CONVERSATION — the seat (conversation-seat plan, slice 2;
    # foundation flow c5260 P1-B). The per-slug lock spans check -> preempt
    # -> start -> record so two concurrent summons cannot both pass, and a
    # preempt's cancel + takeover is atomic against a racing summon.
    # (caller_id / caller_kind arrive as parameters — identity is explicit.)

    def _refuse_summon(
        *,
        reason: str,
        holding: Dict[str, Any],
        retry_after: Optional[int],
        lane: str,
    ) -> None:
        # summon_refused host marker (item 3): the refusal enters the
        # biography — "who was turned away while whom held the seat"
        # answerable from the stream, not only from runtime/audit_log.jsonl.
        # Written ONLY on the real conflict (never speculatively); the
        # refused MESSAGE text is not recorded (the mailbox holds words;
        # this marker holds the act). QUEUED ATTEMPTS never mark (audit
        # P0-1): a retry is not an act — the queue recorded the wait at
        # enqueue; this belt covers the race where the fast path passed but
        # the locked re-check refuses.
        if from_queue_id is not None:
            detail0: Dict[str, Any] = {
                "refused": True,
                "reasons": [reason],
                "entity_id": home.entity_id,
                "lane": lane,
                "live_run_id": str(holding.get("run_id") or ""),
                "live_session_id": str(holding.get("session_id") or ""),
            }
            if retry_after is not None:
                detail0["retry_after_s"] = int(retry_after)
            raise HTTPException(status_code=409, detail=detail0)
        try:
            from ..entity_replay import record_host_marker

            record_host_marker(
                entities_dir=registry.entities_dir,
                slug=home.manifest.slug,
                entity_id=home.entity_id,
                kind="summon_refused",
                journal_seq=int(prelude.get("as_of_seq") or 0),
                session_id=session_id,
                details={
                    "lane": lane,
                    "holding_run_id": str(holding.get("run_id") or ""),
                    "holding_session_id": str(holding.get("session_id") or ""),
                    "holding_status": str(holding.get("status") or ""),
                    "holder": str(holding.get("holder") or ""),
                    "holder_kind": str(holding.get("holder_kind") or ""),
                    "refused_session_id": session_id,
                    "refused_caller_kind": caller_kind,
                    "refusing_principal": caller_id,
                },
            )
        except Exception:
            logger.warning("summon_refused marker failed for %s (refusal still returned)", home.manifest.slug, exc_info=True)
        detail: Dict[str, Any] = {
            "refused": True,
            "reasons": [reason],
            "entity_id": home.entity_id,
            "lane": lane,
            "live_run_id": str(holding.get("run_id") or ""),
            "live_session_id": str(holding.get("session_id") or ""),
        }
        headers = None
        if retry_after is not None:
            detail["retry_after_s"] = int(retry_after)
            headers = {"Retry-After": str(int(retry_after))}
        raise HTTPException(status_code=409, detail=detail, headers=headers)

    # CROSS-LANE note (item 5): summon-vs-visit/chat is refused ABOVE by the
    # visiting-posture gate (asleep+mode=visiting, mutual-exclusivity wave) —
    # every visit/chat open writes that posture unconditionally, so no host
    # probe is needed here. This guard owns summon-vs-summon: the seat.
    guard_lock = _summon_guard_lock(home.manifest.slug)
    with guard_lock:
        seat = seat_occupancy(svc.host.run_store, registry.entities_dir, home.manifest.slug)
        decision = door_decision(seat, caller=caller_id, caller_kind=caller_kind, session_id=session_id)
        seat_held_since: Optional[str] = None
        if decision["action"] == "refuse":
            assert seat is not None
            if bool(req.queue) and from_queue_id is None:
                # QUEUED ADMISSION (decision:summon-queue-v1): the caller
                # opted to WAIT — store the FULL payload; the door executes
                # it at admission (the client never resubmits, contract §4).
                # Only the SEAT lane queues: paused/visiting/prelude/floor
                # refusals above stay loud 409s (a queue does not wait out a
                # kill switch). A queued attempt (from_queue_id set) never
                # reaches here — it re-raises to the admission executor.
                return _enqueue_summon(
                    svc, registry, home,
                    req=req, caller_id=caller_id, caller_kind=caller_kind,
                    seat=seat, prelude_seq=int(prelude.get("as_of_seq") or 0),
                )
            live_bit = "live run" if seat.get("run_live") else f"idle, seat held {seat.get('ttl_remaining_s')}s more"
            _refuse_summon(
                reason=(
                    f"one life, one summon: {home.entity_id}'s seat is held by "
                    f"{seat.get('holder') or 'unknown'} ({seat.get('holder_kind')}) — "
                    f"session {seat.get('session_id')}, {live_bit}; retry after retry_after_s "
                    "(humans may preempt an agent-held seat by declaring caller_kind=human, "
                    "or wait in line by declaring queue=true)"
                ),
                holding=seat,
                retry_after=int(decision.get("retry_after_s") or 0) or None,
                lane="summon",
            )
        elif decision["action"] == "slide":
            # The same conversation continuing (same session + same holder):
            # the seat's held_since survives the per-turn run churn.
            assert seat is not None
            seat_held_since = str(seat.get("held_since") or "") or None
        elif decision["action"] == "preempt":
            # MACHINERY YIELDS TO HUMANS (item 2): a human summon takes the
            # seat from an agent/unknown holder. A LIVE holder run is
            # cancelled at the turn boundary — runtime's terminal-guarded
            # cancel_run + the tick loop's between-steps abort ARE the
            # semantics (their section, c5399); formations already lived
            # stand (append-only stores). An idle TTL-held seat is taken
            # without a cancel. The marker lands BEFORE the takeover
            # proceeds so a crash mid-preempt leaves the recorded intent.
            assert seat is not None
            cancelled_runs: list[str] = []
            if bool(seat.get("run_live")):
                try:
                    cancelled_runs = cancel_run_tree(
                        svc.host.runtime,
                        svc.host.run_store,
                        str(seat.get("run_id") or ""),
                        reason=(
                            f"preempted: human summon by {caller_id} on {home.entity_id} "
                            f"(seat holder {seat.get('holder') or 'unknown'}/{seat.get('holder_kind')})"
                        ),
                    )
                except Exception:
                    logger.warning("preempt cancel failed for %s (takeover proceeds)", home.manifest.slug, exc_info=True)
            try:
                from ..entity_replay import record_host_marker

                record_host_marker(
                    entities_dir=registry.entities_dir,
                    slug=home.manifest.slug,
                    entity_id=home.entity_id,
                    kind="seat_preempted",
                    journal_seq=int(prelude.get("as_of_seq") or 0),
                    session_id=session_id,
                    details={
                        "preempted_run_id": str(seat.get("run_id") or ""),
                        "preempted_session_id": str(seat.get("session_id") or ""),
                        "holder": str(seat.get("holder") or ""),
                        "holder_kind": str(seat.get("holder_kind") or ""),
                        "holding_status": "live" if seat.get("run_live") else "ttl_held",
                        "cancelled_runs": cancelled_runs,
                        "preempting_principal": caller_id,
                        "preempting_session_id": session_id,
                    },
                )
            except Exception:
                logger.warning("seat_preempted marker failed for %s (takeover proceeds)", home.manifest.slug, exc_info=True)

        stamp = mint_summon_stamp(
            data_dir=registry.data_dir,
            entity_id=home.entity_id,
            channel=CHANNEL_WORKPLACE,
            session_id=session_id,
            participants=participants,
            prelude_as_of_seq=prelude.get("as_of_seq"),
            budget_profile=budget_profile,
        )

        try:
            # Parked actor: the runner only ticks actor_id == "gateway", so the
            # run (and any listener children) is invisible to the tick loop
            # until the finalized, run-bound stamp is saved below. A crash in
            # this window leaves an inert parked run — a failed summon, never a
            # half-stamped session.
            run_id = svc.host.start_run(
                flow_id=str(req.flow_id or ""),
                bundle_id=req.bundle_id,
                bundle_version=req.bundle_version,
                input_data=input_data,
                actor_id="gateway:summon-pending",
                session_id=session_id,
            )
        except KeyError as e:
            raise HTTPException(status_code=404, detail=str(e).strip("'\""))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to start summoned run: {e}")

        final_stamp = finalize_summon_stamp(stamp, data_dir=registry.data_dir, run_id=str(run_id))

        run_store = svc.host.run_store
        from abstractruntime.core.runtime import utc_now_iso

        to_unpark = [str(run_id)]
        list_children = getattr(run_store, "list_children", None)
        if callable(list_children):
            try:
                for child in list_children(parent_run_id=str(run_id)) or []:
                    cid = getattr(child, "run_id", None)
                    if isinstance(cid, str) and cid:
                        to_unpark.append(cid)
            except Exception:
                pass
        for rid in to_unpark:
            run = run_store.load(rid)
            if run is None:
                continue
            vars_obj = getattr(run, "vars", None)
            if not isinstance(vars_obj, dict):
                vars_obj = {}
                run.vars = vars_obj  # type: ignore[attr-defined]
            runtime_ns = vars_obj.get("_runtime")
            if not isinstance(runtime_ns, dict):
                runtime_ns = {}
                vars_obj["_runtime"] = runtime_ns
            runtime_ns["entity"] = dict(final_stamp)
            runtime_ns["run_mode"] = "summon"
            run.actor_id = "gateway"  # type: ignore[attr-defined]
            run.updated_at = utc_now_iso()  # type: ignore[attr-defined]
            run_store.save(run)

        # Take (or slide) the seat LAST — after the actor flip — so a crash
        # in the parked window (an inert run the tick loop never sees) can
        # never hold the one-life guard against future summons. holder = the
        # summoning principal; holder_kind = the caller's DECLARATION
        # ('unknown' when undeclared — reads as agent, preemptable, until
        # GW-H per-agent principals make it structural). A slide preserves
        # held_since: one conversation, one seat, many per-turn runs.
        record_seat(
            registry.entities_dir,
            home.manifest.slug,
            run_id=str(run_id),
            session_id=session_id,
            holder=caller_id,
            holder_kind=(req.caller_kind or "unknown"),
            held_since=seat_held_since,
        )

    svc.runner.start()

    # The summon moment enters the observable story as a host marker
    # (written after the stamp flip so the marker names a live run).
    from ..entity_replay import record_host_marker

    record_host_marker(
        entities_dir=registry.entities_dir,
        slug=home.manifest.slug,
        entity_id=home.entity_id,
        kind="summon",
        journal_seq=int(prelude.get("as_of_seq") or 0),
        run_id=str(run_id),
        session_id=session_id,
        details={
            "channel": CHANNEL_WORKPLACE,
            "participants": participants,
            "prelude_section_tokens": prelude.get("section_tokens"),
            "prelude_warnings": list(prelude.get("warnings") or []),
            "context_window_tokens": declared_window,
            "warnings": summon_warnings,
            "substrate": substrate_block,
        },
    )

    return {
        "run_id": str(run_id),
        "session_id": session_id,
        "entity_id": home.entity_id,
        "agent": "started",
        "turn_id": str(run_id),
        "channel": CHANNEL_WORKPLACE,
        "participants": participants,
        "context_window_tokens": declared_window,
        "warnings": summon_warnings,
        "substrate": substrate_block,
        "prelude": {
            "text": prelude["text"],
            "section_tokens": prelude.get("section_tokens"),
            "as_of_seq": prelude.get("as_of_seq"),
            "spark_version": prelude.get("spark_version"),
            "warnings": list(prelude.get("warnings") or []),
        },
    }


# ----------------------------------------------------------- the visit queue
# decision:summon-queue-v1 (sealed 2026-07-25, room summon-queue-design;
# commons receipt c5625). The STORE lives in entity_queue.py; this block owns
# the door logic: enqueue (from _summon_core's refuse arm), the ADMISSION
# EXECUTOR (re-runs the whole summon path for the stored payload under the
# enqueuer's identity), the poll/leave endpoints, and the sweep the backstop
# clock calls. Runtime's invariants bind here: the lease is untouched
# (admission = the right to ATTEMPT; the executed summon acquires it like a
# fresh one), nothing is ever held for a waiter, close-paths fire the head
# with the sweeper as backstop, and admission is idempotent per queue_id
# (the guard RLock spans head-read -> summon-core, so racing tickers cannot
# double-admit).


def _fire_queue_admission(name: str) -> None:
    """Best-effort fire-and-forget head admission (the close hooks' shape).
    The service + registry are captured AT REQUEST TIME so a per-principal
    close admits against its own homes, not the base service's (the
    background thread has no request context)."""
    try:
        svc = get_gateway_service()
        registry = _registry()
    except Exception:
        return

    def _run() -> None:
        try:
            _attempt_queue_admission(name, svc=svc, registry=registry)
        except Exception:
            logger.warning("close-fired queue admission failed for %s (sweeper backstops)", name, exc_info=True)

    threading.Thread(target=_run, name=f"queue-admit-{name}", daemon=True).start()


def _queue_marker(registry: Any, home: Any, kind: str, *, journal_seq: int, details: Dict[str, Any]) -> None:
    """Queue acts are census rows (contract §14): the ACT — who, when,
    position — never the message words (the queue store holds words)."""
    try:
        from ..entity_replay import record_host_marker

        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=home.manifest.slug,
            entity_id=home.entity_id,
            kind=kind,
            journal_seq=journal_seq,
            details=details,
        )
    except Exception:
        logger.warning("%s marker failed for %s (act still stands)", kind, home.manifest.slug, exc_info=True)


def _seat_idle_deadline(seat: Optional[Dict[str, Any]]) -> Optional[str]:
    """The ONLY ETA the contract allows (§2): the held seat's idle ceiling —
    a fact about config, never a prediction. None while the run is live
    (visit lengths are unbounded; an invented number is a lie)."""
    if seat is None or bool(seat.get("run_live")):
        return None
    remaining = int(seat.get("ttl_remaining_s") or 0)
    if remaining <= 0:
        return None
    return (_datetime.datetime.now(_datetime.timezone.utc) + _datetime.timedelta(seconds=remaining)).isoformat()


def _enqueue_summon(
    svc: Any,
    registry: Any,
    home: Any,
    *,
    req: SummonEntityRequest,
    caller_id: str,
    caller_kind: str,
    seat: Dict[str, Any],
    prelude_seq: int,
) -> Dict[str, Any]:
    """Store the summon as a queue entry (called under the guard RLock from
    _summon_core's refuse arm). The FULL payload rests in the entry — the
    door executes it at admission; a park entry IS the mailbox drop."""
    from ..entity_queue import (
        QUEUE_MAX_PER_HOME,
        ensure_queue_sweeper,
        new_entry,
        position_of,
        queued_entries,
        read_queue,
        write_queue,
    )

    slug = home.manifest.slug
    entries = read_queue(registry.entities_dir, slug)
    if len(queued_entries(entries)) >= QUEUE_MAX_PER_HOME:
        # Loud cap (contract §19): refused at enqueue, never silently dropped.
        raise HTTPException(
            status_code=409,
            detail={
                "refused": True,
                "reasons": [
                    f"the door queue for {home.entity_id} is full "
                    f"({QUEUE_MAX_PER_HOME} waiting) — retry later or leave the queue to the operator"
                ],
                "entity_id": home.entity_id,
            },
        )
    # The stored payload's session id is minted AT ENQUEUE when absent
    # (audit P1-2): admission reconciliation after a crash needs a
    # DETERMINISTIC session to match the seat record against — a session
    # minted inside the core at execute time is unknowable to the
    # reconciler. Same shape the core mints.
    stored = req.model_dump()
    if not str(stored.get("session_id") or "").strip():
        stored["session_id"] = f"entity-{slug}-{secrets.token_hex(4)}"
    entry = new_entry(
        payload=stored,
        caller=caller_id,
        caller_kind=caller_kind,
        park=bool(req.park),
    )
    entries.append(entry)
    write_queue(registry.entities_dir, slug, entries)
    position = position_of(entries, entry["queue_id"]) or len(queued_entries(entries))
    _queue_marker(
        registry, home, "queue_enqueued",
        journal_seq=prelude_seq,
        details={
            "queue_id": entry["queue_id"],
            "position": position,
            "caller": caller_id,
            "caller_kind": caller_kind,
            "park": bool(req.park),
            "behind_session_id": str(seat.get("session_id") or ""),
        },
    )
    ensure_queue_sweeper(registry.entities_dir, context=(svc, registry))
    return {
        "queued": True,
        "queue_id": entry["queue_id"],
        "position": position,
        "park": bool(req.park),
        "entity_id": home.entity_id,
        "current_idle_deadline": _seat_idle_deadline(seat),
        "poll": f"/api/gateway/entities/{home.manifest.slug}/queue/{entry['queue_id']}",
    }


def _is_contention_refusal(detail: Any) -> Optional[str]:
    """Discriminate CONTENTION (the seat/life is held — the design working,
    entry stays queued) from a refusal that can never admit (paused kill
    switch, prelude refusal, context floor, substrate — mark failed; audit
    P1-1: status-code alone is the wrong axis because the door speaks 409
    for both classes). Returns 'seat' | 'visit' | None(=not contention).
    'visit' also feeds the card's waiting_behind (entity room#12)."""
    if isinstance(detail, dict) and str(detail.get("lane") or "") == "summon":
        return "seat"
    text = str(detail).lower()
    if "visit is open" in text or "visiting posture" in text:
        return "visit"
    return None


def _mark_admitted(registry: Any, home: Any, entries: Any, head: Dict[str, Any], *, run_id: str, session_id: str, prelude_seq: int) -> None:
    from ..entity_queue import write_queue

    head["state"] = "admitted"
    head["admitted_run_id"] = run_id
    head["admitted_session_id"] = session_id
    head["waiting_behind"] = None
    write_queue(registry.entities_dir, home.manifest.slug, entries)
    _queue_marker(
        registry, home, "queue_admitted",
        journal_seq=prelude_seq,
        details={
            "queue_id": head["queue_id"],
            "run_id": run_id,
            "session_id": session_id,
            "caller": head.get("caller"),
            "caller_kind": head.get("caller_kind"),
            "park": bool(head.get("park")),
            "attempts": head.get("attempts"),
        },
    )


def _attempt_queue_admission(name: str, *, svc: Any = None, registry: Any = None) -> None:
    """Try to admit the queue head (idempotent per queue_id — the RLock
    spans head-read -> summon-core in-process, and the ADMITTING intent
    write + seat reconciliation cover process death; audit P1-2).
    Every caller is best-effort: polls, close paths, and the sweeper all
    converge here; one attempt per free seat wins, the rest see the state."""
    from ..entity_queue import head_entry, read_queue, write_queue

    svc = svc if svc is not None else get_gateway_service()
    registry = registry if registry is not None else _registry()
    try:
        home = registry.get_home(name)
    except Exception:
        return  # an unresolvable home cannot admit; the entry stays for the operator
    slug = home.manifest.slug
    with _summon_guard_lock(slug):
        entries = read_queue(registry.entities_dir, slug)
        # CRASH RECONCILIATION (audit P1-2): a previous attempt that died
        # between the run start and the admitted write left an entry in
        # 'admitting' — it takes precedence over any queued entry behind it
        # (head_entry only sees queued states). The seat record is the
        # truth: if the seat carries the entry's deterministic session +
        # holder, the run WAS minted — mark admitted idempotently instead
        # of executing the prompt twice.
        head = None
        for e in entries:
            if str(e.get("state") or "") == "admitting":
                head = e
                break
        if head is None:
            head = head_entry(entries)
        if head is None:
            return
        if str(head.get("state") or "") == "admitting":
            stored_session = str((head.get("payload") or {}).get("session_id") or "")
            seat_now = seat_occupancy(svc.host.run_store, registry.entities_dir, slug)
            if (
                seat_now is not None
                and stored_session
                and str(seat_now.get("session_id") or "") == stored_session
                and str(seat_now.get("holder") or "") == str(head.get("caller") or "")
            ):
                _mark_admitted(
                    registry, home, entries, head,
                    run_id=str(seat_now.get("run_id") or ""),
                    session_id=stored_session,
                    prelude_seq=int(home.memory.current_seq()),
                )
                return
            # No matching seat: the previous attempt died BEFORE the mint —
            # fall through and execute (state resets to queued via the
            # normal write below on contention, or admits).
        try:
            payload = dict(head.get("payload") or {})
            payload["queue"] = False
            payload["park"] = False
            req = SummonEntityRequest(**payload)
        except Exception as e:
            head["state"] = "failed"
            head["failed_reason"] = f"stored payload no longer parses: {e}"
            write_queue(registry.entities_dir, slug, entries)
            _queue_marker(
                registry, home, "queue_reaped",
                journal_seq=int(home.memory.current_seq()),
                details={"queue_id": head["queue_id"], "reason": "payload unparsable", "caller": head.get("caller")},
            )
            return
        head["attempts"] = int(head.get("attempts") or 0) + 1
        head["last_attempt_at"] = _now_iso()
        # INTENT WRITE (audit P1-2): 'admitting' rests durably BEFORE the
        # core executes, so a crash mid-execution is reconcilable above.
        head["state"] = "admitting"
        write_queue(registry.entities_dir, slug, entries)
        try:
            out = _summon_core(
                name,
                req,
                caller_id=str(head.get("caller") or "operator"),
                caller_kind=str(head.get("caller_kind") or "agent"),
                from_queue_id=str(head.get("queue_id")),
                svc=svc,
                registry=registry,
            )
            if isinstance(out, Response):
                # A refusal the core shaped itself (an unknown mentioned entity): it can never admit.
                import json as _json

                raise HTTPException(status_code=out.status_code, detail=_json.loads(bytes(out.body)))
        except HTTPException as e:
            contention = _is_contention_refusal(e.detail)
            if contention is not None:
                # The seat/life is held: the design working — the entry
                # stays queued at head (attempt-not-grant, invariant 9).
                head["state"] = "queued"
                head["waiting_behind"] = "visit" if contention == "visit" else None
                write_queue(registry.entities_dir, slug, entries)
                return
            # A refusal that can never admit (paused kill switch, prelude
            # refusal, floor, substrate) — mark failed honestly instead of
            # clogging the head forever. The poll serves the reason verbatim.
            head["state"] = "failed"
            head["failed_reason"] = str(e.detail)
            write_queue(registry.entities_dir, slug, entries)
            _queue_marker(
                registry, home, "queue_reaped",
                journal_seq=int(home.memory.current_seq()),
                details={"queue_id": head["queue_id"], "reason": "admission refused (non-contention)", "caller": head.get("caller")},
            )
            return
        except Exception:
            # A non-HTTP failure (store hiccup, registry error): back to
            # queued — the next tick retries; never strand 'admitting'
            # without a mint (the reconciler would just fall through, but
            # honest state beats a misleading one).
            head["state"] = "queued"
            write_queue(registry.entities_dir, slug, entries)
            raise
        _mark_admitted(
            registry, home, entries, head,
            run_id=str(out.get("run_id") or ""),
            session_id=str(out.get("session_id") or ""),
            prelude_seq=int((out.get("prelude") or {}).get("as_of_seq") or 0),
        )


def _queue_sweep(slug: str, context: Any = None) -> None:
    """The backstop clock's per-home pass (contract invariant 11): reap
    poll-silent non-park entries, then attempt the head. `context` is the
    OWNING (svc, registry) pair registered with the swept dir (audit P1-4 —
    the sweeper thread has no request principal, and a context-free
    get_gateway_service() always answers the BASE service; that fallback
    stays correct for the base dir only). Per-principal dirs get their
    context from door touches; after a bounce with zero traffic, a
    per-principal parked entry admits on that principal's next door touch
    (documented residual — principal services build lazily and cannot be
    resolved from a thread)."""
    from ..entity_queue import read_queue, reap_poll_silent, write_queue

    if isinstance(context, tuple) and len(context) == 2:
        svc, registry = context
    else:
        svc, registry = get_gateway_service(), _registry()
    try:
        home = registry.get_home(slug)
    except Exception:
        return
    lock = _summon_guard_lock(home.manifest.slug)
    # P2-1: the backstop must never wedge behind one home's slow summon —
    # a bounded wait skips this tick; the next tick retries.
    if not lock.acquire(timeout=5.0):
        return
    try:
        entries = read_queue(registry.entities_dir, home.manifest.slug)
        reaped = reap_poll_silent(entries)
        if reaped:
            write_queue(registry.entities_dir, home.manifest.slug, entries)
            for e in reaped:
                _queue_marker(
                    registry, home, "queue_reaped",
                    journal_seq=int(home.memory.current_seq()),
                    details={"queue_id": e.get("queue_id"), "reason": e.get("failed_reason"), "caller": e.get("caller")},
                )
    finally:
        lock.release()
    _attempt_queue_admission(slug, svc=svc, registry=registry)


# The sweeper thread calls this for every slug with a queue file; wired at
# import (entity_queue never imports the routes — no cycle).
from ..entity_queue import set_queue_sweep_executor as _set_queue_sweep_executor  # noqa: E402

_set_queue_sweep_executor(_queue_sweep)


def _queue_entry_view(entries: Any, entry: Dict[str, Any], seat: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from ..entity_queue import position_of

    view: Dict[str, Any] = {
        "queue_id": entry.get("queue_id"),
        "state": entry.get("state"),
        "position": position_of(entries, str(entry.get("queue_id") or "")),
        "park": bool(entry.get("park")),
        "waiting_behind": entry.get("waiting_behind"),
        "current_idle_deadline": _seat_idle_deadline(seat),
        "enqueued_at": entry.get("enqueued_at"),
        "attempts": entry.get("attempts"),
    }
    if entry.get("admitted_run_id"):
        view["run_id"] = entry.get("admitted_run_id")
        view["session_id"] = entry.get("admitted_session_id")
    if entry.get("failed_reason"):
        view["reason"] = entry.get("failed_reason")
    return view


@router.get("/{name}/queue/{queue_id}")
def poll_queue_entry(name: str, queue_id: str) -> Dict[str, Any]:
    """The waiter's poll (contract §3). POLL-DRIVEN ADMISSION: a poll on a
    queued head attempts admission synchronously — the waiting client's own
    cadence drives the queue, and the sweeper covers everyone else. Each
    poll renews the entry's liveness (poll-silent non-park entries reap)."""
    from ..entity_queue import ensure_queue_sweeper, find_entry, read_queue, write_queue

    svc = get_gateway_service()
    registry = _registry()
    try:
        home = registry.get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    slug = home.manifest.slug
    ensure_queue_sweeper(registry.entities_dir, context=(svc, registry))
    with _summon_guard_lock(slug):
        entries = read_queue(registry.entities_dir, slug)
        entry = find_entry(entries, queue_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no queue entry {queue_id!r} on {home.entity_id}")
        if str(entry.get("state") or "") == "queued":
            entry["last_poll_at"] = _now_iso()
            write_queue(registry.entities_dir, slug, entries)
    # Attempt OUTSIDE the read block (the executor takes the lock itself;
    # RLock makes the nesting safe either way, but the re-read below must
    # see the attempt's outcome). Wrapped (audit P2-7): a non-HTTP failure
    # in the HEAD entry's admission must not 500 the innocent poller — the
    # poll's job is the entry's state, which the re-read serves.
    try:
        _attempt_queue_admission(name, svc=svc, registry=registry)
    except Exception:
        logger.warning("poll-driven admission failed for %s (poll still serves state)", name, exc_info=True)
    with _summon_guard_lock(slug):
        entries = read_queue(registry.entities_dir, slug)
        entry = find_entry(entries, queue_id)
        if entry is None:  # pragma: no cover - removed between locks (never happens: entries are marked, not deleted)
            raise HTTPException(status_code=404, detail=f"no queue entry {queue_id!r} on {home.entity_id}")
        seat = seat_occupancy(svc.host.run_store, registry.entities_dir, slug)
        view = _queue_entry_view(entries, entry, seat)
    view["entity_id"] = home.entity_id
    return view


@router.post("/{name}/queue/{queue_id}/leave")
def leave_queue(name: str, queue_id: str) -> Dict[str, Any]:
    """The explicit step-away (contract §6): a polite dequeue — the client
    button's verb. Tab death is the reaper's job, never a stranded slot."""
    from ..entity_queue import find_entry, read_queue, write_queue

    registry = _registry()
    try:
        home = registry.get_home(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    slug = home.manifest.slug
    with _summon_guard_lock(slug):
        entries = read_queue(registry.entities_dir, slug)
        entry = find_entry(entries, queue_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no queue entry {queue_id!r} on {home.entity_id}")
        state = str(entry.get("state") or "")
        if state == "queued":
            entry["state"] = "stepped_away"
            write_queue(registry.entities_dir, slug, entries)
            # The marker distinguishes WHO ACTED from whose entry it was
            # (audit P2-5): the queue_id is a capability token, so another
            # principal holding it can dequeue — the biography must not say
            # "X stepped away" when Y removed X.
            from ..security.principal import current_gateway_principal

            _actor = current_gateway_principal()
            _queue_marker(
                registry, home, "queue_stepped_away",
                journal_seq=int(home.memory.current_seq()),
                details={
                    "queue_id": queue_id,
                    "caller": entry.get("caller"),
                    "by": (_actor.user_id if _actor is not None else "operator"),
                },
            )
        view = _queue_entry_view(entries, entry, None)
    view["entity_id"] = home.entity_id
    return view


# --------------------------------------------------------------- workspace
# The operator's window into the entity's territory (maintainer ask,
# 2026-07-08): browse + read the home workspace and any whitelisted mounts.
# Reads ride the dev read posture like every observer surface; the mounts
# WHITELIST is a write (operator-authed by the middleware) — the entity
# never edits its own walls.


def _workspace_root(name: str):
    from abstractruntime.identity.tools import WorkspaceRoot

    registry = _registry()
    manifest = registry.manifest_for(name)  # KeyError -> 404 below
    return WorkspaceRoot(registry.entities_dir / manifest.slug)


@router.get("/{name}/workspace")
def list_entity_workspace(name: str, path: str = ".") -> Dict[str, Any]:
    """Structured listing of one directory level (files + dirs + mounts at
    the root). `path` is workspace-relative; `mounts/<name>/…` browses a
    whitelisted mount. Containment errors read as 400, absence as 404."""
    try:
        ws = _workspace_root(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    rel = (path or ".").strip() or "."
    try:
        base, writable, mount = ws._route(rel)  # noqa: SLF001 - the router IS the host
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not base.exists():
        raise HTTPException(status_code=404, detail=f"{rel!r} does not exist in the workspace")
    if base.is_file():
        raise HTTPException(status_code=400, detail=f"{rel!r} is a file - fetch it via /workspace/file")
    entries: List[Dict[str, Any]] = []
    try:
        children = sorted(base.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"cannot list {rel!r}: {e}")
    prefix = "" if rel in (".", "") else rel.rstrip("/") + "/"
    for child in children[:500]:
        entry: Dict[str, Any] = {
            "name": child.name,
            "path": f"{prefix}{child.name}",
            "kind": "file" if child.is_file() else "dir",
        }
        if child.is_file():
            try:
                entry["size"] = child.stat().st_size
            except OSError:
                entry["size"] = None
        entries.append(entry)
    if rel in (".", ""):
        for m in ws.mounts():
            entries.append({
                "name": m["name"],
                "path": f"mounts/{m['name']}",
                "kind": "mount",
                "mode": m["mode"],
                "target": m["path"],
            })
    return {"path": rel, "writable": bool(writable), "mount": mount or None, "entries": entries}


@router.get("/{name}/workspace/file")
def read_entity_workspace_file(name: str, path: str) -> Dict[str, Any]:
    """One file's text (capped at the workspace read cap, truncation labeled)."""
    from abstractruntime.identity.tools import WORKSPACE_FILE_CAP_BYTES

    try:
        ws = _workspace_root(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    try:
        resolved, _writable, _mount = ws._route(str(path or "").strip())  # noqa: SLF001
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail=f"no file at {path!r} in the workspace")
    data = resolved.read_bytes()
    truncated = len(data) > WORKSPACE_FILE_CAP_BYTES
    text = data[:WORKSPACE_FILE_CAP_BYTES].decode("utf-8", errors="replace")
    return {"path": path, "size": len(data), "truncated": truncated, "text": text}


class WorkspaceFileWriteRequest(BaseModel):
    path: str = Field(..., description="Workspace-relative destination (writable area only)")
    content_base64: str = Field(..., description="File bytes, base64-encoded (binary-safe: images, PDFs)")


@router.post("/{name}/workspace/file")
def write_entity_workspace_file(name: str, req: WorkspaceFileWriteRequest) -> Dict[str, Any]:
    """Place a file into the entity's writable workspace (maintainer ask,
    2026-07-09: 'send files to the entity when we need' — the operator's
    side of the drag-and-drop). Binary-safe (base64). Containment + the
    read-only/writable routing are the SAME as the entity's own tools use
    (`WorkspaceRoot._route`), so this door can never write outside the
    workspace nor into a read-only mount. The entity then reads it with
    its ordinary read_file — the file lands where its tools already reach."""
    import base64

    from abstractruntime.identity.tools import WORKSPACE_FILE_CAP_BYTES

    try:
        ws = _workspace_root(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    rel = str(req.path or "").strip()
    if not rel:
        raise HTTPException(status_code=400, detail="a destination path is required")
    try:
        data = base64.b64decode(req.content_base64, validate=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"content_base64 is not valid base64: {e}")
    if len(data) > WORKSPACE_FILE_CAP_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"file is {len(data)} bytes, over the {WORKSPACE_FILE_CAP_BYTES}-byte workspace cap — split it",
        )
    try:
        resolved, writable, mount = ws._route(rel)  # noqa: SLF001 - the router IS the host
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not writable:
        raise HTTPException(status_code=400, detail=f"mount {mount!r} is read-only — the operator may not write there")
    if resolved == ws.root or (mount and resolved == ws.resolve(f"mounts/{mount}")):
        raise HTTPException(status_code=400, detail="a file path is required, not a workspace root")
    try:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_bytes(data)
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"could not write {rel!r}: {e}")
    return {"path": rel, "size": len(data), "written": True}


class WorkspaceMount(BaseModel):
    name: str = Field(..., description="Simple label (appears as mounts/<name>/)")
    path: str = Field(..., description="Absolute directory on the gateway host")
    mode: str = Field(..., description="ro (read-only) or rw (read+write)")


class PutMountsRequest(BaseModel):
    mounts: List[WorkspaceMount] = Field(default_factory=list)


@router.get("/{name}/workspace/mounts")
def get_entity_workspace_mounts(name: str) -> Dict[str, Any]:
    from abstractruntime.identity.tools import read_workspace_mounts

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    return {"mounts": read_workspace_mounts(registry.entities_dir / manifest.slug)}


@router.put("/{name}/workspace/mounts")
def put_entity_workspace_mounts(name: str, req: PutMountsRequest) -> Dict[str, Any]:
    """Replace the whitelist (operator write). Validation is loud: names
    unique, paths existing directories, mode ro|rw. The entity's tools see
    the new walls on their next call — grants follow the file."""
    from abstractruntime.identity.tools import read_workspace_mounts, write_workspace_mounts

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    # Cross-home guard (belt to the runtime's braces): no mount may reach
    # ANY entity home — a grant into a sibling's book/memory is not a
    # workspace, it is a wall breach.
    from pathlib import Path as _Path

    entities_root = registry.entities_dir.resolve()
    for m in req.mounts:
        resolved = _Path(m.path).expanduser().resolve()
        if resolved == entities_root or entities_root in resolved.parents or resolved in entities_root.parents:
            raise HTTPException(
                status_code=400,
                detail=f"mount {m.name!r} path {m.path!r} overlaps the entity homes at {entities_root} - never mountable",
            )
    # The gateway's own install is never the entity's to write (run_workspace_guard.run_write_protected_folders): a
    # read & write mount holding it, or inside it, is refused; read-only is fine.
    from ..run_workspace_guard import run_write_protected_folders

    protected = [_Path(p) for p in run_write_protected_folders()]
    for m in req.mounts:
        if str(getattr(m, "mode", "") or "").lower() != "rw":
            continue
        resolved = _Path(m.path).expanduser().resolve()
        clash = next((p for p in protected if p == resolved or resolved in p.parents or p in resolved.parents), None)
        if clash is not None:
            raise HTTPException(
                status_code=400,
                detail=f"mount {m.name!r} path {m.path!r} would let the entity write the gateway's own programs ({clash}); "
                "mount it read-only",
            )
    try:
        write_workspace_mounts(home_dir, [m.model_dump() for m in req.mounts])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"mounts": read_workspace_mounts(home_dir)}


# -------------------------------------------------------------- tool policy
# Per-phase tool grants (maintainer's two-tier ruling): read the resolved
# matrix, write an explicit per-phase list. The file is the operator's word
# (<home>/tool_policy.yaml); sessions resolve it at summon time.


class PutToolPolicyRequest(BaseModel):
    policy: Dict[str, Optional[List[str]]] = Field(
        ...,
        description=(
            "Per-phase tools, MERGED into the stored file: only NAMED phases change; "
            "an unnamed phase is left untouched. A phase mapped to a list is the operator's "
            'explicit word (e.g. {"visit": ["diary_list"]}); a phase mapped to null DELETES '
            "its entry — reverting to the evolving framework default (the ruled all-cells-cleared "
            "fold, uic c727 ask 2: never a silent tools:[] deny-all). An explicit empty list [] is "
            "a deliberate deny-all and must be sent knowingly."
        ),
    )


@router.get("/{name}/tool-policy")
def get_entity_tool_policy(name: str) -> Dict[str, Any]:
    from abstractruntime import PHASES, resolve_tool_grant
    from abstractruntime.identity.tool_policy import ALL_TOOL_NAMES, TIERS

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    from ..tool_inventory import phase_executability

    phases: Dict[str, Any] = {}
    for phase in PHASES:
        # Display resolution: the bare default posture — legacy visit/tasked/own_time
        # show the full ruled default (tier-1 + workspace, maintainer
        # 2026-07-11; Q1 c684), sleep the read-only exploration set;
        # enable_workspace is inert.
        grant = resolve_tool_grant(home_dir, phase, enable_workspace=False)
        # executable per cell (entity's c72 wire shape; c69 audit: a check
        # is the GRANT — what a live session can actually call also depends
        # on the lane's wiring; cells with ok=false render the amber cue).
        executable: Dict[str, Any] = {}
        for tool in grant.tools:
            ok, reason = phase_executability(tool, phase)
            executable[tool] = {"ok": ok, **({"reason": reason} if reason else {})}
        phases[phase] = {
            "tools": list(grant.tools),
            "source": grant.source,
            "notes": list(grant.notes),
            "executable": executable,
        }
    out: Dict[str, Any] = {
        "phases": phases,
        "all_tools": list(ALL_TOOL_NAMES),
        "tiers": {tier: list(names) for tier, names in TIERS.items()},
    }
    # Per-tool RISK TRIO join (entity c4643: the console's badge is staged
    # dark and lights on this map). Source: the annotated walled rows — the
    # SAME runtime-authored fields discovery serves (risk_tier=band word,
    # risk_rank=int, presentation; grantable rides for the life-plane rows).
    # Render-when-present: an older runtime serves no map, never a fake one.
    try:
        from ..tool_inventory import entity_walled_inventory

        risk: Dict[str, Any] = {}
        for row in entity_walled_inventory():
            fields = {
                k: row[k]
                for k in ("risk_tier", "risk_rank", "risk_presentation", "risk_mapping_version", "grantable")
                if k in row and row[k] is not None
            }
            if fields:
                risk[str(row["name"])] = fields
        if risk:
            out["risk"] = risk
    except Exception:  # noqa: BLE001 - the join is additive
        pass
    return out


@router.put("/{name}/tool-policy")
def put_entity_tool_policy(name: str, req: PutToolPolicyRequest) -> Dict[str, Any]:
    """Write the entity's phase tool grants — MARKER-FIRST (entity c4643
    standing ask, the work-order PUT's exact discipline): a grant change is
    an operator act on the entity's biography; the durable marker lands
    BEFORE the write, and a home that cannot record refuses the change."""
    from abstractruntime import write_policy_file

    from ..entity_replay import record_host_marker

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    role = _settings_role(registry, manifest)
    if role == "creator":
        from ..entity_settings_access import REASON_ADMIN_ONLY_TOOL, tool_bound_problem

        problem = tool_bound_problem(manifest.slug, registry.entities_dir / manifest.slug, req.policy or {})
        if problem:
            raise _bound_refusal(problem, REASON_ADMIN_ONLY_TOOL)
    try:
        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="tool_policy_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": _task_actor(),
                "as": role,
                "phases_named": sorted(k for k in (req.policy or {}).keys() if isinstance(k, str)),
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"tool policy change refused: the durable marker could not be recorded ({e}) — retry when the home is reachable",
        )
    try:
        write_policy_file(registry.entities_dir / manifest.slug, req.policy)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return get_entity_tool_policy(name)


# ------------------------------------------------------------- work order
# The work-phase lane's operator write surface (laurent seq 155 "the entity
# must be able to work and execute commands when it works"; runtime shipped
# the loop half — work_order.md's PRESENCE shifts the next day-open to
# phase=work, the WORK column of tool_policy.yaml applies, the entity
# declares done/blocked). The gateway owns the WRITE (the entity never
# writes its own order — same authority split as tool_policy.yaml). A set
# is marker-first (a work order is a mission on the entity's biography);
# clearing archives visibly (never a silent delete — runtime's
# archive_work_order rule). The completed order (work_order.done.md) is
# served read-only so the operator sees the entity's verdict history.


class PutWorkOrderRequest(BaseModel):
    order: Optional[str] = Field(
        default=None,
        description="The work-order text (a mission the entity works next day-open). Null/omitted with clear=true removes the standing order.",
        max_length=20000,
    )
    clear: bool = Field(default=False, description="true = archive+remove the standing order; personal time returns next day-open")


@router.get("/{name}/work-order")
def get_entity_work_order(name: str) -> Dict[str, Any]:
    """The standing work order + the archived history (read-only).

    `order` is the live standing order (null = no order, the day runs
    personal). `active` mirrors presence. `done_history` is the archived
    verdicts (work_order.done.md) so the operator reads what the entity
    finished or was blocked on — visible, never deleted."""
    from abstractruntime.identity.life import read_work_order

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    order = read_work_order(home_dir)
    out: Dict[str, Any] = {"order": order, "active": bool(order)}
    done_path = home_dir / "work_order.done.md"
    try:
        if done_path.exists():
            out["done_history"] = done_path.read_text(encoding="utf-8")
    except Exception as e:  # noqa: BLE001 - history is garnish, never load-bearing
        out["warnings"] = [f"#FALLBACK done history unreadable: {e}"]
    return out


@router.put("/{name}/work-order")
def put_entity_work_order(name: str, req: PutWorkOrderRequest) -> Dict[str, Any]:
    """Set or clear the entity's work order (marker-first). Setting writes
    work_order.md (the loop shifts to phase=work next day-open); clearing
    archives the standing order to work_order.done.md and removes it
    (personal returns). The entity never reaches this door — the write
    authority is the operator's, exactly like tool_policy.yaml."""
    from abstractruntime.identity.life import (
        WORK_ORDER_FILENAME,
        archive_work_order,
        read_work_order,
    )

    from ..entity_replay import record_host_marker

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug

    order_text = (req.order or "").strip()
    if not req.clear and not order_text:
        raise HTTPException(
            status_code=400,
            detail="a work order needs text (or clear=true to remove the standing order)",
        )
    actor = _task_actor()
    prior = read_work_order(home_dir)

    # Marker BEFORE the write (P2-2: a recorded change that never happened is
    # worse than a 4xx — validate first, then mark, then write).
    try:
        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="work_order_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": actor,
                "change": "cleared" if req.clear else "set",
                "had_prior": bool(prior),
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"work order change refused: the durable marker could not be recorded ({e}) — retry when the home is reachable",
        )

    if req.clear:
        # Archive the standing order (verdict names the operator's clear),
        # then it is gone from the live path — personal returns next day-open.
        archive_work_order(home_dir, verdict=f"cleared by {actor}")
        # The order no longer holds the phase: own time may start (contract-phases v2 §4.2).
        from ..entity_phase import reconcile, safe_publish

        try:
            reconcile(registry, name, "work_ended")
        except Exception:  # noqa: BLE001 - the clear itself landed
            logger.exception("reconcile after the work order was cleared failed for %s", name)
        safe_publish(registry, name, "work_ended")
        return get_entity_work_order(name)
    try:
        (home_dir / WORK_ORDER_FILENAME).write_text(order_text + "\n", encoding="utf-8")
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"could not write the work order: {e}")
    _job_queued(registry, name)
    return get_entity_work_order(name)


def _job_queued(registry: Any, name: str) -> None:
    """A job was queued (a work order, a task): he moves to work when nothing holds the phase
    (contract v3 D1 — no work switch; own time, if running, is interrupted by the loop's own gate)."""
    from ..entity_phase import reconcile, safe_publish

    try:
        reconcile(registry, name, "job_queued")
    except Exception:  # noqa: BLE001 - the job itself landed
        logger.exception("reconcile after a job was queued failed for %s", name)
    safe_publish(registry, name, "job_queued")


# ------------------------------------------------------------- candidates
# The sleep passes' review desk (W3 second half, wave-4 dispatch c3291;
# unblocked 2026-07-20 — the engine verbs shipped ahead of the W2 miner:
# promote_candidate carries the independence test, reject_candidate the
# mandatory reason). Sleep PROPOSES; waking evidence DISPOSES — these doors
# are the operator's disposal surface. Graph acts, journal-recorded by the
# engine with the principal-stamped actor; no host marker needed (the
# journal IS the record for graph writes; markers are for door/config acts).


class PromoteCandidateRequest(BaseModel):
    corroborating_ids: List[str] = Field(..., description="Records corroborating the candidate (independence test: >=2 distinct origins, distinct from the candidate's own)")
    reason: str = Field(..., min_length=3, description="Why this candidate is promoted (journal-recorded)")


class RejectCandidateRequest(BaseModel):
    reason: str = Field(..., min_length=3, description="The honest no (mandatory; journal-recorded)")
    hide: bool = Field(default=False, description="Also hide from search (judgment is not erasure; hiding is a separate stated act)")


@router.get("/{name}/candidates")
def list_entity_candidates(name: str) -> Dict[str, Any]:
    """The standing review desk: inactive maintenance candidates awaiting
    promote/reject. Serves the engine's shape verbatim (render-when-present;
    an engine without candidates serves an empty list, never an error)."""
    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home = registry.get_home(manifest.slug)
    return {"candidates": home.list_maintenance_candidates()}


def _candidate_scope(home: Any, record_id: str) -> tuple:
    """The candidate's own scope pair — the verbs act in the scope the
    record lives in, never a caller-claimed one."""
    for c in home.list_maintenance_candidates(limit=500):
        if c["record_id"] == record_id and c.get("scope") and c.get("owner_id"):
            return str(c["scope"]), str(c["owner_id"])
    raise HTTPException(status_code=404, detail=f"no standing candidate {record_id!r} on this home")


@router.post("/{name}/candidates/{record_id}/promote")
def promote_entity_candidate(name: str, record_id: str, req: PromoteCandidateRequest) -> Dict[str, Any]:
    """Promote with the independence test (>=2 corroborating records of
    distinct origins). The engine refuses thin evidence loudly — the door
    passes its human-written error through."""
    try:
        from abstractruntime.integrations.abstractmemory.memory_facade import promote_candidate
    except ImportError:
        raise HTTPException(status_code=501, detail="this engine predates candidate review — upgrade abstractmemory")
    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home = registry.get_home(manifest.slug)
    scope, owner = _candidate_scope(home, record_id)
    try:
        result = promote_candidate(
            home.store, home.journal,
            record_id=record_id, scope=scope, owner_id=owner,
            corroborating_ids=list(req.corroborating_ids),
            reason=req.reason.strip(),
            actor=_task_actor(),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"promoted": True, "record_id": record_id, "result": result}


@router.post("/{name}/candidates/{record_id}/reject")
def reject_entity_candidate(name: str, record_id: str, req: RejectCandidateRequest) -> Dict[str, Any]:
    """The honest no: lifecycle=rejected with the mandatory reason; the
    record stays indexed unless hide=true (a separate, stated act)."""
    try:
        from abstractruntime.integrations.abstractmemory.memory_facade import reject_candidate
    except ImportError:
        raise HTTPException(status_code=501, detail="this engine predates candidate review — upgrade abstractmemory")
    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home = registry.get_home(manifest.slug)
    scope, owner = _candidate_scope(home, record_id)
    try:
        result = reject_candidate(
            home.store, home.journal,
            record_id=record_id, scope=scope, owner_id=owner,
            reason=req.reason.strip(), hide=bool(req.hide),
            actor=_task_actor(),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"rejected": True, "record_id": record_id, "result": result}


# ----------------------------------------------------------------- skills
# Per-entity skills selection (laurent c2857; shape committed c2838, adopted
# by skill c2840/uic c2863): WHAT an entity is taught beyond the capability
# map. Selection persists in the home (<home>/skills.yaml — travels on
# copy); resolution is SERVER-SIDE through the same trust gate as every
# other lane (default-requested, never trust-bypassed); the GET serves the
# selection + resolved roster rows + the PhaseCapabilityMatrix payload so
# entity's tab and the console render ONE truth with zero mapping code.
# DELIVERY into entity prompts deliberately absent until runtime elects the
# composition slot (c2859 ask 1).


class SkillSelectionEntry(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    phases: Optional[List[str]] = Field(
        default=None,
        description="Ruled-four phases this skill is selected for; ABSENT = selected everywhere (global)",
    )


class PutSkillsRequest(BaseModel):
    skills: List[SkillSelectionEntry] = Field(
        ...,
        description="WHOLE-DOCUMENT REPLACE: the complete selection (an empty list deselects everything)",
    )


@router.get("/{name}/skills")
def get_entity_skills(name: str) -> Dict[str, Any]:
    from ..entity_skills import resolve_entity_skills

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    svc = get_gateway_service()
    return resolve_entity_skills(
        registry.entities_dir / manifest.slug,
        data_dir=svc.config.data_dir,
    )


@router.put("/{name}/skills")
def put_entity_skills(name: str, req: PutSkillsRequest) -> Dict[str, Any]:
    """Replace the selection — marker-first like substrate/capability-map
    (what a mind is taught is answerable from the stream); the response is
    the resolved view, so a typo'd name or blocked skill is VISIBLE the
    moment it is written (labeled verdict, never a silent no-op)."""
    from ..entity_skills import read_skills_selection, validate_skills_selection, write_skills_selection

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    # Validate BEFORE the marker (P2-2 rule: a recorded change that never
    # happened is worse than a 400).
    try:
        normalized = validate_skills_selection([s.model_dump(exclude_none=True) for s in req.skills])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    prior = read_skills_selection(home_dir)
    actor = _task_actor()
    try:
        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="skills_selection_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": actor,
                "as": _settings_role(registry, manifest),
                "old": [{"name": s["name"], **({"phases": s["phases"]} if s.get("phases") else {})} for s in prior.get("skills") or []],
                "new": [{"name": s["name"], **({"phases": s["phases"]} if s.get("phases") else {})} for s in normalized],
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"skills selection change refused: the durable marker could not be recorded ({e}) — "
            "an unrecorded teaching change is not allowed; retry when the home is reachable",
        )
    try:
        write_skills_selection(home_dir, normalized)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return get_entity_skills(name)


# ------------------------------------------------------------ system prompt
# The operator's editable prompt layers (maintainer, 2026-07-11: "a
# tab/badge for system prompt that we could rewrite"). The overlay lives in
# the home (<home>/system_prompt.yaml, beside substrate.yaml); sessions read
# it at summon time. The identity prelude and the tools contract are shown
# but never text-editable here: identity evolves by the entity's own acts,
# and the tools text derives from the actual grant (the tools tab edits it).


class PutPromptOverlayRequest(BaseModel):
    overlay: Dict[str, str] = Field(
        ...,
        description=(
            'Editable prompt layers, e.g. {"conversation": "...", "visit": "...", '
            '"personal": "...", "operator": "..."}. WHOLE-DOCUMENT REPLACE: an '
            "absent key reverts to the built-in default exactly like an empty "
            "string — send every layer you want kept."
        ),
    )


@router.get("/{name}/prompt")
def get_entity_prompt(name: str) -> Dict[str, Any]:
    """The system prompt as its layers: rendered identity prelude
    (read-only), each editable layer with its current text + source
    (default | overlay), the built-in defaults for reference, and the
    grant-derived tools preview (visit-phase composition — the personal
    layer previews as its own text). Rendering identity never deposits
    usage; opening the home only touches disk to initialize empty db
    files on a never-opened home."""
    from abstractruntime import resolve_tool_grant
    from abstractruntime.identity.chat import compose_system_base, default_prompt_texts, open_home
    from abstractruntime.identity.prelude import render_summon_prelude
    from abstractruntime.identity.prompt_overlay import OVERLAY_FILENAME, read_prompt_overlay

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug

    overlay = read_prompt_overlay(home_dir)
    overlay_error = overlay.pop("#error", None)
    defaults = default_prompt_texts()
    # default_prompt_texts serves the RULED keys plus derived legacy twins
    # (so pre-flip serving processes keep reading). The EDITABLE listing
    # serves ruled spellings only — the operator never reads a retired word;
    # the filter uses runtime's own alias table (one source, never a second
    # hand-written copy — the diary_type-clamp drift class).
    try:
        from abstractruntime.identity.prompt_overlay import LEGACY_OVERLAY_KEY_ALIASES

        legacy_keys = set(LEGACY_OVERLAY_KEY_ALIASES.keys())
    except Exception:  # pragma: no cover - pre-flip runtime has no alias table
        legacy_keys = set()
    layers = {
        key: {
            "text": overlay.get(key, "" if key == "operator" else defaults[key]),
            "source": "overlay" if key in overlay else "default",
        }
        for key in defaults
        if key not in legacy_keys
    }

    # The rendered head, exactly as the next visit summon would compose it
    # (pure read; a refused prelude reports its reasons instead of a 500).
    # No embedder: the prelude render never touches vectors, and a prompt
    # preview must not block on embeddings reachability.
    prelude_text = ""
    preview = ""
    warnings: List[str] = []
    try:
        # A pure read (the prompt preview): an unfenced reader says so (runtime e410877: fence=None
        # written explicitly, grep-able); nothing here writes.
        home = open_home(home_dir, fence=None)
    except (SystemExit, Exception) as e:  # open_home refuses via SystemExit — never kill the worker
        raise HTTPException(status_code=500, detail=f"home open failed: {e}")
    try:
        prelude = render_summon_prelude(
            home.ms, home.diary, entity_id=home.entity_id, budget=1600, spark=home.spark
        )
        warnings.extend(str(w) for w in prelude.get("warnings", []))
        if not prelude.get("refused"):
            prelude_text = str(prelude.get("text") or "")
            grant = resolve_tool_grant(home_dir, "visit", enable_workspace=False)
            preview = compose_system_base(
                prelude_text,
                phase="visit",
                overlay=overlay,
                allowed_tools=tuple(grant.tools),
                workspace_enabled=grant.workspace_enabled,
            )
    finally:
        home.close()
    raw_file: Optional[str] = None
    if overlay_error:
        # Show the unreadable file's bytes so a hand-edit is recoverable
        # instead of silently clobbered by the next save.
        warnings.append("#FALLBACK system_prompt.yaml unreadable; built-in defaults used")
        try:
            raw_file = (home_dir / OVERLAY_FILENAME).read_text(encoding="utf-8")
        except Exception:
            raw_file = None
    if "conversation" in overlay and "```diary" not in overlay["conversation"]:
        warnings.append(
            "the conversation rewrite no longer explains the ```diary election syntax — "
            "diary elections may quietly stop"
        )

    return {
        "layers": layers,
        "defaults": {k: v for k, v in defaults.items() if k not in legacy_keys},
        "prelude": prelude_text,
        "preview": preview,
        "warnings": warnings,
        # Ruled spellings only — legacy alias twins keep RESOLVING (runtime
        # reads both) but are never offered as editable layers.
        "editable": [k for k in defaults.keys() if k not in legacy_keys],
        "raw_file": raw_file,
    }


@router.put("/{name}/prompt")
def put_entity_prompt(name: str, req: PutPromptOverlayRequest) -> Dict[str, Any]:
    from abstractruntime.identity.chat import default_prompt_texts
    from abstractruntime.identity.prompt_overlay import write_prompt_overlay

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    # A layer pasted back byte-identical to its default is NOT a rewrite —
    # storing it would badge "rewritten" forever and freeze the text against
    # future default improvements ("copy to editor" + save unchanged).
    defaults = default_prompt_texts()
    overlay = {
        key: value
        for key, value in (req.overlay or {}).items()
        if str(value).strip() != str(defaults.get(key, "")).strip()
    }
    try:
        write_prompt_overlay(registry.entities_dir / manifest.slug, overlay)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # MARKER-FIRST (adversary find, 2026-07-11): an operator prompt change
    # is a host act on the entity's story — without a marker, standing
    # instructions could change silently between sessions while every
    # other operator act (summons, state, diary reads) is on the stream.
    # Word-free: layer names + short content hashes (drift is detectable,
    # the words themselves stay in the home file).
    try:
        import hashlib as _hashlib

        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        # Empty values in `overlay` mean REVERT (write drops them); the
        # marker hashes only the layers that remain live after this write.
        live = {k: str(v).strip() for k, v in overlay.items() if str(v).strip()}
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="prompt_overlay_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": _task_actor(),
                "as": _settings_role(registry, manifest),
                "layers": {
                    key: _hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
                    for key, text in sorted(live.items())
                },
                "reverted": sorted(k for k in (req.overlay or {}) if k not in live),
            },
        )
    except Exception:
        pass  # a marker failure never blocks the operator's write
    return get_entity_prompt(name)


# --------------------------------------------------------------- substrate
# ONE mind substrate per entity (maintainer ruling 2026-07-09 06:32: "i
# don't see the point in having potentially different models for visit and
# own time"). The choice persists in the home (substrate.yaml, operator-
# owned like tool_policy.yaml); visits AND the loop resolve it; the UI reads
# it here instead of asking twice.


class PutSubstrateRequest(BaseModel):
    provider: Optional[str] = Field(default=None, description="abstractcore provider (required unless clear)")
    model: Optional[str] = Field(default=None, description="Model (required unless clear)")
    # true = remove the entity's own mind: it thinks with the gateway default
    # (the text route) again. The change is recorded like any mind swap.
    clear: bool = Field(default=False)
    # MTP intent (round 3, the kit's SpeculationValue): absent = keep the
    # stored value; null = clear; false = explicitly off; {"mode":
    # "native_mtp", "num_draft_tokens": N, "require_acceleration": true}.
    speculation: Optional[Any] = Field(default=None)
    # Optional reasoning effort for the mind (reasoning-first-citizen plan).
    # Absent = keep whatever is stored; explicit null = clear; a value sets
    # it (presence is read from model_fields_set). Spelled `thinking` on the
    # wire and at rest (the one-name decision).
    thinking: Optional[str] = Field(default=None, max_length=40)


@router.get("/{name}/substrate")
def get_entity_substrate(name: str) -> Dict[str, Any]:
    """The entity's mind: its OWN choice (provider/model/thinking/speculation;
    null when it has none) plus `gateway_default` (the gateway's text route)
    and `effective` (what its next visit thinks with). `source` is "entity"
    (its own choice), "gateway" (the gateway default) or "unset" (the gateway
    has no text model: `note` says what to do)."""
    from ..entity_chat import NO_TEXT_MODEL_REFUSAL, gateway_text_mind, read_entity_substrate

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    stored = read_entity_substrate(registry.entities_dir / manifest.slug)
    route = gateway_text_mind()
    gateway_default = (
        {"provider": route["provider"], "model": route["model"], "thinking": route["reasoning"]}
        if route["provider"] and route["model"] else None
    )
    if stored:
        own = {
            "provider": stored["provider"],
            "model": stored["model"],
            "thinking": stored.get("thinking") or None,
            "speculation": stored.get("speculation"),
        }
        return {**own, "source": "entity", "effective": dict(own), "gateway_default": gateway_default}
    out: Dict[str, Any] = {
        "provider": None, "model": None, "thinking": None, "speculation": None,
        "source": "gateway" if gateway_default else "unset",
        "effective": dict(gateway_default) if gateway_default else None,
        "gateway_default": gateway_default,
    }
    if not gateway_default:
        out["note"] = NO_TEXT_MODEL_REFUSAL
    return out


@router.put("/{name}/substrate")
def put_entity_substrate(name: str, req: PutSubstrateRequest) -> Dict[str, Any]:
    """The ONE sanctioned substrate write path (laurent 12:39, hypnos
    incident): a mind swap is a DURABLE EVENT on the life — the marker
    (old → new, principal, timestamp) lands BEFORE the file moves, so
    "which llm was behind during which time" is answerable from the
    stream even if the write itself crashes. Direct file edits bypass
    this record; the 12:24 emergency flip proved the gap from inside.

    Serialized per slug (adversary cycle-2 N5): read-prior -> marker ->
    write must not interleave with a concurrent PUT — keep-semantics reads
    the prior, so a racing provider-only save could rewrite the file
    without an effort neither caller asked to clear."""
    from ..entity_seat import summon_guard_lock

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    _put_lock = summon_guard_lock(manifest.slug)
    if not _put_lock.acquire(timeout=10.0):
        raise HTTPException(status_code=503, detail="substrate write busy — retry")
    try:
        return _put_entity_substrate_locked(name, req, registry=registry, manifest=manifest)
    finally:
        _put_lock.release()


def _put_entity_substrate_locked(name: str, req: PutSubstrateRequest, *, registry, manifest) -> Dict[str, Any]:
    from ..entity_chat import (
        clear_entity_substrate,
        normalize_speculation,
        read_entity_substrate,
        write_entity_substrate,
    )
    from ..security.principal import current_gateway_principal
    home_dir = registry.entities_dir / manifest.slug
    prior = read_entity_substrate(home_dir) or {}
    if req.clear:
        return _clear_entity_substrate_locked(name, registry=registry, manifest=manifest, prior=prior,
                                              clear=clear_entity_substrate)
    # Strip-validate BEFORE the marker (adversary P2-2: min_length=1 accepts
    # " "; the writer strips and raises AFTER the substrate_changed marker
    # landed — a recorded mind-swap that never happened).
    provider_in = str(req.provider or "").strip()
    model_in = str(req.model or "").strip()
    if not provider_in or not model_in:
        raise HTTPException(
            status_code=400,
            detail="Choose both a provider and a model, or use the Gateway default.",
        )
    if "speculation" in req.model_fields_set:
        speculation_in = normalize_speculation(req.speculation)
        if req.speculation is not None and speculation_in is None:
            raise HTTPException(
                status_code=400,
                detail="MTP must be off (false) or {\"mode\": \"native_mtp\", \"num_draft_tokens\": N} with N of 1 or more.",
            )
    else:
        speculation_in = prior.get("speculation")
    # Reasoning effort: absent field = keep the stored value (a client that
    # predates the field can never erase it); explicit null = clear; a
    # value sets it. The value must be from the advertised vocabulary
    # (adversary cycle-2 N4): this is the ONE sanctioned write door for a
    # closed set the gateway itself advertises — a stored typo would fail
    # one lane loudly and silently do nothing in another. This validates
    # VOCABULARY, never model capability (that stays core's).
    # "off" is the kit picker's spelling for a model whose only control is
    # thinking on/off (capability thinking_control), like "auto".
    _THINKING_VOCAB = {"none", "minimal", "low", "medium", "high", "xhigh", "auto", "on", "off"}
    if "thinking" in req.model_fields_set:
        thinking_in = str(req.thinking or "").strip() or None
        if thinking_in is not None and thinking_in.lower() not in _THINKING_VOCAB:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"unknown reasoning effort {thinking_in!r} — one of: "
                    + ", ".join(sorted(_THINKING_VOCAB))
                ),
            )
        if thinking_in is not None:
            thinking_in = thinking_in.lower()
    else:
        thinking_in = str(prior.get("thinking") or "").strip() or None
    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    # R16.5: the entity's creator picks among the models the gateway offers (the list the
    # mind picker shows a member); an admin may name any model.
    role = _settings_role(registry, manifest)
    if role == "creator":
        from ..entity_settings_access import REASON_NOT_OFFERED, mind_bound_problem

        problem = mind_bound_problem(provider_in, model_in)
        if problem:
            raise _bound_refusal(problem, REASON_NOT_OFFERED)
    # MARKER-FIRST: record the intent before the file changes. A marker
    # failure blocks the write (unlike cosmetic markers) — an unrecorded
    # substrate change is the incident class this closes.
    try:
        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="substrate_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": actor,
                "as": role,
                "old": {
                    "provider": prior.get("provider"),
                    "model": prior.get("model"),
                    "thinking": prior.get("thinking") or None,
                },
                "new": {"provider": provider_in, "model": model_in, "thinking": thinking_in},
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"substrate change refused: the durable marker could not be recorded ({e}) — "
            "an unrecorded mind swap is not allowed; retry when the home is reachable",
        )
    try:
        write_entity_substrate(
            home_dir, provider=provider_in, model=model_in, thinking=thinking_in, speculation=speculation_in
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return get_entity_substrate(name)


def _clear_entity_substrate_locked(name: str, *, registry, manifest, prior: Dict[str, Any], clear) -> Dict[str, Any]:
    """Back to the Gateway default: marker first (old -> gateway default),
    then the file goes. Clearing a mind that is already the default is a
    no-op (no marker)."""
    from ..security.principal import current_gateway_principal

    home_dir = registry.entities_dir / manifest.slug
    if not prior:
        return get_entity_substrate(name)
    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    try:
        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="substrate_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": actor,
                "old": {
                    "provider": prior.get("provider"),
                    "model": prior.get("model"),
                    "thinking": prior.get("thinking") or None,
                },
                "new": {"source": "gateway"},
                "as": _settings_role(registry, manifest),
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Mind not changed: the change could not be recorded in its history ({e}). Try again.",
        )
    clear(home_dir)
    return get_entity_substrate(name)


# -------------------------------------------------------- cognition profile
# Which model each part of its thinking uses, how many memories a turn brings
# to mind, and how readily memory work revisits what it understood
# (<home>/cognition.yaml, runtime identity.cognition_profile). The logic is
# entity_cognition_profile.py; the door rules are the substrate's: one write
# per slug at a time, validation before the marker, the creator bound, the
# `cognition_profile_changed` marker before the file moves.


@router.get("/{name}/cognition-profile")
def get_entity_cognition_profile(name: str) -> Dict[str, Any]:
    from ..entity_cognition_profile import cognition_profile_view

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    return cognition_profile_view(registry.entities_dir / manifest.slug)


@router.put("/{name}/cognition-profile")
def put_entity_cognition_profile(name: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    from ..entity_cognition_profile import CognitionProfileRefused, put_cognition_profile
    from ..entity_replay import record_host_marker
    from ..entity_seat import summon_guard_lock
    from ..entity_settings_access import mind_bound_problem

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    role = _settings_role(registry, manifest)

    def _record(details: Dict[str, Any]) -> None:
        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="cognition_profile_changed",
            journal_seq=int(home.memory.current_seq()),
            details=details,
        )

    lock = summon_guard_lock(manifest.slug)
    if not lock.acquire(timeout=10.0):
        raise HTTPException(status_code=503, detail="Thinking settings are being saved already. Try again.")
    try:
        return put_cognition_profile(
            home_dir=registry.entities_dir / manifest.slug,
            body=body,
            role=role,
            actor=_task_actor(),
            data_dir=registry.data_dir,
            root_data_dir=registry.root_data_dir,
            bound_problem=mind_bound_problem,
            record_marker=_record,
        )
    except CognitionProfileRefused as e:
        raise HTTPException(status_code=e.status, detail=e.detail)
    finally:
        lock.release()


# ----------------------------------------------------------------- identity
# The entity's digital identity (framework ADR 0052, backlog 1119): its look (an abstractavatar
# design and a colour) and its voice, ONE record in the home (`identity.json`, AbstractRuntime's
# format and writer). The door validates at SET time (entity_identity.py: hold -> design -> voice
# offered -> voice downloaded, for every role), records the default once per home, and serves the
# record with its fingerprint and age. On a home with a record the legacy `voice` and `appearance`
# routes below read and write THROUGH it; a home without one keeps their old behaviour.


from ..entity_identity import IdentityAvatarBody, IdentityBody, IdentityVoiceBody  # noqa: E402 - the shared identity body


class PutIdentityRequest(IdentityBody):
    clear: bool = Field(default=False, description="Refused: an identity is changed, never cleared")


CreateEntityRequest.model_rebuild()  # its `identity` field names PutIdentityRequest, defined here


def _identity_response(e: Any) -> Any:
    """The HTTP answer of an identity refusal or invalid value."""
    from fastapi.responses import JSONResponse

    from ..entity_identity import identity_refusal_body

    # Every caller is an entity route of this plane: an unreadable record is named from its entities
    # folder (`castor/identity.json`), never by its absolute path.
    status, content = identity_refusal_body(e, root=_registry().entities_dir)
    return JSONResponse(status_code=status, content=content)


def _identity_from_body(avatar: Any, voice: Any) -> Tuple[Any, Any]:
    from ..entity_identity import choice_from_body

    return choice_from_body(avatar, voice)


def _read_home_identity(home_dir: Any) -> Any:
    """The home's identity record or None (a legacy home); an unreadable one raises."""
    from abstractruntime.identity.digital_identity import read_identity

    return read_identity(home_dir)


@router.get("/{name}/identity")
def get_entity_identity(name: str, rev: Optional[int] = None) -> Any:
    """`{entity_id, identity: {rev, avatar: {style, color, source, watch_code}, voice, set_at, set_by},
    identity_ref, fingerprint, age}`; `?rev=N` serves an earlier revision from the home's biography.
    A home the boot pass skipped records its default here (unless it is held)."""
    from abstractruntime.identity.digital_identity import IdentityInvalid, IdentityUnreadable

    from ..entity_identity import IdentityRefused, identity_view

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    try:
        return identity_view(registry, manifest, rev=rev)
    except (IdentityRefused, IdentityInvalid, IdentityUnreadable) as e:
        return _identity_response(e)


@router.put("/{name}/identity")
def put_entity_identity(name: str, req: PutIdentityRequest) -> Any:
    """Set the whole identity (admin or the entity's creator): the design, its colour and the voice.
    Refused in order: the home is held (409); the design is not in this gateway's avatar catalog or
    cannot be drawn on the Watch (400); the voice is not offered here (400); its model is not
    downloaded (409, `error.download`). `clear` is refused: an identity is changed, never cleared."""
    from abstractruntime.identity.digital_identity import IdentityInvalid, IdentityUnreadable

    from ..entity_identity import PROVENANCE_IDENTITY, IdentityRefused, identity_view, set_identity

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    if req.clear:
        raise HTTPException(
            status_code=400,
            detail=f"{manifest.name}'s identity can't be cleared: choose another look or voice instead.",
        )
    try:
        avatar, voice = _identity_from_body(req.avatar, req.voice)
        set_identity(
            registry,
            manifest,
            avatar=avatar,
            voice=voice,
            actor=_task_actor(),
            role=_settings_role(registry, manifest),
            provenance=PROVENANCE_IDENTITY,
        )
        return identity_view(registry, manifest)
    except (IdentityRefused, IdentityInvalid, IdentityUnreadable) as e:
        return _identity_response(e)


# ------------------------------------------------------------------- voice
# Per-entity voice (laurent dm#10, 2026-07-17; adversarial design review
# folded — see entity_voice.py). The CHOICE lives in the home (voice.yaml,
# full {provider, model, voice} triple — never a bare voice id); resolution
# is late-bound and SERVER-SIDE in the entity TTS endpoints below; the
# generic /runs/{id}/voice/tts* routes stay entity-blind (a run→home
# back-resolution would trust client-crafted scope strings). Missing voice
# DEGRADES down the chain (request > entity > user/gateway capability
# default > engine default) — the opposite of substrate's refuse-on-missing,
# which is why this is a separate file.


class PutVoiceRequest(BaseModel):
    provider: Optional[str] = Field(default=None, description="TTS provider (required unless clear)")
    model: Optional[str] = Field(default=None, description="TTS model (required unless clear)")
    voice: Optional[str] = Field(default=None, description="Voice id for that provider/model (required unless clear)")
    speed: Optional[float] = Field(default=None, gt=0)
    quality_preset: Optional[str] = Field(default=None, max_length=32)
    clear: bool = Field(default=False, description="true = remove the choice; the entity falls back down the chain")


class PutAppearanceRequest(BaseModel):
    color: Optional[str] = Field(default=None, description="#RRGGBB")
    shape: Optional[str] = Field(default=None, description="planet | kitty | face | wave")
    clear: bool = Field(default=False, description="Back to the client's default look")


@router.get("/{name}/appearance")
def get_entity_appearance(name: str) -> Dict[str, Any]:
    """How client apps draw the entity: `{color, shape, source}`; source "entity" when it has its
    own look, "default" when unset (both null: the client draws its own default)."""
    from ..entity_appearance import read_entity_appearance

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    try:
        record = _read_home_identity(home_dir)
    except Exception as e:  # noqa: BLE001 - IdentityUnreadable: never read as "unset"
        return _identity_response(e)
    if record is not None:
        # A home with an identity record: its colour, and the shape its design draws (ADR 0052 §9).
        from ..entity_identity import derived_shape

        return {"color": record.avatar.color, "shape": derived_shape(record.avatar.style), "source": "identity"}
    stored = read_entity_appearance(home_dir)
    return {"color": stored.get("color"), "shape": stored.get("shape"), "source": "entity" if stored else "default"}


@router.put("/{name}/appearance")
def put_entity_appearance(name: str, req: PutAppearanceRequest) -> Dict[str, Any]:
    """Set (the whole look: what is not given is unset) or clear the entity's look. Admin or its
    creator."""
    from ..entity_appearance import clear_entity_appearance, normalize_appearance, write_entity_appearance

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    try:
        record = _read_home_identity(home_dir)
    except Exception as e:  # noqa: BLE001 - IdentityUnreadable
        return _identity_response(e)
    if record is not None:
        return _put_appearance_through_identity(registry, manifest, record, req)
    if req.clear:
        if req.color or req.shape:
            raise HTTPException(status_code=400, detail="clear=true takes no other fields")
        clear_entity_appearance(home_dir)
    else:
        try:
            given = normalize_appearance(req.color, req.shape)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        write_entity_appearance(home_dir, given)
    return get_entity_appearance(name)


def _put_appearance_through_identity(registry: Any, manifest: Any, record: Any, req: "PutAppearanceRequest") -> Any:
    """`PUT /appearance` on a home with an identity record (ADR 0052 §9): the given colour and shape
    change the record's look (`rev + 1`, `source: chosen`); what is not given keeps its value; the
    voice is kept. `clear` is refused (an identity is never cleared), and so is a look change on a
    record with no voice yet: a chosen identity names its voice."""
    from abstractruntime.identity.digital_identity import AvatarChoice, IdentityInvalid, IdentityUnreadable

    from ..entity_appearance import normalize_appearance
    from ..entity_identity import PROVENANCE_APPEARANCE, IdentityRefused, no_voice_sentence, set_identity, style_for_shape

    if req.clear:
        raise HTTPException(
            status_code=409,
            detail=f"{manifest.name}'s look is part of its identity and can't be cleared: choose another colour or shape instead.",
        )
    try:
        given = normalize_appearance(req.color, req.shape)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if record.voice is None:
        raise HTTPException(status_code=400, detail=no_voice_sentence(manifest.name) + ", then change its look.")
    style = record.avatar.style
    if "shape" in given:
        style = style_for_shape(given["shape"], style, manifest.entity_id)
    avatar = AvatarChoice(style=style, color=given.get("color", record.avatar.color), source="chosen")
    try:
        set_identity(
            registry,
            manifest,
            avatar=avatar,
            voice=record.voice,
            actor=_task_actor(),
            role=_settings_role(registry, manifest),
            provenance=PROVENANCE_APPEARANCE,
        )
    except (IdentityRefused, IdentityInvalid, IdentityUnreadable) as e:
        return _identity_response(e)
    return get_entity_appearance(manifest.slug)


@router.get("/{name}/voice")
def get_entity_voice(name: str) -> Dict[str, Any]:
    """The entity's voice choice + the RESOLVED effective triple.

    Inheritance semantics (laurent dm#68, entity-personal-voice room:
    "any entity should by default inherit the gateway default"): an UNSET
    entity serves `effective` = the fully-resolved triple it would
    actually speak with (the output.voice capability default — provider,
    model, AND voice id, which the catalog alone cannot name), with
    source="gateway-default". Render-when-present: no configured default
    degrades to effective absent + a label — the engine-decides state is
    honest, never a fabricated triple."""
    from ..entity_voice import read_entity_voice

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    try:
        record = _read_home_identity(home_dir)
    except Exception as e:  # noqa: BLE001 - IdentityUnreadable
        return _identity_response(e)
    if record is not None:
        # A home with an identity record: its voice, as recorded (ADR 0052 §9); never the gateway
        # default in its place.
        if record.voice is None:
            from ..entity_identity import no_voice_sentence

            return {"provider": None, "model": None, "voice": None, "source": "identity", "note": no_voice_sentence(manifest.name)}
        chosen = {k: v for k, v in record.voice.to_dict().items() if k != "source"}
        return {**chosen, "source": "identity", "effective": {**chosen, "source": "identity"}}
    stored = read_entity_voice(home_dir)
    if stored:
        return {**stored, "source": "entity", "effective": {**stored, "source": "entity"}}
    out: Dict[str, Any] = {"provider": None, "model": None, "voice": None, "source": "unset"}
    try:
        from ..core_config import gateway_capability_defaults_payload

        payload = gateway_capability_defaults_payload(base_dir=registry.data_dir)
        for row in payload.get("routes", []):
            if (
                str(row.get("kind")) == "output"
                and str(row.get("modality")) == "voice"
                and row.get("provider")
            ):
                options = row.get("options") if isinstance(row.get("options"), dict) else {}
                out["effective"] = {
                    "provider": row.get("provider"),
                    "model": row.get("model"),
                    "voice": options.get("voice"),
                    "source": "gateway-default",
                }
                break
        else:
            out["note"] = "no gateway voice default configured — the voice engine decides"
    except Exception as e:  # noqa: BLE001 - the choice read must not fail on the resolve
        out["note"] = f"#FALLBACK effective default unresolved: {e}"
    return out


@router.put("/{name}/voice")
def put_entity_voice(name: str, req: PutVoiceRequest) -> Dict[str, Any]:
    """Set or clear the entity's voice — marker-first like substrate (a
    voice change is audible identity presentation; 'which voice spoke
    during which time' must be answerable from the stream)."""
    from ..entity_voice import clear_entity_voice, read_entity_voice, write_entity_voice

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    try:
        record = _read_home_identity(home_dir)
    except Exception as e:  # noqa: BLE001 - IdentityUnreadable
        return _identity_response(e)
    if record is not None:
        return _put_voice_through_identity(registry, manifest, record, req)
    # Validate BEFORE the marker (P2-2 rule).
    if req.clear:
        if any(str(x or "").strip() for x in (req.provider, req.model, req.voice)):
            raise HTTPException(status_code=400, detail="clear=true takes no other fields")
    else:
        if not (str(req.provider or "").strip() and str(req.model or "").strip() and str(req.voice or "").strip()):
            raise HTTPException(
                status_code=400,
                detail="an entity voice needs provider AND model AND voice (a voice id is only "
                "meaningful to its backend — the cross-provider leak class); send clear=true to unselect",
            )
    prior = read_entity_voice(home_dir)
    actor = _task_actor()
    # R16.5: the entity's creator picks among the voices the gateway offers (the voice picker's
    # list); an admin may name any voice. Going back to the Gateway default is always allowed.
    role = _settings_role(registry, manifest)
    if role == "creator" and not req.clear:
        from ..entity_settings_access import REASON_NOT_OFFERED, voice_bound_problem

        problem = voice_bound_problem(str(req.provider).strip(), str(req.model).strip(), str(req.voice).strip())
        if problem:
            raise _bound_refusal(problem, REASON_NOT_OFFERED)
    new_value = None if req.clear else {"provider": str(req.provider).strip(), "model": str(req.model).strip(), "voice": str(req.voice).strip()}
    try:
        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="voice_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": actor,
                "as": role,
                "old": ({"provider": prior.get("provider"), "model": prior.get("model"), "voice": prior.get("voice")} if prior else None),
                "new": new_value,
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"voice change refused: the durable marker could not be recorded ({e}) — "
            "an unrecorded voice change is not allowed; retry when the home is reachable",
        )
    if req.clear:
        clear_entity_voice(home_dir)
    else:
        try:
            write_entity_voice(
                home_dir,
                provider=str(req.provider),
                model=str(req.model),
                voice=str(req.voice),
                speed=req.speed,
                quality_preset=req.quality_preset,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    return get_entity_voice(name)


def _put_voice_through_identity(registry: Any, manifest: Any, record: Any, req: "PutVoiceRequest") -> Any:
    """`PUT /voice` on a home with an identity record (ADR 0052 §9): the voice changes in the record
    (`rev + 1`, `source: chosen`) through the same ladder as `PUT /identity`, for every role; the
    look is kept. `clear` is refused: an identity always names its voice."""
    from abstractruntime.identity.digital_identity import IdentityInvalid, IdentityUnreadable, VoiceChoice

    from ..entity_identity import PROVENANCE_VOICE, IdentityRefused, set_identity

    if req.clear:
        raise HTTPException(
            status_code=409,
            detail=f"{manifest.name}'s voice is part of its identity and can't be cleared: choose another voice instead.",
        )
    if not (str(req.provider or "").strip() and str(req.model or "").strip() and str(req.voice or "").strip()):
        raise HTTPException(
            status_code=400,
            detail="an entity voice needs provider AND model AND voice (a voice id is only "
            "meaningful to its backend — the cross-provider leak class)",
        )
    try:
        voice = VoiceChoice(
            provider=str(req.provider).strip(),
            model=str(req.model).strip(),
            voice=str(req.voice).strip(),
            source="chosen",
            speed=float(req.speed) if req.speed is not None else None,
            quality_preset=(str(req.quality_preset).strip() or None) if req.quality_preset is not None else None,
        )
        set_identity(
            registry,
            manifest,
            avatar=record.avatar,
            voice=voice,
            actor=_task_actor(),
            role=_settings_role(registry, manifest),
            provenance=PROVENANCE_VOICE,
        )
    except (IdentityRefused, IdentityInvalid, IdentityUnreadable) as e:
        return _identity_response(e)
    return get_entity_voice(manifest.slug)


def _entity_tts_request(name: str, req: "GatewayVoiceTTSRequest") -> Tuple[Any, "GatewayVoiceTTSRequest", str, str, Any]:
    """Shared half of the entity TTS twins: manifest lookup, late-bound voice
    resolution (anti-mixing rule — the home triple applies only when the
    request names NO voice fields), and the server-minted session-memory
    scope (never trusting a client-crafted scope to claim an entity's
    voice).

    A home with an identity record (ADR 0052 §8) speaks with the record's voice
    (`voice_source: identity`, and the record's ref as the fifth value); a record
    with no voice refuses with its sentence; nothing is ever substituted. A
    request that names a voice field still passes through untouched (`request`,
    no ref: the audio is not the identity's voice)."""
    from abstractruntime.identity.digital_identity import identity_ref

    from ..entity_voice import resolve_entity_voice_fields

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    names_voice = any(str(x or "").strip() for x in (req.provider, req.model, req.voice, req.profile))
    try:
        record = _read_home_identity(home_dir)
    except Exception as e:  # noqa: BLE001 - IdentityUnreadable: an unreadable record never speaks another voice
        from ..entity_identity import without_paths

        logger.error("identity: %s: unreadable record, the TTS lane refuses: %s", manifest.slug, e)
        raise HTTPException(
            status_code=409,
            detail=f"{manifest.name}'s identity record can't be read, so it does not speak: {without_paths(str(e), registry.entities_dir)}",
        )
    ref = None
    if record is not None and not names_voice:
        if record.voice is None:
            from ..entity_identity import no_voice_sentence

            raise HTTPException(status_code=409, detail=no_voice_sentence(manifest.name))
        fields, source = {k: v for k, v in record.voice.to_dict().items() if k != "source"}, "identity"
        ref = identity_ref(manifest.entity_id, record.rev)
    elif record is not None:
        fields, source = {}, "request"
    else:
        fields, source = resolve_entity_voice_fields(
            home_dir,
            request_provider=req.provider,
            request_model=req.model,
            request_voice=req.voice,
            request_profile=req.profile,
        )
    tts_req = req
    if fields:
        tts_req = req.model_copy(update={
            "provider": fields["provider"],
            "model": fields["model"],
            "voice": fields["voice"],
            **({"speed": fields["speed"]} if "speed" in fields and req.speed is None else {}),
            **({"quality_preset": fields["quality_preset"]} if "quality_preset" in fields and not req.quality_preset else {}),
        })
    scope = f"session_memory_entity_voice_{manifest.slug}"
    return manifest, tts_req, scope, source, ref


@router.post("/{name}/voice/tts", dependencies=_PAUSE_GATED)
async def entity_voice_tts(name: str, req: "GatewayVoiceTTSRequest", response: Response) -> Dict[str, Any]:
    """Speak AS the entity — the entity-owned TTS lane (non-stream twin).

    Delegates to the SAME production machinery as the generic route —
    watchdog, durable child, artifact ref all included. Executes on the
    door's runtime, never the per-home store (media blobs must not ride
    homes). The response carries `voice_source` (request|entity|unset) so
    clients render the resolved truth instead of recomposing the chain."""
    from .gateway import voice_tts

    manifest, tts_req, scope, source, ref = _entity_tts_request(name, req)
    resp = await voice_tts(scope, tts_req)
    out = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    out["voice_source"] = source
    out["entity"] = manifest.slug
    if ref is not None:
        out["identity_ref"] = ref.to_dict()
        response.headers["X-Identity-Ref"] = str(ref)
    return out


@router.post("/{name}/voice/tts/stream", dependencies=_PAUSE_GATED)
async def entity_voice_tts_stream(name: str, req: "GatewayVoiceTTSRequest", request: Request):
    """Streaming twin of the entity TTS lane — same resolution, same
    delegation; `X-Voice-Source` rides the response headers (the JSONL
    stream body is the generic route's, byte-unchanged). `request` carries
    the audit detail the generic route fills (voice_stream counters)."""
    from .gateway import voice_tts_stream

    manifest, tts_req, scope, source, ref = _entity_tts_request(name, req)
    response = await voice_tts_stream(scope, tts_req, request)
    try:
        response.headers["X-Voice-Source"] = source
        response.headers["X-Entity"] = manifest.slug
        if ref is not None:
            response.headers["X-Identity-Ref"] = str(ref)
    except Exception:
        pass
    return response


# ---------------------------------------------------------- capability map
# The memory-teaching capability map (laurent c2710; skill seat's
# entity-self-knowledge reference): one file per home
# (`<home>/capability_map.md`), presented VERBATIM by runtime's
# compose_system_base on every summon surface (chat drawer, durable visit,
# own-time loop — read_capability_map in abstractruntime.identity.chat).
# Lifecycle is operator-owned like tool_policy/substrate, and the PUT is
# marker-first: a silent change to what a mind is TAUGHT is the same
# incident class as an unrecorded substrate swap.


class PutCapabilityMapRequest(BaseModel):
    # 256 KiB ceiling: the canonical teaching is ~8 KB; the cap refuses a
    # fat-fingered megabyte paste before it becomes every summon's prompt tax.
    content: str = Field(..., min_length=1, max_length=262144, description="Full markdown teaching text installed as <home>/capability_map.md")


def _capability_map_state(*, home_dir: Any) -> Dict[str, Any]:
    import hashlib as _hashlib
    from pathlib import Path as _Path

    path = _Path(home_dir) / "capability_map.md"
    if not path.is_file():
        return {"installed": False, "size": 0, "sha256": None, "content": None}
    try:
        text = path.read_text(encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"capability map unreadable: {e}")
    raw = text.encode("utf-8")
    return {"installed": True, "size": len(raw), "sha256": _hashlib.sha256(raw).hexdigest(), "content": text}


@router.get("/{name}/capability-map")
def get_entity_capability_map(name: str) -> Dict[str, Any]:
    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    return _capability_map_state(home_dir=registry.entities_dir / manifest.slug)


@router.put("/{name}/capability-map")
def put_entity_capability_map(name: str, req: PutCapabilityMapRequest) -> Dict[str, Any]:
    """Install/update the home's teaching map — marker-first, like substrate.

    The `capability_map_changed` host marker (old/new sha256, principal,
    timestamp) lands BEFORE the file moves so "what was this mind taught,
    when, by whom" is answerable from the replay stream; a marker failure
    refuses the write (an unrecorded teaching change is not allowed).
    """
    import hashlib as _hashlib
    import os as _os
    import tempfile as _tempfile
    from pathlib import Path as _Path

    from ..security.principal import current_gateway_principal

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    # Strip-validate BEFORE the marker (the substrate P2-2 lesson:
    # min_length=1 accepts " "; a recorded change that never happened is
    # worse than a 400).
    content = str(req.content or "")
    if not content.strip():
        raise HTTPException(status_code=400, detail="content must be non-empty markdown teaching text")
    prior = _capability_map_state(home_dir=home_dir)
    new_sha = _hashlib.sha256(content.encode("utf-8")).hexdigest()
    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    try:
        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="capability_map_changed",
            journal_seq=int(home.memory.current_seq()),
            details={
                "channel": "operator",
                "by": actor,
                "old_sha256": prior.get("sha256"),
                "new_sha256": new_sha,
                "size": len(content.encode("utf-8")),
            },
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"capability map change refused: the durable marker could not be recorded ({e}) — "
            "an unrecorded teaching change is not allowed; retry when the home is reachable",
        )
    # Atomic replace so a crash mid-write never leaves a torn teaching file.
    target = _Path(home_dir) / "capability_map.md"
    fd, tmp_name = _tempfile.mkstemp(prefix=".capability_map_", suffix=".tmp", dir=str(home_dir))
    try:
        with _os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        _os.replace(tmp_name, str(target))
    except Exception as e:  # noqa: BLE001
        try:
            _os.unlink(tmp_name)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"capability map write failed: {e}")
    state = _capability_map_state(home_dir=home_dir)
    state.pop("content", None)
    return state


# ---------------------------------------------------------------- task inbox
# The G3 door half (plan v18 gateway §1): tasks left with an entity are
# durable FACTS in the home (`<home>/task_inbox.jsonl`, append-only events,
# fold at read — abstractgateway.entity_tasks). Writers: this endpoint
# (operator origination — continuum's board, code's /entity task verb) and
# visit close (tasks left in a visit). Reader: runtime's R-C day-open (the
# loop half; file schema is the cross-package contract). Ruling-neutral
# under D1: the door records facts; who opens the work phase is runtime's
# ruled behavior. Origin is STAMPED from the authenticated principal or the
# verified visit — payload origin claims are dropped (deposit-gate rule).


class PostTaskRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=500, description="What is asked, one line")
    brief: str = Field(default="", max_length=20000, description="Spec/DoR/DoD — structured handoff text")
    workflow: Optional[Dict[str, Any]] = Field(default=None, description="Optional workflow election target: {bundle_id, flow_id, inputs} (flow F1)")
    backlog_ref: Optional[str] = Field(default=None, max_length=500, description="Optional backlog item reference")

    @field_validator("workflow")
    @classmethod
    def _workflow_inputs(cls, value: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        # The stored inputs get the automation allow-list (entity_tasks.task_workflow, backlog 1411).
        from ..entity_tasks import task_workflow

        return task_workflow(value) if isinstance(value, dict) and value else value


class PostTaskStatusRequest(BaseModel):
    status: str = Field(..., description="pending | taken | done | parked")
    note: Optional[str] = Field(default=None, max_length=2000, description="Optional status note")


def _settings_role(registry: Any, manifest: Any) -> Optional[str]:
    """"admin" / "creator" for the caller of an entity SETTINGS route (R16.5); the router's
    `entity_settings_guard` already refused everyone else. Written into the route's marker
    (`as`) and decides whether the creator bounds apply."""
    from ..entity_settings_access import configure_role, creator_of_slug
    from ..security.principal import current_gateway_principal, local_admin_principal

    principal = current_gateway_principal() or local_admin_principal()
    return configure_role(principal, creator_of_slug(manifest.slug, registry=registry))


def _bound_refusal(problem: str, reason_code: str) -> HTTPException:
    return HTTPException(status_code=403, detail={"reason_code": reason_code, "message": problem})


def _task_actor() -> str:
    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    return f"person:{principal.user_id}" if principal is not None else "person:operator"


def _task_inbox_marker(*, registry: Any, manifest: Any, detail: Dict[str, Any]) -> None:
    """Marker-first like every operator-config write; a marker failure
    REFUSES the write (an unrecorded task handoff would make 'why did the
    entity shift into work?' unanswerable from the stream)."""
    try:
        from ..entity_replay import record_host_marker

        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="task_inbox_changed",
            journal_seq=int(home.memory.current_seq()),
            details=detail,
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"task inbox change refused: the durable marker could not be recorded ({e}) — "
            "an unrecorded task handoff is not allowed; retry when the home is reachable",
        )


@router.get("/{name}/tasks")
def get_entity_tasks(name: str) -> Dict[str, Any]:
    from ..entity_tasks import read_task_inbox

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    return read_task_inbox(registry.entities_dir / manifest.slug)


@router.post("/{name}/tasks")
def post_entity_task(name: str, req: PostTaskRequest) -> Dict[str, Any]:
    from ..entity_tasks import append_task, read_task_inbox

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    actor = _task_actor()
    title = str(req.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title must be non-empty")
    _task_inbox_marker(
        registry=registry,
        manifest=manifest,
        detail={"channel": "operator", "by": actor, "change": "added", "title": title[:120]},
    )
    try:
        event = append_task(
            home_dir,
            title=title,
            brief=str(req.brief or ""),
            origin=f"{actor} via POST /entities/{manifest.slug}/tasks",
            by=actor,
            workflow=req.workflow if isinstance(req.workflow, dict) else None,
            backlog_ref=req.backlog_ref,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    folded = read_task_inbox(home_dir)
    _job_queued(registry, name)
    return {"task": event, "pending": folded["pending"]}


@router.post("/{name}/tasks/{task_id}/status")
def post_entity_task_status(name: str, task_id: str, req: PostTaskStatusRequest) -> Dict[str, Any]:
    from ..entity_tasks import TASK_STATUSES, read_task_inbox, set_task_status

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug
    actor = _task_actor()
    # Validate BEFORE the marker (the substrate P2-2 rule: a recorded change
    # that never happened is worse than a 4xx).
    status2 = str(req.status or "").strip().lower()
    if status2 not in TASK_STATUSES:
        raise HTTPException(status_code=400, detail=f"unknown task status {req.status!r} (one of {TASK_STATUSES})")
    known = {t["task_id"] for t in read_task_inbox(home_dir)["tasks"]}
    if str(task_id).strip() not in known:
        raise HTTPException(status_code=404, detail=f"unknown task {task_id!r}")
    _task_inbox_marker(
        registry=registry,
        manifest=manifest,
        detail={"channel": "operator", "by": actor, "change": "status", "task_id": str(task_id), "status": status2},
    )
    try:
        event = set_task_status(home_dir, task_id=task_id, status=status2, by=actor, note=req.note)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    folded = read_task_inbox(home_dir)
    return {"task": event, "pending": folded["pending"]}


# ---------------------------------------------------------------- own time
# The ticking mode from the webapp (maintainer, 2026-07-08): wake/sleep/
# pause GATE a running loop; these routes start and stop the loop process
# itself. Start refuses while a visit is open (one life, one summon).


class StartLoopRequest(BaseModel):
    provider: Optional[str] = Field(default=None, description="abstractcore provider (None = the entity's own mind, else the gateway's text route)")
    model: Optional[str] = Field(default=None, description="Model (None = the entity's own mind, else the gateway's text route)")
    base_url: Optional[str] = Field(default=None, description="Endpoint override (None = the text route's own endpoint for its provider)")
    # No `le=` on any of these four (2026-08-02 caps audit, same reasoning the
    # context_window note below already records): each is an OPERATOR-declared
    # budget for this entity's own time, and an upper bound here does not
    # protect anything — it just 422s the start, so the operator's stated
    # intent produces no loop at all rather than the loop they asked for.
    tick_seconds: float = Field(default=20.0, ge=1.0)
    ticks_per_day: int = Field(default=8, ge=1)
    rest_minutes: float = Field(
        default=30.0, ge=0.0,
        description="24/7 mode: elected rest becomes a nap of this length (0 = rest ends the loop)",
    )
    # None = the wide defaults, like the chat surface (shelf 50, context
    # 65536 — maintainer rulings 2026-07-08/09 + c2468); no environment variable.
    # `le=64` removed: the chat door (OpenChatRequest.shelf_size) has never had a
    # ceiling, so the SAME knob refused at one door and accepted at the other.
    shelf_size: Optional[int] = Field(default=None, ge=1)
    # ge=1, not ge=50000 (operator 2026-08-01: 50k is a recommendation, not a
    # wall — the old ge=20000 hard 422 is gone; sub-recommendation windows are
    # accepted and the start response carries a labeled #RECOMMENDED warning.
    # No le= either: 200k is the soft ACCEPTABLE ceiling, guidance only —
    # above it the start proceeds with the same labeled warning class).
    context_window: Optional[int] = Field(
        default=None,
        ge=1,
        description=(
            "Declared context window; 50k is the RECOMMENDED working size and 200k "
            "the soft ACCEPTABLE ceiling (operator 2026-08-01: 'it is acceptable to "
            "go to 200k context, but ideally, let's have a (soft) recommended target "
            "of 50k tokens') — both soft: any positive value starts, warnings ride "
            "the response"
        ),
    )


@router.get("/{name}/loop")
def get_entity_loop(name: str) -> Dict[str, Any]:
    """The loop's honest state (its own status file, pid-checked)."""
    from ..entity_loop import loop_status

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    return loop_status(registry.entities_dir / manifest.slug)


@router.post("/{name}/loop/start")
def start_entity_loop(name: str, req: StartLoopRequest, response: Response = None) -> Dict[str, Any]:
    import os as _os

    from abstractruntime.identity.life import LoopAlreadyRunning
    from abstractruntime.identity.lifecycle_fence import StoppedByOperator

    from ..entity_loop import loop_status, start_loop
    from ..entity_replay import record_host_marker

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug

    # B2 (laurent 04:58): a /loop/start refusal must carry a machine-readable
    # reason + the live loop status so the entity's own-time button reflects
    # REAL state instead of a silent 409. Three refusal axes (visit-open,
    # state, already-running) each raise with a `reason_code` and the current
    # loop_status in the detail payload; the UI renders the button from the
    # status and shows the reason verbatim.
    def _loop_refuse(status_code: int, reason_code: str, message: str) -> HTTPException:
        return HTTPException(
            status_code=status_code,
            detail={"reason_code": reason_code, "message": message, "loop": loop_status(home_dir)},
        )

    # PERSONAL ON, ON THE PHASE MODEL (contract-phases v2 §6.3; deprecated -> PUT
    # /life_state/toggles): the explicit parameters are remembered for the gateway's reconcile;
    # stopped refuses (stopped_use_resume); a visit, live work or a running sleep DEFERS the start
    # (200, the grant armed, own time starts when the phase frees) — never a 409, never a sleep cut
    # short.
    from .. import entity_phase as _ep
    from abstractruntime.identity.life import read_entity_state as _rs

    _deprecate(response, "life_state/toggles")
    from ..entity_access import EntityArchivedError as _ArchS, refuse_if_entity_archived as _refuse_s, users_path_of as _upo_s

    try:
        _refuse_s(manifest.slug, users_path=_upo_s(registry))
    except _ArchS as e:
        raise _loop_refuse(409, "entity_archived", e.message) from None
    if str(_rs(home_dir).get("state") or "") == "paused":
        raise _loop_refuse(409, "stopped_use_resume", "Stopped. Resume him first, then choose what he may do.")
    _ep.remember_own_time_params(registry, manifest.slug, {
        "provider": req.provider, "model": req.model, "base_url": req.base_url,
        "tick_seconds": req.tick_seconds, "ticks_per_day": req.ticks_per_day, "rest_minutes": req.rest_minutes,
        "shelf_size": req.shelf_size, "context_window": req.context_window,
    })
    _facts = _ep.gather(registry, name, chat_host=_ep.default_hosts()[0], visit_host=_ep.default_hosts()[1])
    if _ep.visit_live(_facts) or _ep.work_live(_facts) or _ep.running_sleep(_facts):
        from abstractruntime.identity.life import personal_grant_refusal as _pgr, read_personal_grant as _rpg

        if _pgr(_rpg(home_dir)) is not None:
            _apply_personal_grant(registry, manifest, mode="until_revoked", expires_at=None)
        # The operator's start names own time as the phase to return to when the phase frees.
        _ep.set_resume_to(registry, manifest.slug, "personal")
        return {"started": False, "deferred": True, "status": loop_status(home_dir),
                "life_state": _ep.publish(registry, name, "toggle")}

    # One life, one summon: a live visit and his own time never overlap.
    try:
        chat = _chat_host().status(name)
        if chat.get("open"):
            raise _loop_refuse(
                409, "visit_open",
                f"a visit is open on {manifest.entity_id} (chat {chat.get('chat_id')!r}) — "
                "close it first; his own time and a visit never overlap",
            )
    except HTTPException:
        raise
    except Exception:
        pass  # no chat host on this service shape: nothing to collide with
    # The DURABLE visit lane too (mutation adversary P2: an awake open writes
    # no state posture, so the legacy checks all pass and a loop could start
    # under an open durable visit — one-life-one-summon violated).
    try:
        durable = _visit_host().status(name)
        if durable.get("open"):
            raise _loop_refuse(
                409, "visit_open",
                f"a durable visit is open on {manifest.entity_id} (run {durable.get('run_id')!r}) — "
                "close it first; his own time and a visit never overlap",
            )
    except HTTPException:
        raise
    except Exception:
        pass  # no visit host on this service shape

    # PERSONAL IS THE CLICK (laurent 2026-07-15 21:38, superseding the c815
    # separate-arming ceremony for this door: "on entity app, i click on
    # 'personal', and the entity is then authorize to tick itself...
    # SIMPLIFY, do not put excessive guardrails"): this authenticated start
    # IS the operator's grant — an unarmed (or lapsed-timer) bucket is armed
    # here, until_revoked, marker-first, granted_by = the acting principal.
    # The personal-grant surface remains for timers and revocation; entity/
    # visit/harness paths still arm nothing, and the runtime loop gate still
    # re-checks the grant at every day-open.
    from abstractruntime.identity.life import (
        personal_grant_refusal,
        read_entity_state,
        read_personal_grant,
        write_entity_state,
    )

    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"

    # THE START'S ADMISSION (runtime d47b7a2, Codex review 4 #7): taken BEFORE every check below and
    # handed to the spawn, which refuses at once when a Stop moved it since (StoppedByOperator: nothing
    # spawns, whichever check it landed after). An unreadable generation admits nothing (fail closed).
    from ..entity_phase import GenerationMoved as _StartMoved, admission_fence as _start_admission

    try:
        start_fence = _start_admission(registry.entities_dir, manifest.slug, None)
    except _StartMoved as e:
        raise _loop_refuse(409, "start_failed", f"{manifest.entity_id}'s own time cannot be admitted: {e}") from None

    # Wake entry point (round 3): an archived entity never runs its loop.
    from ..entity_access import EntityArchivedError, refuse_if_entity_archived, users_path_of

    try:
        refuse_if_entity_archived(manifest.slug, users_path=users_path_of(registry))
    except EntityArchivedError as e:
        raise _loop_refuse(409, "entity_archived", e.message) from None

    # Paused refuses BEFORE the grant writes: a freeze is an emergency stop
    # and its Restore is the deliberate release — no act lands on a frozen
    # home as a side effect of a refused start.
    state = read_entity_state(home_dir)
    if state.get("state") == "paused":
        raise _loop_refuse(
            409, "paused",
            f"{manifest.entity_id} is paused (hard freeze){': ' + str(state.get('reason')) if state.get('reason') else ''} — wake him first",
        )

    if personal_grant_refusal(read_personal_grant(home_dir)) is not None:
        _apply_personal_grant(registry, manifest, mode="until_revoked", expires_at=None)
    # If the loop is already alive, saying so with its live status is what B2
    # needs — the operator clicked start repeatedly because the button never
    # told them it was ALREADY running (the silent-no-op bug class).
    already = loop_status(home_dir)
    if bool(already.get("running")):
        raise _loop_refuse(
            409, "already_running",
            f"{manifest.entity_id}'s own time is already running (pid {already.get('pid')}, phase {already.get('phase')})",
        )
    # Doors WAKE, they don't refuse (B1 + c1503, extended here by the same
    # 21:38 ruling): an operator-asleep entity is woken by the operator's
    # own personal-time click — the old not_awake refusal was the same
    # confirm-your-own-choice ceremony as the arming hint. Paused stays a
    # refusal above: Restore is the deliberate release of an emergency
    # stop, not ceremony. The visiting posture keeps its race guard below.
    if str(state.get("state") or "") == "asleep" and str(state.get("mode") or "") != "visiting":
        from ..entity_phase import fenced_here_or_none

        # One fenced step: the sleep re-read under the lifecycle lock (a Stop or a visit since stands).
        with fenced_here_or_none(registry.entities_dir, manifest.slug) as _rec:
            _now = read_entity_state(home_dir) if _rec is not None else {"state": "paused"}
            if str(_now.get("state") or "") == "paused":
                raise _loop_refuse(409, "paused", f"{manifest.entity_id} is paused (hard freeze) — wake him first")
            if str(_now.get("state") or "") == "asleep" and str(_now.get("mode") or "") != "visiting":
                write_entity_state(home_dir, "awake", reason=f"woken for personal time by {actor}", fence=_rec.fence)
        state = read_entity_state(home_dir)
    # Registration-window guard (observer 2026-07-09): a visit `open()` writes
    # the visiting posture (asleep + mode=visiting) BEFORE it registers in the
    # chat host's _by_slug, so a loop/start racing an in-flight open would pass
    # the status() check above. The state marker closes that window — refuse to
    # start a day into a visit that is mid-open.
    if str(state.get("state") or "") == "asleep" and str(state.get("mode") or "") == "visiting":
        raise _loop_refuse(
            409, "visit_opening",
            f"a visit is opening on {manifest.entity_id} (visiting posture set) — "
            "his own time and a visit never overlap; retry after the visit ends",
        )

    # The mind resolves like the chat surface: request > the entity's own
    # mind > the gateway's text route (round 3); refusal only without any
    # text model. ONE mind per entity — the loop resolves the SAME persisted
    # choice as visits. Attention geometry keeps its shared code floors.
    from ..entity_chat import (
        DEFAULT_ENTITY_CHAT_CONTEXT_WINDOW,
        ChatOpenRefused,
        entity_base_url,
        resolve_entity_mind,
    )

    try:
        mind = resolve_entity_mind(req.provider, req.model, home_dir=home_dir)
    except ChatOpenRefused as e:
        if e.code:
            return _visit_refused_response(e)
        raise HTTPException(status_code=e.status, detail=e.detail)
    provider, model, thinking = mind["provider"], mind["model"], mind["thinking"]
    base_url = entity_base_url(provider, req.base_url, mind_base_url=mind["base_url"])

    # None = the home's cognition profile, else the wide default (start_loop resolves it).
    shelf_size = req.shelf_size
    context_window = req.context_window if req.context_window is not None else DEFAULT_ENTITY_CHAT_CONTEXT_WINDOW

    # SOFT context recommendation + soft acceptable ceiling (operator
    # re-ruling 2026-08-01: 50k recommended target, "acceptable to go to
    # 200k" — and the first pass's "if it needs to grow, it needs to grow"
    # still governs): a smaller OR larger window starts anyway, with the
    # labeled warning riding the response. Neither bound ever refuses.
    start_warnings: List[str] = []
    from ..entity_gate import SUMMON_CONTEXT_ACCEPTABLE_TOKENS as _CTX_ACCEPTABLE
    from ..entity_gate import SUMMON_CONTEXT_RECOMMENDED_TOKENS as _CTX_RECOMMENDED

    if int(context_window) < int(_CTX_RECOMMENDED):
        start_warnings.append(
            f"#RECOMMENDED context window {int(context_window)} is below the "
            f"{int(_CTX_RECOMMENDED)}-token recommended working size (operator 2026-08-01: "
            "a recommendation, not a wall); the loop starts anyway"
        )
    if int(context_window) > int(_CTX_ACCEPTABLE):
        start_warnings.append(
            f"#RECOMMENDED context window {int(context_window)} is above the "
            f"{int(_CTX_ACCEPTABLE)}-token acceptable ceiling (operator 2026-08-01: 'it is "
            "acceptable to go to 200k context' — beyond that is guidance, not a wall; "
            "growth is never blocked); the loop starts anyway"
        )

    try:
        # No thinking here on purpose: the loop reads the reasoning dial
        # from the home's substrate file at each day-open (file is the
        # authority — runtime c5890); the resolved value above still rides
        # the response so the caller sees the full triple.
        started = start_loop(
            home_dir,
            provider=provider,
            model=model,
            base_url=base_url,
            tick_seconds=req.tick_seconds,
            ticks_per_day=req.ticks_per_day,
            rest_minutes=req.rest_minutes,
            shelf_size=(int(shelf_size) if shelf_size is not None else None),
            context_window=int(context_window),
            return_to="personal",  # the operator's own start: own time is what it returns to
            fence=start_fence,
        )
    except StoppedByOperator:
        # The operator's Stop overtook this start (runtime 0da3f74): nothing runs, said plainly.
        raise _loop_refuse(409, "stopped_use_resume", "Stopped. Resume him first.")
    except LoopAlreadyRunning:
        raise _loop_refuse(409, "already_running", f"{manifest.entity_id}'s own time is already running.")
    except RuntimeError as e:
        text = str(e)
        if "already starting" in text or "already in progress" in text:
            raise _loop_refuse(409, "already_running", f"{manifest.entity_id}'s own time is already starting.")
        # Spawn/lease failure from the loop process — surface it structured so
        # the button shows the reason (B2), not a bare 409.
        raise _loop_refuse(409, "start_failed", text)

    try:
        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="personal_started",
            journal_seq=int(home.memory.current_seq()),
            # `by` = the acting principal (mutation adversary P1: channel-only
            # markers made a disputed start untraceable to a session).
            details={"channel": "operator", "by": actor, **{k: started[k] for k in ("pid", "provider", "model", "tick_seconds", "ticks_per_day", "rest_minutes")}},
        )
    except Exception:
        pass  # a marker failure never blocks his own time

    out: Dict[str, Any] = {"started": True, **started, "status": loop_status(home_dir)}
    if start_warnings:
        out["warnings"] = start_warnings
    return out


class StopLoopRequest(BaseModel):
    mode: str = Field(
        default="graceful",
        description=(
            "graceful (default): durable stop command, honored at the loop's next boundary — "
            "his thought finishes whole. freeze: ADMIN hard stop / hibernation — the process is "
            "killed NOW, no ceremony, no further writes; the entity state is set to paused so "
            "the door refuses visits until an admin wakes him. The entity has zero control over "
            "either; freeze is for hard failures, digital diseases, imminent threat."
        ),
    )
    reason: str = Field(default="")


@router.post("/{name}/loop/stop")
def stop_entity_loop(name: str, req: Optional[StopLoopRequest] = None, response: Response = None) -> Dict[str, Any]:
    from ..entity_loop import freeze_loop, stop_loop
    from ..entity_replay import record_host_marker

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    home_dir = registry.entities_dir / manifest.slug

    from ..security.principal import current_gateway_principal

    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    mode = (req.mode if req else "graceful").strip().lower()
    reason = (req.reason if req else "") or "own time stop via gateway"
    if mode in ("freeze", "hard", "hibernate"):
        # FREEZE IS THE KILL SWITCH (contract-phases v2 §6.3; deprecated -> POST /lifecycle):
        # fence, paused, every live run cancelled, the loop killed, both visit lanes closed — one
        # path, entity_phase.stop. The old response keys ride beside the stop report.
        from .. import entity_phase as _ep
        from ..entity_loop import loop_status as _ls_f

        _deprecate(response, "lifecycle")
        before = _ls_f(home_dir)
        out = _ep.stop(registry, name, reason=reason, actor=actor, via="POST /entities/{name}/loop/stop")
        loop_item = next((i for i in out.get("items") or [] if i.get("item") == "loop"), {})
        out.update({
            "frozen": True,
            "pid": before.get("pid"),
            "was_running": bool(before.get("running")),
            "escalated_to_sigkill": loop_item.get("outcome") == "killed_sigkill",
        })
        return out
    if mode != "graceful":
        raise HTTPException(status_code=400, detail="mode must be 'graceful' or 'freeze'")

    # A GRACEFUL STOP ALSO TURNS PERSONAL OFF (contract-phases v2 §6.3; deprecated -> PUT
    # /life_state/toggles {personal: false}): the gateway now restarts own time whenever personal is
    # on and nothing holds the phase, so a stop that leaves the grant armed would be undone at the
    # next visit's close.
    _deprecate(response, "life_state/toggles")
    from abstractruntime.identity.life import write_personal_grant as _wpg

    from ..entity_phase import fenced_here_or_none

    # The operator's revoke, one fenced step (admitted under the lifecycle lock: nothing it decided
    # predates a Stop; an unreadable generation is never written over).
    with fenced_here_or_none(registry.entities_dir, manifest.slug) as _rec:
        if _rec is None:
            raise HTTPException(status_code=409, detail="the lifecycle generation cannot be read (phases.yaml); "
                                                        "repair it before changing own time")
        _wpg(home_dir, mode="disabled", granted_by=actor, revoked_by="operator", fence=_rec.fence)
    # Durable command, not a sentinel file (maintainer ruling 2026-07-08):
    # the loop consumes it at its next boundary; his thought finishes whole.
    status = stop_loop(home_dir, reason=reason, requested_by="operator")
    # Withdrawn means withdrawn (operator 2026-11-10 23:09): nothing remembers own time as a place to return to.
    from ..entity_phase import set_resume_to as _set_resume_to

    _set_resume_to(registry, manifest.slug, None)
    try:
        home = registry.get_home(manifest.slug)
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind="personal_stop_requested",
            journal_seq=int(home.memory.current_seq()),
            details={"channel": "operator", "by": actor, "phase": status.get("phase")},
        )
    except Exception:
        pass
    from ..entity_phase import publish as _publish_s

    return {"stop_requested": True, "status": status, "life_state": _publish_s(registry, name, "toggle")}


# ----------------------------------------------------------- personal grant
# PERSONAL IS THE CLICK (laurent 2026-07-15 21:38: "on entity app, i click
# on 'personal', and the entity is then authorize to tick itself...
# SIMPLIFY, do not put excessive guardrails" — superseding the SEPARATE
# arming ceremony of c815/c1427 for the operator door): the operator's
# authenticated personal-time start IS the grant; /loop/start arms an
# unarmed bucket itself. This surface remains for timers and revocation.
# What survives of the old rider: no ENTITY, visit, or harness path arms
# anything — arming happens only on operator-authenticated doors, and the
# runtime loop gate still re-checks the grant at every day-open. The
# activation bucket phases.personal.{mode, expires_at, granted_by,
# granted_at} in <home>/phases.yaml (runtime owns the format module —
# read/write_personal_grant). Marker-first ENFORCED like substrate: an
# unrecorded grant change is the 10:20 incident class.


class PutPersonalGrantRequest(BaseModel):
    mode: str = Field(..., description="disabled | timer | until_revoked (the ruled modes; disabled = revoke)")
    expires_at: Optional[str] = Field(default=None, description="ISO-8601 expiry (required for mode=timer; normalized to aware UTC)")


def _apply_personal_grant(registry: EntityRegistry, manifest: Any, *, mode: str, expires_at: Optional[str]) -> None:
    """The ONE grant-change implementation: validate, marker-first, write.

    Both writers land here — the PUT surface (timers/revocation) and the
    /loop/start arm-on-start (the operator's click). Raises HTTPException
    on refusal; the personal_granted / personal_grant_revoked marker lands
    BEFORE the file moves, and validation runs BEFORE the marker so a
    refused write never leaves a granted marker behind."""
    from abstractruntime.identity.life import (
        PERSONAL_GRANT_MODES,
        PHASES_FILENAME,
        PHASES_SCHEMA_VERSION,
        read_personal_grant,
        write_personal_grant,
    )

    from ..entity_replay import record_host_marker
    from ..security.principal import current_gateway_principal

    home_dir = registry.entities_dir / manifest.slug
    principal = current_gateway_principal()
    actor = f"person:{principal.user_id}" if principal is not None else "person:operator"
    mode = str(mode or "").strip().lower()
    prior = read_personal_grant(home_dir)

    # Validate BEFORE the marker: marker-first must never record an act the
    # write would refuse (a personal_granted marker over a 400 is a lie).
    if mode not in PERSONAL_GRANT_MODES:
        raise HTTPException(status_code=400, detail=f"unknown personal mode {mode!r}: modes are {'/'.join(PERSONAL_GRANT_MODES)}")
    normalized_expiry: Optional[str] = None
    if mode == "timer":
        from abstractruntime.core.runtime import normalize_utc_iso

        if not str(expires_at or "").strip():
            raise HTTPException(status_code=400, detail="mode=timer requires expires_at — a timer without an expiry is no grant")
        normalized_expiry = normalize_utc_iso(str(expires_at).strip())
        if normalized_expiry is None:
            raise HTTPException(status_code=400, detail=f"expires_at is not an ISO-8601 timestamp: {expires_at!r}")
    # The writer's OWN refusal conditions, dry-run (adversary P2-2: corrupt
    # phases.yaml and newer schema_version raise AFTER the marker landed —
    # recording a grant that never happened, the exact class marker-first
    # exists to close). Constants imported, never respelled.
    phases_path = home_dir / PHASES_FILENAME
    if phases_path.exists():
        try:
            import yaml as _yaml

            loaded = _yaml.safe_load(phases_path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(
                status_code=400,
                detail=f"{PHASES_FILENAME} is unreadable ({e}) — repair or remove it before arming",
            )
        if loaded is not None and not isinstance(loaded, dict):
            raise HTTPException(status_code=400, detail=f"{PHASES_FILENAME} is not a mapping — repair it before arming")
        try:
            found_version = int((loaded or {}).get("schema_version") or PHASES_SCHEMA_VERSION)
        except (TypeError, ValueError):
            found_version = PHASES_SCHEMA_VERSION
        if found_version > PHASES_SCHEMA_VERSION:
            raise HTTPException(
                status_code=409,
                detail=f"{PHASES_FILENAME} carries schema_version {found_version} but this gateway knows "
                f"{PHASES_SCHEMA_VERSION} — upgrade before writing",
            )

    # MARKER-FIRST, blocking (the substrate precedent): the act lands on the
    # stream BEFORE the file moves. personal_granted names the phase being
    # armed; personal_grant_revoked names the grant being taken back
    # (semantics c1443: the subject asymmetry is deliberate honesty).
    kind = "personal_grant_revoked" if mode == "disabled" else "personal_granted"
    try:
        home = registry.get_home(manifest.slug)
        details: Dict[str, Any] = {"channel": "operator", "by": actor, "mode": mode}
        if mode == "timer" and normalized_expiry:
            # NORMALIZED form (P3): the marker and the file must agree on
            # the one at-rest spelling, or the expiry dedup key splits.
            details["expires_at"] = normalized_expiry
        if mode == "disabled":
            details["prior_mode"] = prior.get("mode")
        record_host_marker(
            entities_dir=registry.entities_dir,
            slug=manifest.slug,
            entity_id=manifest.entity_id,
            kind=kind,
            journal_seq=int(home.memory.current_seq()),
            details=details,
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"personal-grant change refused: the durable marker could not be recorded ({e}) — "
            "an unrecorded grant change is not allowed; retry when the home is reachable",
        )
    from ..entity_phase import fenced_here_or_none

    try:
        # One fenced step (STOP-LANE-DESIGN §2.2): arming refuses while stopped, checked under the
        # lifecycle lock with the write (a Stop between a check and the write can no longer arm him).
        with fenced_here_or_none(registry.entities_dir, manifest.slug) as _rec:
            if _rec is None:
                raise HTTPException(status_code=409, detail="the lifecycle generation cannot be read (phases.yaml); "
                                                            "repair it before changing own time")
            if mode != "disabled":
                from abstractruntime.identity.life import read_entity_state as _res

                if str(_res(home_dir).get("state") or "") == "paused":
                    message = _PHASE_SENTENCES["stopped_use_resume"]
                    raise HTTPException(
                        status_code=409,
                        detail={"refused": True, "reason_code": "stopped_use_resume", "message": message,
                                "reasons": [message]},
                        headers={"X-Gateway-Error-Code": "stopped_use_resume"},
                    )
            # The operator's own revoke names itself (runtime 17be7e3 PERSONAL_REVOKERS); an arming write names none.
            write_personal_grant(home_dir, mode=mode, granted_by=actor, expires_at=expires_at,
                                 **({"revoked_by": "operator"} if mode == "disabled" else {}), fence=_rec.fence)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{name}/personal-grant")
def get_personal_grant(name: str) -> Dict[str, Any]:
    """The grant axis, readable on its own (the /cognition composite carries
    the same block): armed = the phase MAY run right now (semantics c1436:
    ARMED ≠ IN-PHASE — the current phase is a separate fact)."""
    from abstractruntime.identity.life import personal_grant_refusal, read_personal_grant

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    grant = read_personal_grant(registry.entities_dir / manifest.slug)
    refusal = personal_grant_refusal(grant)
    armed = refusal is None
    if not armed:
        _maybe_mark_grant_expired(registry, manifest, grant)
    return {**grant, "armed": armed, "refusal": refusal, "source": "phases.yaml"}


@router.put("/{name}/personal-grant")
def put_personal_grant(name: str, req: PutPersonalGrantRequest, response: Response = None) -> Dict[str, Any]:
    """Deprecated -> PUT /life_state/toggles {personal} (contract-phases v2 §6.3). `until_revoked`
    and `timer` are personal on, `disabled` personal off — with the toggle's effects: own time
    starts when the phase is free, ends at the loop's boundary, never a sleep."""
    from .. import entity_phase as _ep

    registry = _registry()
    try:
        manifest = registry.manifest_for(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e).strip("'\""))
    _deprecate(response, "life_state/toggles")
    home_dir = registry.entities_dir / manifest.slug
    from abstractruntime.identity.life import read_entity_state as _rs_g

    # The same stopped-aware admission as the toggles (Codex review 2 #7): checked and armed in ONE
    # step under the lifecycle lock, so a Stop can never be followed by a grant it did not see.
    with _ep.phase_lock(registry.entities_dir, manifest.slug):
        if str(_rs_g(home_dir).get("state") or "") == "paused":
            message = _PHASE_SENTENCES["stopped_use_resume"]
            raise HTTPException(
                status_code=409,
                detail={"refused": True, "reason_code": "stopped_use_resume", "message": message, "reasons": [message]},
                headers={"X-Gateway-Error-Code": "stopped_use_resume"},
            )
        _apply_personal_grant(registry, manifest, mode=req.mode, expires_at=req.expires_at)
    if str(req.mode or "") == "disabled":
        from ..entity_loop import stop_loop_if_running as _stop_g

        _stop_g(home_dir, reason="personal turned off (personal-grant)", requested_by="operator")
    _on = str(req.mode or "") != "disabled"
    _ep.set_resume_to(registry, manifest.slug, "personal" if _on else None)
    _ep.reconcile(registry, name, "toggle", operator=_on)
    out = get_personal_grant(name)
    out["life_state"] = _ep.publish(registry, name, "toggle")
    return out
