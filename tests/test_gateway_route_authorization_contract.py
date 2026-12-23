"""Route authorization contract test (backlog 0070, S half).

THE INVARIANT, in three layers that must each stay pinned:

1. BOUNDARY — the security middleware only guards paths under
   ``/api/gateway`` (``GatewaySecurityMiddleware.__call__`` returns early for
   everything else). A route mounted OUTSIDE that prefix bypasses
   authentication entirely, so every route the app serves must either live
   under ``/api/gateway`` or be on the EXPLICIT public allowlist below with a
   recorded reason.

2. DECISION — every WRITE route under ``/api/gateway`` must have an explicit
   authorization decision: either a ``GATEWAY_ROUTE_POLICIES`` row admin-gates
   it, or it appears on the user-level allowlist below (safe because the
   per-principal service resolution in ``service.get_gateway_service`` scopes
   the mutation to the caller's OWN runtime, or because the handler gates
   in-handler). A new write route lands RED here until its author decides
   which side it belongs to — the one-table auditability 0070 exists for.

3. SERVED SURFACE — the table is only real if the middleware enforces it:
   a non-admin principal is 403'd on a representative route of EVERY policy
   row (refusal names the required role), and representative user-level
   writes pass authorization (downstream 4xx is scoping/validation speaking,
   never the authz layer).

The entities-only twin (`test_gateway_entities_admin_gate.py`) keeps its
richer per-route proofs; this file is the whole-app superset.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from abstractgateway import workflow_folder

pytestmark = pytest.mark.basic

pytest.importorskip("abstractmemory")
pytest.importorskip("yaml")


# ---------------------------------------------------------------------------
# Layer 1: routes allowed OUTSIDE the /api/gateway middleware boundary.
# Every entry needs a reason — these are served with NO bearer/session check.
# ---------------------------------------------------------------------------
PUBLIC_ROUTES: set[tuple[str, str]] = {
    ("GET", "/"),  # redirect to /console (no data)
    ("GET", "/console"),  # static operator HTML; every API call it makes is authenticated
    ("GET", "/console/assets/apps/{name}"),  # Apps-card illustrations: registry-allowlisted package images
    ("GET", "/docs"),  # offline OpenAPI viewer (static HTML)
    ("GET", "/redoc"),  # offline OpenAPI viewer (static HTML)
    ("GET", "/openapi.json"),  # FastAPI schema (route shapes only, no data)
    ("GET", "/api/health"),  # liveness contract for Docker/launcher probes
    # Email triage action links are CAPABILITY URLS: the {token} is an
    # HMAC-signed credential verified against TRIAGE_ACTION_SECRET, and the
    # whole surface is 503-disabled unless the operator configured the
    # secret. The token IS the auth; bearer auth cannot ride an email link.
    ("GET", "/api/triage/action/{token}"),
    ("POST", "/api/triage/action/{token}"),
    # Browser-app sign-in handover (routes/apps.py): a CAPABILITY URL. The
    # {code} is minted by the authenticated `POST /api/gateway/apps/{id}/open`,
    # works once, for 2 minutes, only on the host it was minted for, and
    # creates a session for the principal who minted it — never another.
    ("GET", "/apps/handover/{code}"),
    # Terminal-app sign-in handover (routes/apps.py, mission Y): the one-time
    # {code} in the body is minted by the ADMIN-gated
    # `POST /api/gateway/apps/{id}/launch-tui`, works once, for 2 minutes, only
    # from a loopback socket peer with no proxy headers, and yields a
    # loopback-only token acting as the principal who minted it.
    ("POST", "/apps/tui-handover"),
    # The browser apps served THROUGH the gateway (app_proxy.py): outside
    # /api/gateway because a browser reaches them by plain navigation, but
    # NOT open: every request needs a valid gateway session for that app
    # (its own session cookie, minted by the handover above), a signed-out
    # page load goes to the console and anything else is 401; a cross-origin
    # request is 403. Pinned in test_gateway_app_proxy.py.
    # Previews of a room's product (previews.py, contract abstractoffice product-preview.md): a CAPABILITY URL.
    # The {secret} (256 bits, memory only, 20 minutes idle, 4 hours at most) is minted for the signed-in caller by
    # `seam_api.RequestPlane.open_preview` (the room package's user-level route) over a fixed copy in the package's
    # own storage; only the files of that copy are served, never through a link, and every response sandboxes the
    # page into an opaque origin (no allow-same-origin), so it can never use the gateway's session. Pinned in
    # test_product_preview.py.
    ("GET", "/previews/{secret}/{path:path}"),
    ("HEAD", "/previews/{secret}/{path:path}"),
    ("GET", "/apps/{app_id}"),  # redirect to /apps/{app_id}/ only
    ("HEAD", "/apps/{app_id}"),
    *{(m, "/apps/{app_id}/{path:path}") for m in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")},
}


# ---------------------------------------------------------------------------
# Layer 2: WRITE routes under /api/gateway that are deliberately user-level
# (no GATEWAY_ROUTE_POLICIES row). Grouped by the reason they are safe.
# ---------------------------------------------------------------------------
USER_LEVEL_WRITES: set[tuple[str, str]] = {
    # Voice library changes (routes/voice_library.py, backlog 0942): in-handler gate. An account
    # changes its OWN voice store (`<plane>/voices`, multi-user mode, local voice); where every
    # account shares one store, `_require_change_rights` refuses a non-admin with 403.
    ("POST", "/api/gateway/voice/clones"),
    ("PATCH", "/api/gateway/voice/clones/{voice_id}"),
    ("DELETE", "/api/gateway/voice/clones/{voice_id}"),
    ("POST", "/api/gateway/voice/design"),
    # AbstractNote's writes (abstractnote_seam.py mounts `abstractnote.gateway.router` under
    # /api/gateway/note when the package is installed: the 14 write routes of abstractnote 0.2.0 as
    # mounted, read from the live route table). In-handler gate: every handler runs through the
    # router's `_run`, which resolves the caller's principal (`_principal_from_request`: 401 without a
    # credential) and `get_gateway_service()`: in multi-user mode the CALLER's plane (an admin acting
    # for an entity owner gets the owner's), and the notebook is that plane's own
    # (`<plane data dir>/abstractnote/`). Twelve routes are account-stamped, reversible knowledge
    # edits that a shared notebook exists for. Two act on the whole plane: `PUT /settings` (filing and
    # answering models, schedules) and `POST /processor/ensure` (archives automations another account
    # may have created, recreates them under the caller) — in a plane an admin bound several accounts
    # to, or an entity's plane, those should ask for admin or the plane owner; that gate belongs in
    # abstractnote's handler (abstractnote backlog, 2026-10-29), not in an admin row here, which would
    # break the Note app for every member. Gateway CI does not install abstractnote, so these rows are
    # exercised only where it is (every install profile; the operator's instances); verified with 0.2.0
    # mounted. Incident note: docs/security.md, 2026-10-29.
    ("POST", "/api/gateway/note/claims/{claim_id}/retract"),
    ("POST", "/api/gateway/note/communities/recompute"),
    ("POST", "/api/gateway/note/entities/normalize"),
    ("POST", "/api/gateway/note/entities/{entity_id}/unmerge"),
    ("POST", "/api/gateway/note/insights/{note_id}/ack"),
    ("POST", "/api/gateway/note/notes/{note_id}/archive"),
    ("POST", "/api/gateway/note/notes/{note_id}/redate"),
    ("POST", "/api/gateway/note/processor/ensure"),
    ("POST", "/api/gateway/note/queue/{note_id}/priority"),
    ("POST", "/api/gateway/note/queue/{note_id}/retry"),
    ("POST", "/api/gateway/note/refile"),
    ("POST", "/api/gateway/note/review/{review_id}/confirm"),
    ("POST", "/api/gateway/note/tasks/{task_id}/close"),
    ("PUT", "/api/gateway/note/settings"),
    # AbstractOffice's writes (abstractoffice_seam.py mounts `abstractoffice.gateway.write_router` under
    # /api/gateway/office when the package is installed; contract untracked/contracts/office-write-routes.md, the
    # reviewer's verdict: user level for all six). Each handler takes the caller's plane with
    # `seam_api.request_plane(request)` and acts only on that account's own office: its rooms, its person seat, its
    # seats' automations through the request plane (the automation and connection routes' own checks; those routes
    # are user level above). A room of another account is 404. Gateway CI does not install abstractoffice yet, so
    # these rows are checked where it is installed (CI_SEAMS_REQUIRED=abstractoffice, test_gateway_seams_mounted.py).
    ("POST", "/api/gateway/office/rooms"),
    ("POST", "/api/gateway/office/rooms/{room}/messages"),
    ("PUT", "/api/gateway/office/rooms/{room}/power"),
    ("PUT", "/api/gateway/office/rooms/{room}/seats/{seat}/profile"),
    ("POST", "/api/gateway/office/rooms/{room}/upgrade"),
    ("POST", "/api/gateway/office/rooms/{room}/close"),
    # The person's switches (contract floors-and-switches.md): a floor's power, the whole office's, and moving one
    # room to another floor; each acts only on the caller's own office (its rooms' seats through the request plane).
    ("PUT", "/api/gateway/office/floors/{floor}/power"),
    ("PUT", "/api/gateway/office/power"),
    ("PUT", "/api/gateway/office/rooms/{room}/floor"),
    # Stopping one seat's turn in flight in the CALLER's own room (room package room-reads.md section 8): the seam's
    # `stop_current` on that seat's automation, as the person's act; another account's room is 404.
    ("POST", "/api/gateway/office/rooms/{room}/seats/{seat}/stop"),
    # A person's try of the CALLER's own room's result (contract product-preview.md 6b): open a try session (a fresh
    # copy of the result in the session's gateway-owned folder), run one typed command as one run of the caller's own
    # account through `RequestPlane.start_try_run` (/runs/start's own checks, the office's bundles only, the command
    # tool only), end it (the folder thrown away). Another account's room is 404.
    ("POST", "/api/gateway/office/rooms/{room}/try"),
    ("POST", "/api/gateway/office/rooms/{room}/try/{session}/commands"),
    ("POST", "/api/gateway/office/rooms/{room}/try/{session}/end"),
    # The person grants or withdraws the network for the commands of the CALLER's own room (contract
    # command-network-gate.md section 6: the seats' targets get or lose `_runtime.command_network: "none"`).
    ("PUT", "/api/gateway/office/rooms/{room}/network"),
    # The person grants or withdraws the sites the CALLER's own room may read from the web (room package
    # web-reading.md section 2, the row asked of the gateway in its section 4, ask 2): `{sites: [...]}`, the whole list
    # replacing the former, `[]` withdrawing the grant; `Room.reading` is the room package's own record, and the
    # reader that fetches a page under that list is the office's own; nothing of the gateway's changes.
    ("PUT", "/api/gateway/office/rooms/{room}/reading"),
    # The person has every granted page the CALLER's own room has kept read again (room package web-reading.md
    # section 8, the row named the gateway's there): the office's own "read again" pass through its fetch seam under
    # the room's grant, the differences to the room's seats as one note, one log entry `room.read_again`; nothing of
    # the gateway's changes.
    ("POST", "/api/gateway/office/rooms/{room}/reading/again"),
    # The person switches one seat of the CALLER's own room off or on: that seat's automation paused or resumed
    # through the seam, as the room's switch does for all of them.
    ("PUT", "/api/gateway/office/rooms/{room}/seats/{seat}/power"),
    # The person switches the CALLER's own room to hands-on or back: what the person's own messages may address in
    # that room (the room package's record), nothing of the gateway's.
    ("PUT", "/api/gateway/office/rooms/{room}/hands-on"),
    # The person groups two to five of the CALLER's own open rooms into a program: a hub channel among those rooms'
    # representatives and a record in the office's own folder (the room package's), nothing of the gateway's.
    ("POST", "/api/gateway/office/programs"),
    # The person's named act on a task card of the CALLER's own hands-on room (cancel, postpone, queue, pin).
    ("POST", "/api/gateway/office/rooms/{room}/tasks/act"),
    # The person chooses the look of the CALLER's own room (the room package's record; nothing of the gateway's).
    ("PUT", "/api/gateway/office/rooms/{room}/look"),
    # The person asks, without answering it, that a question asked of them in the CALLER's own room be explained: the
    # office posts a fixed-text ask to the seat that raised it (one turn, counted in the room's budget).
    ("POST", "/api/gateway/office/rooms/{room}/waiting/{message_id}/explain"),
    # The person calls a meeting of the managers of a floor of the CALLER's own office (the room package's hub and
    # records; one turn per manager, counted in each room's budget).
    ("POST", "/api/gateway/office/floors/{floor}/meetings"),
    # The person ends an open meeting of a floor of the CALLER's own office: closed with the positions that are in
    # (the room package's record; a meeting with no deadline closes this way or when every position is in;
    # abstractoffice `9666a4d`).
    ("POST", "/api/gateway/office/floors/{floor}/meetings/{meeting}/end"),
    # The person sets, changes or removes the schedule of a floor's managers' meeting in the CALLER's own office: one
    # automation of the caller's own account (a schedule@2 trigger, its target the office's floor bundle), the old one
    # archived (abstractoffice `e67bd9d`).
    ("PUT", "/api/gateway/office/floors/{floor}/meeting-schedule"),
    # The person approves some calls of one of the CALLER's own seat's waiting tool batch, the rest refused with the
    # reason, or refuses the whole batch (abstractoffice `823e703`, contract approve-tool-calls.md): through
    # `request_plane(request).answer_wait(..., tool_ids=, reason=)`, which answers a run of the caller's own office only.
    ("POST", "/api/gateway/office/rooms/{room}/seats/{seat}/calls/answer"),
    # The person marks a milestone of a program of the CALLER's own office: one review turn of the lead room's reviewer
    # on a frozen joint copy (abstractoffice `dad57e8`, collaboration-between-rooms.md 6b; the office of the caller's
    # own plane, `_office_for`).
    ("POST", "/api/gateway/office/programs/{program}/milestones"),
    # The consulting stay (abstractoffice `1e8e114`, collaboration-between-rooms.md 6d), the person's three acts on a
    # program of the CALLER's own office: propose a stay (`{borrower, lender, role, task, why?}`: a seat of the lending
    # room lent to the borrowing room for one task, the lender's representative deciding), start an agreed stay (only
    # the person's click starts one the representatives agreed), and end an open stay (`{reason?}`). The checks (both
    # rooms in the program, the task, the seat, one stay per seat, the daily caps) and the record `stays` are the room
    # package's own (stays.py); nothing of the gateway's changes.
    ("POST", "/api/gateway/office/programs/{program}/stays"),
    ("POST", "/api/gateway/office/programs/{program}/stays/{stay}/start"),
    ("POST", "/api/gateway/office/programs/{program}/stays/{stay}/end"),
    # The person requests a review from one turn's screen of the CALLER's own hands-on room: a snapshot of the seat's
    # folder laid as a frozen copy for one or two reviewers (abstractoffice `3e7a10e`, room-reads.md 4d).
    ("POST", "/api/gateway/office/rooms/{room}/seats/{seat}/turns/{n}/review"),
    # The person names a floor of the CALLER's own office (title, specialty, look), and deletes an empty floor's record
    # (refused 409 while a room is on it) (abstractoffice `ec297f0`).
    ("PUT", "/api/gateway/office/floors/{floor}"),
    ("DELETE", "/api/gateway/office/floors/{floor}"),
    # The person restores one of the CALLER's own closed rooms: each seat's automation unarchived (back paused), given a
    # new trigger connection and resumed (abstractoffice `bba239d`, room-reads.md 12; `request_plane(request)`).
    ("POST", "/api/gateway/office/rooms/{room}/restore"),
    # The person ends the assistant's remaining rounds in the CALLER's own room and gets the result's question at once
    # (409 before a result or on a closed room) (abstractoffice `e777f3b`).
    ("POST", "/api/gateway/office/rooms/{room}/result/now"),
    # The room package's preview of a room's own product (contract product-preview.md section 4): mints a read-only
    # address of a fixed copy of the CALLER's own room through `request_plane(request).open_preview`.
    ("POST", "/api/gateway/office/rooms/{room}/preview"),
    # Ending one of the CALLER's own previews (previews.py): another account's id is 404; it changes nothing else.
    ("DELETE", "/api/gateway/previews/{preview_id}"),
    # --- session lifecycle -------------------------------------------------
    # login is the ONE public write (`_public_auth_path`); logout needs the
    # session it destroys.
    ("POST", "/api/gateway/session/login"),
    ("POST", "/api/gateway/session/logout"),
    # First-run claim (2026-09-23): the second public write. It mints a
    # session only for a one-time code written by the LOCAL CLI into the data
    # dir, and the route itself refuses any non-loopback or proxied peer.
    ("POST", "/api/gateway/session/claim"),
    # Desktop hand-over (CONTRACTS A1, 2026-09-25): the third public write.
    # It mints a session only for a one-time code the gateway wrote into a
    # 0600 file of its data dir when a person opened the Assistant, and the
    # route refuses any non-loopback, proxied or app-server-relayed caller.
    ("POST", "/api/gateway/apps/desktop-handover"),
    # The local terminal proof (gateway 0.25.0): public, answered only straight from this
    # computer (404 otherwise), an HMAC from memory; it changes nothing.
    ("POST", "/api/gateway/local-terminal/proof"),
    # --- self-service surfaces: the caller acts only on itself -------------
    # A polite dequeue of the CALLER from a queue it joined (interaction
    # surface, same class as chat/visit/summon).
    ("POST", "/api/gateway/entities/{name}/queue/{queue_id}/leave"),
    # ONE account's default workspaces (round 11). The handler resolves the
    # target and refuses (403) anyone but an admin, the account itself (`me` =
    # the caller) or an entity's creator; every ro/rw row must lie inside the
    # gateway's eligible set at most at its cap (400 workspace_refused).
    ("PUT", "/api/gateway/workspace/policy/{account}"),
    # Round 14: one account's client preferences (default workflow per app): the caller's own
    # (me), an admin any account, an entity's creator its entity — gated in the handler
    # (routes/account_preferences.py, the /workspace/policy/{account} rule).
    ("PUT", "/api/gateway/accounts/{account}/preferences"),
    # The effective-set DRY RUN (round 11): a READ despite the POST — it stores
    # nothing and answers what a run with this one-off payload would get, for
    # the same targets as the GET (admin, self, an entity's creator).
    ("POST", "/api/gateway/workspace/effective/{account}"),
    # ONE conversation's workspaces (round 11). Stored in the CALLER's plane
    # (a session of another account is never reached); `?account=` (another
    # account's plane) is admin-only in the handler; rows are validated like
    # the account level.
    ("PUT", "/api/gateway/sessions/{session_id}/workspaces"),
    # The Workspaces page's folder check (round 8): a READ despite the POST —
    # it mutates nothing and answers whether ONE typed path is an absolute,
    # existing folder (the same rule every policy write enforces). Any
    # signed-in principal: a user checks folders for their own policy, whose
    # PUT above already names a missing folder in its refusal; the gateway
    # policy's writes stay admin-gated by the runtime-config row.
    ("POST", "/api/gateway/workspace/path-check"),
    # The caller's OWN email account and notification preferences (framework
    # backlog 0992). Every handler resolves the plane from the authenticated
    # principal (mail/accounts.py `plane_for_principal`), never from a path or
    # body id, and refuses entities: a principal can only connect, test,
    # disconnect, configure or sign in to ITS OWN mailbox; test notifications
    # go to its own registered address through its own account.
    # --- named API keys for /v1 (round 16): the caller's OWN account only (resolved from the
    # principal, never from a path or body id); a named key itself is refused here (401).
    ("POST", "/api/gateway/me/openai-keys"),
    ("DELETE", "/api/gateway/me/openai-keys/{fingerprint}"),
    # Reveal (round 16 keys fix): the caller's OWN key only, audited; another account's
    # fingerprint answers 403 not_owner (admins included).
    ("POST", "/api/gateway/me/openai-keys/{fingerprint}/reveal"),
    # The caller's own event stream (backlog 1046): a client channel (the tray) records the
    # notice it showed, in the caller's own stream only (no parameter names another person).
    ("POST", "/api/gateway/me/events/notifications"),
    ("POST", "/api/gateway/me/events/seen"),
    # Conversation read receipts (routes/session_reads.py): the caller marks turns of its own
    # sessions read in ITS OWN receipt ledger (keyed by the request principal's tenant and user);
    # the run is only read to check it is a conversation turn root of that session; execution is
    # never modified (test_session_reads.py: isolation between accounts, no run mutation).
    ("POST", "/api/gateway/me/session-reads"),
    # Apple push (backlog 1049): the caller registers or forgets ITS OWN devices; the plane and the
    # principal come from the request (a device of another principal is never touched; a token the
    # caller registers leaves other registrations because the caller holds that token).
    ("PUT", "/api/gateway/me/push/devices/{device_id}"),
    ("DELETE", "/api/gateway/me/push/devices/{device_id}"),
    ("PUT", "/api/gateway/me/email"),
    ("DELETE", "/api/gateway/me/email"),
    ("POST", "/api/gateway/me/email/test"),
    ("PUT", "/api/gateway/me/email/policy"),
    ("POST", "/api/gateway/me/email/policy/check"),
    ("PUT", "/api/gateway/me/email/limits"),
    ("PUT", "/api/gateway/me/email/enabled"),
    ("PUT", "/api/gateway/me/email/agent-tools"),
    ("POST", "/api/gateway/me/email/oauth/start"),
    ("POST", "/api/gateway/me/email/oauth/poll"),
    ("POST", "/api/gateway/me/email/oauth/finish"),
    ("POST", "/api/gateway/me/email/oauth/cancel"),
    ("PUT", "/api/gateway/me/notifications"),
    ("POST", "/api/gateway/me/notifications/test"),
    # Same rule (2026-09-30 settings model): discovery only looks up the
    # public mail configuration of the address the caller gives (no account is
    # read or written); the address route writes the caller's OWN user record
    # (`email` of the principal's registry row, never another id); the
    # notification switches are the caller's own preferences file.
    ("POST", "/api/gateway/me/email/discover"),
    ("PUT", "/api/gateway/me/email/address"),
    ("PUT", "/api/gateway/me/email/notifications"),
    # The caller's OWN mailbox folder (same plane rule as PUT /me/email/limits).
    ("PUT", "/api/gateway/me/email/folder"),
    # The caller's further mailboxes (framework backlog 1044): the same plane rule (the
    # principal's own plane; `{mailbox_id}` names a mailbox OF THAT PLANE only, validated).
    ("PUT", "/api/gateway/me/email/accounts/{mailbox_id}"),
    # Read only / Read and write for one of the caller's further mailboxes: the same plane rule
    # (`_self_plane`; a mailbox of another plane answers 404).
    ("PUT", "/api/gateway/me/email/accounts/{mailbox_id}/access"),
    ("POST", "/api/gateway/me/email/accounts/{mailbox_id}/test"),
    ("PUT", "/api/gateway/me/email/accounts/{mailbox_id}/enabled"),
    ("DELETE", "/api/gateway/me/email/accounts/{mailbox_id}"),
    # OAuth2 sign-in of a further mailbox: the same plane rule; a flow belongs to the user AND the
    # mailbox it was started for (another user's or another mailbox's flow reads as unknown).
    ("POST", "/api/gateway/me/email/accounts/{mailbox_id}/oauth/start"),
    ("POST", "/api/gateway/me/email/accounts/{mailbox_id}/oauth/poll"),
    ("POST", "/api/gateway/me/email/accounts/{mailbox_id}/oauth/finish"),
    ("POST", "/api/gateway/me/email/accounts/{mailbox_id}/oauth/cancel"),
    # Entity mailboxes (round 3 §3.1): the /accounts/{account_id}/... mirror of the
    # routes above. The handler (routes/email.py `_entity_target`) admits only an
    # admin or the entity's CREATOR, refuses user targets, entities the caller
    # can't see and archived entities (403), and acts on that entity's own plane;
    # nobody reads its mail.
    ("PUT", "/api/gateway/accounts/{account_id}/email"),
    ("DELETE", "/api/gateway/accounts/{account_id}/email"),
    ("POST", "/api/gateway/accounts/{account_id}/email/test"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/policy"),
    ("POST", "/api/gateway/accounts/{account_id}/email/policy/check"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/limits"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/enabled"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/agent-tools"),
    ("POST", "/api/gateway/accounts/{account_id}/email/oauth/start"),
    ("POST", "/api/gateway/accounts/{account_id}/email/oauth/poll"),
    ("POST", "/api/gateway/accounts/{account_id}/email/oauth/finish"),
    ("POST", "/api/gateway/accounts/{account_id}/email/oauth/cancel"),
    ("PUT", "/api/gateway/accounts/{account_id}/notifications"),
    ("POST", "/api/gateway/accounts/{account_id}/notifications/test"),
    ("POST", "/api/gateway/accounts/{account_id}/email/discover"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/address"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/notifications"),
    ("PUT", "/api/gateway/accounts/{account_id}/email/folder"),
    # Archiving / unarchiving / switching an entity YOU created (round 3 §2, R16.5 "the
    # creator configures their entity"): the handlers admit only the caller's own entities
    # (entity_settings_access.configure_role; anything else answers 404 like a missing account).
    ("POST", "/api/gateway/me/accounts/{account_id}/archive"),
    ("POST", "/api/gateway/me/accounts/{account_id}/unarchive"),
    ("PUT", "/api/gateway/me/accounts/{account_id}/active"),
    # Rotating YOUR OWN token (round 3): the handler acts only on the caller's own
    # registry record (resolved from the principal, never from a path or body id).
    ("POST", "/api/gateway/me/token/rotate"),
    # Setting YOUR OWN password (0.18.0): the handler acts only on the caller's own registry
    # record (from the principal, never a path or body id), asks the current password once one is
    # set, under the sign-in attempt limits (routes/session_passwords.py).
    ("PUT", "/api/gateway/me/password"),
    # First-run onboarding (0.18.0, public, below): answers only while the data dir is
    # unclaimed; see test_gateway_onboarding.py.
    ("POST", "/api/gateway/session/onboarding"),
    # Account recovery by email (framework backlog 0992): the public writes
    # below — single-use HMAC-stored codes, 10-minute expiry, rate-limited
    # per account and client address, a constant answer (no enumeration);
    # see test_gateway_email_recovery.py.
    ("POST", "/api/gateway/session/recovery/request"),
    ("POST", "/api/gateway/session/recovery/redeem"),
    # Opening a RUNNING browser app mints a one-time sign-in link for the
    # CALLER only (routes/apps.py); it starts nothing and installs nothing.
    ("POST", "/api/gateway/apps/{app_id}/open"),
    # Opening the terminal app ON THE GATEWAY MACHINE (routes/apps.py, operator ruling 2026-11-29):
    # only for a browser on that machine (loopback peer + Host, no proxy header; 409 otherwise),
    # signed in as the CALLER through a one-time handover (the token acts as the caller, never
    # more); it installs nothing. Installing / updating the terminal app stays admin.
    ("POST", "/api/gateway/apps/{app_id}/launch-tui"),
    # --- run lifecycle: per-principal service scoping ----------------------
    # `get_gateway_service()` resolves the CALLER's runtime via the principal
    # contextvar — these mutate the caller's own runs, flows, and stores,
    # never another principal's.
    #
    # THIS JUSTIFICATION IS CONDITIONAL ON THE MODE, and that is fine only
    # because of the rule that closes the other half. With user accounts ON,
    # `get_gateway_service()` resolves a per-principal service. With user
    # accounts OFF it hands EVERY principal the ONE shared service, the
    # operator's — so a non-admin registry identity reaching these routes
    # would act on the operator's own runs, bundles and gateway-wide config
    # (mission AA reproduced exactly that through `/session/login`, 2026-09-24).
    # What makes the sentence above true in both modes is that such an
    # identity can no longer be AUTHENTICATED with user accounts off: bearer
    # auth only consults the registry when user accounts are on, and every
    # session path (login, `create_session`, `authenticate_session`) refuses
    # it via `security/sessions.py::principal_barred_from_shared_runtime`,
    # which reads the same mode the service routing reads. (An earlier comment
    # here credited a `_principal_requires_isolation` function; it never
    # existed.) Layer 4 at the bottom of this file pins both modes; if that
    # rule is ever narrowed, every entry below stops being safe.
    ("POST", "/api/gateway/runs/start"),
    ("POST", "/api/gateway/runs/schedule"),
    ("POST", "/api/gateway/runs/purge_drafts"),
    ("POST", "/api/gateway/runs/ledger/batch"),
    ("POST", "/api/gateway/commands"),
    # Automations v1: the caller's OWN seen cursor, in the caller's own plane
    # (file named by the caller's (tenant, user)); an automation of another
    # principal is absent from the caller's store (404).
    ("POST", "/api/gateway/automations/{automation_id}/seen"),
    # Automations v1: the caller's OWN automations in the caller's own run
    # store (plane selected per principal; another principal's id is 404).
    ("POST", "/api/gateway/automations"),
    ("PATCH", "/api/gateway/automations/{automation_id}"),
    ("POST", "/api/gateway/automations/{automation_id}/commands"),
    ("POST", "/api/gateway/automations/{automation_id}/discuss"),
    # R16.1: a stateless preview of the caller's own trigger (nothing stored).
    ("POST", "/api/gateway/automations/schedule-preview"),
    # The public trigger webhook ingress (PUBLIC_WRITES below): signature-authenticated,
    # no principal; it writes only the connection's own inbox stream.
    ("POST", "/api/gateway/triggers/webhooks/{connection_id}"),
    # Trigger connections (framework backlog 1041): the caller's OWN connections in the caller's
    # own runtime plane (store filtered by the owner string "<tenant>:<user>"; a foreign id
    # answers 404 like an unknown one). An admin may also revoke / read any account's (in-handler
    # `is_admin()`); `?all=true` on the list is refused 403 for non-admins in the handler.
    ("POST", "/api/gateway/triggers/connections"),
    ("PUT", "/api/gateway/triggers/connections/{connection_id}"),
    ("DELETE", "/api/gateway/triggers/connections/{connection_id}"),
    ("POST", "/api/gateway/triggers/connections/{connection_id}/test-fire"),
    # Sample inputs (Flow's Run on a triggered flow): a READ despite the POST: it builds the
    # inputs from the caller's OWN mailbox / connections (another account's: 404), moves no
    # cursor and stores nothing but the artifacts holding message bodies.
    ("POST", "/api/gateway/triggers/sample"),
    ("POST", "/api/gateway/runs/{run_id}/chat"),
    ("POST", "/api/gateway/runs/{run_id}/chat_threads"),
    ("POST", "/api/gateway/runs/{run_id}/summary"),
    ("POST", "/api/gateway/runs/{run_id}/workspace/open"),
    # --- capability execution: run-scoped or stateless ---------------------
    ("POST", "/api/gateway/runs/{run_id}/audio/transcribe"),
    ("POST", "/api/gateway/runs/{run_id}/images/generate"),
    ("POST", "/api/gateway/runs/{run_id}/images/edit"),
    ("POST", "/api/gateway/runs/{run_id}/images/upscale"),
    ("POST", "/api/gateway/runs/{run_id}/music/generate"),
    ("POST", "/api/gateway/runs/{run_id}/decisions"),
    ("POST", "/api/gateway/runs/{run_id}/videos/generate"),
    ("POST", "/api/gateway/runs/{run_id}/videos/from_image"),
    ("POST", "/api/gateway/runs/{run_id}/voice/tts"),
    ("POST", "/api/gateway/runs/{run_id}/voice/tts/stream"),
    ("POST", "/api/gateway/embeddings"),
    ("POST", "/api/gateway/sandbox/generate"),
    ("POST", "/api/gateway/kg/query"),  # read-shaped POST (query in body)
    # Memory graph (routes/memory.py, backlog 0948): read-shaped POSTs over the caller's plane; the
    # handler applies the owner rule itself (a non-admin reads only its derivable owners, 403 otherwise).
    ("POST", "/api/gateway/memory/query"),
    ("POST", "/api/gateway/memory/sources/reconstruct"),
    # --- uploads / reports: principal-scoped stores ------------------------
    ("POST", "/api/gateway/attachments/upload"),
    ("POST", "/api/gateway/bugs/report"),
    ("POST", "/api/gateway/features/report"),
    # --- catalog authoring: per-principal flows/bundles dir ----------------
    ("POST", "/api/gateway/bundles/reload"),
    ("POST", "/api/gateway/bundles/upload"),
    ("DELETE", "/api/gateway/bundles/{bundle_id}"),
    ("POST", "/api/gateway/bundles/{bundle_id}/deprecate"),
    ("POST", "/api/gateway/bundles/{bundle_id}/undeprecate"),
    # archive/unarchive gate IN-HANDLER (DESIGN-v3 §5.3): admin for gateway
    # workflows, the owner for their own; shipped bundles refuse (409).
    ("POST", "/api/gateway/bundles/{bundle_id}/archive"),
    ("POST", "/api/gateway/bundles/{bundle_id}/unarchive"),
    # description edit (round 8) gates IN-HANDLER the same way: the owner, an
    # admin for gateway workflows; shipped refuse (test_gateway_workflow_description_edit.py).
    ("PATCH", "/api/gateway/bundles/{bundle_id}"),
    ("POST", "/api/gateway/visualflows"),
    ("POST", "/api/gateway/visualflows/code/simulate"),
    ("PUT", "/api/gateway/visualflows/{flow_id}"),
    ("DELETE", "/api/gateway/visualflows/{flow_id}"),
    ("POST", "/api/gateway/visualflows/{flow_id}/publish"),
    # --- config: per-principal data dir or in-handler scope gating ---------
    # capability-defaults write to the CALLER's service data dir (the
    # gateway-global copy is only reachable by the admin identity) — with
    # user accounts on; with them off only an admin can be signed in at all
    # (Layer 4).
    ("PUT", "/api/gateway/config/capability-defaults/{kind}/{modality}"),
    ("DELETE", "/api/gateway/config/capability-defaults/{kind}/{modality}"),
    ("PUT", "/api/gateway/config/capability-defaults/{kind}/{modality}/{task}"),
    ("DELETE", "/api/gateway/config/capability-defaults/{kind}/{modality}/{task}"),
    # endpoint profiles gate IN-HANDLER: gateway-scoped mutations require
    # admin, user-scoped ones don't (test_gateway_provider_endpoint_profiles
    # pins that split).
    ("POST", "/api/gateway/config/provider-endpoint-profiles"),
    ("POST", "/api/gateway/config/provider-endpoint-profiles/discover-models"),
    ("PUT", "/api/gateway/config/provider-endpoint-profiles/{profile_id}"),
    ("DELETE", "/api/gateway/config/provider-endpoint-profiles/{profile_id}"),
    # --- prompt-cache SESSION lane (the /prompt_cache CONTROL plane and
    # /blocs are admin-gated by policy rows; the per-session lane is scoped
    # to the caller's session) ----------------------------------------------
    ("POST", "/api/gateway/sessions/{session_id}/prompt_cache/prepare"),
    ("POST", "/api/gateway/sessions/{session_id}/prompt_cache/clear"),
    ("POST", "/api/gateway/sessions/{session_id}/prompt_cache/rebuild"),
    # --- session archive (round 5): a mark in the CALLER's plane; a session
    # another account owns is absent from that plane and answers 404
    # (test_session_archive.py pins it) --------------------------------------
    ("POST", "/api/gateway/sessions/{session_id}/archive"),
    ("POST", "/api/gateway/sessions/{session_id}/unarchive"),
    # session title (rename): the same plane rule as archive (test_session_titles.py pins it).
    ("PUT", "/api/gateway/sessions/{session_id}/title"),
    # @entity mentions (entity_mentions.py): the session turn is written in the CALLER's plane, the
    # entity is gated in-handler by require_entity_visible (a member mentions only the entities they
    # created; hidden = 404), and the visit turn runs as the signed-in person (test_gateway_entity_mentions.py).
    ("POST", "/api/gateway/sessions/{session_id}/mentions"),
    # A conversation's tool policy (session_tool_policy.py): read and written in
    # the caller's own plane (per-principal data root), so another account's
    # session is a different, empty row; approve selectors are clamped to the
    # caller's own authorized tools (GET /discovery/tools), deny only narrows.
    ("PUT", "/api/gateway/sessions/{session_id}/tool-policy"),
    ("POST", "/api/gateway/sessions/{session_id}/tool-policy"),
    ("DELETE", "/api/gateway/sessions/{session_id}/tool-policy"),
    # --- entity interaction surfaces (chat class) --------------------------
    # The richer rationale lives in test_gateway_entities_admin_gate.py;
    # entity MUTATION routes (state/substrate/skills/voice/...) are policy-
    # gated and therefore absent from this list.
    ("POST", "/api/gateway/entities"),
    ("POST", "/api/gateway/entities/auth/probe"),
    ("POST", "/api/gateway/entities/{name}/validate"),
    ("POST", "/api/gateway/entities/{name}/summon"),
    ("POST", "/api/gateway/entities/{name}/chat/open"),
    ("POST", "/api/gateway/entities/{name}/chat/{chat_id}/turn"),
    ("POST", "/api/gateway/entities/{name}/chat/{chat_id}/close"),
    ("POST", "/api/gateway/entities/{name}/visit/open"),
    # Deprecated alias of visit/open kept for Assistant clients that opened a
    # visit with per-tool choices through it (routes/session_tools.py): the same
    # visitor-scoped open, the same entity guards, bound to its caller.
    ("POST", "/api/gateway/entities/{name}/sessions"),
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/turn"),
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/close"),
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/tick"),
    # Per-tool choices of a managed visit (routes/session_tools.py): each route
    # loads the visit and refuses a caller who is not its owner (require_owner),
    # the choices only narrow the home's grants, and the decision answers the
    # visit's own pending approval wait. `end` is the deprecated alias of close.
    ("PUT", "/api/gateway/entities/{name}/visit/{run_id}/tool-policy"),
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/decision"),
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/end"),
    # A person's live correction and answer to a conversational question in
    # their own visit (routes/session_tools.py -> entity_session_tools
    # guide_visit / answer_question): both refuse a caller who is not a
    # participant of the visit (_participant: 404, and require_owner for a
    # managed visit), refuse a paused entity, and only queue guidance or
    # resume the visit's own pending question wait (a child run must descend
    # from the visit). Same chat class as turn; proven in
    # test_entity_conversation_opt_in.py (another owner gets 404).
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/guidance"),
    ("POST", "/api/gateway/entities/{name}/visit/{run_id}/answer"),
    ("POST", "/api/gateway/entities/meets/open"),
    ("POST", "/api/gateway/entities/meets/{meet_id}/relay"),
    ("POST", "/api/gateway/entities/meets/{meet_id}/close"),
    ("POST", "/api/gateway/entities/{name}/workspace/file"),
    ("POST", "/api/gateway/entities/{name}/voice/tts"),
    ("POST", "/api/gateway/entities/{name}/voice/tts/stream"),
}


def _live_route_table() -> set[tuple[str, str]]:
    """Every (method, path) the real app serves, straight from app.routes.

    HEAD/OPTIONS are implementation noise (FastAPI adds them); the middleware
    passes OPTIONS through deliberately (CORS preflight carries no data).
    """
    from abstractgateway.app import app

    rows: set[tuple[str, str]] = set()

    def _walk(routes: Any, prefix: str = "") -> None:
        # FastAPI >= 0.141 does NOT flatten an included router into
        # `app.routes` any more: `include_router` appends ONE `_IncludedRouter`
        # wrapper holding the original router plus the prefix it was mounted
        # under. A flat scan of `app.routes` therefore returns ZERO gateway
        # routes, and every assertion in this module that loops over them
        # passes VACUOUSLY — the contract stops catching new ungated write
        # routes precisely when it is most needed. Recurse through the wrapper
        # so this table means what its docstring says again.
        for route in routes or []:
            original = getattr(route, "original_router", None)
            if original is not None:
                ctx = getattr(route, "include_context", None)
                _walk(getattr(original, "routes", None), prefix + str(getattr(ctx, "prefix", "") or ""))
                continue
            path = getattr(route, "path", None)
            if not path:
                continue
            for method in getattr(route, "methods", None) or {"GET"}:
                if method in {"HEAD", "OPTIONS"}:
                    continue
                rows.add((str(method), prefix + str(path)))

    _walk(app.routes)
    assert any(p.startswith("/api/gateway") for _m, p in rows), (
        "the live route table found ZERO /api/gateway routes — the enumeration "
        "broke (framework upgrade?) and every contract below would pass vacuously"
    )
    return rows


def _concrete(path: str) -> str:
    """Substitute path params so policy patterns match a real request shape."""
    return re.sub(r"\{[^}]+\}", "x", path)


def test_every_route_is_behind_the_security_middleware_or_explicitly_public() -> None:
    """BOUNDARY: the middleware guards only /api/gateway/* — anything mounted
    elsewhere is served unauthenticated. A new route outside the prefix lands
    RED here until it is either moved under the boundary or recorded above
    with the reason it may be public."""
    for method, path in sorted(_live_route_table()):
        if path.startswith("/api/gateway"):
            continue
        if path in ("/v1", "/core"):
            # The OpenAI-compatible API (/v1): an ASGI serving mount, stopped
            # by default, whose callers authenticate with their own gateway
            # token resolved by the security middleware's /v1 branch;
            # /core answers 308 to /v1 (deprecated alias).
            # test_core_endpoint / test_openai_api pin auth, reach and routes.
            from abstractgateway.app import app
            from abstractgateway.core_endpoint import CoreEndpoint, LegacyCoreRedirect
            from starlette.routing import Mount

            want = CoreEndpoint if path == "/v1" else LegacyCoreRedirect
            mounts = [r for r in app.routes if isinstance(r, Mount) and r.path == path]
            assert len(mounts) == 1 and isinstance(mounts[0].app, want)
            continue
        assert (method, path) in PUBLIC_ROUTES, (
            f"{method} {path} is served OUTSIDE the /api/gateway security boundary "
            "and is not on the explicit public allowlist — it bypasses auth entirely. "
            "Move it under /api/gateway or record it in PUBLIC_ROUTES with a reason."
        )


PUBLIC_WRITES = {
    ("POST", "/api/gateway/session/login"),
    # First-run claim (2026-09-23): loopback-peer-only, one-time code from the
    # local CLI; see test_gateway_first_run.py for the peer/replay pins.
    ("POST", "/api/gateway/session/claim"),
    # Desktop hand-over (2026-09-25): direct-loopback-only, one-time code the
    # gateway wrote into a 0600 file; see test_gateway_desktop_handover.py.
    ("POST", "/api/gateway/apps/desktop-handover"),
    # Not a write: the one public READ inside the boundary (versions only,
    # no paths or secrets; see test_gateway_about.py).
    ("GET", "/api/gateway/about"),
    # Account recovery by email (framework backlog 0992; see
    # test_gateway_email_recovery.py): a constant answer whether or not the
    # account exists or has email, the mail sent off the request thread;
    # single-use HMAC-stored codes, 10-minute expiry, 5 tries, rate limits per
    # account and client address. The GET is one gateway-wide boolean
    # ("does any account here have email"), never per account.
    ("POST", "/api/gateway/session/recovery/request"),
    ("POST", "/api/gateway/session/recovery/redeem"),
    ("GET", "/api/gateway/session/recovery"),
    # Trigger webhook ingress (framework backlog 1042; see
    # test_gateway_trigger_webhooks.py): the Standard Webhooks signature with the
    # connection's sealed secret IS the auth (401 unsigned / bad signature, 409 stale
    # or replayed id), rate limited per connection and client address, body capped;
    # it only appends to that connection's inbox stream and wakes its automations.
    ("POST", "/api/gateway/triggers/webhooks/{connection_id}"),
    # First-run onboarding (0.18.0; see test_gateway_onboarding.py): only while the data dir is
    # UNCLAIMED (fresh, admin without a password, no admin sign-in yet); browser requests only;
    # 5 refused setup codes per address and 20 per gateway per 15 minutes; the six-word setup
    # code unless the request comes straight from the gateway's machine. The GET is the
    # gateway-wide "unclaimed / needs the code" answer (the admin account id while unclaimed).
    ("POST", "/api/gateway/session/onboarding"),
    ("GET", "/api/gateway/session/onboarding"),
    # The local terminal proof (gateway 0.25.0, routes/local_terminal.py; see
    # test_gateway_local_terminal.py): answered only straight from this computer (404 otherwise,
    # before the body is read), from memory, an HMAC that never reveals the token; no audit line.
    ("POST", "/api/gateway/local-terminal/proof"),
}


def test_the_public_write_exemption_is_exactly_session_login() -> None:
    """Inside the boundary, exactly the listed routes skip authentication: the
    login that mints credentials, the first-run claim and the desktop
    hand-over that redeem one-time local codes, and the public version read
    (GET /about). Widening `_public_auth_path` widens the unauthenticated
    surface — it must never happen silently."""
    from abstractgateway.security import load_gateway_auth_policy_from_env
    from abstractgateway.security.gateway_security import GatewaySecurityMiddleware

    middleware = GatewaySecurityMiddleware(lambda *_: None, policy=load_gateway_auth_policy_from_env())
    for method, path in PUBLIC_WRITES:
        assert middleware._public_auth_path(path, method) is True
    for method, path in sorted(_live_route_table()):
        if not path.startswith("/api/gateway"):
            continue
        if (method, path) in PUBLIC_WRITES:
            continue
        assert middleware._public_auth_path(_concrete(path), method) is False, (
            f"{method} {path} is exempted from authentication by _public_auth_path — "
            "only the PUBLIC_WRITES routes may be public inside the boundary"
        )


def test_every_write_route_has_an_explicit_authorization_decision() -> None:
    """DECISION: every write under /api/gateway is either admin-gated by a
    GATEWAY_ROUTE_POLICIES row or on the user-level allowlist above. Both
    directions are pinned so the allowlist stays honest: a listed route that
    GAINS a policy row must be removed from the list."""
    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    for method, path in sorted(_live_route_table()):
        if not path.startswith("/api/gateway"):
            continue
        if method not in {"POST", "PUT", "PATCH", "DELETE"}:
            continue
        requirement = gateway_route_authorization_requirement(_concrete(path), method)
        if (method, path) in USER_LEVEL_WRITES:
            assert requirement is None, (
                f"{method} {path} is on the user-level allowlist but a policy row now "
                "gates it — remove it from USER_LEVEL_WRITES so the list stays truthful"
            )
        else:
            assert requirement is not None, (
                f"{method} {path} is a NEW write route with no authorization decision — "
                "add a GATEWAY_ROUTE_POLICIES row (admin) or record it in "
                "USER_LEVEL_WRITES with the reason it is safe for any principal"
            )
            # R16.5: the one admin-or-creator row is an entity's settings (decided by the entity
            # routers' guard, matrix in test_r16w6_entity_settings_authz.py); everything else is admin.
            if requirement.required_role == "admin_or_creator":
                assert path.startswith("/api/gateway/entities/{name}/") and path.rsplit("/", 1)[-1] in {
                    "substrate", "cognition-profile", "identity", "voice", "appearance", "tool-policy", "prompt", "skills",
                }, f"{method} {path}: admin_or_creator is for an entity's settings only"
            else:
                assert requirement.required_role == "admin"


def test_no_policy_row_is_dead() -> None:
    """Every GATEWAY_ROUTE_POLICIES row must match at least one live route.
    A dead row means the surface it guarded moved or was renamed — the
    protection silently stopped applying (drift in the other direction)."""
    from abstractgateway.security.authorization import GATEWAY_ROUTE_POLICIES

    live = [(_concrete(path), method) for method, path in _live_route_table()]
    for index, policy in enumerate(GATEWAY_ROUTE_POLICIES):
        hits = [x for x in live if policy.matches(x[0], x[1])]
        assert hits, (
            f"GATEWAY_ROUTE_POLICIES[{index}] (resource={policy.resource!r}, "
            f"prefixes={policy.prefixes!r}, exact={policy.exact!r}, pattern={policy.pattern!r}) "
            "matches ZERO live routes — the surface it guarded moved; update or remove the row"
        )


# ---------------------------------------------------------------------------
# Layer 3: served-surface proof through the real middleware.
# ---------------------------------------------------------------------------


def _client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, user_accounts: bool = True) -> TestClient:
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setattr(workflow_folder, "chosen", Path(tmp_path / "flows").resolve())
    monkeypatch.setenv("ABSTRACTGATEWAY_WORKFLOW_SOURCE", "bundle")
    monkeypatch.setenv("ABSTRACTGATEWAY_RUNNER", "0")
    monkeypatch.setenv("ABSTRACTGATEWAY_AUTH_TOKEN", "admin-token")
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1" if user_accounts else "0")

    from abstractgateway.routes import (
        entities_router,
        entity_replay_router,
        gateway_router,
        triage_router,
    )
    from abstractgateway.security import GatewaySecurityMiddleware, load_gateway_auth_policy_from_env

    app = FastAPI()
    app.add_middleware(GatewaySecurityMiddleware, policy=load_gateway_auth_policy_from_env())
    # Mirror app.py's mount order (entities first: literal paths win).
    app.include_router(entities_router, prefix="/api")
    app.include_router(entity_replay_router, prefix="/api")
    app.include_router(gateway_router, prefix="/api")
    app.include_router(triage_router, prefix="/api")
    return TestClient(app)


def _non_admin_bearer(client: TestClient) -> dict[str, str]:
    created = client.post(
        "/api/gateway/admin/users",
        headers={"Authorization": "Bearer admin-token"},
        json={"user_id": "mallory", "tenant_id": "default", "roles": ["user"]},
    )
    assert created.status_code == 200, created.text
    token = created.json().get("token")
    assert token, "user creation must issue a token"
    return {"Authorization": f"Bearer {token}"}


def _representative_route_per_policy_row() -> list[tuple[int, str, str]]:
    """One live (method, concrete path) per policy row, deterministically.

    Firing a request per ROW (not per route) keeps the served-surface proof
    fast while still exercising every protection family through the real
    middleware. Refusal happens in the middleware BEFORE the handler runs, so
    write representatives execute no handler side effects.
    """
    from abstractgateway.security.authorization import GATEWAY_ROUTE_POLICIES

    live = sorted(_live_route_table())
    out: list[tuple[int, str, str]] = []
    for index, policy in enumerate(GATEWAY_ROUTE_POLICIES):
        for method, path in live:
            concrete = _concrete(path)
            if policy.matches(concrete, method):
                out.append((index, method, concrete))
                break
    return out


def test_served_surface_non_admin_is_refused_on_every_policy_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abstractgateway.security.authorization import GATEWAY_ROUTE_POLICIES

    representatives = _representative_route_per_policy_row()
    assert representatives, "policy table must not be empty"
    with _client(tmp_path, monkeypatch) as client:
        headers = _non_admin_bearer(client)
        for index, method, path in representatives:
            if GATEWAY_ROUTE_POLICIES[index].required_role == "admin_or_creator":
                # R16.5: an entity's settings are admin-OR-CREATOR; the non-creator / entity-itself
                # refusals are proven per route in test_r16w6_entity_settings_authz.py.
                continue
            response = client.request(method, path, headers=headers, json={})
            assert response.status_code == 403, (
                f"policy row {index}: {method} {path} answered {response.status_code} "
                f"for a non-admin principal, expected 403: {response.text}"
            )
            payload = response.json()
            named = payload.get("required_role") or payload.get("detail", "")
            assert "admin" in str(named).lower(), (
                f"policy row {index}: {method} {path} refusal must name the required role: {payload}"
            )


def test_served_surface_user_level_writes_pass_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Representative user-level writes reach the route table for a non-admin
    principal — downstream 4xx (validation, unknown ids, empty stores) is the
    ROUTE speaking, which proves the authorization layer passed."""
    representatives = [
        ("POST", "/api/gateway/attachments/upload"),
        ("POST", "/api/gateway/runs/start"),
        ("POST", "/api/gateway/kg/query"),
        ("POST", "/api/gateway/memory/query"),
        ("POST", "/api/gateway/memory/sources/reconstruct"),
        ("POST", "/api/gateway/visualflows"),
        ("POST", "/api/gateway/entities/Nobody/chat/open"),
    ]
    with _client(tmp_path, monkeypatch) as client:
        headers = _non_admin_bearer(client)
        for method, path in representatives:
            response = client.request(method, path, headers=headers, json={})
            assert response.status_code not in (401, 403), (
                f"{method} {path} must stay user-level, got {response.status_code}: {response.text}"
            )


def test_served_surface_unauthenticated_requests_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No credential = 401 on both reads and writes (fail-closed defaults),
    while the public login write is served without one."""
    with _client(tmp_path, monkeypatch) as client:
        assert client.get("/api/gateway/runs").status_code == 401
        assert client.post("/api/gateway/runs/start", json={}).status_code == 401
        # Login is public: a garbage body must reach the HANDLER (its own
        # 4xx), never the middleware's bearer demand.
        response = client.post("/api/gateway/session/login", json={})
        assert response.status_code != 503, response.text
        www = response.headers.get("www-authenticate", "")
        assert "bearer" not in www.lower(), "login must not demand a bearer token"


# ---------------------------------------------------------------------------
# Layer 4: a NON-admin session never reaches the operator's gateway-wide
# state, in EITHER mode (mission BB, 2026-09-24).
#
# User accounts OFF: one shared service, so the non-admin must not be signed
# in at all — every write route answers 401 to a session that already exists
# (minted before the fix), and login refuses. User accounts ON: the admin
# families answer 403, the user-level ones act on the caller's OWN runtime,
# and the admin's gateway-wide view is byte-identical afterwards.
# ---------------------------------------------------------------------------

#: Route families whose writes reach gateway-wide state (config, admin,
#: the workflow registry). Enumerated from the LIVE table, never by hand.
GATEWAY_WIDE_PREFIXES = ("/api/gateway/config/", "/api/gateway/admin/", "/api/gateway/bundles")

#: The routes the brief names; the enumeration must keep finding each one,
#: so a rename can never silently empty the families above.
GATEWAY_WIDE_SENTINELS = {
    ("PUT", "/api/gateway/config/capability-defaults/{kind}/{modality}"),
    ("POST", "/api/gateway/config/provider-endpoint-profiles"),
    ("PUT", "/api/gateway/config/provider-endpoint-profiles/{profile_id}"),
    ("POST", "/api/gateway/admin/runtime-config"),
    ("POST", "/api/gateway/bundles/reload"),
    ("POST", "/api/gateway/bundles/{bundle_id}/deprecate"),
    ("POST", "/api/gateway/bundles/{bundle_id}/undeprecate"),
    ("POST", "/api/gateway/admin/users"),
    ("PATCH", "/api/gateway/admin/users/{user_id}"),
    ("DELETE", "/api/gateway/admin/users/{user_id}"),
}

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _gateway_wide_writes() -> list[tuple[str, str]]:
    rows = sorted(
        (method, path)
        for method, path in _live_route_table()
        if method in _WRITE_METHODS and path.startswith(GATEWAY_WIDE_PREFIXES)
    )
    missing = GATEWAY_WIDE_SENTINELS - set(rows)
    assert not missing, f"the gateway-wide enumeration lost named routes: {sorted(missing)}"
    return rows


def _mode_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, user_accounts: bool) -> TestClient:
    # Refused sessions count as presented-invalid credentials; keep the
    # lockout out of the way so every refusal reads as itself.
    monkeypatch.setenv("ABSTRACTGATEWAY_LOCKOUT_AFTER", "100000")
    return _client(tmp_path, monkeypatch, user_accounts=user_accounts)


def _admin_gateway_view(client: TestClient) -> dict:
    admin = {"Authorization": "Bearer admin-token"}
    caps = client.get("/api/gateway/config/capability-defaults", headers=admin)
    profiles = client.get("/api/gateway/config/provider-endpoint-profiles", headers=admin)
    users = client.get("/api/gateway/admin/users", headers=admin)
    runtime_config = client.get("/api/gateway/admin/runtime-config", headers=admin)
    bundles = client.get("/api/gateway/bundles?include_deprecated=true", headers=admin)
    for res in (caps, profiles, users, runtime_config, bundles):
        assert res.status_code == 200, res.text
    return {
        "capability_routes": caps.json().get("routes"),
        "profiles": sorted(str(p.get("id")) for p in profiles.json().get("profiles") or []),
        "users": sorted((u["user_id"], tuple(u["roles"]), u["enabled"]) for u in users.json().get("users") or []),
        "runtime_config": runtime_config.json(),
        "bundles": bundles.json().get("items"),
    }


def test_user_accounts_off_a_non_admin_session_reaches_no_write_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """User accounts OFF: login refuses the non-admin, and a session that
    already exists is refused on EVERY write route of the live table (the
    gateway-wide families included) — authentication fails before any
    handler, so nothing downstream can be reached."""
    import abstractgateway.security.sessions as sessions
    from abstractgateway.security.sessions import (
        gateway_csrf_cookie_name,
        gateway_csrf_header_name,
        gateway_session_cookie_name,
    )
    from abstractgateway.users import GatewayUserRegistry

    wide = _gateway_wide_writes()
    with _mode_client(tmp_path, monkeypatch, user_accounts=False) as client:
        _rec, token = GatewayUserRegistry().create_user(user_id="mallory", roles=["user"])
        before = _admin_gateway_view(client)
        login = client.post("/api/gateway/session/login", json={"user_id": "mallory", "token": token})
        assert login.status_code == 401, login.text
        assert login.json()["detail"]["reason_code"] == "user_accounts_off_admin_only"

        answers: dict[str, int] = {}
        for method, path in sorted(_live_route_table()):
            if not path.startswith("/api/gateway") or method not in _WRITE_METHODS or (method, path) in PUBLIC_WRITES:
                continue
            # A fresh pre-fix session per request: the first refusal drops the
            # record, and every route must be refused on its own merits.
            principal = GatewayUserRegistry().get_user("mallory").to_principal()
            with monkeypatch.context() as m:
                m.setattr(sessions, "principal_barred_from_shared_runtime", lambda *_a, **_k: False)
                cookie, csrf, _r = sessions.GatewaySessionStore().create_session(principal)
            client.cookies.set(gateway_session_cookie_name(), cookie)
            client.cookies.set(gateway_csrf_cookie_name(), csrf)
            res = client.request(method, _concrete(path), headers={gateway_csrf_header_name(): csrf}, json={})
            answers[f"{method} {path}"] = res.status_code
        client.cookies.clear()
        refused_wide = {k: v for k, v in answers.items() if tuple(k.split(" ", 1)) in set(wide)}
        assert len(refused_wide) == len(wide), "every gateway-wide write must have been exercised"
        not_refused = {k: v for k, v in answers.items() if v != 401}
        assert not not_refused, f"a non-admin session got past authentication with user accounts off: {not_refused}"
        after = _admin_gateway_view(client)
    assert after == before


def test_user_accounts_on_a_non_admin_session_never_writes_gateway_wide_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """User accounts ON: through a real browser session, every gateway-wide
    write that has a policy row answers 403; every user-level one passes
    authorization (its own runtime); and the admin's gateway-wide view is
    unchanged afterwards."""
    from abstractgateway.security.authorization import gateway_route_authorization_requirement
    from abstractgateway.security.sessions import gateway_csrf_cookie_name, gateway_csrf_header_name
    from abstractgateway.users import GatewayUserRegistry

    wide = _gateway_wide_writes()
    with _mode_client(tmp_path, monkeypatch, user_accounts=True) as client:
        _rec, token = GatewayUserRegistry().create_user(user_id="mallory", roles=["user"])
        before = _admin_gateway_view(client)
        login = client.post("/api/gateway/session/login", json={"user_id": "mallory", "token": token})
        assert login.status_code == 200, login.text
        csrf = {gateway_csrf_header_name(): client.cookies.get(gateway_csrf_cookie_name()) or ""}
        for method, path in wide:
            concrete = _concrete(path)
            res = client.request(method, concrete, headers=csrf, json={})
            if gateway_route_authorization_requirement(concrete, method) is not None:
                assert res.status_code == 403, f"{method} {path}: {res.status_code} {res.text}"
            else:
                assert res.status_code not in (401, 403), f"{method} {path}: {res.status_code} {res.text}"
        # The substantive writes the brief names, with real bodies.
        own = client.put(
            "/api/gateway/config/capability-defaults/output/text",
            headers=csrf,
            json={"provider": "openai", "model": "gpt-mallory"},
        )
        assert own.status_code == 200, own.text
        prof = client.post(
            "/api/gateway/config/provider-endpoint-profiles",
            headers=csrf,
            json={"id": "malprof", "display_name": "M", "provider_family": "openai-compatible", "base_url": "http://127.0.0.1:9/v1"},
        )
        assert prof.status_code == 200, prof.text
        after = _admin_gateway_view(client)
    assert after == before, "a non-admin session changed the operator's gateway-wide state"


def test_a_signed_in_person_passes_authorization_for_the_offices_person_level_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The office's person-level writes added on 2026-12-14 (the room's look, asking that a question be explained,
    calling a floor's managers' meeting, ending an open one, setting its schedule, answering a seat's waiting tool calls, marking a program's milestone, requesting a turn's review, naming or deleting a floor, restoring a closed room, asking for the result now):
    no admin policy row gates them, and the security middleware lets a signed-in non-admin account through to the
    route (here a stand-in answering 200 at the same paths; the room package's handler then acts on the caller's own
    room only, 404 for another account's)."""
    from fastapi import APIRouter

    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    routes = [("PUT", "/api/gateway/office/rooms/{room}/look"), ("POST", "/api/gateway/office/rooms/{room}/waiting/{message_id}/explain"),
              ("POST", "/api/gateway/office/floors/{floor}/meetings"), ("PUT", "/api/gateway/office/floors/{floor}/meeting-schedule"),
              ("POST", "/api/gateway/office/floors/{floor}/meetings/{meeting}/end"),
              ("POST", "/api/gateway/office/rooms/{room}/seats/{seat}/calls/answer"),
              ("POST", "/api/gateway/office/programs/{program}/milestones"),
              ("POST", "/api/gateway/office/rooms/{room}/seats/{seat}/turns/{n}/review"),
              ("PUT", "/api/gateway/office/floors/{floor}"), ("DELETE", "/api/gateway/office/floors/{floor}"),
              ("POST", "/api/gateway/office/rooms/{room}/restore"), ("POST", "/api/gateway/office/rooms/{room}/result/now")]
    for method, path in routes:
        assert (method, path) in USER_LEVEL_WRITES
        assert gateway_route_authorization_requirement(_concrete(path), method) is None, (method, path)
    stand_in = APIRouter()
    stand_in.add_api_route("/gateway/office/rooms/{room}/look", lambda room: {"ok": True}, methods=["PUT"])
    stand_in.add_api_route("/gateway/office/rooms/{room}/waiting/{message_id}/explain", lambda room, message_id: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/floors/{floor}/meetings", lambda floor: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/floors/{floor}/meetings/{meeting}/end", lambda floor, meeting: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/floors/{floor}/meeting-schedule", lambda floor: {"ok": True}, methods=["PUT"])
    stand_in.add_api_route("/gateway/office/rooms/{room}/seats/{seat}/calls/answer", lambda room, seat: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/programs/{program}/milestones", lambda program: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/rooms/{room}/seats/{seat}/turns/{n}/review", lambda room, seat, n: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/floors/{floor}", lambda floor: {"ok": True}, methods=["PUT", "DELETE"])
    stand_in.add_api_route("/gateway/office/rooms/{room}/restore", lambda room: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/rooms/{room}/result/now", lambda room: {"ok": True}, methods=["POST"])
    with _client(tmp_path, monkeypatch) as client:
        client.app.include_router(stand_in, prefix="/api")
        headers = _non_admin_bearer(client)
        for method, path in routes:
            r = client.request(method, _concrete(path), headers=headers, json={})
            assert r.status_code == 200, (method, path, r.status_code, r.text)
        for method, path in routes:  # without a credential: refused by the middleware, as every write is
            assert client.request(method, _concrete(path), json={}).status_code == 401


def test_a_signed_in_person_passes_authorization_for_the_rooms_reading_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`PUT /office/rooms/{room}/reading` (room package web-reading.md section 2; its row asked of the gateway in
    section 4, ask 2): the person grants or withdraws the sites the CALLER's own room may read. No admin policy row
    gates it, and the security middleware lets a signed-in non-admin account through to the route (a stand-in
    answering 200 at the same path; the room package's handler then acts on the caller's own room only, 404 for
    another account's); without a credential the middleware refuses it, as every write."""
    from fastapi import APIRouter

    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    method, path = "PUT", "/api/gateway/office/rooms/{room}/reading"
    assert (method, path) in USER_LEVEL_WRITES
    assert gateway_route_authorization_requirement(_concrete(path), method) is None
    stand_in = APIRouter()
    stand_in.add_api_route("/gateway/office/rooms/{room}/reading", lambda room: {"ok": True}, methods=["PUT"])
    with _client(tmp_path, monkeypatch) as client:
        client.app.include_router(stand_in, prefix="/api")
        headers = _non_admin_bearer(client)
        r = client.request(method, _concrete(path), headers=headers, json={"sites": ["example.org"]})
        assert r.status_code == 200, (r.status_code, r.text)
        assert client.request(method, _concrete(path), json={"sites": ["example.org"]}).status_code == 401


def test_a_signed_in_person_passes_authorization_for_reading_the_rooms_pages_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`POST /office/rooms/{room}/reading/again` (room package web-reading.md section 8, the row named the gateway's
    there): the person has every granted page the CALLER's own room has kept read again by the office's own pass. No
    admin policy row gates it; a signed-in non-admin account reaches the route (a stand-in answering 200 at the same
    path; the room package's handler then acts on the caller's own room only, 404 for another account's); without a
    credential the middleware refuses it, as every write."""
    from fastapi import APIRouter

    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    method, path = "POST", "/api/gateway/office/rooms/{room}/reading/again"
    assert (method, path) in USER_LEVEL_WRITES
    assert gateway_route_authorization_requirement(_concrete(path), method) is None
    stand_in = APIRouter()
    stand_in.add_api_route("/gateway/office/rooms/{room}/reading/again", lambda room: {"ok": True}, methods=["POST"])
    with _client(tmp_path, monkeypatch) as client:
        client.app.include_router(stand_in, prefix="/api")
        headers = _non_admin_bearer(client)
        r = client.request(method, _concrete(path), headers=headers, json={})
        assert r.status_code == 200, (r.status_code, r.text)
        assert client.request(method, _concrete(path), json={}).status_code == 401


def test_a_signed_in_person_passes_authorization_for_the_consulting_stay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The consulting stay's three acts (abstractoffice `1e8e114`, collaboration-between-rooms.md 6d): the person
    proposes a stay on a program of the CALLER's own office, starts an agreed one and ends an open one. No admin policy
    row gates them; a signed-in non-admin account reaches each route (a stand-in answering 200 at the same paths; the
    room package's handlers then act on the caller's own office only, 404 for an unknown program); without a credential
    the middleware refuses them, as every write."""
    from fastapi import APIRouter

    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    routes = [("POST", "/api/gateway/office/programs/{program}/stays"),
              ("POST", "/api/gateway/office/programs/{program}/stays/{stay}/start"),
              ("POST", "/api/gateway/office/programs/{program}/stays/{stay}/end")]
    for method, path in routes:
        assert (method, path) in USER_LEVEL_WRITES
        assert gateway_route_authorization_requirement(_concrete(path), method) is None, (method, path)
    stand_in = APIRouter()
    stand_in.add_api_route("/gateway/office/programs/{program}/stays", lambda program: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/programs/{program}/stays/{stay}/start", lambda program, stay: {"ok": True}, methods=["POST"])
    stand_in.add_api_route("/gateway/office/programs/{program}/stays/{stay}/end", lambda program, stay: {"ok": True}, methods=["POST"])
    with _client(tmp_path, monkeypatch) as client:
        client.app.include_router(stand_in, prefix="/api")
        headers = _non_admin_bearer(client)
        for method, path in routes:
            r = client.request(method, _concrete(path), headers=headers, json={})
            assert r.status_code == 200, (method, path, r.status_code, r.text)
        for method, path in routes:  # without a credential: refused by the middleware, as every write is
            assert client.request(method, _concrete(path), json={}).status_code == 401


OFFICE_PREFIX = "/api/gateway/office"  # where abstractoffice_seam.office_router mounts the office's router and write_router


def _office_write_routes_served(module: Any) -> set[tuple[str, str]]:
    """Every write (method, full path) the office's two routers serve once the seam mounts them: the room package's
    own (`ROOM_WRITE_ROUTES`) and the programs seat's, included into `write_router`; read from the router objects."""
    out: set[tuple[str, str]] = set()
    for router in (module.router, module.write_router):
        for route in router.routes:
            for method in (getattr(route, "methods", None) or ()):
                if method in {"POST", "PUT", "PATCH", "DELETE"}:
                    out.add((method, OFFICE_PREFIX + route.path))
    return out


@pytest.mark.office_installed
def test_every_office_write_route_has_an_authorization_decision_without_anyone_naming_it() -> None:
    """The office's write routes are mounted only where `abstractoffice.gateway` imports, so the live-table walk above
    does not see them in this suite's conditions (found 2026-12-16: a route added with no row stayed green until a
    test named it). This walk reads the office's OWN tables from the installed package: `ROOM_WRITE_ROUTES`
    (abstractoffice gateway.py) and what its routers serve. Forward: every write there has a decision, a
    USER_LEVEL_WRITES row or an admin policy row; the missing ones are named. Reverse: every USER_LEVEL_WRITES row
    under the office prefix is a route the office still serves; the stale ones are named."""
    module = pytest.importorskip("abstractoffice.gateway", reason="the room package is not importable here")
    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    declared = {(method, OFFICE_PREFIX + path) for method, path in module.ROOM_WRITE_ROUTES}
    served = _office_write_routes_served(module)
    assert declared and served, "the office declares and serves write routes"
    undecided = sorted(
        (method, path) for method, path in declared | served
        if (method, path) not in USER_LEVEL_WRITES and gateway_route_authorization_requirement(_concrete(path), method) is None
    )
    assert undecided == [], (
        "office write route(s) with no authorization decision: add a USER_LEVEL_WRITES row with the reason it is a "
        f"person-level write of the caller's own office, or a GATEWAY_ROUTE_POLICIES row (admin): {undecided}"
    )
    stale = sorted((method, path) for method, path in USER_LEVEL_WRITES
                   if path.startswith(OFFICE_PREFIX + "/") and (method, path) not in served)
    assert stale == [], f"USER_LEVEL_WRITES row(s) under {OFFICE_PREFIX}/ for route(s) the office no longer serves: {stale}"
