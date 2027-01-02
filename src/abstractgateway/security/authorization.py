from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from .principal import GatewayPrincipal


@dataclass(frozen=True)
class GatewayAuthorizationDecision:
    allowed: bool
    reason: str = ""


@dataclass(frozen=True)
class GatewayRouteAuthorizationRequirement:
    resource: str
    action: str
    reason_code: str = "admin_required"
    required_role: str = "admin"
    admin_required: bool = True

    def public_dict(self) -> dict[str, str]:
        return {
            "resource": self.resource,
            "action": self.action,
            "reason_code": self.reason_code,
            "required_role": self.required_role,
        }


@dataclass(frozen=True)
class GatewayRoutePolicy:
    """Route-family authorization rule.

    The Gateway has many endpoint families. Keeping high-risk route checks in
    one table makes the admin/user split auditable and prevents each route from
    inventing a local `if admin` branch.
    """

    resource: str
    reason_code: str
    prefixes: tuple[str, ...] = ()
    exact: tuple[str, ...] = ()
    pattern: str = ""
    methods: tuple[str, ...] = ()
    admin_required: bool = True
    required_role: str = "admin"

    def matches(self, path: str, method: str) -> bool:
        p = str(path or "").rstrip("/") or "/"
        m = str(method or "GET").upper()
        if self.methods and m not in {str(x).upper() for x in self.methods}:
            return False
        if p in self.exact:
            return True
        for prefix in self.prefixes:
            prefix0 = prefix.rstrip("/") or "/"
            if p == prefix0 or p.startswith(prefix0 + "/"):
                return True
        if self.pattern and re.search(self.pattern, p):
            return True
        return False

    def requirement(self, method: str) -> GatewayRouteAuthorizationRequirement:
        action = "write" if str(method or "GET").upper() in {"POST", "PUT", "PATCH", "DELETE"} else "read"
        return GatewayRouteAuthorizationRequirement(
            resource=self.resource,
            action=action,
            reason_code=self.reason_code,
            required_role=self.required_role,
            admin_required=self.admin_required,
        )


GATEWAY_ROUTE_POLICIES: tuple[GatewayRoutePolicy, ...] = (
    GatewayRoutePolicy(resource="admin", reason_code="admin_required", prefixes=("/api/gateway/admin",)),
    GatewayRoutePolicy(resource="audit", reason_code="admin_required", prefixes=("/api/gateway/audit",)),
    GatewayRoutePolicy(resource="processes", reason_code="admin_required", prefixes=("/api/gateway/processes",)),
    GatewayRoutePolicy(resource="backlog", reason_code="admin_required", prefixes=("/api/gateway/backlog",)),
    GatewayRoutePolicy(resource="triage", reason_code="admin_required", prefixes=("/api/gateway/triage",)),
    GatewayRoutePolicy(resource="reports", reason_code="admin_required", prefixes=("/api/gateway/reports",)),
    # Legacy aliases of the retired process-wide email routes: they now act on
    # the CALLING admin's own account (routes/email.py) and are removed one
    # minor later. Per-user email lives at /api/gateway/me/email* — self-only
    # BY CONSTRUCTION (the plane is resolved from the authenticated principal,
    # never from a path or body id), so no row is needed there; the admin's
    # per-user switch (/api/gateway/admin/users/{id}/email) rides the admin row.
    GatewayRoutePolicy(resource="email", reason_code="admin_required", prefixes=("/api/gateway/email",)),
    # The gateway-wide Push forwarder address (routes/push.py; read and write: admins). Each
    # person's devices live at /api/gateway/me/push/devices, self-only by construction.
    GatewayRoutePolicy(resource="push", reason_code="admin_required", exact=("/api/gateway/push/settings",)),
    # Sharing a voice with every account (routes/voice_library.py): the library is everyone's.
    GatewayRoutePolicy(
        resource="voice_library",
        reason_code="admin_required",
        pattern=r"^/api/gateway/voice/clones/[^/]+/deploy$",
        methods=("POST",),
    ),
    # Host/model MUTATIONS are operator surfaces; the READ side (which models
    # are resident, how much memory is left — /models/loaded, /host/state,
    # /host/metrics/*, /models/context_estimate) is visibility every
    # authenticated client needs to render an "agentic OS" view, so no row
    # gates those GETs (`/host/runner` and `/host/tray` joined them on
    # 2026-09-05: paused-or-not and tray-running-or-not are visibility). The
    # /host WRITES are the process's own controls — pause/resume execution,
    # retry the tray helper, restart/shutdown, self-update — and
    # `GET /host/update` names the interpreter prefix and the upgrade
    # command (admin-classed paths, the runtime-config rule).
    GatewayRoutePolicy(
        resource="host",
        reason_code="admin_required",
        exact=(
            # `/host/runs` is a READ, and still admin: it crosses tenant
            # boundaries (every data plane on this machine), which is the
            # `/admin/runtimes` rule, not the `/host/state` one.
            "/api/gateway/host/runs",
            "/api/gateway/host/pause",
            "/api/gateway/host/resume",
            "/api/gateway/host/tray/show",
            "/api/gateway/host/restart",
            "/api/gateway/host/shutdown",
            "/api/gateway/host/update",
            "/api/gateway/host/update/check",
            "/api/gateway/host/update/start",
            # Start at login: the READ names host files and programs, the
            # write registers a login item for the gateway's account.
            "/api/gateway/host/start-at-login",
            # Keep the Mac awake while the gateway runs: a power assertion of
            # the gateway's process, the operator's to govern (backlog 1149).
            "/api/gateway/host/keep-awake",
        ),
    ),
    # Network exposure (routes/network.py): changing who can reach this host
    # (localhost / lan / internet) and restarting to apply it are operator
    # acts. `GET /network` (status + addresses to copy) stays visibility; its
    # `lookup_public=1` outbound call is admin-gated in the handler.
    GatewayRoutePolicy(
        resource="host",
        reason_code="admin_required",
        exact=("/api/gateway/network", "/api/gateway/network/restart"),
        methods=("POST",),
    ),
    # The GATEWAY workspace policy (round 11: the eligible set and its caps) is the admin's act;
    # reading it is visibility every level below needs. One account's workspaces
    # (/workspace/policy/{account}) are admin, self or (entities) the creator, and a conversation's
    # (/sessions/{id}/workspaces) its owner's plane or an admin — gated in the handlers.
    GatewayRoutePolicy(
        resource="workspace",
        reason_code="admin_required",
        exact=("/api/gateway/workspace/policy",),
        methods=("PUT",),
    ),
    # Marking the first-run wizard done is a host-level act (it stops the
    # wizard opening for every admin of this data dir); reading the state is
    # visibility.
    GatewayRoutePolicy(
        resource="host",
        reason_code="admin_required",
        exact=("/api/gateway/host/first-run",),
        methods=("POST",),
    ),
    GatewayRoutePolicy(
        resource="models",
        reason_code="admin_required",
        # `/models/download` STARTS a multi-gigabyte pull onto the shared host
        # — the same class of act as load/unload, and the only route here that
        # spends disk on someone else's behalf. Exact paths only: the progress
        # poll `GET /models/download/{job}` stays user-level so a caller can
        # watch a job it was allowed to start. lock/unlock pin/release shared
        # host residency — the same operator class as load/unload.
        exact=(
            "/api/gateway/models/load",
            "/api/gateway/models/unload",
            "/api/gateway/models/download",
            "/api/gateway/models/lock",
            "/api/gateway/models/unlock",
            # The context a model is LOADED with, for everyone on the machine (AbstractCore
            # ADR 0010 point 8): the same operator class as lock/unlock.
            "/api/gateway/models/context",
            # Deleting weights frees (or destroys) someone else's disk on the
            # shared host: the same operator class as download.
            "/api/gateway/models/delete",
            "/api/gateway/models/delete-download",
        ),
    ),
    # Installing a local engine (Ollama, LM Studio's CLI, MLX, llama.cpp) runs
    # a vendor installer on the GATEWAY HOST -- the most privileged act in the
    # models & engines surface. Admin here, AND the runtime-config knob
    # `allow_engine_install` in the handler (default on for a loopback bind
    # and for a caller on the gateway machine itself: security/same_machine.py). Cancelling a host job stops a process tree on the host. The reads
    # (`GET /engines`, `/models/catalog`, `/models/installed`, `/jobs`,
    # `/host/profile`) stay user-level visibility, like `/host/state`.
    GatewayRoutePolicy(
        resource="engines",
        reason_code="admin_required",
        # install / start / stop an engine, and continue (the ONLY door to an
        # administrator prompt) / cancel an install job.
        pattern=r"^/api/gateway/engines/(?:[^/]+/(?:install|start|stop)|jobs/[^/]+/(?:continue|cancel))$",
        methods=("POST",),
    ),
    GatewayRoutePolicy(
        resource="host",
        reason_code="admin_required",
        pattern=r"^/api/gateway/jobs/[^/]+/cancel$",
        methods=("POST",),
    ),
    # Cancelling a model download stops a transfer someone started on the
    # shared host: the same operator class as starting it.
    GatewayRoutePolicy(
        resource="models",
        reason_code="admin_required",
        pattern=r"^/api/gateway/models/download/[^/]+/cancel$",
        methods=("POST",),
    ),
    # Browser apps (apps_manager.py): installing Node.js or an app, updating,
    # starting and stopping app processes run software on the gateway host.
    # `POST /apps/{id}/open` stays user-level: it mints a session for the
    # caller only (routes/apps.py). Terminal apps: installing one writes a
    # binary on the host (admin, like install). `launch-tui` stays user-level:
    # it opens the terminal app on the gateway machine's own screen (only for a
    # browser on that machine), signed in as the caller through a one-time
    # handover, never more (operator ruling 2026-11-29).
    GatewayRoutePolicy(
        resource="apps",
        reason_code="admin_required",
        pattern=r"^/api/gateway/apps/(?:runtime/install|[^/]+/(?:install|update|launch|stop|install-tui)|jobs/[^/]+/cancel)$",
        methods=("POST",),
    ),
    # The HOST's capability-defaults store: which provider/model serves each
    # modality for everyone on this gateway. `apply-recommended` writes that
    # store wholesale, so it belongs with the operator surfaces even though the
    # two-segment {kind}/{modality} writes are separately gated.
    GatewayRoutePolicy(
        resource="settings",
        reason_code="admin_required",
        exact=("/api/gateway/config/capability-defaults/apply-recommended",),
        methods=("POST",),
    ),
    # Server filesystem helpers are not an OS sandbox. Browser uploads remain available.
    GatewayRoutePolicy(resource="workspace", reason_code="admin_required", prefixes=("/api/gateway/files",)),
    GatewayRoutePolicy(resource="workspace", reason_code="admin_required", exact=("/api/gateway/artifacts/import", "/api/gateway/attachments/ingest")),
    GatewayRoutePolicy(
        resource="workspace",
        reason_code="admin_required",
        pattern=r"^/api/gateway/runs/[^/]+/artifacts/[^/]+/export$",
    ),
    # Core prompt-cache/bloc control planes affect process-local model state.
    GatewayRoutePolicy(
        resource="blocs",
        reason_code="admin_required",
        prefixes=("/api/gateway/blocs",),
        methods=("POST", "PUT", "PATCH", "DELETE"),
    ),
    GatewayRoutePolicy(
        resource="prompt_cache",
        reason_code="admin_required",
        prefixes=("/api/gateway/prompt_cache",),
        methods=("POST", "PUT", "PATCH", "DELETE"),
    ),
    # Enumeration-based clear of EVERY runtime-minted cache for a session id.
    # Unlike the identity-derived per-session lane above it takes any
    # session_id and wipes real provider cache state wholesale — an operator
    # act. The read twin (GET /sessions/prompt_cache) stays user-level.
    GatewayRoutePolicy(
        resource="prompt_cache",
        reason_code="admin_required",
        pattern=r"^/api/gateway/sessions/[^/]+/prompt_cache/clear_all$",
        methods=("POST",),
    ),
    # Entity MUTATION routes are operator surfaces (config-object plan, N1 —
    # signed 2026-07-11). GW-H makes entities non-admin principals; without
    # these rows any authenticated user could reembed or re-mind another
    # entity. Interaction surfaces (chat/visit/meet/summon) and every GET
    # stay user-level; the write-classed auth probe stays user-level by
    # design (it answers "would the doors accept me?" for ANY principal).
    #   - state:            sleep/wake/pause (operator lifecycle verbs)
    #   - reembed:          vector-index rebuild (critical mind operation)
    #   - tool-policy:      capability grants (the operator's word per phase)
    #   - prompt:           operator overlay on the composed head
    #   - substrate:        the mind substrate (provider/model)
    #   - loop/start|stop:  own-time lifecycle (start = spend; stop kept in
    #                       the same family — repeatedly stopping an entity's
    #                       own time is meddling with its life)
    #   - lifecycle, life_state/toggles: the phase bar's kill switch and its
    #                       work/personal permissions (contract-phases §2-§3,
    #                       operator ruling 2026-11-08) — the same lifecycle
    #                       family as state and loop/*
    #   - workspace/mounts: NOT in the signed N1 list, added by the same rule
    #                       that already admin-gates /api/gateway/files — a
    #                       mount whitelists a HOST directory into the
    #                       workspace read path (host-filesystem exposure).
    GatewayRoutePolicy(
        resource="entities",
        reason_code="admin_required",
        pattern=r"^/api/gateway/entities/[^/]+/(state|reembed|capability-map|tasks|tasks/[^/]+/status|work-order|candidates/[^/]+/(promote|reject)|personal-grant|maintenance-window|loop/start|loop/stop|workspace/mounts|lifecycle|life_state/toggles)$",
        methods=("POST", "PUT", "PATCH", "DELETE"),
    ),
    # An entity's SETTINGS (operator ruling 2026-10-08, R16.5 "the creator configures their
    # entity"): its mind (substrate), its cognition profile, identity (ADR 0052), voice, appearance, tools per phase, instructions (prompt) and skills are
    # changed by an admin OR the entity's creator, within what the admin authorised; never by
    # another member nor by the entity itself. The middleware lets admins through; everyone else
    # is decided by `entity_settings_access.entity_settings_guard` (a dependency of both entity
    # routers) with the sentence "Only an admin or <name>'s creator can …".
    GatewayRoutePolicy(
        resource="entities",
        reason_code="admin_or_creator_required",
        pattern=r"^/api/gateway/entities/[^/]+/(tool-policy|prompt|substrate|cognition-profile|skills|voice|appearance|identity)$",
        methods=("POST", "PUT", "PATCH", "DELETE"),
        admin_required=False,
        required_role="admin_or_creator",
    ),
    # Spark TEMPLATE mutations (operator directive 2026-07-13: create/edit
    # versioned templates). A template seeds EVERY entity summoned from it,
    # so authoring it is an admin act (same class as re-minding one). GET
    # (view/list/versions) stays user-level. POST /entities/templates
    # (create) + PUT /entities/templates/{id} (edit) are the mutations; the
    # {id} form is the specific-template pattern, the bare create is exact.
    GatewayRoutePolicy(
        resource="entities",
        reason_code="admin_required",
        exact=("/api/gateway/entities/templates",),
        methods=("POST",),
    ),
    # The editable blueprint (laurent dm#104): editing the SHARED state
    # graph modulates every entity's cognition rules — the operator's act
    # alone. GET stays user-level (every client reads the one graph).
    GatewayRoutePolicy(
        resource="entities",
        reason_code="admin_required",
        exact=("/api/gateway/entities/spec/phases",),
        methods=("PUT",),
    ),
    # The DEFAULT tool grant (tool-tiers grant-mode API, laurent dm#221
    # item G): the grant every run inherits when a client sends no policy —
    # widening it widens what agents auto-run gateway-wide, the operator's
    # consent surface alone. GET /tool-grants (read the vocabulary +
    # current grant) stays user-level so clients can render the policy.
    GatewayRoutePolicy(
        resource="settings",
        reason_code="admin_required",
        exact=("/api/gateway/tool-grants/default",),
        methods=("PUT",),
    ),
    GatewayRoutePolicy(
        resource="entities",
        reason_code="admin_required",
        pattern=r"^/api/gateway/entities/templates/[^/]+$",
        methods=("POST", "PUT", "PATCH", "DELETE"),
    ),
    # The swarm-lead doors (routes/city_lead.py): standing up rungs, minting
    # seats and giving projects act on the shared hub as the lead agent —
    # operator surfaces, like the console tab that drives them. Every handler
    # resolves the lead through the admin principal gate; the city READS
    # (snapshot, feed, effort-classes) stay visibility for any admin client
    # and are not touched by this row.
    GatewayRoutePolicy(
        resource="city_lead",
        reason_code="admin_required",
        prefixes=(
            "/api/gateway/city/rungs",
            "/api/gateway/city/seats",
            "/api/gateway/city/projects",
        ),
    ),
)


class GatewayAuthorizationError(PermissionError):
    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


def _norm(value: object) -> str:
    return str(value or "").strip().lower()


def _scope_allows(scopes: tuple[str, ...], *, resource: str, action: str) -> bool:
    resource0 = _norm(resource)
    action0 = _norm(action)
    candidates = {
        "*",
        resource0,
        f"{resource0}:*",
        f"{resource0}:{action0}",
        f"{resource0}.{action0}",
    }
    if action0:
        candidates.add(action0)
    return any(_norm(scope) in candidates for scope in scopes)


def authorize_gateway_principal(
    principal: Optional[GatewayPrincipal],
    *,
    resource: str,
    action: str,
    target_tenant_id: Optional[str] = None,
    admin_required: bool = False,
) -> GatewayAuthorizationDecision:
    if principal is None:
        return GatewayAuthorizationDecision(False, "Gateway principal unavailable")
    if principal.is_admin():
        return GatewayAuthorizationDecision(True)
    if target_tenant_id is not None and _norm(target_tenant_id) != _norm(principal.tenant_id):
        return GatewayAuthorizationDecision(False, "Cross-tenant access denied")
    if admin_required:
        return GatewayAuthorizationDecision(False, "Admin principal required")
    if _scope_allows(tuple(principal.scopes or ()), resource=resource, action=action):
        return GatewayAuthorizationDecision(True)
    return GatewayAuthorizationDecision(False, "Gateway action is not authorized")


def require_gateway_authorization(
    principal: Optional[GatewayPrincipal],
    *,
    resource: str,
    action: str,
    target_tenant_id: Optional[str] = None,
    admin_required: bool = False,
) -> GatewayPrincipal:
    decision = authorize_gateway_principal(
        principal,
        resource=resource,
        action=action,
        target_tenant_id=target_tenant_id,
        admin_required=admin_required,
    )
    if not decision.allowed:
        raise GatewayAuthorizationError(decision.reason or "Gateway action is not authorized")
    assert principal is not None
    return principal


def gateway_route_authorization_requirement(
    path: str,
    method: str,
) -> Optional[GatewayRouteAuthorizationRequirement]:
    for policy in GATEWAY_ROUTE_POLICIES:
        if policy.matches(path, method):
            return policy.requirement(method)
    return None
