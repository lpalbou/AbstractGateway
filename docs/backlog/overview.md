# AbstractGateway Backlog Overview

## Status

AbstractGateway is a durable HTTP/SSE host for AbstractRuntime runs. The current
main-branch surface provides run start/schedule/input/history, durable
commands, ledger replay/streaming, artifacts, VisualFlow CRUD/publish,
workspace policy, provider and tool discovery, Runtime-owned direct voice TTS,
audio transcription, direct generated and edited image child-run artifacts,
direct generated music, provider-level and session-level prompt-cache controls,
optional embeddings/KG helpers with configurable memory stores, Runtime-backed
voice/vision/music discovery routes, explicit install/config profiles, and a
versioned thin-client capability contract for Flow, Assistant, Observer, Code,
and shared Gateway features.

The next planning focus is to make the gateway a premium control plane for thin
AI apps such as AbstractFlow, AbstractAssistant, AbstractObserver, and
AbstractCode. The gateway must report what is actually usable, keep
provider/runtime concerns server-side, and expose stable contracts that clients
can trust without importing local gateway packages.

## Counts

- Planned: 31
- Proposed: 67
- Completed: 69
- Deprecated: 5
- Recurrent: 0

2026-11-07: 1012 proposed (lean entity tile read + card cache, operator ask): proposed 56.

2027-01-01: 1222 and 1223 planned (the city feed; the swarm-lead app — operator
asks via the build program, under root ADRs 0058-0063): planned 30. 1224
proposed (default per-test timeout, from the disconnect-watch review):
proposed 65.
2027-01-02: 1225 planned (identifier-free refusals on every door — the
operator's word via the build program; 54-site census; strictly behind the
1222 lane): planned 31.
2027-01-02: 1226 proposed (project effort classes: prototype | standard |
fully-featured per project, time as the second dimension, tokens uncapped by
default, every triggered limit LOUD — first filed as "city budgets" from the
Paperclip deep-dive, reshaped the same day by the operator's ruling "it's
effort we want to spend on each project"; filing only, no build worded):
proposed 66.
2027-01-02: 1227 proposed (a failed service build hangs authenticated
requests with zero bytes instead of a typed error — observed live during the
1222 acceptance mount, boot6's ImportError; not yet root-caused): proposed 67.
2027-01-02: 1228 proposed (the Swarm tab's stand-up act only CREATES rungs —
re-using an existing room stops the run at the duplicate's 409 before
charter/asks/seats land; from the landing-3 adversarial review of 1223):
proposed 68.
2027-01-02: 1229 proposed (the console's sign-in burst wedges the worker
pools for minutes on an accounts-mode gateway — admin/users and
voice/defaults measured >200s each, heavy pool 4 busy + 14 queued with zero
drain over 60s; measured during the 1223 landing-4 drill, needs a
main-baseline repro): proposed 69.
2026-11-29: 1217 proposed (on Windows the gateway binds its port exclusively; security review of the local terminal sign-in): proposed 60.
2026-12-04: 1218 proposed (the Models tab lists a capability plugin's models that are not installed) and 1219 proposed (no host path in ledger answers; typed bodies for the music route's own 400s), both from the 0.27.0 review: proposed 62.
2026-12-04: 1220 proposed (the watchdog's re-check waits two ticks before calling a live loop hung; measured during the 0.27.0 release): proposed 63.
2026-11-07: 1011 completed (operator scope G4 for 0.21.0, unreleased): proposed 54, completed 71.
2026-11-07: 1012 completed (operator scope G5 for 0.21.0: GET /entities/{name}/tile + card cache, unreleased): proposed 54, completed 72.
2026-11-07: 1147 planned (P0: every installed workflow version stays loadable; new runs take the latest; a session resumes on its own version): planned 23.
2026-11-08: 1166 planned (session kinds automation + process; probes are processes, visits are conversations; operator ruling 11:45): planned +1.
2026-11-08: 1153 planned (run listing serves `error`; ledger error stored whole; from the Observer Board review): planned +1.
2026-11-08: 1147 moved to PROPOSED with the simple seam fix written first (operator: "too long, find a simpler solution"; a pointer stub stays in planned/ until the operator runs `git rm` on it); 1149 planned (keep-awake is a user setting: console, terminal, tray): planned 23 (+1 −1), proposed 55.
2026-11-07: 1011 proposed (notification emails render the automation's Markdown safely): proposed 55; 1010
2026-11-08: 1156 proposed (run listing stays fast under load; the long-lived process slowed to >60 s before the 01:20 restart): proposed +1.
2026-11-08: release/0.21.0 merged into main; counts recounted from the files (topic folders included, README/template excluded).


2026-11-06: recounted proposed items (53 existing, plus 1010 = 54), including
topic folders. Legacy date-named, three-digit and unnumbered files remain flagged
for dedicated filename hygiene; 1010 is unique across lifecycle directories.
Agora was unavailable at intake; 1010's hub mirror remains pending.

<!-- 2026-11-03: 1008 and 1009 filed completed (salvaged from PR #22, there 0962 and 0966): completed 70. 2026-10-29: 0979 planned (shared Core store incident; merge desk). 2026-10-29: 0976 planned; Planned recomputed from the directory (16 listed, 19 files). 0967 filed completed, 0968 planned (ADR 0002). Counts recomputed from the directories on 2026-08-29 while filing
     0234. They had drifted (planned 0→1, proposed 30→38, completed
     20→22) across earlier passes that added items without updating this
     block; the skill treats count drift as a real backlog bug to fix in
     the same pass rather than carry. The Proposed Items table below
     still lists fewer rows than the directory holds — untabled items
     are a separate hygiene pass, flagged rather than silently
     backfilled.
     Recomputed again on 2026-09-26 while filing 0928-0930: planned 2→5,
     proposed 39→40 (drift carried from an earlier untracked addition).
     Recomputed on 2026-09-27 while completing 0928: the directory held 6
     planned files (0934, the uninstall process-tree item, had been added
     without a count update); after the 0928 move, planned = 5 and
     completed = 23. 0934 is still missing from the Planned Items table
     below (flagged, not backfilled in this pass).
     2026-10-08: 0846 completed (R16.2) -> planned 4, completed 24.
     2026-10-27: recounted from the directories while filing 0945 (completed
     directly): planned 7, proposed 44, completed 26, deprecated 1.
     2026-10-28 (0.16.0 release): 0946, 0947 and 0949 completed; recounted from the
     directories: planned 8, proposed 46, completed 29, deprecated 1.
     2026-10-28 (backlog wave follow-ups): recounted from the directories: completed 30
     (one more than the note above); +3 planned for 0951 (typed runs, root 1063), 0952
     (concurrency suite and benchmark, root 1064) and 0953 (service lifecycle, from
     0945's follow-up note): planned 11, proposed 46, completed 30, deprecated 1.
     Same day: +1 planned for 0954 (live token text on the replay view stream): planned 12.
     Same day: +1 planned for 0955 (TTS model not downloaded answers 500, E2E defect D5): planned 13.
     Same day (0.17.1): 0956 filed and completed directly (console islands resync): completed 31.
     Same day: +4 planned for 0957-0960 (fresh-Linux release test: linger hint, setup engine pick,
     default voice at first use, llama.cpp card copy): planned 17.
     Same day (0.17.2): 0961 filed and completed directly (fresh-Linux fixes): completed 32; 0960 completed
     by it (completed 33); 0959 deprecated as merged into 0955 (operator rule: no auto-download, no 500);
     recounted from the directories: planned 15, proposed 46, completed 33, deprecated 2. -->

## Priority Bands

- Completed: 69 capability discovery and thin-client feature gating.
- Completed: 69 AbstractFlow gateway-first editor contract and validation.
- Completed: 69 Gateway-owned session prompt-cache lifecycle.
- Completed: 69 Generated-media artifact and direct image contract.
- Completed: model residency truth, truthful media residency, durable bloc prompt-cache exposure, direct music contract truth, and Runtime boundary cleanup for workspace/comms/Telegram.
- Completed: install profiles and configuration entrypoint.
- Completed: memory store resolver and TripleStore abstraction.
- Completed: Core-backed Voice/Vision catalog proxy endpoints.
- Completed: provider-private prompt-cache save/load migration via Runtime.
- Completed: Gateway-owned thin-client catalog envelope normalization.
- Completed: Gateway-owned thin-client surface readiness summary.

## Next Recommended Work

A 2026-07-05 adversarial review (three code/security/product reviewers plus
dedicated design reviews of the ops suite and SSE streaming) produced a phased
roadmap now captured as proposed items `0059`-`0081`. The prior inward
contract/boundary work is largely complete; the review's finding is that effort
should shift to (a) restoring truth the code has drifted from, (b) making the
already-shipped hosted multi-user mode safe and durable, (c) unblocking velocity
and shrinking the trust surface, and (d) letting external clients cross the
contract boundary.

Recommended sequencing:

- Phase 0 (truth and footguns): `0059` import boundary + abstractcore regression,
  `0060` fail-closed auth/network defaults, `0061` documentation/contract truth.
- Phase 1 (safe + durable hosted multi-user): `0084` per-user RBAC + workspace
  grants, `0062` tenant execution isolation tiers (depends on `0084`), `0063`
  eager run rehydration + runner lock-retry, `0064` per-principal quotas +
  retention, `0065` auth DoS hardening, `0079` secret-at-rest + ledger-redaction,
  `0080` audit reads/integrity + session signature.
- Phase 2 (velocity + trust surface): `0066` decompose the router, `0067` ops
  suite boundary + durable execution (layer C with `0083`), `0068` externalize
  console, `0069` unified settings + generated config docs, `0070` authorization
  contract test + exception audit (COMPLETED 2026-07-21), `0081` failure-mode
  test suite, `0083` agentic orchestration parity to retire codex.
- Phase 3 (adoptability): `0071` client SDKs, `0072` conformance kit + frozen
  event vocabulary, `0073` webhooks/event egress, `0074` OpenAI-compatible
  facade, `0082` ledger replay integrity + durable cursor (prerequisite spike),
  then `0075` event-driven ledger streaming.
- Phase 4 (scale + hosted viability, behind explicit triggers): `0076` scale-out
  runner leasing + durable-log tail, `0077` usage metering/analytics, `0078`
  premium-control-plane SLOs + deprecation policy.

The pre-existing deeper provider/backend truth item (`0055`) and the three
older proposed items remain valid and are folded into the phases above where
relevant.

## Planned Items

Resources track (operator, completed 2026-10-30): [0980/0981](completed/resources/README.md) implement the graphical dashboard inside the shared AbstractUIC shell, handle unified RAM versus dedicated VRAM, and add isolated host probes. Implementation receipts: `ee918dc9`, `dfc72e6f`; 124 tests and 96 browser checks pass; two pre-existing Runtime-gated failures are recorded in the reports. Retained history/serving metrics remain [proposed as 0982](proposed/0982_resources_retained_history_and_serving_metrics.md). Counts above were reconciled against lifecycle files (excluding topic README indexes); legacy filename hygiene is outside this change. Deployed locally on 2026-10-30 through the existing graceful restart; live health, metrics and shared widgets verified (deployment Runtime 0.15.3).

Priority P1: user-scoped MCP credentials and access (0936), requested after the shared RAGnarok demo.
Priority P1: push every registered device (0940) — the phone-first rule leaves a watch away from its iPhone without alerts (operator, 2026-10-26); review by Fable + an adversarial architect before code.

| Item | Acceptance summary |
| --- | --- |
| [1153 Run listing serves the error; ledger error whole](planned/1153_run_listing_serves_the_error_and_the_ledger_error_is_whole.md) | P1; ADR 0054; the listing hard-codes `error: None` (routes/gateway.py ~10244); part of the current release. |
| [1166 Session kinds: automation and process; probes are processes; visits are conversations](planned/1166_session_kinds_automation_and_process_probes_are_processes_visits_are_conversations.md) | P1; operator ruling 2026-11-08: kinds = conversation, docs, notes, automation, process; migration by workflow; listing rows carry the kind; Code/Observer chips; part of the current release (root 1063 is the full design). |
| [1149 Keep-awake is a user setting](planned/1149_keep_awake_is_a_user_setting.md) | P1; operator 2026-11-08: console + terminal + tray switch, live, default on; part of the current release. |
| [1147_every_installed_workflow_version_stays_loadable.md](proposed/1147_every_installed_workflow_version_stays_loadable.md) | PROPOSED since 2026-11-08 (simple seam fix first). Was: P0. Only the installed AbstractNote (and shipped) bundle version loads, so old sessions, waiting runs and pinned automations break on every upgrade (live: Notes processor FAILED 2026-11-07 on `abstractnote@0.3.0:note-drain`). Keep every served version write-once in the data dir and load it; new runs and unversioned automations take the installed latest; resumes use the exact version; a missing one is a typed `workflow_version_unavailable` with the recovery. Companion: abstractnote 0041. |
| [0968_model_host_stage_2_remaining_engines_and_mcp.md](planned/0968_model_host_stage_2_remaining_engines_and_mcp.md) | Model host stage 2 (ADR 0002): direct speech routes, embeddings, tool-built providers and MCP into the child; the 0944 load drill; console controls |
| [0940_push_every_registered_device.md](planned/0940_push_every_registered_device.md) | Every active registration of the account is pushed (phones and watches), filtered only by a Notify me alert's channels; one rule in docs/tests; hardware check of the wrist; Fable + adversarial review recorded first. |
| [0936_mcp_user_credentials_and_access.md](planned/0936_mcp_user_credentials_and_access.md) | Admin-approved servers and user grants, optional shared tokens, personal token overrides, per-user activation and connection status across Assistant clients. |
| [0941_endpoint_image_models_through_the_vision_registry.md](planned/0941_endpoint_image_models_through_the_vision_registry.md) | Recognise an endpoint's image models by name and aliases through AbstractVision's registry (its 0025) instead of prefixes; the endpoint's own word still first. |
| [0950_cancel_a_running_synthesis.md](planned/0950_cancel_a_running_synthesis.md) | A running `/voice/tts` synthesis can be cancelled: a cancel token from the route (client disconnect, explicit cancel) through the runtime voice facade to the AbstractVoice engines, checked between sentences; root 1060. |
| [0951_typed_runs_listing_filters_and_migration.md](planned/0951_typed_runs_listing_filters_and_migration.md) | P1. Every gateway start path stamps the runtime's `run_type` + `origin.surface`; `/runs` and search filter on them; `session_kinds.json` folded into the index; one resumable backfill; root 1063, runtime 0858. |
| [0952_concurrency_correctness_suite_and_benchmark.md](planned/0952_concurrency_correctness_suite_and_benchmark.md) | P1. N users x M sessions on a real server: no cross-talk, gap-free `seq`, complete SSE, tool-policy isolation, each red under an injected fault; p50/p95/p99 + throughput + memory benchmark with a CI smoke gate; root 1064. |
| [0953_service_lifecycle_stop_entity_threads_and_gc_freeze.md](planned/0953_service_lifecycle_stop_entity_threads_and_gc_freeze.md) | P1. A stopped service stops and joins its entity chat/visit/repair threads; re-freeze after eviction so evicted services are collected; flat threads/RSS over 20 rebuilds (0945 follow-up). |
| [0954_live_token_text_on_the_replay_view_stream.md](planned/0954_live_token_text_on_the_replay_view_stream.md) | P1. `/view/stream` carries ephemeral `text` frames from `LiveDeltaHub` (not persisted, superseded by the committed message), or clients keep `/ledger/stream` alongside until then; regression found by the Assistant desktop migration; root 0993, runtime 0854/0859. |
| [0955_tts_model_not_downloaded_typed_answer.md](planned/0955_tts_model_not_downloaded_typed_answer.md) | P1. A TTS model whose engine is installed but whose files are not downloaded (fresh-install default `supertonic-3`) answers a typed 409 `model_not_downloaded` with the model id and the `POST /models/download` action instead of HTTP 500; catalog marks `downloaded`; red test; E2E defect D5 on 0.17.0. |
| [0957_service_enable_says_when_linger_is_off.md](planned/0957_service_enable_says_when_linger_is_off.md) | P1. On Linux, `service enable` drops the linger note: with `Linger=no` the user service stops at SSH logout and never starts at boot; print `sudo loginctl enable-linger <user>` when lingering is off, and show it under the consoles' switch. |
| [0958_setup_recommends_an_installed_text_engine.md](planned/0958_setup_recommends_an_installed_text_engine.md) | P1. The setup guide recommends LM Studio (not installed, no desktop) on a Linux/NVIDIA server where llama.cpp and vLLM are Ready; recommend the installed engine (core seam). |
| [0969_instances_registry_file_lock.md](planned/0969_instances_registry_file_lock.md) | P3. `instances.json` slot assignment is guarded by a threading lock only: two installers started in the same second can draw the same slot; add an inter-process file lock (merge desk review of #37). |
| [0974_console_resyncs_its_vendored_kit_to_ui_kit_0_9_6.md](planned/0974_console_resyncs_its_vendored_kit_to_ui_kit_0_9_6.md) | P1. The console's vendored kit (`console_islands.py`, kit 0.9.4) is behind ui-kit 0.9.6: its approval card still shows the pre-0068 rendering. Re-sync it and add a CI-visible pin. Done when the console's approval card reads in words on 8443/8080 at a stated sha. |
| [0976_console_about_adopts_the_kit_about_dialog.md](planned/0976_console_about_adopts_the_kit_about_dialog.md) | P2. The console About (local dialog with the update controls) becomes the kit `AfAboutDialog` with the controls as `about.extra`, once AbstractUIC #37 is released and the islands are resynced. Done when the operator's instance shows the kit About and its update controls work. |
| [0978_one_weights_copy_and_the_visible_model_queue.md](planned/0978_one_weights_copy_and_the_visible_model_queue.md) | P0. Core ADR 0011, the gateway half: gateway-side generations borrow the principal's pool (R2), one copy after a model-host restart, the pool fields and the queued sentence on the Models row, `/api/health`, chat status and `/v1`; the audit probe as a test; the 1064 benchmark with real models. |
| [0977_console_browser_tests_expect_the_old_first_screen.md](planned/0977_console_browser_tests_expect_the_old_first_screen.md) | P2. The console's four browser tests fail on main since the first-run onboarding: a fresh gateway opens on the setup screen; drive the setup (or start claimed), assert the setup screen once, wire the lane into CI. |
| [0972_ci_installs_seam_packages_so_the_route_contract_covers_them.md](planned/0972_ci_installs_seam_packages_so_the_route_contract_covers_them.md) | P1 (security). Gateway CI installs only `.[dev]`, so the routers it mounts from other packages (abstractnote) never exist in CI: the route authorization contract stayed green while 14 note write routes had no decision on every real install (security incident 2026-10-29, PR #55). Install every seam package in CI and assert the seam is mounted. |
| [0979_gateway_with_a_data_dir_never_writes_outside_it.md](planned/0979_gateway_with_a_data_dir_never_writes_outside_it.md) | P1 (security). A gateway started with an explicit data dir derives its Core config dir from it (the instances runner's rule) unless `ABSTRACTCORE_CONFIG_DIR`/`_FILE` is set; only a gateway with no data dir uses the machine store; a test PUTs a capability default with a data dir and asserts `~/.abstractcore/config/abstractcore.json` is unchanged (red without the fix); every path the gateway writes is listed in docs/configuration.md. From the 2026-10-29 incident (docs/security.md). |
| [0233_real_run_cancellation.md](planned/0233_real_run_cancellation.md) | Cancel aborts the in-flight generation (cross-package; see the framework-root master item). |
| [0929_automations_v2_external_event_admission.md](planned/0929_automations_v2_external_event_admission.md) | Automations v2: authenticated, idempotent external event admission into the runtime's durable inbox, event-kind trigger sources exposed, terminal-run chaining reconciled across restarts. Requires 0928 and the runtime v2 inbox. |
| [0930_console_automations_inventory_and_controls.md](planned/0930_console_automations_inventory_and_controls.md) | Phase after v1: console lists automations, pauses/resumes/archives them with visible outcomes, and labels legacy schedules distinctly. Requires 0928. |
| 0934 | [`service uninstall` waits for the gateway process tree](completed/0934_service_uninstall_waits_for_the_gateway_process_tree.md) | completed 2026-10-29 (unreleased) | the tree is captured before `bootout`/`disable --now`, waited for, then TERM/KILL; reported; fails naming survivors; XDG autostart stopped too |

## Proposed Items

| Item | Promotion criteria |
| --- | --- |
| [1227 A failed service build hangs authenticated requests](proposed/1227_a_failed_service_build_hangs_authenticated_requests.md) | P1 bug, observed live 2027-01-02 (boot6 of the 1222 acceptance mount): a build that raises leaves every authenticated request hanging with zero bytes while health answers; promote with a red gate — the next request answers a typed error in bounded time. |
| [1228 The stand-up act cannot address an existing rung](proposed/1228_the_standup_act_cannot_address_an_existing_rung.md) | Normal UX gap from the landing-3 review of 1223: the act only creates rungs, so re-using a standing room 409s before charter/asks/seats land. Promote with the lane owner's word; exit = explicit continue-past-409 opt-in or a third "into an existing room" act — never a silent skip. |
| [1229 The console's sign-in burst wedges the worker pools for minutes](proposed/1229_console_signin_burst_wedges_the_worker_pools_for_minutes.md) | P1-smelling, measured live (accounts rig): admin/users and voice/defaults >200s each, heavy pool zero drain over 60s, every later door queued minutes; client aborts hide it from [SLOW]. Promote after a main-baseline repro; exit = listing doors never build planes or probe synchronously + a bounded-time red gate. |
| [1226 Project effort classes: prototype / standard / fully-featured](proposed/1226_project_effort_classes.md) | Normal priority, strictly behind the 1222 lane; promote only on the operator's word. Effort class per project shapes depth/iteration/polish; time ("finish in X hours/days") is the second dimension; tokens uncapped by default; every limit that triggers is LOUD — silent truncation is an ADR violation. Prior art: abstractflow's quick/standard/thorough effort profiles. |
| [1217 On Windows the gateway binds its port exclusively](proposed/1217_on_windows_the_gateway_binds_its_port_exclusively.md) | P2 security hardening; promote with a Windows CI job (no Windows machine here); inferred by the 2026-11-29 security review, not reproduced. |
| [1156 Run listing stays fast under load](proposed/1156_run_listing_stays_fast_under_load.md) | P1 investigation; the 3-hour-old process answered the listing in >60 s under swap pressure, a fresh one in 0.15 s (2026-11-08). |
| [0989 Native stack capture](proposed/0989_native_stack_capture_crash.md) | Isolate native exit 139 coinciding with signal dumping before modifying diagnostics; existing supervisor recovered. |
| [0990 Console startup contention](proposed/0990_console_startup_workflow_contention.md) | Measure workflow compilation/GIL and initial discovery work before choosing cold-start improvements; warm catalog fix delivered in 0986. |
| [0982 Retained history and serving metrics](proposed/0982_resources_retained_history_and_serving_metrics.md) | Promote after retention/access/overhead and Runtime serving-metric ownership are agreed; browser-local history is insufficient for the operator. |
| [0939_sessions_index_with_exact_counts.md](proposed/0939_sessions_index_with_exact_counts.md) | A sessions index (one row per conversation with exact turn and tool-call counts, kept as runs end) so no client groups capped run pages; the iPhone's "1+" and the watch's undercount go away. Promote when the gateway seat picks the aggregate's home. |
| [0938_ai_identity_presentation_avatar_voice_image.md](proposed/0938_ai_identity_presentation_avatar_voice_image.md) | One presentation record per AI (avatar design, voice, optional image) held by the runtime and served by the gateway, so every client shows and speaks the same identity. Promote when the runtime and gateway seats agree on the record's home and the two routes. |
| [0937_session_titles_written_by_the_model.md](proposed/0937_session_titles_written_by_the_model.md) | A session title written by the model after its first answer, into the existing `title` tag; clients change nothing. Promote when the operator asks or assistant 0006 needs it. |
| [0935_per_principal_provider_access_policy.md](proposed/0935_per_principal_provider_access_policy.md) | Admin-selected provider access for human and entity principals. Promote when prioritized and policy/revocation semantics are settled; enabled admin providers stay shared by default until then. |
| [2026-05-09_abstractflow_draft_spaces_and_ephemeral_runs.md](proposed/2026-05-09_abstractflow_draft_spaces_and_ephemeral_runs.md) | Remaining optional hardening: draft-bundle cleanup and default memory-scope isolation; run-tree purge is implemented. |
| [2026-05-13_shared_identity_context.md](proposed/2026-05-13_shared_identity_context.md) | Promote when shared identity/session context becomes an active Gateway contract decision instead of exploratory design work. Related: `0062`, `0064`. |
| [0055_gateway_provider_backend_readiness_truth_for_thin_clients.md](proposed/0055_gateway_provider_backend_readiness_truth_for_thin_clients.md) | Promote when Runtime/Core can supply selected backend/provider/model and stable degraded-state truth for Gateway to relay to thin clients. |
| [offline_first_gateway_connectivity.md](proposed/offline_first_gateway_connectivity.md) | Promote when offline-first connectivity guarantees become a near-term product commitment. |
| [0059_enforce_gateway_import_boundary_and_fix_abstractcore_regression.md](proposed/0059_enforce_gateway_import_boundary_and_fix_abstractcore_regression.md) | Phase 0. Promote now for the CI guard + ledger correction; facade migration when Runtime adds a config facade. |
| [0060_fail_closed_auth_and_network_defaults.md](proposed/0060_fail_closed_auth_and_network_defaults.md) | Phase 0. Promote now; catastrophic-downside, near-zero-cost footguns. |
| [0061_documentation_truth_and_contract_consistency.md](proposed/0061_documentation_truth_and_contract_consistency.md) | Phase 0. Promote now; cheapest trust repairs. |
| [0062_tenant_execution_isolation_tiers.md](proposed/0062_tenant_execution_isolation_tiers.md) | Phase 1. Promote Tier 1 with 0084 (safety floor for shipped multi-user); Tier 2/3 sandboxing with untrusted-tenant commitment. Admins run unsandboxed; regular users sandboxed. |
| [0084_user_rbac_and_workspace_grants.md](proposed/0084_user_rbac_and_workspace_grants.md) | Phase 1 foundation. Promote with 0062 Tier 1 — per-user rwx workspace grants are the policy ceiling execution isolation enforces. |
| [0063_eager_run_rehydration_and_runner_lease_retry.md](proposed/0063_eager_run_rehydration_and_runner_lease_retry.md) | Phase 1. Promote lock-retry now; eager rehydration with per-principal lifecycle work. |
| [0064_per_principal_quotas_and_nondraft_retention.md](proposed/0064_per_principal_quotas_and_nondraft_retention.md) | Phase 1. Promote with 0062 Tier 1. |
| [0065_auth_dos_hardening_token_index_and_rate_limits.md](proposed/0065_auth_dos_hardening_token_index_and_rate_limits.md) | Phase 1. Promote with hosted multi-user hardening. |
| [0066_decompose_gateway_router_god_module.md](proposed/0066_decompose_gateway_router_god_module.md) | Phase 2. Promote after Phase 0; unblocks most other work. |
| [0067_self_hosting_ops_suite_boundary.md](proposed/0067_self_hosting_ops_suite_boundary.md) | Phase 2. Promote layer A (trust-domain) now; B with 0066; C with 0083 when durable self-evolution is prioritized. |
| [0068_externalize_console_static_assets.md](proposed/0068_externalize_console_static_assets.md) | Phase 2. Promote with/after 0066. |
| [0069_unified_gateway_settings_and_generated_config_docs.md](proposed/0069_unified_gateway_settings_and_generated_config_docs.md) | Phase 2. Promote after 0066 or independently. |
| [0071_official_client_sdks_render_kit.md](proposed/0071_official_client_sdks_render_kit.md) | Phase 3. Promote after/with 0072. |
| [0072_client_conformance_kit_and_frozen_event_vocabulary.md](proposed/0072_client_conformance_kit_and_frozen_event_vocabulary.md) | Phase 3. Promote with or just before 0071. |
| [0073_run_lifecycle_webhooks_event_egress.md](proposed/0073_run_lifecycle_webhooks_event_egress.md) | Phase 3. Promote after 0075 (efficient triggering) or with a poll-based trigger. |
| [0074_openai_compatible_facade.md](proposed/0074_openai_compatible_facade.md) | Phase 3. Promote after 0071/0072 or as a demo spike. |
| [0075_event_driven_ledger_streaming.md](proposed/0075_event_driven_ledger_streaming.md) | Phase 3. The single-node part shipped (`ledger_tail.py`, the append subscription; see its 2026-10-27 note); the multi-worker bridge follows demand (0076 triggers). |
| [0082_ledger_replay_integrity_and_durable_cursor.md](proposed/0082_ledger_replay_integrity_and_durable_cursor.md) | Phase 3 prerequisite. Durable cursor (per-run `seq` on every store, JSONL included), `migrate.py` keeping seq and the I1-I5 harness land with 0947 / runtime 0853 (2026-10-27 note); complete it when those merge. |
| [0083_agentic_orchestration_parity_to_retire_codex.md](proposed/0083_agentic_orchestration_parity_to_retire_codex.md) | Phase 2/3 enabler. Promote when durable self-evolution (0067-C) is prioritized; primarily AbstractRuntime/AbstractAgent work that lets the framework retire the codex subprocess. |
| [0076_scale_out_runner_leasing_and_durable_log_tail.md](proposed/0076_scale_out_runner_leasing_and_durable_log_tail.md) | Phase 4. Promote only when explicit scale triggers are measured. |
| [0077_usage_metering_quotas_analytics.md](proposed/0077_usage_metering_quotas_analytics.md) | Phase 4. Promote when hosted use goes beyond trusted teams. |
| [0078_premium_control_plane_slos_and_deprecation_policy.md](proposed/0078_premium_control_plane_slos_and_deprecation_policy.md) | Phase 4. Promote early once 0075 yields real single-node numbers. |
| [0079_secret_at_rest_encryption_and_ledger_redaction_audit.md](proposed/0079_secret_at_rest_encryption_and_ledger_redaction_audit.md) | Phase 1. Promote with hosted multi-user hardening. |
| [0080_audit_reads_integrity_and_session_signature.md](proposed/0080_audit_reads_integrity_and_session_signature.md) | Phase 1. Promote with hosted multi-user hardening. |
| [0081_failure_mode_test_suite.md](proposed/0081_failure_mode_test_suite.md) | Phase 2. Promote alongside 0063/0075 or incrementally now. |
| [0085_runner_lock_adversary_followups.md](proposed/0085_runner_lock_adversary_followups.md) | Hardening residue of the 2026-07-11 runner-lock handover (adversary F3-F13, non-blocking; P0/P1 already fixed + pinned). Runner items (F3-F8) promotable any time — each is small + testable; launcher items (F9-F13) need observer/flow coordination on their duplicated script copies. |
| [0234_deny_verb_for_run_tool_policy.md](proposed/0234_deny_verb_for_run_tool_policy.md) | Promote when a thin client commits to shipping the default-stance permission model — AbstractCode has asked (2026-08-28) and its client half is blocked on this. Verified gap: the run policy's two lists are both allow-shaped (`require_approval_tools` means ASK, not REFUSE), so "deny all", "deny + whitelist" and "approve + blacklist" are not expressible on the wire. |

## Completed Work Ledger

| Item | Original path | Completed path | Outcome | Validation |
| --- | --- | --- | --- | --- |
| 1012 Lean entity tile read and card cache (completed 2026-11-07, unreleased) | `proposed/1012_entity_tile_lean_read_and_card_cache.md` | [completed/1012_entity_tile_lean_read_and_card_cache.md](completed/1012_entity_tile_lean_read_and_card_cache.md) | `GET /entities/{name}/tile` (advertised as `reads.tile` / `common.entities.tile`) + engine card cache keyed by home, memory db file and journal seq | tests/test_gateway_entity_tile.py (10 mutants red); warm tile 3-9 ms vs card 175-552 ms on copies of real homes |
| 1011 Notification emails render the model's Markdown safely (completed 2026-11-07, unreleased) | `proposed/1011_notification_email_renders_model_markdown.md` | [completed/1011_notification_email_renders_model_markdown.md](completed/1011_notification_email_renders_model_markdown.md) | CommonMark with raw HTML off, http/https/mailto links only, images as links, inline styles, fixed-width layout; plain part and title unchanged; digest stays plain | `tests/test_gateway_email_markdown.py` 26 passed, mutation-checked (html=True, no allowlist); 600/400 px renders |
| 1009 Post-start run update and push dispatcher wait races (completed 2026-11-03, unreleased) | (filed completed; was 0966 on PR #22) | [completed/1009_post_start_run_update_and_push_wait_races.md](completed/1009_post_start_run_update_and_push_wait_races.md) | Post-start load-modify-saves under the run's mutation lock; push change tokens taken before the reads | each new test red without its fix |
| 1008 `/v1` reuses the pool's resident model: gateway-level test (completed 2026-11-03, unreleased) | (filed completed; was 0962 on PR #22) | [completed/1008_v1_reuses_the_pools_resident_model_test.md](completed/1008_v1_reuses_the_pools_resident_model_test.md) | Test only; the fix is AbstractCore 2.31.1 (0859), under main's floor | `tests/test_v1_reuses_resident_model.py` 2 passed |
| 1006 App cards: registration template, families, illustrations (completed 2026-11-01, uncommitted) | `planned/1006_app_cards_registration_template_and_families.md` | [completed/1006_app_cards_registration_template_and_families.md](completed/1006_app_cards_registration_template_and_families.md) | One registry template for every app card (description, mark, illustration, family); the Assistant is one card with browser and desktop launchers; illustrations served at `/console/assets/apps/`. | 11 new tests (mutation-checked), suite failures identical to HEAD, Chrome 1280/390 checks on a disposable gateway. |
| 1005 Accounts action containment (completed 2026-10-30, unreleased) | `planned/1005_accounts_action_layout_containment.md` | [completed/1005_accounts_action_layout_containment.md](completed/1005_accounts_action_layout_containment.md) | Eight accessible actions remain inside rows; remaining-width text columns and responsive cards. | `04a3f981`; 121 Accounts browser assertions, 19 focused tests and healthy live dark/light/touch redeploy; [evidence](../../design/accounts-layout-1005/REVIEW.md) records the unrelated stale catalogue assertion. |
| 1004 Primary provider and capability filters (completed 2026-10-30, unreleased) | `planned/1004_models_primary_provider_and_capability_filters.md` | [completed/1004_models_primary_provider_and_capability_filters.md](completed/1004_models_primary_provider_and_capability_filters.md) | Two primary toolbar rows; visible Provider/Capability; no duplicate Status facet. | `2dd60d51` / `a6529057`; 51 focused tests, 286 browser assertions and healthy live redeploy; [evidence](../../design/model-filters-1004/REVIEW.md). |
| 1003 Single-line model headers (completed 2026-10-30, unreleased) | `planned/1003_single_line_model_headers.md` | [completed/1003_single_line_model_headers.md](completed/1003_single_line_model_headers.md) | One header row; recommendation beside the build; narrow internal scroll. | `046f49fe`; 51 checks, 264 browser assertions and healthy live redeploy; [evidence](../../design/model-headers-1003/REVIEW.md). |
| 1002 Local catalogue overview (completed 2026-10-30, unreleased) | `planned/1002_catalogue_overview_and_local_browsing.md` | [completed/1002_catalogue_overview_and_local_browsing.md](completed/1002_catalogue_overview_and_local_browsing.md) | One local read, explicit online discovery, readable primary-build cards and counted comparison controls. | `5c766ce3`; 51 tests, 262 browser assertions and healthy live dark/light/mobile/touch redeploy; [evidence](../../design/catalogue-overview-1002/REVIEW.md). |
| 1001 Full models by default (completed 2026-10-30, unreleased) | `planned/1001_models_only_with_advanced_asset_filter.md` | [completed/1001_models_only_with_advanced_asset_filter.md](completed/1001_models_only_with_advanced_asset_filter.md) | Supporting assets in advanced type filters; coherent Downloaded scope, URLs/counts and declared adapter metadata. | `72079bc2` / `5abd3123`; 38 checks, 248 browser assertions and healthy live dark/light/mobile/touch redeploy; [evidence](../../design/model-types-1001/REVIEW.md). |
| 1000 Discovered catalogue cards (completed 2026-10-30, unreleased) | `planned/1000_render_discovered_catalog_assets.md` | [completed/1000_render_discovered_catalog_assets.md](completed/1000_render_discovered_catalog_assets.md) | Typed cached assets, honest completeness/fit/default actions, no live uncatalogued inventory. | `9021af01`; 35 unit checks, 240 browser assertions; healthy live dark/light/mobile/touch redeploy; [evidence](../../design/catalog-assets-1000/REVIEW.md). |
| 0999 Toolbar and capability matrix (completed 2026-10-30, unreleased) | `planned/0999_models_toolbar_and_capability_matrix.md` | [completed/0999_models_toolbar_and_capability_matrix.md](completed/0999_models_toolbar_and_capability_matrix.md) | Machine in resource widget, refresh after Filters, shorter search, Downloaded label and fixed capability columns. | `cde6956e`/`4a69ff88`; focused gates, 222 browser assertions and healthy live dark/light/320px/touch redeploy; [evidence](../../design/model-matrix-0999/REVIEW.md). |
| 0998 Recommendation and one library toggle (completed 2026-10-30, unreleased) | `planned/0998_model_recommendation_badge_and_single_library_toggle.md` | [completed/0998_model_recommendation_badge_and_single_library_toggle.md](completed/0998_model_recommendation_badge_and_single_library_toggle.md) | Visible Recommended badge; one quick toggle; Core catalogue adoption. | `334dd3bb`; 36 tests, 214 browser assertions and healthy live redeploy; [evidence](../../design/model-library-catalog-0998/REVIEW.md). |
| 0997 Model count and inline status (completed 2026-10-30, unreleased) | `planned/0997_models_count_and_inline_fit_status.md` | [completed/0997_models_count_and_inline_fit_status.md](completed/0997_models_count_and_inline_fit_status.md) | Model-only summary; downloaded/resident icons and fit labels stay on one line. | `55763bab`; 35 tests, 212 browser assertions and healthy live dark/light/mobile redeploy; [evidence](../../design/model-count-status-0997/REVIEW.md). |
| 0996 Explain capability badges (completed 2026-10-30, unreleased) | `planned/0996_explain_model_capability_badges.md` | [completed/0996_explain_model_capability_badges.md](completed/0996_explain_model_capability_badges.md) | Useful explanations for all nine capabilities, native/prompted tools and individual keyboard access. | `c332731e`; 34 tests, 208 browser assertions and healthy live dark/light/mobile redeploy; [evidence](../../design/model-capabilities-0996/REVIEW.md). |
| 0995 Tooltip clarity and quick downloaded filter (completed 2026-10-30, unreleased) | `planned/0995_readable_tooltip_content_and_quick_downloaded_toggle.md` | [completed/0995_readable_tooltip_content_and_quick_downloaded_toggle.md](completed/0995_readable_tooltip_content_and_quick_downloaded_toggle.md) | Shared structured, relevant fit/host/residency tooltips; synchronized Downloaded only switch. | Gateway `15a26edc`, kit `3833355`; 182 catalog and 122 Resources browser assertions, shared guards and healthy live dark/light/mobile redeploy; [evidence](../../design/model-tooltips-0995/REVIEW.md). |
| 0994 Model signals and brands (completed 2026-10-30, unreleased) | `planned/0994_models_header_order_fit_default_and_brand_marks.md` | [completed/0994_models_header_order_fit_default_and_brand_marks.md](completed/0994_models_header_order_fit_default_and_brand_marks.md) | Exact icon/parameter/chevron order, coloured input vision, Fits on by default, shared manufacturer marks. | `9fd6038a`/`b3908d01`, kit `4d0347e`; 162 browser assertions, sync/kit guards and healthy live redeploy; [evidence](../../design/model-signals-0994/REVIEW.md). |
| 0993 Balanced Models spacing (completed 2026-10-30, unreleased) | `planned/0993_models_balanced_spacing_and_aligned_capabilities.md` | [completed/0993_models_balanced_spacing_and_aligned_capabilities.md](completed/0993_models_balanced_spacing_and_aligned_capabilities.md) | 195px cards, 44px rows, two common desktop columns and right-aligned capability icons; updates 0992 density. | `af7a33a4`; 42 tests, 140 browser assertions and healthy live redeploy; [evidence](../../design/balanced-models-0993/REVIEW.md). |
| 0992 Compact Models cards (completed 2026-10-30, unreleased) | `planned/0992_compact_model_cards_and_shared_tooltips.md` | [completed/0992_compact_model_cards_and_shared_tooltips.md](completed/0992_compact_model_cards_and_shared_tooltips.md) | 151px cards, inline capability icons and publisher, shared themed tooltips; repetitive info controls removed. | `a352234b`, kit `fe951fd`; 138 catalog + 122 Resources browser checks, sync/kit guards and healthy live redeploy; [evidence](../../design/compact-models-0992/REVIEW.md). |
| 0991 Model header affordance (completed 2026-10-30, unreleased) | `planned/0991_model_card_header_affordance.md` | [completed/0991_model_card_header_affordance.md](completed/0991_model_card_header_affordance.md) | Distinct themed header band, subtle hover/focus highlight and full-header expansion through native chevron. | `549680a7`; 42 tests, 124 browser checks and healthy live redeploy; [evidence](../../design/model-header-0991/REVIEW.md). |
| 0986 Catalog loading (completed 2026-10-30, unreleased) | `proposed/0986_catalog_fetch_latency.md`, then planned | [completed/0986_catalog_fetch_latency.md](completed/0986_catalog_fetch_latency.md) | Request-scoped Core work sharing, identical HTTP read sharing, progressive curated first paint, explicit enrichment/error states. | 106 Core + 30 endpoint/concurrency + 81 console tests; 234 browser checks; warm live cards 4.279s / full 4.484s; [evidence](../../design/catalog-loading-0986-0988/REVIEW.md). |
| 0988 Three-version cards (completed 2026-10-30, unreleased) | `planned/0988_models_three_versions_header_chevron.md` | [completed/0988_models_three_versions_header_chevron.md](completed/0988_models_three_versions_header_chevron.md) | Three rows with accessible header-right chevron; no footer button or result cap. | `ce0c2e12`; same console/browser gate and live disclosure verification. |
| 0987 Models library (completed 2026-10-30, unreleased) | `planned/0987_models_library_visual_redesign.md` | [completed/0987_models_library_visual_redesign.md](completed/0987_models_library_visual_redesign.md) | Compact responsive grid, icon actions, explicit default-text star, Downloaded library and on-demand details/filters. | `e0da0fdc`; 81-test gate, final 43-test focused gate, 222 browser checks and healthy live redeploy; [evidence](../../design/models-library-0987/REVIEW.md). |
| 0984 (completed 2026-10-30, unreleased) | `planned/0984_catalog_loading_and_version_disclosure.md` | [completed/0984_catalog_loading_and_version_disclosure.md](completed/0984_catalog_loading_and_version_disclosure.md) | 4-bit by default, five-version disclosure, visible loading and explicit All links; fetch latency follow-up in 0986. | `334a2e6a`; kit `3b99aa4`/`8a25c33`; 86 targeted tests, 174 browser checks and live redeploy. |
| 0985 (completed 2026-10-30, unreleased) | `planned/0985_wizard_shared_provider_cards_and_official_marks.md` | [completed/0985_wizard_shared_provider_cards_and_official_marks.md](completed/0985_wizard_shared_provider_cards_and_official_marks.md) | Official shared company marks; kit 0.9.10 OVH/generic cards integrated; interim filter copies removed. | `334a2e6a`; kit `3b99aa4`/`8a25c33`; 86 targeted tests, 174 browser checks and live redeploy. |
| Memory inspector clarity (0983, completed 2026-10-30, unreleased) | `planned/0983_simplify_memory_inspector.md` | [completed/resources/0983_simplify_memory_inspector.md](completed/resources/0983_simplify_memory_inspector.md) | Two compact memory cards, three allocation figures and kit info details; topology and measurement scope preserved. | `08f963ff`; 18 focused tests, 122 browser checks, live graceful restart and browser verification (44 visible words). |
| Resources dashboard (0980, completed 2026-10-30, unreleased) | `planned/resources/0980_resources_dashboard_and_memory_topology.md` | [completed/resources/0980_resources_dashboard_and_memory_topology.md](completed/resources/0980_resources_dashboard_and_memory_topology.md) | Shared kit chrome/themes preserved; unified/VRAM capacity, real local history and existing operations. | `ee918dc9`, `dfc72e6f`; 124-test gate + 37-test topology lane; 96 browser checks; two baseline Runtime-gated failures recorded. |
| Host system observations (0981, completed 2026-10-30, unreleased) | `planned/resources/0981_host_cpu_storage_and_swap_metrics.md` | [completed/resources/0981_host_cpu_storage_and_swap_metrics.md](completed/resources/0981_host_cpu_storage_and_swap_metrics.md) | Independently cached CPU, storage, swap and transfer rates; honest warm-up/reset/failure states. | `ee918dc9`; sampler math/concurrency tests and additive host-state regression. |
| Model host: providers, the model pool and /v1 in a supervised child (ADR 0002 stage 1; completed 2026-10-29, Unreleased) | (filed completed) | [completed/0967_model_host_child_process_isolation_stage_1.md](completed/0967_model_host_child_process_isolation_stage_1.md) | `--model-host process` (Linux default): a crash in the child costs the requests in flight, never the gateway; restarts with backoff and a limit; memory ceiling; incident file per crash | kill -9 e2e (fails in 0.06 s, health 200, back in 0.6 s, next run completes); hop +0.1 ms p50; unit tests |
| Fresh-Linux fixes: apps follow the release matrix, network status auth, llama.cpp card (completed 2026-10-28, 0.17.2) | (filed completed) | [completed/0961_fresh_linux_fixes_app_matrix_and_auth_status.md](completed/0961_fresh_linux_fixes_app_matrix_and_auth_status.md) | Install installs the release's app pins (newer offered, never auto-installed); `network status` reports loopback user auth; the llama.cpp card names the Linux CUDA build | 4 tests red without the fixes, green with them |
| Console islands resynced from ui-kit 0.9.4 (completed 2026-10-28, 0.17.1) | (filed completed) | [completed/0956_console_islands_resync_ui_kit_0_9_4.md](completed/0956_console_islands_resync_ui_kit_0_9_4.md) | The console vendors the released kit (AbstractUIC 0.8.2): the voice picker lists each Qwen3-TTS voice once (the kit's Create-a-voice, approval-card and duration polish ride in the bundle, not yet rendered by the console) | islands/theme drift pins 8 passed against tag `v0.8.2`; old module mutation-checked red |
| Memory graph routes over the runtime facade (completed 2026-10-28, 0.17.0) | `planned/0948_memory_graph_routes_over_the_runtime_facade.md` | [completed/0948_memory_graph_routes_over_the_runtime_facade.md](completed/0948_memory_graph_routes_over_the_runtime_facade.md) | `/api/gateway/memory/*` (query, history, sources, reconstruct, derived) over AbstractRuntime's memory facade; strict owner rule shared with `/kg/query`; direct AbstractMemory imports 34 -> 0. | `tests/test_gateway_memory_routes.py`, the import-boundary test; PR #7 CI green. |
| Console adopts the shared voice section (completed 2026-10-28, 0.16.0) | `planned/0949_console_adopts_the_shared_voice_section.md` | [completed/0949_console_adopts_the_shared_voice_section.md](completed/0949_console_adopts_the_shared_voice_section.md) | The capability editor's `output.voice` mounts the kit's voice picker (ui-kit 0.9.1): voices by name, grouped, language filter, search; choosing a voice plays it (play/stop). PR #12. | PR #12 checks green. |
| Replay view routes (completed 2026-10-28, 0.16.0) | `planned/0947_replay_view_routes_cache_and_client_migration.md` | [completed/0947_replay_view_routes_cache_and_client_migration.md](completed/0947_replay_view_routes_cache_and_client_migration.md) | `GET /runs/{id}/view` (ETag = cursor token, 304, `?at=`) and `/view/stream` served from one fold per record per run tree; `migrate.py` keeps `seq`; principal isolation. PR #8. Client migrations stay in each client's repository. | `tests/test_gateway_replay_view.py`, `tests/test_migrate_preserves_ledger_seq.py`, the isolation matrix; `scripts/bench_replay_view.py` numbers in PR #8. |
| Session tool policy routes (completed 2026-10-27, 0.16.0) | `planned/0946_session_tool_policy_routes.md` | [completed/0946_session_tool_policy_routes.md](completed/0946_session_tool_policy_routes.md) | `/sessions/{id}/tool-policy`: a conversation's approve/deny held server-side, clamped to the caller's authorized tools; runtime floor 0.14.0. PR #9. The live multi-client check stays with the clients (root 1061). | Route, clamp, merge-race and reset tests in PR #9; CI green. |
| Test suite object leak and time sinks (completed 2026-10-27, 0.16.0) | N/A | [completed/0945_test_suite_object_leak_and_time_sinks.md](completed/0945_test_suite_object_leak_and_time_sinks.md) | The harness frees each re-imported app (FastAPI's endpoint memo caches and the package attribute kept every one alive) and no test leaves GC tuning (`gc.freeze`) behind; four harness waits shortened. Follow-ups: entity reaper threads that keep stopped services alive, `gc.freeze` and later cyclic garbage in `serve`. | `tests/test_harness_reimported_app_is_freed.py` (mutations 6/6 red); full suite 63.4 -> 24.3 min, peak RSS 10.1 GB -> 1.22 GB on an M-series Mac. |
| Publish/promote without rebuilding every service (completed 2026-10-08, **UNRELEASED**, R16.2) | `planned/0846_publish_promote_must_not_rebuild_every_service.md` | [completed/0846_publish_promote_must_not_rebuild_every_service.md](completed/0846_publish_promote_must_not_rebuild_every_service.md) | A publish swaps the compiled workflow registry on the running runtime (`registry_swap`); a service's runtime is rebuilt only for a newly needed capability (`service_reload`) or on request (`full_rebuild`); in-flight runs keep their spec; one service per data dir; every publish reports `reload {kind, services, duration_ms, sentence}` and the audit line records it. | `tests/test_gateway_publish_without_rebuild.py`; mutation 12/12 red; live drive before/after (health p99 1048 ms -> 2.1 ms, next turn miss -> hit). |
| Automations v1 façade and acceptance (completed 2026-09-27, **UNRELEASED**) | `planned/0928_automations_v1_gateway_facade_and_acceptance.md` | [completed/0928_automations_v1_gateway_facade_and_acceptance.md](completed/0928_automations_v1_gateway_facade_and_acceptance.md) | The `/api/gateway/automations…` façade and `/trigger-sources` over the runtime's automation objects; `session_kind` / `role` on `/runs` with turn roots; the seen store; the `reason_code` envelope; legacy projection; `automation_defaults`; typed waits and `policy.tool_approval`; the client `_runtime` allowlist. Commits `57f26b9`…`4ece2f5`; reviews 46/47/52 GO after fixes (55 pending); framework E2E 9/9 with a real model. The release needs the runtime floor raised (W1, root 0941). | Full suite 2514 passed; `scripts/accept_automations_v1.py` 16/16 (restart mid-occurrence, discussion read-only, zero-call replay, unattended shell tick, tool approval by kind). |
| Route authorization contract test + exception-swallowing audit | `proposed/0070_route_authorization_contract_test_and_exception_audit.md` | [completed/0070_route_authorization_contract_test_and_exception_audit.md](completed/0070_route_authorization_contract_test_and_exception_audit.md) | Whole-app authorization invariant pinned in three layers (boundary, per-write decision, served-surface proof); 13 durability-relevant silent exception swallows now log with context and consequence. Accepted by laurent 2026-07-21 ("a route can never ship unprotected"). | `pytest -q tests/test_gateway_route_authorization_contract.py tests/test_gateway_runner_swallow_audit.py`; full suite 857 passed. |
| Swagger UI bearer auth docs | N/A | [completed/001_openapi_swagger_auth.md](completed/001_openapi_swagger_auth.md) | OpenAPI advertises bearer auth for `/api/gateway/*`. | `PYTHONPATH=src pytest` passed at completion time. |
| Versioned Gateway client capability contract | `planned/010_versioned_client_capability_contract.md` | [completed/010_versioned_client_capability_contract.md](completed/010_versioned_client_capability_contract.md) | Discovery now exposes `capabilities.contracts.version=1` with common, Flow editor, Assistant, and AbstractCode feature gates. | `PYTHONPATH=src pytest -q tests/test_capabilities_endpoint_contract.py tests/test_abstractflow_editor_gateway_contract.py tests/test_gateway_bundle_llm_tools_agents.py::test_gateway_bundle_metadata_endpoints_expose_entrypoint_inputs`; `PYTHONPATH=src pytest -q -m basic`. |
| AbstractFlow gateway-first editor contract | `planned/020_abstractflow_gateway_first_editor_contract.md` | [completed/020_abstractflow_gateway_first_editor_contract.md](completed/020_abstractflow_gateway_first_editor_contract.md) | Gateway now documents and tests the draft VisualFlow -> publish -> start -> observe editor path and exposes a first-class bundle flow input-schema route. | `PYTHONPATH=src pytest -q tests/test_capabilities_endpoint_contract.py tests/test_abstractflow_editor_gateway_contract.py tests/test_gateway_bundle_llm_tools_agents.py::test_gateway_bundle_metadata_endpoints_expose_entrypoint_inputs`; `PYTHONPATH=src pytest -q -m basic`. |
| Gateway session prompt-cache lifecycle | `planned/030_gateway_session_prompt_cache_lifecycle.md` | [completed/030_gateway_session_prompt_cache_lifecycle.md](completed/030_gateway_session_prompt_cache_lifecycle.md) | Gateway now exposes session-scoped prompt-cache status, prepare, rebuild, and clear routes with deterministic bounded keys and honest unsupported/keyed/local-control-plane modes. | `PYTHONPATH=src python -m compileall -q src/abstractgateway/routes/gateway.py`; `PYTHONPATH=src pytest -q tests/test_capabilities_endpoint_contract.py tests/test_gateway_prompt_cache_endpoints.py tests/test_generated_media_gateway_contract.py`. |
| Generated-media gateway contract | `planned/040_generated_media_gateway_contract.md` | [completed/040_generated_media_gateway_contract.md](completed/040_generated_media_gateway_contract.md) | Gateway now declares generated-image workflow/direct support and exposes `POST /runs/{run_id}/images/generate` with artifact storage and `abstract.media.image.generated` events. | `PYTHONPATH=src python -m compileall -q src/abstractgateway/routes/gateway.py`; `PYTHONPATH=src pytest -q tests/test_capabilities_endpoint_contract.py tests/test_gateway_prompt_cache_endpoints.py tests/test_generated_media_gateway_contract.py`. |
| Gateway install profiles and configuration entrypoint | `proposed/2026-05-08_gateway_install_profiles_and_config_entrypoint.md` | [completed/2026-05-08_gateway_install_profiles_and_config_entrypoint.md](completed/2026-05-08_gateway_install_profiles_and_config_entrypoint.md) | Base install is minimal, dependency cascades live in explicit extras, `abstractgateway-config` was added, and Gateway-owned env is translated into Runtime state. | `PYTHONPATH=src pytest -q tests/test_gateway_install_profiles.py tests/test_gateway_config_cli.py tests/test_gateway_runtime_handoff.py`. |
| Gateway memory store resolver and TripleStore abstraction | `proposed/2026-05-08_gateway_memory_store_resolver_and_triplestore_abstraction.md` | [completed/2026-05-08_gateway_memory_store_resolver_and_triplestore_abstraction.md](completed/2026-05-08_gateway_memory_store_resolver_and_triplestore_abstraction.md) | Bundle memory effects and `/kg/query` now use a shared resolver for LanceDB, in-memory, and SQLite-capable AbstractMemory builds with capability metadata. | `PYTHONPATH=src pytest -q tests/test_gateway_memory_store_resolver.py`. |
| Core-backed Voice/Vision catalog proxy endpoints | `proposed/2026-05-08_voice_profile_discovery_endpoint.md` | [completed/2026-05-08_voice_profile_discovery_endpoint.md](completed/2026-05-08_voice_profile_discovery_endpoint.md) | Gateway now exposes voice, speech-model, and vision provider-model catalog endpoints that proxy AbstractCore catalog routes when configured and use static bounded fallback otherwise. | `PYTHONPATH=src pytest -q tests/test_gateway_capability_catalog_proxy.py`. |
| Gateway model residency control plane | `proposed/2026-05-19_model_residency_gateway_control_plane.md` | [completed/2026-05-19_model_residency_gateway_control_plane.md](completed/2026-05-19_model_residency_gateway_control_plane.md) | Gateway now exposes `/api/gateway/models/loaded|load|unload` through Runtime's public host facade instead of direct Core route logic. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore pytest -q tests/test_gateway_model_residency_endpoints.py tests/test_capabilities_endpoint_contract.py`. |
| Gateway durable bloc prompt-cache contract via Runtime | `proposed/2026-05-20_gateway_durable_bloc_prompt_cache_contract.md` | [completed/2026-05-20_gateway_durable_bloc_prompt_cache_contract.md](completed/2026-05-20_gateway_durable_bloc_prompt_cache_contract.md) | Gateway now exposes durable bloc/KV/binding routes through Runtime and distinguishes that app-facing contract from provider-private snapshot save/load. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore pytest -q tests/test_gateway_durable_bloc_prompt_cache_endpoints.py tests/test_gateway_prompt_cache_endpoints.py tests/test_capabilities_endpoint_contract.py`. |
| Gateway prompt-cache save/load via Runtime | `proposed/2026-05-20_gateway_prompt_cache_save_load_via_runtime.md` | [completed/2026-05-20_gateway_prompt_cache_save_load_via_runtime.md](completed/2026-05-20_gateway_prompt_cache_save_load_via_runtime.md) | Gateway now routes the legacy `saved/save/load` prompt-cache aliases through Runtime's public host facade and no longer reaches into provider-private prompt-cache state. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore python -m pytest -q tests/test_gateway_prompt_cache_endpoints.py tests/test_capabilities_endpoint_contract.py`. |
| Truthful media residency gateway contract | `proposed/2026-05-20_truthful_media_residency_gateway_contract.md` | [completed/2026-05-20_truthful_media_residency_gateway_contract.md](completed/2026-05-20_truthful_media_residency_gateway_contract.md) | Gateway now advertises media residency truthfully and delegates the residency routes through Runtime's public host facade. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore pytest -q tests/test_gateway_model_residency_endpoints.py tests/test_capabilities_endpoint_contract.py tests/test_gateway_capability_catalog_proxy.py`. |
| Gateway Runtime boundary cleanup for workspace, comms, and Telegram | `planned/0050_gateway_runtime_boundary_cleanup_for_workspace_comms_and_telegram.md` | [completed/0050_gateway_runtime_boundary_cleanup_for_workspace_comms_and_telegram.md](completed/0050_gateway_runtime_boundary_cleanup_for_workspace_comms_and_telegram.md) | Gateway now owns workspace/file helpers locally, uses Runtime comms/Telegram helper surfaces for operator paths, and no longer imports `abstractcore` directly in source. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore pytest -q tests/test_gateway_email_inbox_endpoints.py tests/test_gateway_cli_split_runner.py tests/test_gateway_telegram_bridge_unit.py tests/test_gateway_discovery_endpoints.py tests/test_gateway_files_skim_endpoint.py tests/test_gateway_attachments_ingest.py tests/test_gateway_workspace_policy_enforcement.py tests/test_maintenance_notifier_unit.py`. |
| Model residency provider/task contract truth regression | `proposed/0051_model_residency_provider_task_contract_truth_regression.md` | [completed/0051_model_residency_provider_task_contract_truth_regression.md](completed/0051_model_residency_provider_task_contract_truth_regression.md) | Gateway now derives `common.model_residency` from Runtime's public `get_model_residency_capabilities(...)` surface instead of hard-coding media support flags, so higher apps see truthful task support. | `python -m pytest -q tests/test_gateway_model_residency_endpoints.py tests/test_capabilities_endpoint_contract.py`. |
| Gateway music generation contract for thin clients | `proposed/0052_gateway_music_generation_contract_for_thin_clients.md` | [completed/0052_gateway_music_generation_contract_for_thin_clients.md](completed/0052_gateway_music_generation_contract_for_thin_clients.md) | Gateway's direct music route and music catalogs were already present; the remaining workflow-availability truth gap is now closed and recorded as completed history. | `python -m pytest -q tests/test_capabilities_endpoint_contract.py tests/test_generated_media_gateway_contract.py tests/test_gateway_capability_catalog_proxy.py`. |
| Gateway thin-client catalog and readiness contract polish | `proposed/0053_gateway_thin_client_catalog_and_readiness_contract_polish.md` | [completed/0053_gateway_thin_client_catalog_and_readiness_contract_polish.md](completed/0053_gateway_thin_client_catalog_and_readiness_contract_polish.md) | Gateway now exposes a compact `common.readiness` surface summary derived from its own contract descriptors, without inventing deeper lower-layer backend truth. | `python -m pytest -q tests/test_capabilities_endpoint_contract.py tests/test_gateway_capability_catalog_proxy.py tests/test_gateway_discovery_endpoints.py`. |
| Gateway catalog envelope contract for thin clients | `proposed/0053_gateway_thin_client_catalog_and_readiness_contract_polish.md` (catalog half) | [completed/0054_gateway_catalog_envelope_contract_for_thin_clients.md](completed/0054_gateway_catalog_envelope_contract_for_thin_clients.md) | Gateway discovery routes now preserve legacy fields but also expose a versioned canonical `catalog` envelope plus `items` for thin clients. | `python -m pytest -q tests/test_gateway_capability_catalog_proxy.py tests/test_gateway_discovery_endpoints.py tests/test_capabilities_endpoint_contract.py`. |
| Gateway PDF Runtime floor and E2E contract | N/A | [completed/0056_gateway_pdf_runtime_floor_and_e2e_contract.md](completed/0056_gateway_pdf_runtime_floor_and_e2e_contract.md) | Gateway now depends on Runtime `0.4.28` for VisualFlow PDF nodes and proves write/read PDF bundle execution through the normal run path. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore:../abstractagent/src:../abstractmemory/src:../abstractsemantics/src:../abstractvision/src:../abstractvoice/src:../abstractmusic/src:../abstractaudio/src:../abstractvideo/src:../abstractsound/src python -m pytest tests/test_gateway_visualflow_file_nodes.py tests/test_gateway_install_profiles.py tests/test_gateway_artifacts_endpoint.py::test_gateway_artifacts_api_list_metadata_and_download -q`. |
| Gateway Runtime Core Vision upscale surface | `planned/0057_gateway_runtime_core_vision_upscale_surface.md` | [completed/0057_gateway_runtime_core_vision_upscale_surface.md](completed/0057_gateway_runtime_core_vision_upscale_surface.md) | Gateway now exposes Runtime-backed image upscaling, advertises `upscaled_image` contracts/readiness, accepts `task=image_upscale` in Vision catalogs, and forwards richer media controls without calling Core directly. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore python -m compileall -q src/abstractgateway/routes/gateway.py`; `PYTHONPATH=src:../abstractruntime/src:../abstractcore pytest -q tests/test_generated_media_gateway_contract.py::test_gateway_direct_image_upscale_uses_runtime_child_run_contract tests/test_gateway_capability_catalog_proxy.py::test_vision_provider_catalog_accepts_image_upscale_task tests/test_capabilities_endpoint_contract.py`. |
| Gateway vision adapter and batch surface | `proposed/0058_gateway_vision_adapter_and_batch_surface.md` | [completed/0058_gateway_vision_adapter_and_batch_surface.md](completed/0058_gateway_vision_adapter_and_batch_surface.md) | Gateway now exposes Runtime-backed vision adapter discovery, forwards batch/seeds/LoRA/flow-shift media fields, and returns plural artifact refs for batch image/video generation without changing lower-package ownership. | `PYTHONPATH=src:../abstractruntime/src:../abstractcore:../abstractvision/src pytest -q tests/test_generated_media_gateway_contract.py tests/test_gateway_capability_catalog_proxy.py tests/test_capabilities_endpoint_contract.py`. |

## Deprecated Work

| Item | Reason |
| --- | --- |
| [1010_typed_clone_failures_and_explicit_segment_retry.md](deprecated/1010_typed_clone_failures_and_explicit_segment_retry.md) | Superseded 2026-11-07: a cloned reply never fails its speaker check any more (AbstractVoice d0abd24: regenerate the opening once, then speak; later windows recorded in `low_windows`); no typed failure or client retry to expose; Voice 0067 deprecated the same day. |
| [0944_openai_endpoint_as_a_separately_supervised_process.md](deprecated/0944_openai_endpoint_as_a_separately_supervised_process.md) | Superseded by ADR 0002 (2026-10-29): `/v1` is served by the model host child (a separate `/v1` process would load every model twice); drill and controls in 0968 |
| [deprecated/2026-05-20_gateway_runtime_owned_run_truth_and_core_boundary.md](deprecated/2026-05-20_gateway_runtime_owned_run_truth_and_core_boundary.md) | Superseded by completed Runtime-owned media/discovery/control-plane work plus the narrower planned cleanup for workspace, comms, and Telegram. |

## Planning Notes

- 2026-10-17: filed proposed 0935 for administrator-managed per-principal provider
  access. Current behavior is shared access to enabled admin-configured gateway
  providers. Counts checked against every lifecycle directory: 4 planned,
  41 proposed, 24 completed, 1 deprecated, 0 recurrent.

- 2026-09-27: 0928 (Automations v1 gateway slice) completed and UNRELEASED. The release raises
  `AbstractRuntime>=` and `live_deltas.ABSTRACTRUNTIME_FLOOR` to the runtime release carrying automations (review 52 W1;
  root backlog 0941). 0929 (v2 event admission) and 0930 (console inventory) are unchanged and follow the release.
  Cross-package follow-ups are in the root backlog (0937–0941).

- Backlog is not authority over code. Each task has a Current code reality
  section based on inspection of `src/abstractgateway/routes/gateway.py`,
  `docs/api.md`, sibling app clients, and existing tests.
- Capability discovery must be truthful. Installed packages and plugin entry
  points are not enough to claim a feature is ready.
- Prompt cache remains provider/model capability first. The Gateway session
  lifecycle orchestrates names, key hints, and thin-client controls without
  pretending unsupported providers have local KV state.
- Generated image support is now both workflow-backed and directly available
  through Gateway when a Runtime/Core image backend is configured.
- Edited image support is now directly available through Gateway for run-scoped
  image-to-image and optional masked edits.
- Image upscaling is now directly available through Gateway for run-scoped
  artifact-backed source images, using Runtime's durable child-run facade.
- Gateway now exposes run-scoped TTS, STT, and music generation contracts for
  higher apps, plus a host-capture `voice.listen` contract for clients that
  record locally and submit events or uploaded audio.
- Gateway discovery routes now expose a versioned `gateway_catalog_v1`
  envelope plus canonical `items`, so higher apps no longer need route-local
  parsing for common provider/model/voice pickers.
- Gateway now also exposes a narrow `gateway_surface_readiness_v1` summary in
  `common.readiness`, but deeper provider/backend/model truth still belongs in
  Runtime/Core rather than Gateway-side inference.
- Gateway source now imports Runtime rather than Core directly for the main
  execution path and the remaining comms/Telegram helper paths. Deeper Runtime
  host-helper polish can continue without reopening Gateway's source boundary.
- Gateway prompt-cache snapshot aliases now use Runtime's public host facade;
  the old Gateway-local provider-private snapshot code and dead Core catalog
  proxy module were removed.
- Gateway now owns AbstractFlow draft-test run purge through
  `/api/gateway/runs/purge_drafts`, using Runtime optional deletion protocols
  while keeping draft/published taxonomy out of Runtime.

## Completion Process

When a planned item is completed:

1. Finish code, tests, and docs.
2. Add a Completion report to the backlog item.
3. Update metadata with `Status: Completed` and a completion date.
4. Move the file to `docs/backlog/completed/`.
5. Update this overview counts, tables, and completed ledger.
6. Review follow-up signals and create proposed/planned work only when justified
   by code evidence.

Catalog performance: [0986](completed/0986_catalog_fetch_latency.md) closes the repeated catalog-work and blank-screen gating defects. Residual startup contention and diagnostic native crash signals are proposed as 0990 and 0989; no further work was inferred as committed.

2026-10-30 operator catalogue follow-up:

- [0998 Clear recommendation badge and one library control](completed/0998_model_recommendation_badge_and_single_library_toggle.md)

2026-10-30: [0999 Models toolbar and capability matrix](completed/0999_models_toolbar_and_capability_matrix.md) tracks the operator layout follow-up.

2026-10-30: [1000 Render discovered catalogue assets as cards](completed/1000_render_discovered_catalog_assets.md), operator follow-up for the remaining HF cache inventory.

2026-10-30: [1001 Models only with advanced asset filters](completed/1001_models_only_with_advanced_asset_filter.md), operator correction to the model/adapter distinction.

2026-10-30: [1002 Catalogue overview and local browsing](completed/1002_catalogue_overview_and_local_browsing.md), operator UX correction to eager enrichment and uneven cards.

2026-10-30: [1003 Single-line model headers](completed/1003_single_line_model_headers.md), operator follow-up to 1002.

2026-10-30: [1004 Primary provider and capability filters](completed/1004_models_primary_provider_and_capability_filters.md), operator request for two-row controls and no duplicate Status facet.

2026-10-30: [1005 Accounts action containment](completed/1005_accounts_action_layout_containment.md), operator screenshot of action buttons escaping their rows.

2026-11-01: [1006 App cards: registration template, families, illustrations](completed/1006_app_cards_registration_template_and_families.md), operator request to merge the two Assistant cards and make the card a template.

2026-11-14: added planned [1212](planned/1212_gateway_login_registration_and_explicit_quit.md) for the accepted release-recovery scope (root 1209).

2026-11-14: added planned [1216](planned/1216_close_resolution_notices_and_ci_reliability.md) for the accepted release-recovery scope (root 1209).

2026-12-30: added proposed [1221](proposed/1221_adr_0056_env_knob_migration_to_flags_and_console_settings.md) — ADR 0056 debt: the gateway's tuning env vars (the 429 incident's security knobs first, 124 distinct ABSTRACTGATEWAY_* names total) become flags and console settings; credentials stay env.
