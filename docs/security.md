# AbstractGateway — Security guide

AbstractGateway secures the **gateway API surface** (`/api/gateway/*`) using an ASGI middleware:
`GatewaySecurityMiddleware` in `src/abstractgateway/security/gateway_security.py`.

Notes:
- `/api/health` is intentionally not protected.
- `/api/triage/action/*` uses signed action tokens and is not under `/api/gateway` (see `src/abstractgateway/routes/triage.py`).
- Vulnerability reporting policy: see [../SECURITY.md](../SECURITY.md).

## Default behavior

Security is on by default for `/api/gateway/*`:

- A plain `abstractgateway serve` with no auth posture in its environment binds
  `127.0.0.1` (or the stored network mode), turns **user accounts** on and
  creates the admin account `default/admin`
  ([first-run.md](./first-run.md)).
- Choosing `lan` or `internet` with the [network setting](#network-exposure)
  keeps user accounts on.
- An explicit non-loopback `--host` with neither user accounts nor a token
  refuses to start, and so does a weak shared token on a non-loopback bind.

Evidence: startup self-checks in `src/abstractgateway/cli.py`,
`src/abstractgateway/first_run.py`.

Explicit browser-console/browser-app setup:

```bash
export ABSTRACTGATEWAY_USER_AUTH=1
export ABSTRACTGATEWAY_DATA_DIR="$PWD/runtime/gateway"
abstractgateway serve --host 127.0.0.1 --port 8080

# Use this with Gateway user admin.
cat "$ABSTRACTGATEWAY_DATA_DIR/auth/bootstrap-admin-token"
```

API clients can send a Gateway user token:

```text
Authorization: Bearer <token>
```

### Tenant and user isolation

In token mode, `ABSTRACTGATEWAY_AUTH_TOKEN` is a gateway-level control-plane
token and maps to the `local-admin` principal. Treat that token as
full authority for the Gateway instance.

Hosted user-auth mode is enabled with `ABSTRACTGATEWAY_USER_AUTH=1` or
`ABSTRACTGATEWAY_AUTH_MODE=users`. In that mode, Gateway bearer tokens resolve
to concrete principals with `tenant_id`, `user_id`, roles/scopes, and a token
fingerprint. `GET /api/gateway/me` returns the resolved principal and routing
mode. The presence of an `auth/users.json` registry file is readiness state; it
does not silently enable hosted user auth unless `ABSTRACTGATEWAY_USER_AUTH_AUTO=1`
is set for compatibility. Admin principals can manage users through:

- `GET /api/gateway/admin/users?kind=human|entity|all` (default `all`)
- `POST /api/gateway/admin/users`
- `GET /api/gateway/admin/users/{user_id}?tenant_id=...`
- `PATCH /api/gateway/admin/users/{user_id}?tenant_id=...` (`enabled` is the Active switch:
  false = signed out and unable to sign in; an admin cannot deactivate their own account,
  `409 cannot_deactivate_self`, nor the last active admin, `409 last_admin`; `email` is the
  user's email address)
- `DELETE /api/gateway/admin/users/{user_id}?tenant_id=...`
- `GET /api/gateway/admin/runtime-reservations`
- `POST /api/gateway/admin/runtime-reservations/{runtime_id}/transfer`
- `POST /api/gateway/admin/runtime-reservations/{runtime_id}/purge`

Every user row carries a first-class `principal_kind` field (`"human"` or
`"entity"`); clients must read it (or the `kind` filter) instead of
re-deriving kind from the `roles` convention. Census asymmetry is deliberate:
`GET /api/gateway/entities` is the ENTITY census (homes on disk), while
`?kind=entity` here is the entity-PRINCIPAL census — homes created before
principal minting have no user row, so the two lists can legitimately differ
and neither may be derived from the other.

Entity principals (minted at entity creation) are shaped by the entities
lane, not the users lane: `PATCH` refuses `token`/`rotate_token`/`roles`/
`runtime_id` and `DELETE` refuses outright (HTTP 403 naming the lane). A
rotation would mint a live entity bearer that by design must not exist, and
a delete would remove the name-collision guard protecting the entity's
identity. `enabled` (the door-side disable), `email`, and `scopes` stay
editable. The guard lives in `GatewayUserRegistry` itself, so the config CLI
refuses the same writes.

Gateway stores user token hashes in `<ABSTRACTGATEWAY_DATA_DIR>/auth/users.json`
by default. Generated or rotated bearer tokens are returned once from the admin
create/update response and are never stored in plaintext.

Browser apps should exchange user bearer tokens for Gateway browser sessions
instead of storing bearer tokens. `POST /api/gateway/session/login` accepts a
Gateway user id and user token, validates them against the registry, and sets an
opaque signed session id plus a CSRF token as cookies. The JSON response body
does not expose those values. Gateway stores session records in
`<ABSTRACTGATEWAY_DATA_DIR>/auth/sessions.json` by default.
The session cookie is HTTP-only; the CSRF cookie is readable by the hosting app
so it can send the CSRF header. Both cookies use path `/` and `SameSite=Lax`.
Plain HTTP local-dev responses do not set `Secure`; HTTPS responses, including
requests forwarded with `X-Forwarded-Proto: https`, do set `Secure`.
Non-remembered sessions omit `Max-Age`; remembered sessions include one.
Session-authenticated mutating requests must send:

```text
X-AbstractGateway-Session: <session id>
X-AbstractGateway-CSRF: <csrf token>
```

`POST /api/gateway/session/logout` revokes the session. Disabling, deleting, or
rotating the Gateway user invalidates existing browser sessions for that user.

**Who can sign in depends on whether user accounts are on.** With user
accounts on, every registry account (admin or not) can sign in, and each one
works in its own runtime (below). With user accounts off the gateway runs one
runtime, the operator's, so every signed-in person would share the operator's
runtime, capability defaults, endpoint profiles and workflows. In that mode
only accounts with the `admin` role can hold a browser session:

- `POST /api/gateway/session/login` answers `401` for a non-admin account, with
  `reason_code: "user_accounts_off_admin_only"` and a message naming the two
  ways out: the gateway operator turns user accounts on, or the person signs
  in with an admin account.
- A session that already exists for a non-admin account (for example one
  created while user accounts were on) is refused and removed at its next
  use. Every session path applies the same rule (`principal_barred_from_shared_runtime`
  in `security/sessions.py`), including the browser-app sign-in handover.
- `POST /api/gateway/admin/users` answers `409` (same `reason_code`) instead of
  creating a non-admin account that could never sign in, and
  `PATCH /api/gateway/admin/users/{user_id}` refuses to remove the `admin` role
  from an admin account in this mode.

Admin accounts sign in in both modes. The rule reads the same setting the
service routing reads, so the two cannot disagree.

**The last admin account is protected.** `DELETE /api/gateway/admin/users/{user_id}`,
and a `PATCH` that disables it or removes its `admin` role, answer `409` with
`reason_code: "last_admin"` when the target is the only enabled admin account
left (entity principals never count). Create or enable another admin first.

When user auth is active, the Gateway service composition root routes each
principal to an isolated service/data plane under:

```text
<ABSTRACTGATEWAY_DATA_DIR>/users/<tenant_id>/<runtime_id>/runtime
<ABSTRACTGATEWAY_DATA_DIR>/users/<tenant_id>/<runtime_id>/flows
```

Gateway rejects duplicate `runtime_id` values within the same tenant during
user creation and update. This keeps the default multi-user invariant at
`1 user = 1 runtime`. Deleting a user removes the credential but reserves the
retained runtime id for that principal, so another same-tenant user cannot be
assigned to retained data by accident. Reusing the same runtime id in a
different tenant remains valid.

Admins can intentionally resolve retained runtime reservations through
admin-only lifecycle routes. Transfer assigns a retained runtime to an existing
same-tenant user and reserves that user's previous runtime id. Purge requires an
exact `confirm_runtime_id`, deletes the retained runtime root under
`<ABSTRACTGATEWAY_DATA_DIR>/users/<tenant_id>/<runtime_id>/`, then releases the
runtime id for reuse. Regular users cannot list, transfer, or purge retained
runtime reservations.

Clients must not send authoritative `user_id`, `tenant_id`, `runtime_id`, or
workspace-root values. Runtime fields such as `actor_id` and `session_id`, and
references such as `run_id`, `artifact_id`, and memory `owner_id`, remain
correlation and lookup fields; they do not authorize access by themselves.

In hosted multi-user mode, the request path resolves a principal and routes it
to its own service. Gateway also applies a central
route-family authorization table for operator/admin surfaces. Admin-only route
families include user management, audit, process control, backlog/triage/report
operations, the deprecated `/email/*` aliases (the calling admin's own mailbox),
the per-user email switch, model residency mutations
(`POST /models/load|unload|lock|unlock|download`), session-wide prompt-cache
clearing (`POST /sessions/{session_id}/prompt_cache/clear_all`), server
workspace file helpers, server-workspace artifact import/export, and global
prompt-cache/bloc mutation routes. Host and residency reads —
`GET /models/loaded`, `GET /models/context_estimate`, `GET /host/state`,
`GET /host/metrics/*`, and `GET /sessions/prompt_cache` — are visibility every
authenticated client needs and serve any authenticated principal; anonymous
requests remain rejected. Regular users remain able to use
their own runtime data plane for run, ledger, artifact upload, discovery, and
runtime-scoped Core capability-default routes.

The route table is intentionally conservative around server filesystem access:
browser-local files should use `/api/gateway/attachments/upload`; server
workspace reads/imports/exports require an admin principal until a stronger
per-user workspace grant model exists. The one user-level exception is a run's
own folder: the person who started a run can list and preview that run's
workspace (`GET /runs/{run_id}/workspace`, `/files`, `/content`), confined to
it and with the built-in deny list applied
([api.md](./api.md#a-runs-workspace-folder-browse-and-preview)).

Capability discovery follows the same policy. Regular users can still discover
ordinary run, ledger, artifact, upload, provider/model catalog, KG, and
runtime-scoped defaults surfaces, but admin-only workspace artifact
import/export and provider prompt-cache controls are advertised as unavailable
with machine-readable `admin_required` metadata. Session-level prompt-cache
keys remain available for users; the private hash includes the current
principal scope, so two users using the same session id/provider/model tuple do
not collide in a shared provider control plane.

Hosted provider secrets are supported through Gateway provider connections.
Connections are stored under the relevant Gateway data plane, expose only
non-secret metadata and a virtual provider id such as `endpoint:office-vllm`,
and inject the raw key only into the transient Runtime provider call. Normal
users can manage their own private user-scoped connections. Admin-configured
gateway connections are shared by default with all authenticated human and entity
principals; historical root profiles marked `scope: user` are included. Sharing
permits use through the gateway, while configuration/deletion stays admin-only
and raw provider keys stay server-side. Disabled providers remain unavailable.
Per-principal provider access restrictions are not part of this release.
The current capability-default cascade uses execution-host
Core defaults, then the Gateway/root Core config baseline, then the user's
runtime Core config override under that user's Gateway data plane. A stronger encrypted vault, audit model, and
bridge/delegated-tool propagation policy remain future hardening work.

### Who sees which account

An admin sees every user and every entity (`GET /api/gateway/admin/accounts`,
admin-only: other accounts get 403). Anyone else sees only their own account
and the entities they created (`GET /api/gateway/me/accounts`, and
`GET /api/gateway/me/accounts/{id}/activity` for their own activity or an own
entity's). The console's Accounts page follows the same rule.

- `POST /entities` records the creator (`created_by: {tenant_id, user_id}`) in
  the new entity's manifest. Entities created before this field existed have
  no creator and are visible to admins only; no creator is guessed and no
  manifest is rewritten.
- Every entity route checks visibility first. An entity you may not see
  answers exactly like a missing one (404, same message), so names cannot be
  probed.
- Entity names belong to the whole gateway: creating an entity under a name
  another account already holds (an entity in any runtime, or a user account)
  answers 409 "That name is taken".
- Seeing an entity is not the same as configuring it: its creator configures
  it ([below](#who-configures-an-entity)); its lifecycle acts stay an admin's,
  and only an admin rotates a user's token.
- A gateway without user accounts is one shared world: every entity is visible.

### Roles: admin and member

An account has one of two roles: **admin** (manages the gateway) or
**member**. A member is a human account (role `user` on the wire) or an entity
account (an AI member, created by a human account). There is no viewer,
read-only or third role: `POST /admin/users` and `PATCH /admin/users/{id}`
refuse any other role with `400 unknown_role` ("'readonly' is not a role: an
account is an admin or a member (roles "admin" and "user").").

### Who configures an entity

The entity's **creator** configures it, within what the admin authorised; an
admin always can (operator ruling 2026-10-08). Nobody else: another member
gets 403 "Only an admin or <entity>'s creator can …" (or 404 when they can't
see it at all), and the entity itself never changes its own settings.

| Setting | Route | Creator's bound |
|---|---|---|
| Mind (model) | `PUT /entities/{name}/substrate` | a model the gateway offers for that provider (the list `GET /discovery/providers/{provider}/models` shows a member); **Gateway default** always |
| Thinking settings | `PUT /entities/{name}/cognition-profile` | each capability it changes: a model the gateway offers for that provider; **the same as the mind** always; memory settings within their ranges |
| Voice | `PUT /entities/{name}/voice` | a voice (and speech model) the gateway offers (`GET /voice/voices`); the gateway default voice always |
| Tools per phase | `PUT /entities/{name}/tool-policy` | the tier-1 and workspace tools; a tier-2 tool (`execute_command`) is given only by an admin (keeping or removing it is fine) |
| Instructions | `PUT /entities/{name}/prompt` | — |
| Skills | `PUT /entities/{name}/skills` | the shelf's skills (as at creation) |
| Workspaces | `PUT /workspace/policy/{entity}` | within the admin's eligible workspaces and caps |
| Preferences | `PUT /accounts/{entity}/preferences` | the declared keys |
| Archive, unarchive, Active | `POST /me/accounts/{id}/archive\|unarchive`, `PUT /me/accounts/{id}/active` | — |

A creator outside the bound gets `403` with `reason_code` `not_offered` or
`admin_only_tool` and a sentence that names what is offered ("llama-x isn't a
lmstudio model this gateway offers. Offered: qwen3-4b, qwen3-30b.").

An admin always can, wherever the entity lives: on a gateway with user
accounts a member's entity lives in that member's runtime, and an admin's
request on `/entities/{name}/…` (and Accounts' Active, Archive, Unarchive) is
served by the runtime that holds it, so the console's Manage works on every
entity the admin's Accounts page lists.

These stay an admin's: sleep and wake (`state`), personal time (`loop/*`,
`personal-grant`), the work order and tasks, memory review (`candidates`), the
memory index rebuild (`reembed`), maintenance windows, the capability map and
host-folder mounts (`workspace/mounts`).

The settings routes are one row of the route table (required role
`admin_or_creator`); the entity routers decide it once for every such route,
so no route can forget the check. `GET /entities/{name}/access` answers
`{can_configure, as: "admin"|"creator"|null, reason, admin_only_tools,
admin_only}` so clients enable their controls from the gateway's answer.
Every decision is on the request's audit line (`entity_settings: {entity,
setting, actor, as, outcome}`), and the entity's own history records who
changed a setting and as whom (`by`, `as` on `substrate_changed`,
`voice_changed`, `tool_policy_changed`, `prompt_overlay_changed`,
`skills_selection_changed`).

An entity has no token to rotate (its credential is discarded when it is
created) and cannot be deleted (its name is kept for life); an admin or its
creator suspends or archives it instead. Details: [api.md](./api.md#who-sees-which-account).

### Sealed secrets: one key file per data folder

Every secret the gateway keeps encrypted — each mailbox's password or OAuth
tokens, the bring-your-own OAuth clients, MCP header values and the named API
keys kept for owner reveal — is sealed with AES-256-GCM under ONE key per data
folder:

    <data dir>/secrets/               0700
    <data dir>/secrets/sealing.key    0600, 32 random bytes (base64), made on first use

The gateway never uses an OS keychain (since 0.14.0): the same file, the same
code and the same guarantees on macOS, Linux and Windows. Each sealed file is
bound to its place in the data folder, so a sealed file copied into another
store does not open, and a data folder restored elsewhere *with* its
`secrets/` keeps working.

What the key file protects, plainly:

- It protects copies of the data folder taken **without** `secrets/sealing.key`:
  a synced or shared sub-folder, a file-reading tool, a log or a support bundle
  that captured one sealed file. Such a copy reveals nothing.
- It does **not** protect against code running as the gateway's OS user: that
  code can read the key file, exactly as it could read the same user's keychain
  items before 0.14.0. It does not protect a copy of the *whole* data folder
  either (the key travels with it). Protect the data folder like a password.
- **Backups must include `secrets/`**, or the sealed secrets in them cannot be
  opened (mailboxes must then be connected again and keys re-made). There is no
  `abstractgateway backup` command yet: copy the whole data folder, `secrets/`
  included, while the gateway is stopped or idle, and store that backup as
  carefully as the folder itself.
- **Windows:** the 0600 / 0700 modes are best effort (Python maps them to the
  read-only flag), so `secrets/` and the key also get an owner-only ACL
  (`icacls`, AbstractCore 2.26); when that cannot be applied, the data folder's
  NTFS permissions (your user only, the default under your profile) are what
  protect the key file there.

Secrets sealed by gateway 0.13 or older with the key in the macOS keychain are
**never opened** — no keychain call, no password prompt: each such mailbox shows
"The mailbox credentials were sealed with the old macOS keychain key; connect
the mailbox again — the new key lives in the data folder." (`mailbox.state`
`needs_reconnect`), the other stores read as empty (the old file is kept as
`secret.keychain-old.enc`, never read) and their cards say to enter the values
again (`needs_reconnect` on each MCP server row whose header values were lost and
on each OAuth sign-in provider not entered again), and the audit log has one
`…secret_key_migrated_to_file` line per store. The old keychain items stay in
the login keychain until you delete them ([email.md](email.md#upgrading-from-013-the-keychain-key)).

### Per-user email

Each user's mailbox ([email.md](email.md)) lives in that user's own data plane,
resolved from the authenticated principal on every route; no path or body id
selects another user's account, and entities have none.

- **Credentials** (password or OAuth tokens) are sealed with AES-256-GCM
  (`<plane>/email/account/email/secret.enc`, 0600 in a 0700 folder) under the
  data folder's sealing key (see [Sealed secrets](#sealed-secrets-one-key-file-per-data-folder)).
  They are used in memory at the moment of a connection and never enter run
  variables, ledgers, events, logs, the audit log or API responses.
- **TLS** is verified on every IMAP, SMTP and OAuth connection (certificate
  chain and host name); there is no plaintext mode. A private CA file is an
  administrator setting.
- **OAuth endpoints** come from the provider preset for Google and Microsoft;
  endpoint and scope overrides are refused (`403 email_oauth_override_refused`),
  for administrators too. Only an administrator may use `provider: "custom"`,
  which brings its own client. The gateway's and the built-in OAuth client are
  sent only to their provider's own endpoints.
- **Turned off by an administrator** means no connection at all: the user's
  Connect, Test and OAuth sign-in are refused before any connection.
- **Administrators** can turn email on or off per user and see its state,
  address and last error — never messages, recipient policies or credentials.
- **Sending** always passes the user's recipient policy (allowlist or denylist)
  and send limits; an agent's send to anyone but the user waits for approval.
- **Inbound mail** is untrusted data: it reaches a model inside a fixed frame and
  cannot change a run's recipients or tools. The mailbox is only read.
- **Availability** is the administrator's: `email`, `email_agent_tools` (off by default) and
  `email_recovery` are gateway-wide defaults with per-user overrides; agents get email tools only
  when available, connected and switched on by the user — checked when toolsets are built and
  again on every tool call (the runtime's own send actions only need the account).
- **Recovery by email** trusts the mailbox: whoever controls a user's mailbox can sign in as that
  user. It is on by default for users with email; administrators can turn it off gateway-wide
  (`email_recovery`).
- **Recovery codes** are single use, expire after 10 minutes, are stored as
  keyed hashes, are rate-limited per account and client address, and the request
  answer never reveals whether an account exists or has email. Issue and use are
  audited without the code.
- **Audit**: typed events (`email.connected`, `email.tested`, `email.disconnected`,
  `email.capability_changed`, `email.cursor_reset`, `email.message_unprocessable`,
  `email.notification_sent|failed`, `email.recovery_code_issued|used|refused`)
  in `<data_dir>/audit_log.jsonl`.

A user-supplied IMAP/SMTP host is a connection the gateway makes on that
user's behalf; deployments that must restrict outbound destinations should do
so at the network layer.

### Workflow registry ownership

Writing a workflow registry requires owning it. Under hosted user auth the
`/api/gateway/bundles` routes resolve to the calling principal's own bundle
directory, which that user may change freely. The gateway's own directory is
the shared set every user can see and run, so changing it requires an admin
principal.

One check covers every route that writes a registry — `POST /bundles/upload`,
`POST /bundles/reload`,
`POST /bundles/{bundle_id}/deprecate`, `POST /bundles/{bundle_id}/undeprecate`
and `POST /visualflows/{flow_id}/publish` — so a shared workflow cannot be
replaced through one route while another is restricted. The check runs before
the route looks the bundle up, so a non-admin gets `403` for a bundle that
does not exist as well. Since a non-admin account cannot be signed in while user accounts are off
(above), this check is the second, independent line of defence. `POST /visualflows/{flow_id}/publish` accepts a caller-supplied
`bundle_id`, `bundle_version` and `overwrite`, and installs into the same
registry as `upload`; it is gated on the same rule. Non-admin requests against
the shared registry return `403`. Read routes are unchanged.

Workflows are archived, never deleted: `DELETE /bundles/{bundle_id}` answers
`410` for everyone. `POST /bundles/{bundle_id}/archive` and `/unarchive`
(optional body `{"bundle_version": "..."}`) hide a bundle from lists and refuse
its new runs while the file and every past run stay; an admin archives shared
bundles, a user their own, and bundles that ship with the gateway (including
`basic-agent`) answer `409`. `PATCH /bundles/{bundle_id}` `{"description"}`
follows the same rule (the owner, an admin for shared bundles, `409` for
shipped ones) and is audited as `workflow.description`.

### Workflow availability

`PUT /api/gateway/admin/workflows/{bundle_id}/availability` with
`{"available": false}` (admin only; `403` otherwise) hides a shared workflow
from non-admins. One rule applies everywhere: `GET /bundles` (the list every
app picker reads), `GET /bundles/{bundle_id}`, its flows and download, run start,
scheduling and automation creation (`403` with "This workflow isn't available to
users on this gateway. Ask an admin."). An app's default workflow keeps running
for everyone. The setting is stored in
`<data_dir>/config/workflow_availability.json`; archives in
`<data_dir>/config/workflow_archive.json` (shared bundles) and
`<data_dir>/users/<tenant>/<user>/config/workflow_archive.json` (a user's own).

### Shared workflow catalog

Do not share workflows by pointing multiple users at another user's private
bundle directory. Private `/api/gateway/bundles` routes stay scoped to the
current principal's runtime. Shared/default workflows belong in the Gateway
workflow catalog:

- catalog versions are immutable by `scope + tenant + bundle_id +
  bundle_version + sha256`;
- admins move explicit default pointers instead of overwriting existing
  versions;
- catalog ACLs are checked at run start against the authenticated principal's
  tenant, roles, and user id;
- catalog runs execute in the requesting user's runtime by default;
- catalog run policy is Gateway-issued and HMAC-signed before it is handed to
  Runtime state; client-supplied `_runtime.workflow_policy` values are stripped;
- private bundle inspection routes reject catalog-internal bundle ids, so
  catalog flow/schema inspection remains ACL-aware;
- deprecate/block/tombstone changes block new starts without deleting stored
  bundle bytes.

Catalog mutation routes are admin-only under
`/api/gateway/admin/workflow-catalog/*`. User-visible catalog discovery is
available at `GET /api/gateway/workflow-catalog`.

## Sign-in: passwords, tokens and the first-run window

Since 0.19.0 an account signs in with its **account id and a password** or with its
**gateway token**; both open the same browser session (`POST /api/gateway/session/login`
with `{user_id, password}` or `{user_id, token}`, exactly one of the two). Tokens stay
for apps, scripts and the OpenAI-compatible API (`/v1` takes named API keys).

**Password storage.** The hash is on the account's registry record
(`<data dir>/auth/users.json`, `password_hash`): `hashlib.scrypt` (N=2^16, r=8, p=1,
16-byte salt, 32-byte key) in the self-describing form `scrypt$N$r$p$salt$key`, compared in
constant time. No password is ever written, logged or returned. The strength rule: at least
10 characters with at least 5 different ones, not built around the account name, not a
well-known password.

**Attempt limits** (process-local; a restart clears them, like the token lockout below;
every counter decays: refusals older than 15 minutes stop counting; an IPv6 address counts
as its /64). Ten refused passwords from one address in 15 minutes lock that address for 15
minutes. Five refused passwords in a row for one account FROM ONE ADDRESS lock that (account,
address) pair for 30 seconds, doubling up to 15 minutes. Every 20 refused passwords for one
account from all addresses within 15 minutes lock the account for 15 minutes, doubling at each
further lock up to 24 hours (back to 15 minutes after a quiet 30 minutes past the last lock);
an address that signed this account in during the last 30 days is not held by that lock, so a
distributed guesser cannot lock the owner out. Counters are kept per hashed account name and
never dropped while locked, so a flood of made-up names cannot reset them. Residual: the
"signed in before" exemption is per address, so callers sharing the owner's address (a shared
NAT, the same IPv6 /64) share it too and fall back to the per-address limits (never for a
loopback address, which every caller behind a header-less proxy has).
A lock answers 429 `too_many_attempts` with `retry_after_s`, even for the right password; the
account's TOKEN still signs in, so a guesser cannot lock automation out. Residual: with proxy
trust on (or behind a proxy that passes the header through), the address is the left-most
`X-Forwarded-For` entry, which a client can vary; the per-account limit still holds. Every refusal is the same sentence (`password_refused`:
"That account and password don't match.") whether the account is unknown, has no password,
is deactivated or the password is wrong, and an unknown account costs the same scrypt time.

**Sessions follow credentials.** A browser session is bound to the account's credentials
(token hash, and the password hash once one is set), and setting, changing or removing a
password also deletes the account's other sessions at once (so none can revive when a
credential returns to an earlier value). `PUT /me/password` and an admin's `PUT /admin/accounts/{id}/password`
give the browser that made the change a fresh session.

**Who sets passwords.** Anyone signed in sets their own (`PUT /me/password`, current password
required once one exists, under the attempt limits). Admins set or remove anyone's
(`PUT|DELETE /admin/accounts/{id}/password`) and may give one at creation
(`POST /admin/users` `password`). Entities never have a password. The last-admin rule is
unchanged.

**Where tokens come from (automation).** `POST /api/gateway/admin/users` answers the new
account's token once; an admin rotates another account's token with
`PATCH /api/gateway/admin/users/{id}` `{"rotate_token": true}` (answered once); anyone rotates
their own with `POST /api/gateway/me/token/rotate`. The bootstrap admin's token is in
`<data dir>/auth/bootstrap-admin-token` (0600).

### The first-run window (an unclaimed gateway)

A fresh data folder (the bootstrap admin was just created, with a generated token, on an
empty registry) is **unclaimed** until an admin signs in or the admin gets a password. While
unclaimed, `GET /api/gateway/session/onboarding` (public) answers `unclaimed: true` and
`POST /api/gateway/session/onboarding` sets the admin password and signs the browser in.
That window is the risk, and it is fenced:

- **browser only**: the POST needs an `Origin` header, and the security middleware has
  already refused any Origin the gateway does not accept;
- **the setup code** (six words from a list of 273, about 48 bits, stored in
  `<data dir>/auth/onboarding.json`, 0600) is ALWAYS required. A gateway behind
  `tailscale serve`/Funnel, a container's port mapping, a shared LAN, or a proxy that adds
  no forwarding headers at all (a minimal nginx `proxy_pass`, `tailscale funnel --tcp`,
  `ssh -R`) looks like a local caller to itself, so nothing about a request proves the person
  is at the machine. (A first draft skipped the code for a loopback peer without forwarding
  headers; the adversarial review took the gateway through a header-less proxy.) Someone at
  the machine has the no-code path anyway: the one-time claim link;
- **limits**: 5 refused setup codes per address and 20 across all addresses per 15 minutes
  (then 429 for 15 minutes; the gateway-wide lock never applies to a loopback peer without
  forwarding headers, so strangers cannot lock the machine's own browser out);
- **logged**: a warning log line and the audit line's `onboarding` detail with the client
  address, and `claimed_at / claimed_via / claimed_from` in `onboarding.json`;
- **closes for good** on the first admin sign-in of any kind (password, token, one-time
  link, email code), when the admin gets a password, or when an admin creates an account
  (bearer-token API use alone does not close it; the code still guards it); pending one-time links are deleted
  then. A data folder that was not fresh when 0.19.0 first ran never has the record, so an
  upgrade never opens the window.

The one-time claim link (`abstractgateway claim`) stays the loopback-only path: it is
refused from any non-loopback peer or through a proxy.

## Origin allowlist (browser/origin defense)

If the request includes an `Origin` header, the middleware allows it only when
it matches the allowlist (glob-style patterns, fnmatch). The allowlist is
`http://localhost:*` and `http://127.0.0.1:*`, the pages served at the
addresses the gateway detects (`http://<interface address, Bonjour or Tailscale
name>:<listening port>` and `https://<Tailscale name>`, refreshed every 60 s;
see [configuration.md](./configuration.md#detected-addresses-are-accepted-origins)),
plus the **`allowed_origins` setting** (console: Network → *Reached through another address?*; TUI:
Connection screen; CLI:
`abstractgateway network set --allowed-origins https://gateway.example.com`).
The setting is read per request: a change applies to the next request, no
restart. Each origin is validated (`scheme://host[:port]`, no path, no trailing
slash); `*` and wildcard patterns are accepted only as typed and are flagged.
See [configuration.md](./configuration.md#reverse-proxy-allowed-origins-and-trust-proxy).

One more case is allowed without a list entry: an https page asking its own
address. The Origin is `https://` plus the request's `Host`, and the request
itself arrived over TLS: either native TLS, or `X-Forwarded-Proto: https`
from a proxy on the gateway machine (the only peer whose forwarded headers
are believed). This is `tailscale serve` or a local nginx that keeps the
browser's `Host`. DNS rebinding cannot produce it. The browser writes the
Origin, a rebinding page is plain `http://`, and an `https://` rebinding page
would need a certificate for its own name from the proxy on this machine.

A gateway started with `ABSTRACTGATEWAY_ALLOWED_ORIGINS` in its environment
uses that list instead (a deployment pin): every surface says "This gateway was
started with ABSTRACTGATEWAY_ALLOWED_ORIGINS in its environment" and reports
`overridden_by_env: true`; the saved setting applies once it starts without it.

Evidence: `GatewayAuthPolicy.allowed_origins`, `_effective_allowed_origins()`,
`_origin_allowed()` and `_https_same_origin()` in `src/abstractgateway/security/gateway_security.py`;
`live_reverse_proxy()` in `src/abstractgateway/network_exposure.py`.

Important nuance:
- FastAPI’s CORS middleware in `src/abstractgateway/app.py` is permissive, but **origin enforcement for gateway endpoints is done by this security middleware**.
- In a network exposure mode from the settings store, `serve` adds the
  gateway's own discovered LAN origins (IP literals and `<name>.local`). A
  foreign origin, including a DNS-rebinding name that resolves to your LAN IP,
  is still refused (403) unless it is in `allowed_origins`.

## Network exposure

The network exposure setting ([configuration.md](./configuration.md#network-exposure-localhost--local-network--internet))
chooses `localhost`, `lan` or `internet`. What changes for someone else on
your network:

- **`localhost`** (default for a first run): the gateway listens on
  `127.0.0.1` only. Nobody else can open a connection; every local process of
  every local user still can, which is why user auth stays on.
- **`lan`**: the gateway listens on every IPv4 interface. Anyone on the same
  network (and anyone on a VPN such as Tailscale whose address is listed) can
  reach the sign-in page and the API. The gate is authentication: `lan` is
  refused unless user auth will be on at the next start; unauthenticated
  requests answer 401, failed credentials are locked out per client address
  with a growing wait, and a browser page from a foreign origin is refused
  (403). `lan` and `internet` are also refused when the gateway was started
  with read protection off (`ABSTRACTGATEWAY_PROTECT_READ=0`: unauthenticated
  reads would be answered as the admin). What `lan` does NOT give you:
  - **encryption**: it is plain HTTP. Passwords, bearer tokens and the
    session cookie cross the network in clear; the session cookie is
    `HttpOnly; SameSite=Lax` but not `Secure` over HTTP. Anyone who can sniff
    the network (shared Wi-Fi, a compromised router) can capture and replay a
    session. Use `lan` on networks you trust, or use a TLS proxy / VPN.
  - **a smaller attack surface**: every admin route is reachable to whoever
    holds an admin credential. Give each person their own account, keep the
    admin token off other machines, and prefer non-admin accounts for daily use.
  - **exposure of the browser apps**: apps always listen on `127.0.0.1` and
    are reached through the gateway at `/apps/<app>/`, which requires a
    gateway session for that app on every request (a signed-out page load
    goes to the console, anything else gets 401), relays only the app's own
    cookies (never the console's session or an `Authorization` header), and
    tells the app the browser's real address (`X-Forwarded-For`, written by
    the gateway). The sign-in handover (`/apps/handover/{code}`) only works on
    the host it was minted for. An app version that does not announce it can
    be served this way is never served under `/apps/` and stays reachable
    from the gateway machine only.
  - **engine and app installs for remote admins**: `allow_engine_install`
    defaults to off on a non-loopback bind for callers on other computers.
    Someone at the gateway machine itself can still install (see
    [Callers on this computer](#callers-on-this-computer)). One exception: an
    admin may update a browser app the gateway already installed to a newer
    published version from any computer, unless `allow_engine_install` was
    stored off.
- **`internet`**: the same bind plus an explicit acknowledgement. The gateway
  does **not** terminate TLS and does not configure your router or firewall.
  Put a TLS reverse proxy (Caddy, nginx, Traefik) or a tunnel (Cloudflare
  Tunnel, Tailscale Funnel, ngrok) in front and expose that; add the public
  `https://` origin under *Reverse proxy* (`allowed_origins`), turn on *Trust
  the proxy's client address* (`trust_proxy`) only when your own proxy is in
  front of every request, and rate-limit at the proxy. Forwarding the raw port
  means plain HTTP on the internet: do not.

The mode is applied at the next start and `serve --host/--port` override it;
`GET /api/gateway/network` always says what is configured, what is running,
and why they differ.

## Callers on this computer

Some defaults belong to the person sitting at the gateway computer and not to
the rest of the network: installing engines and apps
([`allow_engine_install`](./configuration.md#allow_engine_install)), opening a
run's folder in the file manager (`open_supported` on
`GET /runs/{run_id}/workspace`), and the `caller_is_this_machine` fact the
workspace routes report. One rule decides them all
(`src/abstractgateway/security/same_machine.py`):

- The caller's address is the socket peer. `serve` runs uvicorn with
  `forwarded_allow_ips` pinned to `127.0.0.1` and `::1` (a
  `FORWARDED_ALLOW_IPS` value in the environment is ignored with a warning),
  so `X-Forwarded-For` is believed only from a peer on this computer.
- The browser apps' servers (the AbstractCode web server and the AbstractUIC
  app server) run on this computer and relay requests with the browser's real
  address in `X-Forwarded-For` (overwritten, never appended) and their marker
  header `X-AbstractFramework-App-Proxy: <app id>`. A browser on another
  computer that opens an app is therefore not local; a browser on this
  computer is.
- The caller is local when that address is loopback or one of this host's own
  interface addresses. A remote computer cannot use this host's own address
  as the source of an established TCP connection.

Fail-safes:

- A request with the app-proxy marker but no `X-Forwarded-For` is never local
  (a proxy that dropped the header would make every browser look local).
- While the gateway trusts a reverse proxy (`trust_proxy`), a request relayed
  by an app server is never local: the reverse proxy hides the browser's
  address. For this rule the saved `trust_proxy` setting decides first; the
  `ABSTRACTGATEWAY_TRUST_PROXY` launch environment counts only when nothing
  is saved.
- A forwarded header (`X-Forwarded-For`, `Forwarded`, `X-Forwarded-Host`,
  `X-Real-IP`) sent by a peer that is not on this computer is never local,
  and neither is a request that carries a proxy header other than
  `X-Forwarded-For` (a proxy this rule cannot read).

Native clients on this computer (the web console, the terminal console, the
Assistant, the tray) call the gateway directly, so their loopback peer
decides.

### Open in Terminal (a person's terminal window)

"Open in Terminal" on the console's Code card opens AbstractCode in a new
terminal window on the gateway's own screen, signed in as the person who
clicked. Any signed-in person may ask, only from a browser on the gateway's
computer, judged by the same strict rule as the local terminal credential
(above). Entities' accounts and accounts that are not active are refused. The
launcher is given the gateway's own loopback address, never anything from the
request; the sign-in helper takes only a token of the shape the gateway mints
and starts the app with its own fixed variable and flag; the token is the
account as it is at each request (disabled, archived: refused; roles: current).
One window opens at a time per person, and a person holds at most three
terminal tokens. Details: [apps.md](./apps.md#signed-in-without-a-token-anywhere-it-could-leak).

### Desktop Assistant sign-in

The Assistant opened from the console or the tray is signed in through a
one-time code the gateway writes into a file only your account can read
(`<data dir>/handover/<random>.json`, mode 0600) and names on the Assistant's
command line (`--gateway-handover-file`); the code itself is never on a command
line or in the environment. The Assistant trades it at
`POST /api/gateway/apps/desktop-handover`, which answers only a direct caller
on this computer (no proxy header and no app-server session header; 403
otherwise), once, within two minutes (410 after). The resulting session is a
remembered session (30 days) of the user who clicked Open. See
[apps.md](./apps.md) and
[architecture.md](./architecture.md#desktop-assistant-hand-over).

### The local terminal credential

`abstractcode` typed in a terminal on the gateway's computer signs in by
itself ([apps.md](./apps.md#typed-in-a-terminal-on-the-gateways-computer)).
It reads one file the gateway keeps per data folder,
`<data dir>/auth/local-terminal.json`:

```json
{"schema": 1, "token": "aglocal_<random>", "url": "http://127.0.0.1:8080",
 "acts_as": {"tenant_id": "default", "user_id": "admin"}}
```

(`src/abstractgateway/local_terminal.py`.)

- **What it is.** A bearer token that acts as the gateway's admin account,
  `default/admin` (the account a new gateway creates), with that account's
  roles as they are at each request. While the account does not exist, is
  disabled or archived when the gateway starts, there is no such credential:
  nothing is registered and the file is not written. An account disabled or
  archived while the gateway runs stops it at the next request.
- **Who can read it.** On Linux and macOS, only the gateway's own OS account:
  the file is mode 0600 in the `auth` folder, mode 0700. On Windows it is in
  the per-user data folder (`%LOCALAPPDATA%\AbstractGateway\auth`), which
  inherits the user profile's permissions: that account, SYSTEM and the
  Administrators group. A custom data folder outside the profile (for example
  under `C:\`) can be readable by the other accounts of that computer: keep
  the data folder in the profile. Anyone who can read the file is the
  gateway's admin on this computer, so treat it like the admin token.
  On Windows the gateway does not yet bind its port exclusively, so on a
  computer shared by several accounts another account might be able to listen
  on the same port while the gateway runs and relay the proof below (not
  tested; macOS and Linux refuse that bind; backlog 1217): on a shared Windows
  computer, prefer a personal sign-in.
- **Only from this computer.** It is accepted only on a request that comes
  straight from a program here (`GatewaySecurityMiddleware._direct_from_this_machine`):
  the socket peer is a loopback address, the request carries none of the
  headers a relaying proxy adds (`Forwarded`, `Via`, `X-Real-IP`,
  `X-Client-IP`, `True-Client-IP`, `X-Forwarded-For/-Host/-Proto/-Port/-Server/-Scheme`,
  `X-Scheme`, `X-Original-Forwarded-For`, Cloudflare's `CF-Connecting-IP`,
  `CF-Ray`, `CF-Visitor`, `CDN-Loop`, the app servers'
  `X-AbstractFramework-App-Proxy`, `Tailscale-User-*`,
  `Tailscale-Headers-Info`, `Tailscale-App-Capabilities`), and its one `Host`
  header is `127.x.x.x`, `[::1]` or `localhost`. The `tailscale serve` the
  gateway runs in front of itself connects from 127.0.0.1, so a peer check
  alone would let a remote person through it; what it relays is refused three
  times over (uvicorn hands the gateway the remote address as the peer, the
  request carries `X-Forwarded-*`, and its `Host` is the `ts.net` name). The
  token presented from anywhere else is an unknown token (401, counted by the
  auth lockout). A forward that adds no header at all (an SSH tunnel, a raw
  TCP proxy) looks like a program on this computer: there, the 0600 file is
  what protects the sign-in.
- **The gateway proves it first.** Before AbstractCode sends the token, the
  gateway answers `POST /api/gateway/local-terminal/proof` `{"nonce"}` with an
  HMAC of the nonce keyed by the token, so a program of another account
  listening on the gateway's port while it is down never receives it (no
  sign-in; the same "straight from this computer" rule, 404 for anything else
  and while there is no such sign-in; no audit line). The proof protects the
  automatic admin sign-in only: a sign-in a person saved in AbstractCode
  without an address (a token or a password session) is sent to this
  computer's gateway address as before, without the proof step.
- **Audit.** A write made with it is logged with
  `principal_source: "loopback-ephemeral:local-terminal"`, so it is told apart
  from the admin's own token (`user-registry`).
- **Lifetime.** Created once, then the same token at every start; each start
  rewrites the file only when something changed (the `url` when the port
  moved). The gateway keeps a token only from a regular file owned by its own
  account and readable by nobody else: a file with wider permissions, a
  symlink, or a file without a valid token gets a NEW token (the old one may
  have been read). A file cut mid-write is set aside
  (`local-terminal.damaged-<time>.json`) and replaced; a file the gateway
  cannot read, or JSON that is not an object, is left alone and the sign-in
  is off, with the reason in the start log. The token is never printed,
  logged, or put in the pointer (`~/.abstractframework/gateway.json`).
- **Change it.** Delete the file and restart the gateway: a new token is
  written, and the old one is refused (it is in no gateway's memory any more).
  Rotating the admin's token or password does NOT renew it.
- **Not under `serve --reload`** (the app runs in a reloader child): the
  start log says so.

### Trigger webhooks: signed, not signed in

`POST /api/gateway/triggers/webhooks/{connection_id}` is the one public write
that is not a sign-in step: an external system delivers an event to a trigger
connection without a gateway token. The Standard Webhooks signature with the
connection's secret (sealed with the data folder's key, shown to its owner once)
is the auth: an unsigned or tampered call is 401, a timestamp more than five
minutes off (the connection's window) or a webhook id already accepted is 409 (a
sender treats a replayed id as delivered), a body over 512 KiB is 413,
and calls are limited per connection and per client address (429). It can only
append to that connection's inbox stream and wake the automations bound to it;
the event body reaches them as untrusted data. See [api.md](./api.md#triggers).

## What only the gateway writes in a run's inputs

Some keys of a run's `input_data` decide what the run may do or who it speaks
as, so only the gateway writes them.

- `_runtime.agora_agent`: the agora alias whose key (`AGORA_API_KEY__<ALIAS>`)
  the agora tools use. A client copy would post as any alias this gateway holds
  a key for. Only the agora bridge writes it, for its resident runs.
- `_runtime.entity`, `_runtime.mentions`, `_meta.repeat_of`, `_meta.mention`:
  minted by the entity and mention doors.
- `_runtime.skills_block`, `_runtime.skills_resolution`: written by the
  gateway's trust-gated skills resolver (a `skills` list keeps only the names).
- `_runtime.workflow_policy`: the gateway's signed grant for catalog workflows.
- `_runtime.media_root`: the folder a run without a workspace may read media from (a visit's entity workspace).
- `_runtime.automation`, `_meta.automation`: an automation controller's state and definition, written by
  AbstractRuntime when it creates the controller.

Where they are dropped:

- **Every start.** The host's `start_run`, which every gateway start goes
  through (the routes, the Telegram bridge, the backlog helpers, a seam
  package), drops `_runtime.agora_agent`, `_runtime.entity`, `_runtime.automation`,
  `_meta.automation` and the two skills keys. The agora bridge and the entity doors write theirs after the start,
  while the run is still parked.
- **The three routes that take a client's `input_data`** (`POST /runs/start`,
  `POST /runs/schedule`, `POST /entities/{name}/summon`, a queued summon
  included) drop every key above before anything reads the input. A schedule
  keeps its target's payload nested in the wrapper run, where the start's own
  drop cannot see it.
- **Tasks left with an entity** (`POST /entities/{name}/tasks`, a visit's
  closing tasks) store `workflow.inputs` under the automation allow-list below.
- **Automations** keep an allow-list of the `_runtime` keys a client may set
  ([automations.md](./automations.md)), so none of these reaches an
  occurrence from a client.

The run starts without them and no error is returned
(`tests/test_strip_client_host_stamps.py` reads back what each door stored).
The drop is not retroactive: a `/runs/schedule` wrapper created before
AbstractGateway's 1411 fix keeps the payload it captured, client keys included;
cancel and recreate such a schedule to be sure.

## A run's media are uploaded attachments only

A model call reads every media item it is given; an item that is a string is a local file path that AbstractCore
opens. Up to 0.30.0 any signed-in account could put such a path in a run's inputs (`attachments`, `media`,
`context.attachments`, `context.media`, `context.messages[].attachments|media`) through `POST /runs/start`,
`/runs/schedule`, the entity summon or an automation's target, and the model received any file the gateway's
operating-system user could read. Now:

- every one of those doors, and the host's `start_run` that every start passes, refuses a media item that is not an
  uploaded attachment's reference (`{"$artifact": "<id>"}`) with 400 `media_not_an_attachment` and the sentence
  "media must be an uploaded attachment: upload the file, or ingest it from your workspace, and send its reference";
- a resume (`POST /commands`) whose payload would hand a path to the next model call is refused the same way;
- an automation stored with a path as media before this fails its next occurrence with that sentence; nothing is
  rewritten;
- an uploaded attachment's reference carries only its id and descriptive keys (file name, content type, size, the
  upload's own labels): an item that also names a file (`file_path`, `filePath`, `path`), a URL or inline content,
  or any other key, is refused the same way, at every door, in a resume and at `POST /sandbox/generate` (which calls
  the model directly); every item that passes is rebuilt from its id and those keys, so nothing else travels on;
- a visit's model calls may read media anywhere in the entity's workspace (`<home>/workspace`): a visitor's turn can
  show the model any file saved there, for any visitor, but nothing of the entity's memory, book, manifest,
  artifacts or stamp secret, which live outside it;
- files reach a model only as uploads (`POST /attachments/upload`), files ingested from the caller's own workspace
  (`POST /attachments/ingest`, checked against the workspace policy), or what the gateway's own code produces inside
  an entity's workspace (a visit's images, its `read_file` images).

The rule for the gateway's own code: whatever passes a CALLER's media to a model client directly (not through a run)
rebuilds each item as an uploaded attachment's reference first (`client_media.py`); nothing a client sent ever reaches
a model client's method as a path. AbstractRuntime's model client loads a reference by its id and ignores a path beside
it, but hands a bare path or a path-only object on as given, because host code uses it for its own files (the image
edit, upscale, image-to-video and voice lanes). `tests/test_client_media_paths.py` lists every direct model call that
carries media and fails when a new one appears.

Two layers, each with its own job:

- **The gateway's doors** refuse a client's path early, with a sentence, before anything is stored or started. They
  protect against a client; they cannot see a path a flow builds while it runs.
- **AbstractRuntime 0.27.0** checks every local path a model call reads (`media_path_in_scope`): a run with a
  workspace reads a path only as its `read_file` could; a run without one reads only inside the folder its host
  declared (`_runtime.media_root`, which only the host writes and every door drops from a client), or nothing. That
  holds whatever door or flow produced the path. Entity runs call the model through the gateway's own handler, which
  applies the same rule; a visit declares its entity's workspace as its media folder.

## A flow cannot rewrite what its run may do

A run's variables `_runtime` (its tool ceiling, which tools run without asking, the "reads other
people's text" mark, its email account, its model, the agora seat it acts for), `_meta`, `_limits`
(its budgets) and the workspace variables (`workspace_root`, `workspace_access_mode` and the folder
lists) are written by the host. Up to AbstractRuntime 0.26.0 a flow could overwrite them from inside
its own run (a node's output key), after every door had checked the run's inputs. With AbstractRuntime
0.27.0, which this gateway pins:

- **At upload**, `POST /bundles/upload` refuses, before storing it, a bundle any of whose flows writes
  one of those names (400 `host_owned_write`, the runtime's sentence naming the flow, the node and the
  key). Reading them stays allowed.
- **At load**, a bundle already on disk that writes one is refused by the runtime's compiler: it is not
  served, and `GET /bundles` lists it under `skipped` with that reason.
- **At run time**, the runtime refuses a result, a resume or a set-variable name aimed at one of them.
  The gateway's own effects, wrappers and resume routes never aim at one (their result keys live under
  `_temp`; a resume goes where the run's own wait points).

## Optional packages: AbstractOffice

The `abstractoffice` package (rooms of agents, each agent a "seat" run by an automation) attaches
through `abstractoffice_seam.py`. What the gateway does about it:

- **Routes** are mounted by the gateway under `/api/gateway/office/` (the gateway sets the prefix, so
  a package route cannot sit anywhere else), behind the security middleware and a guard that answers
  503 `office_unavailable` when the caller's plane has no working office. Each write route needs an
  authorization decision in the route-authorization contract test like any other.
- **Every call into the package is caught and named** (`office_<hook>_failed`). A failure switches the
  office off for that plane and the plane starts without it: the account's own runs are never stopped
  by the package. Its office tools refuse with the reason, its seats' occurrences fail their admission
  (never run without a seat), its office routes answer 503 `office_unavailable`, and its boot warnings
  say why. Only with `ABSTRACTGATEWAY_OFFICE=1` (the office required) does a failure stop the plane.
  The API process of a split gateway never imports the package.
- **Tools** are bound to one plane at a time. A tool name already used on the plane (the default
  tools, `read_skill`, the note tools, the runtime's HTTP `agora_*` tools when
  `ABSTRACT_ENABLE_AGORA_TOOLS` is set) fails that plane (`office_tool_name_collision`): nothing is
  merged silently. Their schemas join the Agent node's tool registry.
- **No auto-approval.** Nothing joins the plane's static auto-approve set. A seat's tools are
  pre-approved only by its own automation's per-run grant (`policy.tool_approval` and the run's tool
  ceiling); anywhere else they ask like any unclassified tool.
- **Stamped tools.** The package declares its tools to the runtime when its plane starts, before the
  runner ticks; the gateway then checks the runtime stamps the seat and the call id on every one, and
  the plane does not start otherwise (`office_tools_unstamped`). The runtime writes those arguments
  from the run, never from the model, and refuses a seat tool on a run without a seat.
- **The seat comes from the server, for the office's own automations only.** The office's
  per-occurrence resolver runs after the workspace resolver and only for automations whose target is a
  bundle the gateway loaded from the package (recognised by origin: the package's files load first, and
  an upload may not take one of their ids, in any case or manifest spelling: 409 `bundle_id_reserved`). Its answer is
  turned into plain JSON and compared with its input: it may change only `_runtime.agora_agent`,
  `_runtime.provider`, `_runtime.model` and `_runtime.thinking`, and a seat it writes is exactly
  `office:<id>`; the one fifth key it may write is the untrusted-input mark, `_runtime.untrusted_input: true`
  (a room that has read the web marks every later turn of its seats, and the runtime builds that run's
  untrusted tool policy from the mark it reads in the resolver's answer), set to `true` only, never
  another value, never cleared or changed once the input carried it. Anything else fails that occurrence
  before a run starts (`occurrence_resolver_overreach`). No agora alias can carry `office:` (the bridge
  refuses it), and a client's `_runtime.agora_agent` is dropped on every door (see above). A client may
  put the same mark on an automation's target (`_runtime.untrusted_input: true`, one of the `_runtime`
  keys a client may set; it only narrows, and a creation or a revision keeps it); any other value is
  dropped at the door, as the mark is set, never cleared.
- **No scheduler, and no writes without a person.** The plane the package's background workers get
  (`seam_api.GatewayPlane`) reads its connections and automations, appends to the streams of its own
  trigger sources only (an active connection, at most 64 KiB of data, the trust mark from the source's
  declaration) and wakes the bound automations. Creating, revising, pausing, resuming, stopping and
  archiving automations and changing connections exist only on the plane of a signed-in request
  (`request_plane`), through the routes' own checks. Neither hands over the host's `start_run`.
- **A project handed to a room is an uploaded attachment, never a path.** Only the request plane reads
  one (`open_attachment`): the reference must be an uploaded attachment's (the same allow-list as a
  run's media; a `file_path`, `path`, `url` or `content` beside the id is refused with 400
  `media_not_an_attachment`), only its id selects the bytes, and the attachment must be in the caller's
  own store and visible to the session given, the rule every run start applies. Anything else reads as
  404 `attachment_not_found`. The size is known before the bytes, which are streamed from the store.
- **What a room's confinement rests on.** A seat works in the folder the gateway assigns to its
  automation, with "Deny everything, allow listed workspaces" and no listed folder. File tools are held
  to it by the runtime's workspace scope; commands only by the host's command sandbox. On a gateway
  started with `--unsandboxed-commands` where no sandbox expresses that posture, a command runs with the
  gateway's own file access: `seam_api.workspace_outside_assigned_root` then answers with that reason
  for any seat that may run commands, and the package refuses to run it. The same check refuses an
  assigned folder reached through a link and any widening a later revision brings.
- **Trying a room's product: the preview** (`previews.py`). A page a room made runs in the person's
  browser, on the gateway's own address, without ever reaching the gateway's session:
  - Only the request plane makes one (`open_preview`), for the signed-in caller, over a fixed copy the
    package names file by file: each must lie in the package's own storage (`<plane data
    dir>/abstractoffice/`, which no run can write; a seat's folder under `workspaces/` never can), with
    no link below it, and match its recorded size and SHA-256 (403 `preview_outside_storage`, 409
    `preview_copy_changed`; served paths clean and relative, no hidden segment: 400
    `preview_invalid_path`).
  - The answer is an address `/previews/<secret>/`: 256 random bits, the only credential (a sandboxed
    page sends no cookie), kept in memory only, ending 20 minutes after its last use and 4 hours after
    it was made, at most 8 per account, ended by its owner (`DELETE /api/gateway/previews/{id}`) and
    refused as soon as the account is disabled or archived. Only the files of the copy are served (404
    for anything else), opened without following a link, and a file whose size changed is refused.
  - Every response carries `Content-Security-Policy: sandbox allow-scripts allow-forms allow-modals
    allow-downloads` without `allow-same-origin`: the page has an opaque origin, so it reads nothing of
    the console's or the Office's pages, and its requests to the gateway carry `Origin: null`, which the
    middleware refuses before reading any credential (the session cookies, SameSite Lax, are not sent
    from it either). Also `frame-ancestors 'self'`, `object-src 'none'`, `X-Content-Type-Options:
    nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, `Access-Control-Allow-Origin:
    null` (its module scripts and `fetch` of its own files are cross-origin from an opaque origin), and
    never a cookie.
  - **The web is off unless the person allowed it for that preview** (`open_preview(..., web=True)`,
    the person's own act, recorded by the package): by default the policy names the preview's own
    address as the only source of everything the page loads, sends or submits (`default-src`,
    `form-action`, `base-uri`), plus inline code and `data:`/`blob:`. What no browser policy prevents: a
    page's script can navigate its own frame to another site and carry data in the address (that site
    then shows in the frame, still without access to anything of the gateway), and WebRTC is not
    governed by the policy.
  - The one change made to the product's bytes: each HTML page gets a short script right after its
    doctype that keeps `localStorage`, `sessionStorage` and `document.cookie` in the page's memory
    (an opaque origin has none, and reading them throws). A reload starts empty.
- **Trying a room's program: one command, one run of the person.** The seam schedules nothing by itself;
  a command the person types is what `POST /runs/start` already lets that person do in their own name, so
  only the request plane offers it (`try_folder`, `start_try_run`, `end_try_folder`). Each command is one
  run of the caller's own account through `/runs/start` itself (all its checks), of one of the office's own
  bundles only (404 `bundle_not_found` otherwise), in the try session's gateway-owned folder (a fresh copy
  of the result laid there by the package; a folder that is a link is refused), with posture "Deny
  everything, allow listed workspaces" and no listed folder, `execute_command` as the run's only tool
  (`_runtime.allowed_tools`; any other tool call is refused), and the session's own tool policy approving
  `execute_command` only, clamped to the tools the caller may use (403 `command_tool_not_allowed`
  otherwise): the person typing the command is its approval. Refused (409 `commands_not_confined`) where
  the host's command sandbox cannot confine that posture. The session is a `process`, outside the person's
  conversations. Nothing filters a command's network access (above, "Network").
- **A person answers a wait of a room's run** (`RequestPlane.answer_wait`): only for a run of one of the
  office's automations on the caller's own plane (404 otherwise), only an open tool approval (`approved`) or
  question (`response`) of that run (409 for a wait that is not open or no person answers), through the same
  command store and checks as `POST /commands` `resume`, recorded as the caller's (`client_id
  person:<user>`). A tool approval answers its whole batch, unless it names the calls it approves
  (`tool_ids`, each call's `id` in `summary.attention.waits`): those run with every call that did not ask, the
  other asking calls are refused with `reason`; an id outside the batch is refused at the door.
- **Split mode** is not supported yet: the API process never imports the package and answers
  `office_split_mode_unsupported`.

## Workspaces: three levels

Thin clients (browser apps, bridges, the Assistant) start runs whose file tools
(`list_files`, `read_file`, `write_file`, …) touch the gateway's computer. A
workspace is a directory an agent may work in. Which workspaces a run may use is
decided by the gateway, never by the client, at three levels that share one
shape: a **posture**, a **default mode** and **rows**, each row Read-only
(`ro`), Read & write (`rw`) or Refused (`deny`).

- **Deny everything, allow listed workspaces** (`allowed_only`): nothing is
  reachable except the listed workspaces. A refused row carves a sub-directory
  out of a listed one.
- **Allow everything, refuse listed workspaces** (`any_except_denied`): every
  directory is reachable at the default mode, except the listed workspaces,
  which are refused or carry their own mode.

The levels:

1. **Gateway (admin) = the eligible set.** `GET`/`PUT
   /api/gateway/workspace/policy`. Each row's mode is a CAP. The built-in
   refusals (the gateway's data folder, credential folders such as `~/.ssh`)
   always apply. A fresh gateway allows everything, read & write.
2. **Account = the account's default subset** (people and entities alike):
   `GET`/`PUT /api/gateway/workspace/policy/{account}`. The account picks its
   own posture within the eligible set and its own rows, each inside the set
   and at most at its cap. Not configured = the gateway policy as is. A person
   sets their own; an entity's is set by an admin or the entity's creator.
3. **Session = one conversation's subset**, and **run = a one-off payload**
   (Flow's run window, Observer's launch, an automation): the same shape,
   checked against the gateway's eligible set (not the account default), stored
   by the gateway on the conversation (`GET`/`PUT
   /api/gateway/sessions/{id}/workspaces`) or carried in the start body
   (`workspace`).

A run gets the first that applies: run > session > account > gateway. For every
path its mode is the lower of the gateway's cap and that level's rule (refused
< read-only < read & write). **Nesting: the most specific row wins** (the
longest real-path prefix), refused rows included. Refusing `/Users/me` while
allowing `/Users/me/projects` (read & write) is valid at every level: the
child is reachable and the rest of `/Users/me` is refused. A refused row inside
an allowed one refuses that subtree. Caps still bind: a row below the gateway
never exceeds the gateway's cap at its path (the gateway's most specific row
there), so a child of a read-only gateway row stays read-only, and a child of a
refused gateway row is eligible only where the gateway lists it. The built-in
refusals are absolute: a read-only or read & write row inside one is refused
at every level with `'<path>' is inside the built-in refused workspace
'<built-in>'.` (the one exception: a conversation folder of the account's own
data plane, below). The effective set, its line, the dry run, the run's file
tools, the server file routes, the workspace browser and the command sandbox
all apply this one rule. `GET
/api/gateway/workspace/effective/{account}[?session=]` returns the result and
one line that every surface shows verbatim, for example
`Deny everything, allow listed workspaces · /Users/me/Pictures (rw) · /Users/me/Documents (ro)`,
next to the gateway's own line (`gateway_summary`), for example
`Allow everything, refuse listed workspaces (rw) · /secrets (refused) · /archive (ro)`.
A write outside the eligible set or above a cap is refused (400
`workspace_refused`, one sentence, the offending path); the API is in
[api.md](./api.md#workspaces).

Each conversation also keeps its own **private workspace** in its account's
data plane (protected by the built-in refusals, so another account's agents
never read it). It is always read & write for that run and never listed. A run
that names no workspace works there: a relative path such as `out.txt` is
written to `<data dir>/workspaces/session-…/out.txt` (a run without a
conversation gets its own `<data dir>/workspaces/<run>` folder). The run's
allowed workspaces are listed to the agent with their paths and modes, in the
workspace context of every tool-using call:

```text
Default working directory: "<data dir>/workspaces/session-…"
Allowed workspaces:
  "/Users/me/Pictures" (read & write)
  "/Users/me/Documents" (read-only)
```

Under "Allow everything, refuse listed workspaces" a last line gives the mode
of everything else, for example `Everything else: (read-only)`. Refused
workspaces are never listed as allowed. There is no "Shared workspace" line any
more (a stale `workspace_shared_path` sent by a client is dropped).

Enforcement reads only the effective set:

- **Run starts** (`POST /runs/start`, `/runs/schedule`, entity summons, the
  automation definitions): a one-off `workspace` outside the eligible set or
  above a cap is refused; a `workspace_root` (for example the folder an app was
  launched from) is accepted only when the run reaches it; a legacy
  `workspace_allowed_paths` list may only narrow; a client that sends
  `workspace_access_mode: "all_except_ignored"` is refused. Refusals are 400s
  with a sentence; nothing is silently dropped. A launch folder gets no special
  trust: when the run does not reach it, a client asks the person to add the
  workspace.
- **Every run's tool sandbox**, whatever started it (HTTP, the Telegram, email
  and agora bridges, schedules, automations, entities), is bound by the host
  (`run_workspace_guard.apply_workspace_policy`), which resolves the level
  again and CLAMPS a forwarded one-off (rows outside the set dropped, modes
  lowered), never widens, and never silently: each clamped row is recorded on
  the run with its sentence (`_gateway_workspace.clamped`, shown by
  `GET /runs/{id}/workspace`):
  - "Deny everything, allow listed workspaces" at either level →
    `workspace_or_allowed` with the reachable workspaces.
  - "Allow everything, refuse listed workspaces" at both levels →
    `all_except_ignored`. Only the gateway sets this mode, never a client.
  - Refused rows → `workspace_ignored_paths`. AbstractRuntime resolves a path
    by the longest prefix among the run's own folder, the allowed paths and the
    refused paths (a tie is refused), so a refused parent with an allowed child
    reaches the runtime exactly as the gateway computed it.
  - Read-only workspaces → `workspace_read_only_paths`.
  - A read-only default → every directory is read-only except the run's own
    folder and the read & write workspaces (`workspace_writable_paths`,
    AbstractRuntime; a client's own value is dropped, and child runs inherit
    the parent's exactly). Writes into a read-only workspace are refused with a
    sentence; reads work.
  - The level and its line are recorded on the run (`_gateway_workspace.{level,
    summary}`), so the ledger and replay show what the run could use.
- **A workspace inside the gateway's data folder** (for example another
  conversation folder of the same account) counts only for the account whose
  own data plane holds it. The host lifts the built-in data-folder deny for
  that path, for that account only, never for another account's plane.
- **The run workspace browser** serves a launch folder only while the run still
  reaches it. **The server file routes** (`/files/*`, admin) use the given root
  or the first read & write workspace as their base and the other reachable
  workspaces as mounts; exports into a workspace that is not read & write are
  refused.

Every change is recorded in the audit log as `workspace_policy_changed`
`{scope: gateway|account|session|migration, actor, changed, account?, session_id?}`.

**Every entity has a gateway account.** Entities get theirs at creation; homes
created before entity accounts existed get one at serve start, once, minted
like a creation (roles `entity`, token discarded) and audited as
`entity_account_created` (reason `migration`). A record of the same name that
is not an entity account is never adopted.

**Migrations** run once, at serve start or at the first read, and never reach
beyond the new ceiling:

- From round 9 (shared workspace + "accounts narrow only"), `_migrated.workspace_policy_v2`:
  the gateway posture becomes "Allow everything, refuse listed workspaces"
  (operator decision), keeping its default mode; the old shared workspace
  becomes a listed read & write row; existing rows are kept with their modes as
  caps; each account entry becomes a configured account layer under the same
  posture with its own read-only/refused rows and lowered default.
- From the older model (whitelist/blacklist access modes, per-user allow/deny
  lists, launch-folder trust, "Any folder (old clients)"),
  `_migrated.workspace_policy_v1` first, then v2: the old workspace root (only
  when one was configured) becomes the listed read & write row; the old extra
  workspaces and every account's allowed folders become read & write rows; an
  account that did not have a folder another account had gets a refused row for
  it; old refused folders become refused rows (gateway's or the account's);
  launch folders trusted under the old model are not added. When no root was
  configured, nothing counts as "already reachable": every old folder becomes a
  row (the old runtime's guess, the folder the gateway was started in, is never
  used).
- Repair of a store migrated by gateway 0.13.0, `_migrated.workspace_policy_v1_repair`:
  0.13.0 filtered the old folders by that guess (usually your home folder) and
  then kept no row for it, so folders under it disappeared from the list (access
  was not lost: the posture allows everything not refused). Once, at serve start
  or the first read, the gateway recomputes the old migration from
  `_migrated.workspace_policy_v1.old` and adds the rows it lost (gateway rows,
  and the accounts' refused rows); a path the policy already lists keeps its
  current mode, other rows are untouched. The restored rows are recorded there
  and in the audit log (one `workspace_policy_changed` line per restored row, scope
  `migration_repair`, with its path, mode and account); the restored rows are
  ordinary rows in the console;
  it never runs twice.

Missing folders are dropped and listed in the settings store under
`_migrated.workspace_policy_v1` / `_v2`, next to the old blocks. The old runtime-config
keys (`workspace_root`, `workspace_mounts`, `workspace_allowed_paths`,
`workspace_blocked_paths`, `workspace_default_mode`, `trust_client_launch_folder`,
`client_workspace_scope_overrides`, `user_workspace_policies`) are refused on
write; the `ABSTRACTGATEWAY_ALLOW_CLIENT_WORKSPACE_SCOPE` /
`ABSTRACTGATEWAY_TRUST_CLIENT_WORKSPACE_SCOPE` variables are no longer read.

### Built-in deny list

Whatever the workspace policy allows, the gateway's data folder and the
credential and configuration folders of the gateway's user account (`~/.ssh`,
`~/.aws`, `~/.gnupg`, `~/.config/gcloud`, `~/.kube`, `~/Library/Keychains`,
`~/.abstractgateway`, `~/.abstractcode`, `~/.abstractassistant`,
`~/.abstractcontinuum`, `~/.abstractcore`; on Windows also Credential Manager's
folders `AppData\Roaming\Microsoft\Credentials` and
`AppData\Local\Microsoft\Credentials`, the keys that unlock them in
`AppData\Roaming\Microsoft\Protect`, and `AppData\Roaming\gcloud`) are:

- never listed or served by the workspace browser, for anyone, even when a
  run's folder contains them;
- denied to every run's file tools, as whole-folder rules
  (`workspace_builtin_deny_prefixes`) with the run's own folder inside the
  data folder as the one exception (`workspace_builtin_allow`). Clients cannot
  send these two entries (they are dropped), and the rules are enforced
  without being written into the model's prompt. An admin can turn the run
  side off with the `workspace_builtin_deny` setting; the browser keeps hiding
  the folders.

**The gateway's own install is read-only to every run that can reach it**
(`run_workspace_guard.apply_install_protection`): the interpreter's prefix, base
prefix and exec prefix, its scripts and site-packages folders, the user site, and
the folder of every framework package loaded (for an editable install, its source
folder in the checkout). Where one of them lies inside a run's workspace or an
allowed folder, or anywhere for a run set to "Allow everything", it is added to
the run's read-only paths. The file tools refuse to write there and the command
sandbox mounts it read-only, so a run cannot replace a program the host runs
later. Reading is unchanged. The admin switch above does not turn this off.

**Git on a folder a run wrote** (`host_git.py`). The gateway runs git itself in
two places: the backlog runner, on the candidate folders its executor agent
worked in, and the promotion route (`POST /backlog/exec/requests/{id}/promote`).
A repository's own configuration can name programs git runs (`core.fsmonitor`,
hooks, filters and textconv chosen by `.gitattributes`, a submodule's own
configuration). So every git the gateway runs goes through one function:
- the git directory is named explicitly, and a folder a run could write must be a
  worktree whose git directory, back-link and repository lie outside it;
  otherwise git is not run;
- every program-running setting is switched off on the command line;
- the folder's `.gitattributes` are not read (git 2.40 and later);
- no global or system configuration, a minimal environment and a timeout.

Up to 0.30.0, a `.git` folder planted in a candidate made the runner, or an
admin's promotion, run its command on the host.

Evidence:
- Policy model (three levels), effective set, migrations: `src/abstractgateway/workspace_policy.py`; the session level: `src/abstractgateway/session_workspaces.py`; entity accounts: `src/abstractgateway/entity_accounts.py`
- Every run start: `src/abstractgateway/run_workspace_guard.py` (called from `WorkflowBundleGatewayHost.start_run`)
- Client scope clamping: `src/abstractgateway/routes/gateway.py` (`_sanitize_run_workspace_policy`, `_files_scope`, `_browse_workspace_root`)
- Browse and preview: `src/abstractgateway/workspace_browse.py`
- Runtime tool scoping: `abstractruntime/integrations/abstractcore/workspace_scoped_tools.py`
- Tests: `tests/test_gateway_workspace_policy_r11.py`, `tests/test_r11w1_levels.py`, `tests/test_r11w1_real_boot_migration.py`, `tests/test_gateway_workspace_policy_enforcement.py`, `tests/test_r12w2_nesting.py` (the nesting rule)

Canonical public server paths use `rel/path` for the base workspace and
`mount_alias/rel/path` for the other folders. When two folders share the same
basename, Gateway emits deterministic digest-suffixed mount aliases so the
public path string stays stable across discovery, import/export, and Runtime
execution.

## Command sandbox

Every tool that starts a process (`execute_command`, `shell_exec`,
`execute_python`, the local helpers: AbstractRuntime's `SANDBOXED_TOOL_NAMES`) runs inside an
**operating-system sandbox** built from the run's effective workspaces. These
are the same keys the file tools read, so the two cannot disagree: the run's
private workspace read & write, the allowed workspaces with their modes, the
refused workspaces, the built-in refusals and the posture's default mode. The
command string is never parsed. `cd`, `$(…)`, symlinks, scripts and
interpreters are all confined by the kernel:

- **macOS**: `/usr/bin/sandbox-exec` with a generated profile. Under "Deny
  everything, allow listed workspaces" it denies reading and writing user data
  (`/Users`, `/Volumes`, `/private/var/root`, the gateway user's home) and the
  shared temp folders (`/private/tmp`, `/private/var/folders`), where other
  processes leave files. System folders (`/usr`, `/System`, `/Library`, `/opt`,
  `/usr/local`, `/Applications`) stay readable, because commands need their
  programs and libraries, but nothing outside the listed workspaces and the
  run's private temp folder can be written. A refused workspace is denied
  wherever it is.
- **Linux**: bubblewrap (`bwrap`) when installed; Landlock (kernel 5.13 or
  later) for "Deny everything, allow listed workspaces" when bubblewrap is
  missing.
- **Windows**: a restricted token and access-list entries, for both postures
  and both default modes. See [On Windows](#on-windows) for what it enforces
  and its limits.
- **Anything else** (Linux without either, a posture the host's sandbox cannot
  express): the command is **refused** with one sentence that says why, and
  the run continues.

Every command a run starts (the command tool, the shell session, local helpers,
`execute_python`) receives an **allow-list** of the gateway's environment
(`command_sandbox.run_command_environment`), never the rest of it. An agent acts
in a person's name only where that person granted it, and an inherited
credential is not a grant. The list is what a program needs to run at all:
`PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG` and `LC_*`, `TERM`, `TZ`,
`TMPDIR` and `__CF_USER_TEXT_ENCODING`, plus `SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`,
`COMSPEC`, `PATHEXT`, `TEMP`, `TMP` and `USERPROFILE` on Windows. `PATH` is
rebuilt without the folders a confined command cannot read (user folders such as
`~/.nvm/...`, mounted volumes, the shared temporary folders). Each command also
gets a private `TMPDIR` inside the run's workspace.

Up to 0.30.0 a command received the gateway's whole environment minus names
starting `ABSTRACTGATEWAY_` / `ABSTRACTCORE_` or ending `_TOKEN`, `_SECRET`,
`_API_KEY`, `_PASSWORD`, `_KEY`. The agora bridge's `AGORA_API_KEY__<ALIAS>`
keys, `GITHUB_PAT`, a `DATABASE_URL` with its password, `*_CREDENTIALS`,
`SSH_AUTH_SOCK` and a proxy URL with its password all reached it.

**A variable a command needs** is added by an administrator, on purpose:
`abstractgateway config set command_env_allow "GITHUB_TOKEN NPM_CONFIG_*"` or
`POST /api/gateway/admin/runtime-config {"command_env_allow": ["GITHUB_TOKEN",
"NPM_CONFIG_*"]}`. Each entry is an exact name or a prefix ending with `*`. It
applies from the gateway's next start, and `GET /admin/runtime-config` lists it
under `command_env` with the base list. Listing `PATH` keeps the gateway's `PATH`
unchanged. The gateway's own secrets are refused by name and never handed on,
even through a prefix: its own variables (`ABSTRACT*`), the agora keys
(`AGORA_API_KEY*`), the model providers' `*_API_KEY`, `HF_TOKEN` and
`HUGGING_FACE_HUB_TOKEN`. If a workflow relied on an inherited variable (a proxy,
a certificate bundle such as `SSL_CERT_FILE`, a registry token), its commands
no longer see it: add the variable to `command_env_allow`.

The gateway's own children keep their own rules, since they run the gateway's
code or software an administrator installed, not a run's command:
- the apps it launches: `apps_manager._scrubbed_child_env`, the name-pattern
  scrub above, plus the agora bridge's `AGORA_API_KEY*` keys, which no app
  reads;
- the model host, which needs the provider keys;
- MCP servers, which get exactly the environment their registry entry names;
- the maintenance runners.

A variable whose name contains `PASSWORD`, `PASSWD`, `SECRET`, `TOKEN`,
`CREDENTIAL`, `PASSPHRASE` or `PRIVATE` (`PGPASSWORD` too), or ends in `KEY` or
`PAT`, in any case, or whose value is a URL carrying a password, is never
admitted through a prefix entry. It reaches a command only
when listed exactly.

**A command's home and temporary folder** are its own, outside every workspace
(`command_folders.py`): `<plane>/sandbox/home/<key>` and
`<plane>/sandbox/tmp/<id>`, beside `workspaces/`. `HOME` (with the `XDG_*`
folders) and `TMPDIR` point there, so a `.home/.gitconfig` laid into a workspace
is never read, and a copy of a workspace carries no tool's caches or credentials.
- The home key is the workspace's own folder name (an automation keeps its home
  until it is archived), else the session, else the run.
- A temporary folder lives as long as its run.
- No route lists or serves `sandbox/`.
- On macOS a sandboxed command can no longer reach the keychain, the pasteboard
  or LaunchServices, create launchd jobs or signal another process. `open`,
  `pbcopy` and `pbpaste`, `security`, `osascript` and git's keychain credential
  helper fail inside a run's commands.

**Network.** By default nothing filters a command's network access, sandboxed or
not: a command reaches the internet and the machine's local services as the
gateway can. The sandbox confines files, not connections, unless the run says
its commands get no network: `_runtime.command_network: "none"` in the run's
input (`/runs/start`, an automation's target, where it is one of the `_runtime`
keys a client may set, or the office's runs). Then every command of that run, and
of its child runs, gets no network: on macOS no TCP or UDP to any address,
loopback included, no listening port and no name resolution (a unix socket in its
own folder, pipes and its own processes still work; a program's own test server
over 127.0.0.1 cannot run); on Linux with bubblewrap a network namespace of its
own (its own loopback only). Where the host's sandbox cannot deny the network
(Landlock alone, Windows, no sandbox, `--unsandboxed-commands`) every command of
such a run is refused with the reason. The value only narrows: a flow, a child
run or a client can add it, never remove it. `command_sandbox.network_gate` (in
the state below) names, per posture, the kind that can deny it on this host, else
`none`. The default stays open for every other run.

**A program a confined command needs** must be installed where the sandbox lets a
confined command read it, and on the gateway's `PATH` when it starts: a system
folder (`/usr/local/bin`, `/opt/homebrew/bin`, `/usr/bin`). The command's `PATH`
is the gateway's own without the folders a confined command cannot read (user
data such as `/Users`, the temporary folders, the home folder), so a program
installed under a home folder (for example `node` through nvm,
`~/.nvm/versions/node/.../bin`) is not found unless an administrator appends its
folder: `abstractgateway config set command_path_extra
"/Users/me/.nvm/versions/node/v22.0.0/bin"` or `POST
/api/gateway/admin/runtime-config {"command_path_extra": ["/Users/me/.nvm/versions/node/v22.0.0/bin"]}`
(absolute existing folders, at most 32, resolved to their real paths, never a
gateway data folder; `null` clears). They are appended after the rebuild, in that
order, once each, from the gateway's next start; `GET /admin/runtime-config` lists
them under `command_path`, the command-sandbox state carries them as `path_extra`
and its line ends with "· tools: <folders>", and the boot's audit record
(`command_sandbox_configured`) names them. Under "Deny everything, allow listed
workspaces" a confined command cannot read a folder under `/Users` (or the home
folder) whatever its `PATH` says, so such a folder is refused at the write:
"this posture cannot run a toolchain under /Users: switch the posture or install
it under /opt/homebrew" (a system folder is accepted under either posture). The
state says the same as `allowed_only_note` (and on its line, when this gateway's
posture is that one and nothing is appended): such a run installs its toolchain
into its own workspace folder (a venv made by `/usr/bin/python3`, `pip install`
with the network allowed: the workspace row is readable and writable, and the
profile denies no `process-exec`), or the operator provides it outside `/Users`.
An office seat's occurrence may mount these folders read-only: each listed in
both `workspace_allowed_paths` and `workspace_read_only_paths` (an `ro` sandbox
row), the only folders outside its root its workspace check admits, by real path,
as read at the boot; audited as `office_occurrence_mounts_admitted`. A seat reads
and runs a toolchain the administrator provided and never writes to it.
Listing `PATH` in `command_env_allow` keeps the gateway's `PATH` unchanged
instead. The gateway sets this host policy once
per process at boot (`command_sandbox.configure_at_boot`, from
`start_gateway_runner`; AbstractCore's `configure_host`). From then on a
spawning tool call that does not carry a run's sandbox is refused.

**`abstractgateway serve --unsandboxed-commands`** (also on the split
`abstractgateway runner`) re-enables commands where the host cannot sandbox
them: a host with **no** sandbox, or a run whose posture the host's sandbox
cannot express (Linux Landlock expresses one posture).
They then run with the gateway's own file access, still with the allow-listed
environment. The flag is off by default and has no environment variable. Where
the sandbox applies it changes nothing. With `--reload` it is ignored (the app
runs in uvicorn's reloader child). It is audited at boot as
`command_sandbox_configured`
`{actor: "system:serve"|"system:runner", source, kind, state, line, unsandboxed_commands_allowed, env_keys}`.

**State, not a control.** `GET /api/gateway/workspace/policy` and `GET
/api/gateway/discovery/tools` carry `command_sandbox` `{state:
sandboxed|partial|unsandboxed|refused, kind, line, sentence,
unsandboxed_commands_allowed, configured, flag, network_gate}` (`network_gate`:
per posture, the kind that can deny a run's commands the network, else `none`). The console shows `line`
under the Accounts head, with `sentence` as its tooltip, and the terminal
console shows it on its Workspaces page:

- `Commands sandboxed: macOS sandbox-exec` (or `Linux bubblewrap`, `Windows
  restricted token`)
- `Commands sandboxed: Linux Landlock (Deny everything, allow listed
  workspaces); otherwise commands refused` (state `partial`: the host
  sandboxes one posture, here Landlock without bubblewrap)
- `Commands refused: no sandbox on this host`
- `Unsandboxed commands allowed (flag)`

In `/discovery/tools`, each process-spawning tool row carries `sandboxed:
true|false` and `sandbox` (for example "Sandboxed to this run's workspaces"),
so the apps' tool cards can show the state.

**Evidence per command.** The runtime stamps every spawning call with the
paths it enforced (the hidden `_sandbox` argument, recorded with the tool call
in the run ledger). The tool result carries `sandbox: {kind, label, posture,
default_mode, private_workspace, tmpdir, allowed: [{path, mode}], refused: [...],
builtin_refused: <count>}` and the line `Sandbox: macOS sandbox-exec` (or
`Sandbox: Windows restricted token`, `Sandbox: Linux bubblewrap`), or
`Sandbox: none — commands refused on this host`. `kind` is one of
`macos-sandbox-exec`, `linux-bwrap`, `linux-landlock`,
`windows-restricted-token`, `unsandboxed`, `none`.

**Nested workspaces** follow the most-specific-row rule on every platform: an
allowed workspace inside a refused folder is reachable (read & write when it
says so), the rest of the refused folder is not, and a refused folder inside
the allowed one refuses its subtree again. On Linux, bubblewrap binds the
allowed folder after masking its refused parent; Landlock grants the allowed
folder alone.

### On Windows

The Windows sandbox starts each command with a **restricted token** and
enforces the run's workspaces with entries in the folders' own permissions
and, under the two stricter settings, an integrity level. It applies to every
workspace setting.

In every setting:

- A **refused** workspace, and every built-in refusal (the gateway's data
  folder, `.ssh` and the other credential folders), is closed to the command
  and to everything it starts: its content cannot be read, written, renamed or
  deleted, whatever spelling of the path is used.
- A **read-only** workspace can be read and run from, never written.
- A **read & write** workspace, the run's **own folder** inside the gateway's
  data folder and its temp folder work normally, the permissions of what is
  inside them included (`git`, installers and Python set permissions on what
  they make; Windows' own `ssh-keygen` is the exception, see below). The rest
  of the data folder, other sessions' folders included, stays closed.
- Nested workspaces follow the most-specific-row rule: a read & write
  workspace inside a read-only or refused one is writable, a read-only or
  refused one inside a read & write one is not. A folder you create later
  inside a refused folder can be made a workspace at any time.
- String commands run through `cmd.exe`, exactly as they do without the
  sandbox, with the scrubbed environment and the run's private temp folder
  as `TEMP` and `TMP`.

What each setting does with the rest of the machine:

- **"Allow everything, refuse listed workspaces", read & write by default**
  (what a fresh gateway uses): the command reads and writes what your account
  can.
- **"Allow everything, refuse listed workspaces", read-only by default**: the
  command reads what your account can, and writes nothing outside the read &
  write workspaces, the run's own folder and its temp folder: not your other
  folders, not your own temp folder, not the registry.
- **"Deny everything, allow listed workspaces"**: your user profile, and the
  folders you own at the root of your drives (or the drive itself when it is
  yours), cannot be read outside the listed workspaces. Windows' folders,
  installed programs and the gateway's own Python stay readable, because
  commands need them. Nothing is written outside the read & write workspaces,
  the run's own folder and its temp folder.

**Two runs, one folder.** When one run lists a folder read & write and another
run may only read it (it lists the folder read-only, or not at all under a
read-only default), the second run's commands cannot write that folder:
before, while or after the first run's commands, even a command that was
already running when the folder became read & write, and even if the first
run's command was killed. Two exceptions, each for about one pair of folders
in 256 (the second run has a read & write workspace of its own that the
sandbox happens to group with that folder): a command of the second run that
was already running when the folder first became read & write can write it
until it ends; and if the sandbox's list of marked folders was lost, the
second run can write such a folder marked before the loss until a run lists it
read & write again. The guard protects against mistakes, not against a command
that sets out to share: a command that may write a workspace can open what is
inside it to other runs' commands (by giving it permissions of its own, as
Python's `tempfile.mkdtemp` does with its folders; most programs do not), and
they can then write it. It cannot open anything another run may not read: that
run's refused folders stop it, and no command of another run can change them.

#### Limits

- **Drives without permissions are not protected.** A drive formatted FAT or
  exFAT (many USB sticks and SD cards) and a network share cannot carry the
  sandbox's rules: commands read and change them as you can. Each command's
  result names such drives (`Sandbox: Windows restricted token (not protected:
  drive D: has no permissions (exFAT): …)`), and so does the console's tooltip
  on the command-sandbox line. A refused or read-only workspace on such a drive
  cannot be enforced, so a command of that run does not run (see below); a
  read & write workspace there works. To protect the drive, convert it to NTFS
  (`convert D: /fs:ntfs`).
- **Under "Deny everything", what you cannot change stays readable**: files at
  the root of a drive that is not yours, `C:\Users\Public` (unless your account
  is an administrator that may change `C:\Users`: then `C:\Users` is refused,
  `Public` with it), `ProgramData`, folders an installer made at the root of a
  drive, removable and network drives, and the registry.
- **Names on the way to a workspace are visible.** In a refused folder that
  holds a workspace (the gateway's data folder around a run's own folder, your
  profile under "Deny everything"), and in each folder on the way down to that
  workspace, a command can list the names, sizes and dates of what is directly
  inside, never read it. Git needs this to start.
- **Two runs, one folder** has the two narrow exceptions described above.
- **Content with permissions of its own.** A file or folder moved into a
  refused folder or a read-only workspace from elsewhere on the same drive,
  given permissions of its own by hand after the sandbox set up its rules, or
  created later with permissions of its own inside a read-only workspace,
  keeps those permissions.
- **Git Bash under the two stricter settings** ("Deny everything", and a
  read-only default). Git Bash and other MSYS2 or Cygwin programs (`bash`,
  `sh`, Git's own `ssh-keygen`, and what git runs through its shell: `git
  clone` of a local folder or a `file://` address, hooks, `!` aliases) stop as
  they start when a Git Bash window or another MSYS2 program is already
  running in your Windows session; when none is, they start. `cmd`,
  PowerShell, Python (`venv`, `pip install`) and Node.js work, and so does
  `git` itself (`init`, `add`, `commit`, `status`, `diff`, `log`, `branch`,
  `checkout`, and https through its own TLS); a commit is made even where its
  hook cannot run. Under the same two settings, a junction or hard link can
  only point at something the command may write.
- **Windows' own `ssh-keygen`** (`C:\Windows\System32\OpenSSH\ssh-keygen.exe`)
  writes the private key and then fails on the public one, under every
  setting. The key it leaves behind stays yours: your own programs read and
  delete it.
- **Windows' built-in TLS is not available inside the sandbox.** `curl.exe`,
  PowerShell's `Invoke-WebRequest` and .NET programs fail to open HTTPS
  connections. Programs that bring their own TLS work: Python, Node.js, Git
  (with its OpenSSL backend), `pip`, `npm`. The agent's `fetch_url` tool does
  not run as a command and is not affected. Programs installed as Store app
  aliases (the `python`, `pwsh` and `winget` stubs under `WindowsApps`) do not
  start inside the sandbox; use a regular install.
- **Places Windows marks Low stay writable** under the two stricter settings:
  `HKCU\Software\AppDataLow`, `AppData\Local\Packages\*\AC`,
  `AppData\Local\Publishers` and a few browser cache keys. `AppData\LocalLow`
  and `Favorites` are not writable under a read-only default, and are part of
  the refused profile under "Deny everything".
- **It confines file access, not everything a determined program can do.** The
  command runs as you. It can ask another service of your Windows session to
  act for it (the Task Scheduler, another of your processes). Treat the
  sandbox as protection against a command wandering into folders it should not
  touch, on every platform.
- **Paths, not copies.** A file that also exists under another name outside a
  refused folder (a hard link made earlier) is reached through that name. A
  refused path that does not exist is not refused when it appears later
  during the same command (as with bubblewrap).

#### What the sandbox leaves on your folders

Nothing here reduces your own access, or that of any other program: you can
still read, write, delete and change the permissions of everything.

- **Permission entries on each refused or read-only folder and on its parent
  folder** (the parent's entry stops the command from deleting or renaming the
  refused folder). They name identifiers that begin with `S-1-9-` (Windows
  shows them as unknown accounts), plus one for `OWNER RIGHTS`, and they stay
  in place: they mean nothing to anything but the sandbox's commands. In a
  refused folder that holds a workspace, the entries are on the folder and on
  each thing directly inside it, and the folder keeps the time of its last
  check in a named stream (`<folder>:abstractcore-sandbox-<id>`). For a large
  read-only folder, the first command takes a moment.
- **A mark on each read & write workspace** (and on the run's own folder)
  under the two stricter settings: an integrity level, inherited by its
  content, that lets the sandbox's commands write there. Other programs write
  there as before.
- **The sandbox's own folder**, `%LOCALAPPDATA%\AbstractCore\command-sandbox`:
  the lock that lets one command at a time set up its rules, and the list of
  the folders that carry a mark. No command can open it.

#### When a command does not run

The run continues in every case; the command's result says why.

- **"Commands are not sandboxed on this gateway host, so they are refused:
  …"**: the sandbox cannot be applied, for the reason given (for example, a
  run with more workspace rows than a Windows command line can carry).
  Remove rows, or start the gateway with `--unsandboxed-commands` to run
  commands without a sandbox.
- **Exit code 126 and a line "sandbox: … the command did not run"**, naming a
  path:
  - *a refusal cannot be written*: a refused or read-only workspace, or
    something inside a refused folder that holds a workspace, is a folder
    your account can read but whose permissions it cannot change (a system
    folder, or something an administrator's installer made, as found in
    `AppData\Local\Temp` and at the root of some drives). Remove the row, put
    the workspace somewhere else, or refuse the whole folder.
  - *the path is on a drive the sandbox cannot protect*: a refused or
    read-only workspace on a FAT/exFAT drive or a network share. Remove that
    row, or convert the drive to NTFS.
  - *the folder has permissions of its own*: a folder directly inside a
    refused folder carries its own permissions instead of inherited ones, so
    it cannot become a workspace. Let it inherit: `icacls <path> /reset`.
  - *the lock is held*: another command has been setting up its rules for
    more than 10 minutes (a first use of a very large folder). The line names
    the process holding it: wait, or end that process.
- **"cannot start the command"**: the program could not be started inside the
  sandbox (a Store app alias, for example). Install the program normally or
  call it by its full path.

### Browser probe

`browser_probe` (the render check for a page an agent wrote) never opens a
local page as `file://`. The page is served to the headless browser from a
private loopback origin (`http://<random name>.localhost:<port>`) that answers
only for files the run may read: the same scope as the commands (private
workspace, allowed workspaces read-only or read & write, refused workspaces,
built-in refusals, most specific row first). Relative and root-relative links
keep working; a file outside the scope answers 403, `file://` URLs are never
loaded, and the report lists both under "Local files BLOCKED". A local page
outside the run's workspaces is refused before the browser starts, and on a
gateway host a probe call that carries no run scope is refused. Remote
(`http(s)://`) targets are unchanged.

Evidence: `src/abstractgateway/command_sandbox.py`, `src/abstractgateway/cli.py`
(`--unsandboxed-commands`), AbstractCore `abstractcore/tools/sandbox.py`,
`abstractcore/tools/browser_tools.py` (`_LocalOrigin`),
AbstractRuntime `workspace_scoped_tools.py` (`sandbox_stamp`). Tests:
`tests/test_r12w2_command_sandbox.py`, `tests/test_r12w2_nesting.py`.

## Common security env vars

All are loaded by `load_gateway_auth_policy_from_env()` (see `src/abstractgateway/security/gateway_security.py`).

### Enable/disable

- `ABSTRACTGATEWAY_SECURITY=1|0` (default: enabled)

### Tokens

- `ABSTRACTGATEWAY_AUTH_TOKEN` (single shared secret)
- `ABSTRACTGATEWAY_AUTH_TOKENS` (comma-separated list)
- `ABSTRACTGATEWAY_USER_AUTH=1` or `ABSTRACTGATEWAY_AUTH_MODE=users`: enable
  file-backed user principals and per-principal service routing
- `ABSTRACTGATEWAY_USER_AUTH_AUTO=1`: compatibility mode that also enables
  user auth when the registry file exists
- `ABSTRACTGATEWAY_USERS_FILE`: optional user registry path; defaults to
  `<ABSTRACTGATEWAY_DATA_DIR>/auth/users.json`
- `ABSTRACTGATEWAY_SESSIONS_FILE`: optional browser session registry path;
  defaults to `<ABSTRACTGATEWAY_DATA_DIR>/auth/sessions.json`
- `ABSTRACTGATEWAY_SESSION_TTL_S`: default browser session lifetime in seconds
  (default: 8 hours; bounded)
- `ABSTRACTGATEWAY_REMEMBER_SESSION_TTL_S`: browser session lifetime when an
  app requests "remember me" (default: 30 days; bounded)

### Protect reads vs writes

- `ABSTRACTGATEWAY_PROTECT_WRITE=1|0` (default: `1`)
- `ABSTRACTGATEWAY_PROTECT_READ=1|0` (default: `1`)
- `ABSTRACTGATEWAY_DEV_READ_NO_AUTH=1|0`  
  Dev escape hatch: allow unauthenticated reads **from loopback only**.

### Limits (abuse resistance)

- `ABSTRACTGATEWAY_MAX_BODY_BYTES` (default: `10MB`)  
  Applies to every mutating request. Oversized requests are **rejected** with
  `413` naming both sizes — bodies are never truncated. The default is sized for
  authored documents (a VisualFlow save is a whole workflow, not a small API
  payload), not just for abuse resistance.
- `ABSTRACTGATEWAY_MAX_ATTACHMENT_BYTES` (default: `25MB`)
- `ABSTRACTGATEWAY_MAX_BUNDLE_BYTES` (default: `75MB`)
- `ABSTRACTGATEWAY_MAX_CONCURRENCY` (default: `64`)
- `ABSTRACTGATEWAY_MAX_SSE` (default: `32`)

### Auth lockout (brute-force safety net)

- `ABSTRACTGATEWAY_LOCKOUT_AFTER` (default: `5`)
- `ABSTRACTGATEWAY_LOCKOUT_BASE_S` (default: `1.0`)
- `ABSTRACTGATEWAY_LOCKOUT_MAX_S` (default: `60.0`)

### Bearer tokens under a flood of unknown tokens

A bearer token that is not in the cache of successful checks is checked against every account
(one PBKDF2 of 260,000 iterations per account, about 0.12 s each). That check runs in its own pool
of two threads (`gw-auth-scan`), never on the event loop: cached tokens, browser sessions, `/api/health`
and every other request keep being answered while it works. Its queue has **no cap and no fairness**:
under a flood of unknown tokens, a valid token that is not cached yet (a terminal app's first request,
or the first one after the user registry changed) waits behind them. Measured with ten accounts: 30.8 s
behind 40 unknown tokens; 8 to 28 s under a trickle of 4 unknown tokens a second from an address that was
already locked out, because the lockout is checked after a credential is verified (the order the gateway
has always used, so a locked address never stops a valid credential from being recognised). Before this
pool, the same checks ran on the event loop and the whole gateway stood still for their duration (62 s for
the 40 tokens).

Refusing an already locked-out address before queuing its check would shorten that wait; it is not done,
because it changes the existing rule's order (a valid credential from a locked address would then be
refused until the lock expires).

### Audit log (write requests)

- `ABSTRACTGATEWAY_AUDIT_LOG=1|0` (default: enabled for writes)
- `ABSTRACTGATEWAY_AUDIT_LOG_MAX_BYTES` (default: `50MB`)
- `ABSTRACTGATEWAY_AUDIT_LOG_ROTATIONS` (default: `10`)
- `ABSTRACTGATEWAY_AUDIT_LOG_HEADERS` (comma-separated allowlist; default: `x-client-id,x-client-version,x-forwarded-for`)

### Reverse proxies

- `X-Forwarded-For` from a proxy on the gateway machine (loopback peer, such
  as `tailscale serve`) is always used for IP attribution (audit log) and
  lockout tracking. The `trust_proxy` setting (console: Network → *Reached through another address?* →
  *Trust proxies on other machines*; TUI: Connection screen checkbox; CLI:
  `abstractgateway network set --trust-proxy on|off`) extends that to a proxy
  on another machine. Read per request:
  it applies to the next request. Only when your own proxy sits in front of
  every request; otherwise any client chooses the address the gateway sees.
  The ephemeral tray token never honours it (raw socket peer only).
- Trust proxy follows one rule everywhere (IP attribution, lockouts, the
  same-machine rule and the network status): the saved setting first, and the
  `ABSTRACTGATEWAY_TRUST_PROXY` environment variable only while nothing is
  saved. Once the switch has been saved, the variable no longer applies to
  that data folder; use `abstractgateway network set --trust-proxy on|off`
  (see [Callers on this computer](#callers-on-this-computer)).

## Production checklist (minimal)

- Run behind TLS (reverse proxy) and bind `--host 127.0.0.1` (proxy in front) or lock down your network if binding `0.0.0.0`.
- Use a strong random token and list exact origins in `allowed_origins` (avoid public wildcards).
- Keep `ABSTRACTGATEWAY_SECURITY=1`.

## Related docs

- Configuration overview: [configuration.md](./configuration.md)
- API overview: [api.md](./api.md)
- FAQ: [faq.md](./faq.md)

## OpenAI API

The OpenAI-compatible API at `/v1` is stopped by default. In **Protected** mode a caller's API key is one of their account's named API keys (or, for compatibility, their gateway token), resolved by the security middleware. A named key is checked against a PBKDF2 hash with its fingerprint in the user registry and valid at `/v1` only (anywhere under `/api/gateway/`, sign-in included, it answers 401 and never counts as a guess), obeys its account's OpenAI API switch and Active state, and is revoked one at a time with effect at the next request; making, revealing or revoking one is an audit line (`openai_key_change`: action, name and fingerprint, never the key). Admins see every account's keys (never a key) and can revoke any; the gateway forwards authenticated requests to Core with its own internal credential, so a caller's token never reaches Core, and refused keys count toward the per-address lockout. **Open** mode serves direct local, LAN and VPN clients without a key, never through a proxy or in Internet mode, and Core keeps stored cloud-provider credentials for authenticated callers. **Who can connect** filters on the client address (the socket peer, or `X-Forwarded-For` from a proxy on this machine or a trusted proxy); **Anywhere** requires Internet mode with its acknowledgement and Protected. Request fields that would re-route a provider or carry a credential (`base_url`, `api_key`, `provider`, `headers`, ...) are refused with 400, so a caller cannot make the gateway connect to an address of its choosing. Browser pages without a key are limited to the accepted origins. Every request is one audit-log line naming the account and, for a named key, its name; it records the request and the response with credentials removed (the caller's key, the internal key and fields named like a credential read `[redacted]`), readable by an admin for every request and by each account for its own. See [openai-api.md](./openai-api.md).

**Owner reveal and its trade-off.** By default ("API keys can be revealed by their owner", an admin setting on the OpenAI API page) each named key is also stored encrypted at rest, so its owner, and only its owner, can reveal it again (`POST /api/gateway/me/openai-keys/{fingerprint}/reveal`; anyone else, admins included, gets `403 not_owner`; each reveal and each refused attempt is an audit line). The sealing is the email credentials' own: AES-256-GCM under the data folder's key file (`<data dir>/secrets/sealing.key`; the copies in `<data dir>/auth/openai_key_secrets/`), see [Sealed secrets](#sealed-secrets-one-key-file-per-data-folder). What that protects, honestly: a copy of the data folder without `secrets/` reveals nothing; a copy of the whole folder carries the key, and code running as the gateway's OS user can read it. Keys sealed by 0.13 with the keychain key say "Reveal unavailable: created before the key moved — create a new key" (Revoke still works). The alternative is show-once: with the setting off, every stored copy is erased at once and the gateway keeps only hashes, so a leak of the data folder or a backup never yields a usable key, at the cost that a forgotten key must be replaced in every app. Owner reveal suits a personal gateway, where the person who can read the data folder owns the keys anyway; turn it off for a shared or hosted gateway where data-folder leaks are the larger risk.

## Security incidents

Findings about the gateway's own security posture, newest first: what was exposed, since when, how it was
found, what was decided. The runtime incident ledger (unavailability, restarts) is a different thing (backlog 0943).

### 2026-10-29: scratch gateways wrote capability defaults into the operator's shared Core store

- **What happened**: during the model-residency audit, two scratch gateways (started directly with their own data
  dir, no `ABSTRACTCORE_CONFIG_DIR` / `ABSTRACTCORE_CONFIG_FILE` in their environment) answered the console's
  `PUT /api/gateway/config/capability-defaults/{kind}/{modality}` and wrote the routes into THE Core store,
  `~/.abstractcore/config/abstractcore.json` — the file the operator's own gateway on 8080 reads — not into their
  scratch dir. The operator's `input.text` (endpoint:airelay / gpt-5.6-terra, reasoning minimal) and
  `embedding.text` (lmstudio / text-embedding-qwen3-embedding-0.6b) rows were overwritten with the probe's models.
- **Effect**: the operator's gateway kept its in-memory routes (it was never restarted or chatted with), so no
  request was answered by the wrong model; a restart in that window would have booted on the probe's defaults.
  Scope: the operator's own machine; nothing left it.
- **Why**: by design the gateway ROOT is not a scope — an admin editing a default edits the source
  (`core_config._scoped_core_config_path`), and the source is resolved by AbstractCore's own resolver
  (`ABSTRACTCORE_CONFIG_FILE` / `ABSTRACTCORE_CONFIG_DIR`, else `~/.abstractcore/config/abstractcore.json`).
  The instances runner derives `<data dir>/core-config` for the children it starts (`instances.py`), but a gateway
  started by hand with a data dir and no `ABSTRACTCORE_*` variable shares the machine store with every other
  gateway on the machine. The audit harness set neither variable for its first runs.
- **Found**: 2026-10-29 ~14:00 by the auditor, reading the shared file after its own PUTs; reported to the lead.
- **Recovered**: the two rows were put back through the gateway's own writer
  (`core_config.save_gateway_capability_default`) at ~14:12 — `embedding.text` read back from the live 8080
  gateway's in-memory route, `input.text` from the profile that holds the relay URL; verified against
  `GET /api/gateway/config/capability-defaults` on 8080. Later probe runs set `ABSTRACTCORE_CONFIG_FILE` to a file
  under their scratch dir and the shared store stayed untouched (checked after each run).
- **Decision**: backlog 0979 — a gateway given a data dir never writes outside it: the Core config dir is derived
  from the data dir by default (as the instances runner already does), the machine store is used only by a
  gateway with no explicit data dir, and a test starts a gateway with a data dir, PUTs a capability default and
  asserts the shared store is byte-identical. Rule for every seat until then: a scratch gateway is started with
  `ABSTRACTCORE_CONFIG_FILE` (or `_DIR`) pointing inside its scratch dir.

### 2026-10-29: AbstractNote's 14 write routes had no authorization decision

- **Exposed**: with `abstractnote` installed (every install profile; the operator's instances) the gateway mounts
  `abstractnote.gateway.router` under `/api/gateway/note` (`abstractnote_seam.py`). Its 14 write routes
  (`POST .../claims/{claim_id}/retract`, `.../communities/recompute`, `.../entities/normalize`,
  `.../entities/{entity_id}/unmerge`, `.../insights/{note_id}/ack`, `.../notes/{note_id}/archive`,
  `.../notes/{note_id}/redate`, `.../processor/ensure`, `.../queue/{note_id}/priority`, `.../queue/{note_id}/retry`,
  `.../refile`, `.../review/{review_id}/confirm`, `.../tasks/{task_id}/close`, `PUT .../settings`) carried no
  `GATEWAY_ROUTE_POLICIES` row and were not on the contract test's user-level allowlist.
- **Effect**: no admin requirement applied, so every route was reachable by ANY signed-in principal (member or
  admin); an anonymous caller got 401 as for every other write. Each handler resolves the caller's principal and
  plane itself and acts on that plane's own notebook. In a plane of their own a member could only change their own
  notebook. In a SHARED plane (several accounts bound to one runtime, or an entity's plane) twelve routes are
  account-stamped, reversible knowledge edits; two act on the whole plane — `PUT /settings` (filing and answering
  models, schedules) and `POST /processor/ensure` (archives automations another account may have created and
  recreates them under the caller) — and a member could run them. Nothing was open to the unauthenticated.
- **Since**: the seam mount (checkpoint 840af7e9, 2026-10-22) with abstractnote 0.2.0 (the routes exist since
  2026-10-19). Gateway CI never installs abstractnote, so
  `tests/test_gateway_route_authorization_contract.py::test_every_write_route_has_an_explicit_authorization_decision`
  stayed green in CI and failed on every real install.
- **Found**: 2026-10-29 by a worker running that test on a machine with abstractnote installed; confirmed by the
  merge desk against the PyPI 0.2.0 wheel.
- **Decision** (PR #55): all 14 recorded user-level with the reason above; no runtime behaviour changed. An admin row
  would break the Note app for every member, so the shared-plane gate for `PUT /settings` and `POST /processor/ensure`
  (admin or the plane owner) is an abstractnote handler change (abstractnote backlog, 2026-10-29). Follow-up here:
  backlog 0972 (CI installs every seam package it mounts so the contract covers seam routes).
- **Rule since** (backlog 0972): a seam is covered by CI or it is not shipped. The CI test job installs every
  package a seam mounts (today `abstractnote>=0.2.0`, step "Install the seam packages") and
  `tests/test_gateway_seams_mounted.py` fails when one of them is not mounted in the route table the
  authorization contract walks, so a new seam write route without a decision is red in CI the day it lands.
