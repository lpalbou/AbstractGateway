"""The console's Triggers page (root backlog 1041): the signed-in person's trigger CONNECTIONS.

A trigger source is a type (email received, feed item, webhook received); a connection is one
person's instance of it (this mailbox, this feed URL, this webhook and its secret), created once
here and reused by every automation and flow of its owner (Flow's automation dialog lists them).

Page (`/console#triggers`; `#triggers?new=<source_id>` opens the create dialog on that source):
- a table on one grid (operator 2026-10-25), each cell's first line on the same line:
  **Connection** (name; quiet tags "Main mailbox", "Read and write"/"Read only" on a mailbox; the
  trigger as a sentence under it) · **Handled by** (your rows) · **Status** (the Listening switch,
  the state sentence under it, the quiet "When nothing uses it" disclosure) · **Last event** (a
  Test result under it) · actions as icon buttons whose words are their tooltip and accessible
  name: **Events** (expands the row: the connection's 20 most recent events, each a `<details>`
  holding the event JSON; webhook rows also show their address with a copy button) · **Test**
  (sends a test event) · **Delete** (an inline confirmation under the row, never a dialog), or
  **Manage in My email** on a mailbox. Under 768 px a row is a card: name, sentence, Handled by,
  status, last event, actions;
- **New connection** opens a kit `af-modal`: the sources whose descriptor says
  `needs_connection: true`, a Name, and the source's settings rendered from its
  `connection_schema` (the same JSON Schema subset Flow renders for `config_schema`: string,
  password (`format: password` or `writeOnly`), integer, number, boolean, enum; anything else is
  shown read-only). A webhook's signing secret comes back ONCE in the create answer: the dialog
  then shows the address and the secret with copy buttons and the sentence that it is shown once;
- admins get an **All accounts** switch: every account's connections, an Account column in place
  of Handled by;
- **Handled by** (feeds, webhooks, mailboxes of your own) is one dropdown (operator 2026-10-26): a
  select-looking face the column's width showing the flow that handles the trigger (its name,
  "+1" when several, a muted "paused" when the only one is paused) or "Choose a flow…". The name
  opens that flow in Flow through the app door (POST /apps/flow/open, then `/apps/flow/?flow=<id>`,
  the library flow id a published bundle keeps in `metadata.source.root_flow_id`; a shipped or
  imported workflow has none: the name is plain, tooltip "Not in the Flow library (ADR-0040)");
  the × beside a lone flow stops it handling the trigger. The menu: "New flow for this trigger…"
  (Flow at `/?trigger=<connection id>`, `/?trigger=mail:<mailbox id>` for a mailbox), then your
  published triggered flows (GET /bundles entrypoints with `triggerable`), a checkmark on those
  handling it (plus a handling flow no longer published). An unchecked pick creates the automation
  (POST /automations, named after the flow, the flow's automation_defaults inputs and context, THIS
  trigger), turned on. A checked entry (one per automation) carries Pause (Resume), Runs (Observer's
  Automations page, "Its runs in Observer") and × ("Stop handling this trigger": "Remove <flow>
  from this trigger? Its runs stay in Observer." with Remove / Keep, `automation.archive`), through
  POST /automations/{id}/commands; the list is read again until it shows the change. Outcomes and
  refusals are said in words under the face. Arrows, Home, End move in the menu (ArrowDown on the
  face opens it); Enter picks; Esc or a click elsewhere closes it.

Routes (W2, root backlog 1040/1041/1042): GET /trigger-sources (descriptors with
`needs_connection` + `connection_schema`); GET/POST /triggers/connections (`?all=true` for an
admin: every principal's, rows carry `principal`, the owner string `"<tenant>:<user>"`); DELETE /triggers/connections/{id};
GET /triggers/connections/{id}/events?after=<seq>&limit=; POST /triggers/connections/{id}/test-fire
→ {event_id, sequence}.

Spliced into the console script scope with the UI layer (console.py _console_owned_sources):
`api`, `esc`, `$`, `state`, `afSwitchCreate`, `afSwitchBind`, `setActiveTab`, `bindAccountModal`,
`clipboardWrite` and `uiToast` are the console's own.
"""

from __future__ import annotations

TRIGGERS_CSS = r"""
/* ---- Triggers page (console_triggers.py, root backlog 1041) ---- */
.trg-page { display: flex; flex-direction: column; gap: 12px; }
.trg-purpose { margin: 0; max-width: 90ch; }
.trg-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; }
.trg-toolbar .trg-spacer { flex: 1 1 auto; }
.trg-message:empty { display: none; }
.trg-error { display: block; margin-top: 4px; color: var(--error, #d6336c); font-size: var(--font-size-md); }
.trg-field-error { margin: 2px 0 0; color: var(--error, #d6336c); font-size: var(--font-size-md); }
.trg-field input[aria-invalid="true"] { border-color: var(--error, #d6336c); }
.trg-duration { display: flex; gap: 8px; }
.trg-duration input { max-width: 8rem; }
.trg-duration select { max-width: 12rem; }
.trg-more > summary { cursor: pointer; color: var(--muted); min-height: 28px; }
.trg-warn-line { margin: 0; color: var(--warning, #c77700); }
.trg-event { display: flex; flex-direction: column; gap: 2px; padding: 4px 0; }
.trg-event > details > summary { cursor: pointer; color: var(--muted); font-size: var(--font-size-md); }
.trg-empty__title { margin: 0 0 8px; font-weight: 600; color: var(--text); }
.trg-empty__actions { display: flex; flex-wrap: wrap; gap: 8px; }
.trg-next { margin: 0; padding: 8px 10px; border-left: 3px solid var(--info, var(--accent)); background: color-mix(in srgb, var(--info, var(--accent)) 8%, transparent); border-radius: var(--radius-sm); }
.trg-hints { margin: 6px 0 0; padding-left: 18px; font-size: var(--font-size-md); color: var(--muted); }
.trg-sub { display: block; color: var(--muted); font-size: var(--af-helper-size, var(--font-size-md)); font-weight: 400; margin-top: 2px; }
.trg-mono { font-family: var(--font-mono); font-size: var(--font-size-md); overflow-wrap: anywhere; word-break: break-word; }
.trg-chip { display: inline-flex; align-items: center; min-height: 22px; padding: 1px 8px; border-radius: 999px; border: 1px solid var(--line); font-size: var(--font-size-sm); font-weight: 500; white-space: nowrap; }
.trg-chip.is-ok { border-color: color-mix(in srgb, var(--success, #2f9e44) 55%, transparent); color: var(--success, #2f9e44); }
.trg-chip.is-warn { border-color: color-mix(in srgb, var(--warning, #c77700) 55%, transparent); color: var(--warning, #c77700); }
.trg-chip.is-err { border-color: color-mix(in srgb, var(--error, #d6336c) 55%, transparent); color: var(--error, #d6336c); }
.trg-chip.is-muted { color: var(--muted); }
.trg-fire.is-ok { color: var(--success, #2f9e44); }
.trg-fire.is-failed { color: var(--error, #d6336c); }
.trg-empty { padding: 14px 2px; color: var(--muted); }
.trg-empty.is-error { color: var(--error, #d6336c); }
.trg-loading { display: inline-flex; align-items: center; gap: 8px; }
.trg-spinner { width: 14px; height: 14px; border-radius: 50%; border: 2px solid color-mix(in srgb, currentColor 25%, transparent); border-top-color: currentColor; animation: trg-spin .8s linear infinite; flex: none; }
@keyframes trg-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .trg-spinner { animation: none; } }
.trg-detail > td { padding: 4px 10px 14px; border-top: 0; }
.trg-detail__box { display: flex; flex-direction: column; gap: 10px; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: var(--radius-sm); background: var(--ui-surface-1, transparent); }
.trg-detail__head { margin: 0; font-weight: 600; font-size: var(--font-size-base); }
.trg-copy-row { display: flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; }
.trg-copy-row > code { flex: 1 1 260px; min-width: 0; padding: 6px 8px; border: 1px solid var(--line-soft); border-radius: var(--radius-sm); overflow-wrap: anywhere; word-break: break-all; }
.trg-copy-row > button { min-height: 44px; white-space: nowrap; }
.trg-events { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.trg-events details > summary { cursor: pointer; min-height: 28px; display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
.trg-events details > summary .trg-seq { font-family: var(--font-mono); color: var(--muted); }
.trg-events pre { margin: 6px 0 4px; padding: 8px 10px; max-height: 22rem; overflow: auto; border-radius: var(--radius-sm); background: var(--ui-surface-2, var(--bg-secondary)); font-size: var(--font-size-md); white-space: pre-wrap; overflow-wrap: anywhere; }
.trg-form { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px 18px; }
.trg-field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.trg-field--wide { grid-column: 1 / -1; }
.trg-field > label, .trg-field > .trg-label { font-size: var(--font-size-base); font-weight: 600; text-transform: none; letter-spacing: normal; color: var(--text); }
.trg-field input, .trg-field select { width: 100%; box-sizing: border-box; }
.trg-help { margin: 0; color: var(--muted); font-size: var(--af-helper-size, var(--font-size-md)); line-height: 1.4; }
.trg-once { margin: 0; padding: 10px 12px; border-left: 3px solid var(--warning, var(--accent)); background: color-mix(in srgb, var(--warning, var(--accent)) 9%, transparent); border-radius: var(--radius-sm); font-size: var(--font-size-base); line-height: 1.45; }
.trg-footer-actions { display: flex; gap: 8px; margin-left: auto; flex-wrap: wrap; }
.trg-setup { display: flex; flex-direction: column; gap: 8px; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: var(--radius-sm); }
.trg-setup p { margin: 0; }
.trg-code { flex: 1 1 260px; min-width: 0; margin: 0; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--ui-surface-2, var(--bg-secondary)); font-family: var(--font-mono); font-size: var(--font-size-md); white-space: pre-wrap; overflow-wrap: anywhere; max-height: 22rem; overflow: auto; }
/* The list (operator 2026-10-25): Connection · Handled by · Status · Last event · Actions on one
   grid. Every cell's first line sits on the same line (--trg-line), the rest flows under it. */
.trg-table { --trg-line: 28px; width: 100%; table-layout: fixed; border-collapse: collapse; }
.trg-table th { text-align: left; white-space: nowrap; }
.trg-table td { vertical-align: top; padding-top: 14px; padding-bottom: 14px; overflow-wrap: anywhere; }
.trg-table th.trg-col-name { width: auto; }
.trg-table th.trg-col-handled { width: 25%; }
.trg-table th.trg-col-account { width: 16%; }
.trg-table th.trg-col-status { width: 17rem; }
.trg-table th.trg-col-last { width: 8.5rem; }
.trg-table th.trg-col-actions { width: 7.75rem; }
.trg-table td.trg-account { line-height: var(--trg-line); }
.trg-conn__head { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 8px; min-height: var(--trg-line); }
.trg-name { font-weight: 600; color: var(--text); }
.trg-tag { display: inline-flex; align-items: center; min-height: 20px; padding: 0 7px; border-radius: var(--radius-sm); border: 1px solid var(--line-soft); color: var(--muted); font-size: var(--font-size-xs); font-weight: 500; line-height: 1.2; white-space: nowrap; }
.trg-tag.is-accent { border-color: color-mix(in srgb, var(--info, var(--accent)) 45%, transparent); color: var(--info, var(--accent)); }
.trg-conn .trg-sub { margin-top: 0; }
.trg-card-label { display: none; }
/* Status: the Listening switch (the feature, its pressed state the state), the state sentence
   under its label, then the quiet "When nothing uses it" disclosure. */
.trg-state { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.trg-state__row { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; min-height: var(--trg-line); }
.trg-state .af-switch { min-height: var(--trg-line); padding: 0; color: var(--text); }
.trg-state > .trg-doing, .trg-state > .trg-advanced, .trg-state > .trg-sub { padding-left: 42px; }
.trg-doing { display: block; margin: 0; color: var(--muted); font-size: var(--font-size-md); line-height: 1.4; }
.trg-doing:empty { display: none; }
.trg-doing.trg-error { color: var(--error, #d6336c); }
.trg-advanced { margin: 2px 0 0; font-size: var(--font-size-sm); }
.trg-advanced > summary { cursor: pointer; width: max-content; max-width: 100%; color: var(--muted); min-height: 22px; }
.trg-advanced > summary:hover { color: var(--text); }
.trg-advanced[open] > .af-switch { margin-top: 4px; }
/* Last event: the time on the line, a Test result under it. */
.trg-last__when { display: block; line-height: var(--trg-line); color: var(--text); white-space: nowrap; }
.trg-fire { display: block; margin-top: 2px; font-size: var(--font-size-sm); line-height: 1.35; }
/* Actions: quiet icon buttons, their words in the tooltip and the accessible name. */
.trg-actions { display: flex; flex-wrap: nowrap; justify-content: flex-end; align-items: center; gap: 4px; min-height: var(--trg-line); }
.trg-icon-btn { flex: none; width: 32px; min-width: 32px; height: 32px; min-height: 32px; margin: -2px 0; padding: 0; border: 1px solid transparent; border-radius: var(--radius-md); background: transparent; color: var(--muted); }
.trg-icon-btn .button-icon svg { width: 17px; height: 17px; }
.trg-icon-btn:hover:not(:disabled), .trg-icon-btn:focus-visible { filter: none; border-color: var(--line-soft); background: var(--button-2); color: var(--text); }
.trg-icon-btn[aria-expanded="true"] { border-color: color-mix(in srgb, var(--accent) 50%, transparent); background: color-mix(in srgb, var(--accent) 12%, transparent); color: var(--text); }
.trg-icon-btn.is-danger:hover:not(:disabled), .trg-icon-btn.is-danger:focus-visible { color: var(--danger, var(--error, #d6336c)); }
/* Handled by (operator 2026-10-26): one dropdown, a select-looking face the column's width. The
   toggle covers the whole box (a click anywhere opens the menu); the flow's name (a link to it in
   Flow) and the × sit above it. */
.trg-hb { position: relative; display: flex; flex-direction: column; align-items: stretch; gap: 4px; min-width: 0; }
.trg-dd { position: relative; display: flex; align-items: center; gap: 6px; width: 100%; min-width: 0; box-sizing: border-box; min-height: var(--trg-line); margin: -1px 0; padding: 0 32px 0 10px; border: 1px solid var(--ui-border-1, var(--line)); border-radius: var(--radius-lg); background: var(--ui-surface-3, var(--panel)); color: var(--text-primary, var(--text)); transition: border-color .15s, box-shadow .15s; }
.trg-dd:hover { border-color: color-mix(in srgb, var(--accent) 55%, var(--ui-border-1, var(--line))); }
.trg-dd__toggle { position: absolute; inset: 0; z-index: 0; display: block; width: 100%; height: 100%; min-height: 0; margin: 0; padding: 0; border: 0; border-radius: inherit; background: transparent; color: var(--text-secondary, var(--muted)); cursor: pointer; }
.trg-dd__toggle:hover:not(:disabled) { filter: none; background: transparent; }
.trg-dd__toggle:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.trg-dd__toggle[aria-expanded="true"] { box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 18%, transparent); }
.trg-dd__chev { position: absolute; top: 50%; right: 8px; display: inline-flex; width: 16px; height: 16px; margin-top: -8px; pointer-events: none; }
.trg-dd__chev svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; transition: transform .15s; }
.trg-dd__toggle[aria-expanded="true"] .trg-dd__chev svg { transform: rotate(180deg); }
.trg-dd__value { position: relative; z-index: 1; display: flex; align-items: center; gap: 6px; flex: 1 1 auto; min-width: 0; pointer-events: none; font-size: var(--font-size-md); line-height: 1.3; }
.trg-dd__text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.trg-dd__text.is-placeholder { color: var(--text-secondary, var(--muted)); }
.trg-dd__name { pointer-events: auto; display: inline-block; min-width: 0; max-width: 100%; height: auto; min-height: 0; margin: 0; padding: 1px 0; border: 0; border-radius: 0; background: transparent; color: var(--accent); font: inherit; font-weight: 600; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; text-decoration: underline; text-decoration-color: color-mix(in srgb, currentColor 35%, transparent); text-underline-offset: 3px; }
.trg-dd__name:hover:not(:disabled), .trg-dd__name:focus-visible { filter: none; background: transparent; text-decoration-color: currentColor; }
.trg-dd__name.is-off { color: var(--text-primary, var(--text)); text-decoration: none; cursor: default; }
.trg-dd.is-paused .trg-dd__name { color: var(--text-secondary, var(--muted)); }
.trg-dd__state, .trg-dd__more { flex: none; color: var(--text-secondary, var(--muted)); font-size: var(--font-size-sm); font-weight: 500; }
.trg-dd__x, .trg-flowmenu__x { position: relative; z-index: 1; flex: none; display: inline-flex; align-items: center; justify-content: center; width: 24px; min-width: 24px; height: 24px; min-height: 24px; margin: 0; padding: 0; border: 1px solid transparent; border-radius: var(--radius-sm); background: transparent; color: var(--text-secondary, var(--muted)); }
.trg-dd__x svg, .trg-flowmenu__x svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; }
.trg-dd__x:hover:not(:disabled), .trg-dd__x:focus-visible, .trg-flowmenu__x:hover:not(:disabled), .trg-flowmenu__x:focus-visible { filter: none; border-color: var(--line-soft); background: var(--button-2); color: var(--danger, var(--error, #d6336c)); }
/* The menu: a popover under the face, over the rows below, at least the face's width. */
.trg-hb__anchor { position: relative; width: 100%; height: 0; }
.trg-flowmenu { position: absolute; top: 2px; left: 0; z-index: 30; display: flex; flex-direction: column; gap: 1px; width: 24rem; min-width: 100%; max-width: calc(100vw - 32px); box-sizing: border-box; max-height: min(30rem, 70vh); overflow-y: auto; padding: 6px; border: 1px solid var(--line); border-radius: var(--radius-md); background: var(--bg-secondary, var(--panel)); box-shadow: var(--shadow, 0 10px 28px rgba(0, 0, 0, .22)); }
.trg-flowmenu__item { display: flex; align-items: flex-start; justify-content: flex-start; gap: 10px; width: 100%; min-height: 36px; padding: 7px 10px; border: 0; border-radius: var(--radius-sm); background: transparent; color: var(--text); font-weight: 400; text-align: left; white-space: normal; cursor: pointer; }
.trg-flowmenu__item:hover:not(:disabled), .trg-flowmenu__item:focus-visible { filter: none; outline: none; background: color-mix(in srgb, var(--text) 8%, transparent); }
.trg-flowmenu__item.is-new { color: var(--accent); font-weight: 600; }
.trg-flowmenu__mark { flex: none; display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 20px; color: var(--accent); }
.trg-flowmenu__mark svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.trg-flowmenu__text { display: flex; flex-direction: column; gap: 1px; min-width: 0; line-height: 20px; overflow-wrap: anywhere; }
.trg-flowmenu__meta { color: var(--muted); font-size: var(--font-size-sm); line-height: 1.3; }
.trg-flowmenu__head { margin: 8px 10px 4px; padding-top: 8px; border-top: 1px solid var(--line-soft); color: var(--muted); font-size: var(--font-size-xs); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }
.trg-flowmenu__note { margin: 4px 10px 6px; color: var(--muted); font-size: var(--font-size-md); }
.trg-flowmenu__note.is-error { color: var(--error, #d6336c); }
/* A checked entry: ✓ name (what it is) on the left, Pause (Resume) · Runs · × on the same row. */
.trg-flowmenu__entry { display: flex; align-items: center; gap: 2px; border-radius: var(--radius-sm); }
.trg-flowmenu__entry:hover, .trg-flowmenu__entry:focus-within { background: color-mix(in srgb, var(--text) 5%, transparent); }
.trg-flowmenu__entry > .trg-flowmenu__item { flex: 1 1 auto; min-width: 0; background: transparent; }
.trg-flowmenu__entry.is-paused .trg-flowmenu__name { color: var(--muted); }
.trg-flowmenu__tools { flex: none; display: inline-flex; align-items: center; gap: 2px; padding-right: 4px; }
.trg-flowmenu__tool { min-height: 26px; height: 26px; margin: 0; padding: 0 8px; border: 1px solid var(--line-soft); border-radius: var(--radius-sm); background: transparent; color: var(--text); font-size: var(--font-size-sm); font-weight: 500; }
.trg-flowmenu__tool.is-link { border-color: transparent; color: var(--accent); text-decoration: underline; text-decoration-color: color-mix(in srgb, currentColor 35%, transparent); text-underline-offset: 3px; }
.trg-flowmenu__tool:hover:not(:disabled), .trg-flowmenu__tool:focus-visible { filter: none; border-color: var(--line); background: var(--button-2); }
.trg-flowmenu__confirm-box { display: flex; flex-direction: column; gap: 8px; margin: 0 4px 4px 36px; padding: 8px 10px; border-left: 2px solid var(--danger, var(--error, #d6336c)); background: color-mix(in srgb, var(--danger, var(--error, #d6336c)) 7%, transparent); border-radius: var(--radius-sm); }
.trg-flowmenu__confirm { margin: 0; font-size: var(--font-size-md); line-height: 1.45; }
.trg-flowmenu__acts { display: flex; flex-wrap: wrap; gap: 6px; }
.trg-flowmenu__acts > button { min-height: 30px; padding: 4px 12px; }
@media (max-width: 767.98px) {
  .trg-table, .trg-table tbody, .trg-table tr, .trg-table td { display: block; width: 100%; }
  .trg-table thead { display: none; }
  .trg-table tr.trg-row { display: flex; flex-direction: column; gap: 10px; padding: 16px 0; border-top: 1px solid var(--line-soft); }
  .trg-table tbody tr.trg-row:hover { background: transparent; }
  .trg-table tr.trg-row > td { padding: 0; border: 0; width: auto; white-space: normal; }
  .trg-card-label { display: block; margin: 0 0 2px; color: var(--muted); font-size: var(--font-size-xs); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }
  .trg-table td.trg-last, .trg-table td.trg-account { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 10px; line-height: 1.4; }
  .trg-last__when { line-height: 1.4; }
  .trg-fire { flex-basis: 100%; }
  .trg-actions { justify-content: flex-start; gap: 8px; }
  .trg-icon-btn { width: 44px; min-width: 44px; height: 44px; min-height: 44px; margin: 0; border-color: var(--line-soft); }
  .trg-dd { min-height: 44px; }
  .trg-dd__name { padding: 8px 0; }
  .trg-dd__x { width: 40px; min-width: 40px; height: 40px; min-height: 40px; margin-right: -4px; }
  .trg-flowmenu { width: 100%; max-width: 100%; }
  .trg-toolbar > button, .trg-flowmenu__item, .trg-flowmenu__acts > button { min-height: 44px; }
  .trg-flowmenu__tool { height: 40px; min-height: 40px; padding: 0 10px; }
  .trg-flowmenu__x { width: 40px; min-width: 40px; height: 40px; min-height: 40px; }
  .trg-flowmenu__confirm-box { margin-left: 4px; }
  .trg-form { grid-template-columns: minmax(0, 1fr); }
}
"""

TRIGGERS_JS = r"""
    // ---- Triggers page (console_triggers.py, root backlog 1041) ----
    const trg = {
      opened: false, all: false, rows: null, error: "", sources: null, sourcesError: "", mailboxes: null, mailboxesError: "", hookTest: null,
      expanded: {}, fire: {}, modal: null, release: null, pendingNew: "", feedCatalog: null,
      automations: null, flows: null, flowsError: "", library: {}, flowMenu: "", flowConfirm: "", useMsg: {},
    };
    const TRG_EVENTS_LIMIT = 20;
    const TRG_STATUS = { active: ["Active", "is-ok"], paused: ["Paused", "is-muted"], error: ["Error", "is-err"], failed: ["Error", "is-err"], disabled: ["Off", "is-muted"] };
    function trgAdmin() { return !!(state.principal && state.principal.admin); }
    function trgErr(e) { return String((e && e.message) || e || "The gateway did not say why."); }
    function trgAgo(iso, nowMs) {
      const t = Date.parse(String(iso || ""));
      if (!Number.isFinite(t)) return "";
      const s = Math.max(0, Math.round(((nowMs || Date.now()) - t) / 1000));
      if (s < 60) return "just now";
      const m = Math.round(s / 60);
      if (m < 60) return `${m} min ago`;
      const h = Math.round(m / 60);
      if (h < 24) return `${h} h ago`;
      return `${Math.round(h / 24)} d ago`;
    }
    // The sources a connection can be created for: GET /trigger-sources descriptors whose
    // `needs_connection` is true. A served source WITHOUT the boolean is a gateway older than the
    // connections contract: said loudly, never read as "needs none".
    function trgConnectableSources(items) {
      const out = [];
      const missing = [];
      for (const s of items || []) {
        if (!s || !s.available) continue;
        if (typeof s.needs_connection !== "boolean") { missing.push(`${s.id}@${s.version}`); continue; }
        if (!s.needs_connection) continue;
        // A mailbox-backed source (`connection_provider: "email_accounts"`, email received) reads the
        // person's mail accounts: its mailboxes are listed as rows, managed under Account → My email.
        if (s.connection_provider === "email_accounts") continue;
        if (!s.connection_schema || typeof s.connection_schema !== "object" || Array.isArray(s.connection_schema)) {
          throw new Error(`Trigger source ${s.id}@${s.version} needs a connection but serves no connection_schema object.`);
        }
        out.push(s);
      }
      if (missing.length) {
        throw new Error(`This gateway's trigger sources do not say whether they need a connection (needs_connection missing on ${missing.join(", ")}). Update the gateway.`);
      }
      return out;
    }
    // The trigger as the person reads it (the same words as Flow's trigger choices): "When <name> has a
    // new item", "When <name> is called", "When mail arrives in <mailbox>"; never `source_id@version`.
    function trgTriggerPhrase(row, sources) {
      const name = String(row.label || row.connection_id || "");
      if (row.source_id === "feed.item") return `When ${name} has a new item`;
      if (row.source_id === "webhook.received") return `When ${name} is called`;
      return trgSourceLabel(row, sources);
    }
    function trgSourceLabel(row, sources) {
      const s = (sources || []).find((x) => x.id === row.source_id && Number(x.version) === Number(row.source_version));
      return s ? String(s.label || s.id) : String(row.source_id);
    }
    function trgPrincipalText(p) {
      // The store's owner string is "<tenant>:<user>" (W2 principal_key); the default tenant is implied.
      if (typeof p === "string" && p.trim()) return p.trim().replace(/^default:/, "");
      if (p && typeof p === "object" && p.user_id) return p.tenant_id && p.tenant_id !== "default" ? `${p.tenant_id}/${p.user_id}` : String(p.user_id);
      return "";
    }
    function trgStatusChip(status) {
      const key = String(status || "").trim().toLowerCase();
      const known = TRG_STATUS[key];
      if (known) return `<span class="trg-chip ${known[1]}">${esc(known[0])}</span>`;
      return `<span class="trg-chip is-warn">${esc(key || "unknown")}</span>`;
    }
    // What a connection is doing, in words (operator ruling): the Listening switch is the person's
    // (`paused`), the only control; whether an automation uses it (`used_by`) is the system's economy
    // and never moves the switch. `always_listen` ("When nothing uses it") keeps fetching when nothing uses it.
    function trgUsedBy(r) {
      if (Array.isArray(r.used_by)) return r.used_by.length;
      return typeof r.used_by === "number" ? r.used_by : null;
    }
    // The listening state in words; WHO uses it is the row's Handled by (names and flows), so the
    // status counts the active users ("Listening · used by 2 automations"); an unused connection
    // is "Waiting for an automation to use it".
    function trgListeningWords(paused, usedBy, alwaysListen, names) {
      if (paused) return "Paused";
      const n = (names || []).length;
      if (n) return `Listening · used by ${n} automation${n === 1 ? "" : "s"}`;
      if (usedBy === null) return "Listening";
      if (usedBy > 0) return `Listening · used by ${usedBy} automation${usedBy === 1 ? "" : "s"}`;
      if (alwaysListen) return "Listening · kept on even when nothing uses it";
      return "Waiting for an automation to use it";
    }
    // The titles of your active automations that read a connection (or a mailbox).
    function trgUserNames(automations, match) {
      return (automations || []).filter((a) => a && a.status === "active" && a.trigger && match(a.trigger))
        .map((a) => String(a.title || a.automation_id || "an automation"));
    }
    function trgConnectionMatch(r) {
      return (t) => !!(t.config && t.config.connection_id === r.connection_id);
    }
    // A mail trigger's account: "self", "default" and no value are the primary mailbox (the
    // gateway's validate_trigger_account).
    function trgMailboxMatch(m) {
      return (t) => {
        if (t.source_id !== "email.received") return false;
        const account = String((t.config && t.config.account) || "self");
        return account === m.account_id || ((account === "self" || account === "default") && !!m.primary);
      };
    }
    function trgConnectionUsers(r, automations) {
      return trgUserNames(automations, trgConnectionMatch(r));
    }
    function trgMailboxUsers(m, automations) {
      return trgUserNames(automations, trgMailboxMatch(m));
    }

    // ---- Handled by (operator 2026-10-26): which flows treat a trigger's events, as ONE dropdown.
    // Its face (a select-looking box, the column's width) shows the selected flow's name ("+1" when
    // several, a muted "paused" when the only one is paused), or "Choose a flow…"; the name opens
    // that flow in Flow (`/apps/flow/?flow=<library flow id>`), the × beside a lone flow stops it
    // handling the trigger (asked first). The menu: "New flow for this trigger…", then the published
    // triggered flows, a checkmark on those handling it; a checked one carries Pause (Resume), Runs
    // (Observer) and × on its row. A row's key is its connection id, or `mail:<mailbox id>` for a
    // mailbox: the same key is Flow's `?trigger=` value (Flow docs/web-editor.md).
    const TRG_NEW_FLOW = "New flow for this trigger…";
    const TRG_CHOOSE_FLOW = "Choose a flow…";
    const TRG_NOT_IN_LIBRARY = "Not in the Flow library (ADR-0040)";
    const TRG_STOP_HANDLING = "Stop handling this trigger";
    const TRG_RUNS_TIP = "Its runs in Observer";
    // Observer's documented Automations page (`#automations`; Observer has no per-automation link).
    const TRG_OBSERVER_PATH = "/#automations";
    function trgMailKey(id) { return `mail:${id}`; }
    function trgFlowPath(key) {
      const k = String(key);
      return k.startsWith("mail:") ? `/?trigger=mail:${encodeURIComponent(k.slice(5))}` : `/?trigger=${encodeURIComponent(k)}`;
    }
    // A flow of the Flow library, opened in Flow (Flow docs/web-editor.md, "Open A Library Flow From A Link").
    function trgLibraryPath(flowId) { return `/?flow=${encodeURIComponent(String(flowId))}`; }
    // The library flow behind each workflow published from Flow: bundle id → the id of the flow it
    // was published from (the manifest's `metadata.source.root_flow_id`, written by POST
    // /visualflows/{id}/publish). Shipped and imported workflows have none (ADR-0040).
    function trgLibraryIds(items) {
      const out = {};
      for (const b of items || []) {
        const src = b && b.metadata && b.metadata.source && typeof b.metadata.source === "object" ? b.metadata.source : null;
        const id = src && typeof src.root_flow_id === "string" ? src.root_flow_id.trim() : "";
        if (b && b.source === "published" && id) out[String(b.bundle_id)] = id;
      }
      return out;
    }
    // A flow across its versions: "<bundle id>:<flow id>" (an automation runs one pinned version).
    function trgFlowKey(bundle, flowId) { return `${bundle}:${flowId}`; }
    // Your automations (active and paused) on this trigger, in list order: who handles its events.
    // `library` (trgLibraryIds) gives each its Flow library id ("" when none).
    function trgHandlers(automations, match, library) {
      if (!Array.isArray(automations)) return null;
      return automations.filter((a) => a && (a.status === "active" || a.status === "paused") && a.trigger && match(a.trigger)).map((a) => {
        const bundle = String((a.target && a.target.bundle_ref) || "").split("@")[0];
        return {
          id: String(a.automation_id || ""), title: String(a.title || "an automation"), paused: a.status === "paused",
          flow: String(a.flow_name || (a.target && a.target.flow_id) || ""),
          bundle, flowId: String((a.target && a.target.flow_id) || ""), library: String((library && library[bundle]) || ""),
        };
      });
    }
    // The page's own glyphs next to the console's registry (ICONS): 24x24 strokes, currentColor.
    function trgIcon(name) {
      const own = {
        send: '<path d="M20.5 3.5 10.5 13.5"></path><path d="M20.5 3.5 14 20.5l-3.5-7-7-3.5z"></path>',
        plus: '<path d="M12 5v14M5 12h14"></path>',
        check: '<path d="m5 12.5 4.5 4.5L19 7.5"></path>',
        x: '<path d="M7 7l10 10M17 7 7 17"></path>',
        chevron: '<path d="m7 10 5 5 5-5"></path>',
      };
      return own[name] ? svgIcon(own[name]) : (ICONS[name] || "");
    }
    // A handler's words: the flow's name; when two automations run the same flow here, with the title.
    function trgChipText(h, handlers) {
      const name = h.flow || h.title;
      const twins = (handlers || []).filter((x) => (x.flow || x.title) === name).length;
      return twins > 1 && h.title !== name ? `${name} · ${h.title}` : name;
    }
    // The flow's name on the face: a link to it in Flow, or (no library flow) its name, said why.
    function trgFlowNameMarkup(h, name, cls) {
      if (h.library) {
        return `<button type="button" class="${cls}" data-trg-openflow="${esc(h.library)}" data-af-tip="Open ${esc(name)} in Flow" aria-label="Open ${esc(name)} in Flow">${esc(name)}</button>`;
      }
      return `<span class="${cls} is-off" tabindex="0" role="note" data-af-tip="${TRG_NOT_IN_LIBRARY}" aria-label="${esc(`${name}: ${TRG_NOT_IN_LIBRARY}`)}">${esc(name)}</span>`;
    }
    // The face: the toggle covers the whole box (a click anywhere opens the menu); the name link and
    // the × sit above it. Automations not read (null): said, never a false "Choose a flow…".
    function trgFaceMarkup(key, label, handlers, open) {
      const toggle = `<button type="button" class="trg-dd__toggle" data-trg-useflow="${esc(key)}" aria-haspopup="menu" aria-expanded="${open ? "true" : "false"}" aria-label="${esc(`Flows handling ${label}`)}">`
        + `<span class="trg-dd__chev" aria-hidden="true">${trgIcon("chevron")}</span></button>`;
      if (!handlers) return `<div class="trg-dd">${toggle}<span class="trg-dd__value"><span class="trg-dd__text is-placeholder">Automations not read</span></span></div>`;
      if (!handlers.length) return `<div class="trg-dd">${toggle}<span class="trg-dd__value"><span class="trg-dd__text is-placeholder">${TRG_CHOOSE_FLOW}</span></span></div>`;
      const h = handlers[0];
      const name = trgChipText(h, handlers);
      const more = handlers.length > 1 ? `<span class="trg-dd__more" aria-label="${esc(`and ${handlers.length - 1} more`)}">+${handlers.length - 1}</span>` : "";
      const paused = handlers.length === 1 && h.paused ? `<span class="trg-dd__state">paused</span>` : "";
      const x = handlers.length === 1
        ? `<button type="button" class="trg-dd__x" data-trg-unhandle="${esc(h.id)}" aria-label="${esc(`Stop handling: remove ${name} from ${label}`)}" data-af-tip="${TRG_STOP_HANDLING}">${trgIcon("x")}</button>`
        : "";
      return `<div class="trg-dd has-value${handlers.length === 1 && h.paused ? " is-paused" : ""}">${toggle}<span class="trg-dd__value">${trgFlowNameMarkup(h, name, "trg-dd__name")}${paused}${more}</span>${x}</div>`;
    }
    // The Handled by cell: the face, the menu when open, the last outcome under it.
    function trgHandledMarkup(key, label, handlers, o) {
      const open = o.flowMenu === key;
      return `<div class="trg-hb" data-trg-hb="${esc(key)}"><span class="trg-card-label">Handled by</span>${trgFaceMarkup(key, label, handlers, open)}`
        + (open ? `<div class="trg-hb__anchor">${trgFlowMenuMarkup(key, label, o.flows, o.flowsError, handlers, o.flowConfirm)}</div>` : "")
        + trgUseLine(o.useMsg && o.useMsg[key]) + `</div>`;
    }
    // Your published triggered flows (GET /bundles entrypoints with `triggerable`), by name.
    function trgTriggeredFlows(items) {
      const out = [];
      for (const b of items || []) {
        const defaults = b && b.automation_defaults && typeof b.automation_defaults === "object" ? b.automation_defaults : {};
        for (const ep of (b && b.entrypoints) || []) {
          if (!ep || ep.triggerable !== true) continue;
          out.push({ workflowId: String(ep.workflow_id || ""), bundle: String(b.bundle_id), bundleRef: String(b.bundle_ref || `${b.bundle_id}@${b.bundle_version}`), flowId: String(ep.flow_id), name: String(ep.name || ep.flow_id), defaults: defaults[ep.flow_id] || null });
        }
      }
      return out.sort((a, b) => a.name.localeCompare(b.name));
    }
    // The menu's flows: every published triggered flow, plus any flow handling this trigger that is
    // not published any more (so every automation here is reachable), by name; `handlers` = theirs.
    function trgMenuFlows(flows, handlers) {
      const items = (flows || []).map((f) => ({ key: trgFlowKey(f.bundle, f.flowId), name: f.name, workflowId: f.workflowId }));
      for (const h of handlers || []) {
        const key = trgFlowKey(h.bundle, h.flowId);
        if (!items.some((i) => i.key === key)) items.push({ key, name: h.flow || h.title, workflowId: "" });
      }
      return items.sort((a, b) => a.name.localeCompare(b.name)).map((i) => Object.assign(i, { handlers: (handlers || []).filter((h) => trgFlowKey(h.bundle, h.flowId) === i.key) }));
    }
    function trgFlowMenuMarkup(key, label, flows, flowsError, handlers, confirm) {
      const k = esc(key);
      let html = `<div class="trg-flowmenu" role="menu" aria-label="${esc(`Flows handling ${label}`)}" data-trg-flowmenu="${k}">`;
      html += `<button type="button" role="menuitem" class="trg-flowmenu__item is-new" data-trg-newflow="${k}"><span class="trg-flowmenu__mark" aria-hidden="true">${trgIcon("plus")}</span><span class="trg-flowmenu__text">${TRG_NEW_FLOW}</span></button>`;
      const items = trgMenuFlows(flows, handlers);
      if (flowsError) html += `<p class="trg-flowmenu__note is-error" role="status">Could not read your flows: ${esc(flowsError)}</p>`;
      else if (!flows) html += `<p class="trg-flowmenu__note">${trgLoadingMarkup("Reading your flows...")}</p>`;
      else if (!items.length) html += `<p class="trg-flowmenu__note">No triggered flow yet: start with a new one.</p>`;
      if (items.length) html += `<p class="trg-flowmenu__head" role="presentation">Or let one of your triggered flows handle it</p>`;
      for (const it of items) {
        if (it.handlers.length) { for (const h of it.handlers) html += trgCheckedEntryMarkup(it, h, label, confirm); continue; }
        html += `<button type="button" role="menuitemcheckbox" aria-checked="false" class="trg-flowmenu__item" data-trg-pickflow="${k}" data-trg-flow="${esc(it.workflowId)}">`
          + `<span class="trg-flowmenu__mark" aria-hidden="true"></span><span class="trg-flowmenu__text"><span class="trg-flowmenu__name">${esc(it.name)}</span></span></button>`;
      }
      return html + `</div>`;
    }
    // A flow handling the trigger (one entry per automation): ✓, its name, "Handles it" / "Paused"
    // (with the automation's title when it is not the flow's name), then on the same row Pause
    // (Resume), Runs (its runs in Observer) and × (stop handling, asked here first: Remove / Keep).
    function trgCheckedEntryMarkup(it, h, label, confirm) {
      const id = esc(h.id);
      const meta = [h.paused ? "Paused" : "Handles it", h.title !== it.name ? h.title : ""].filter(Boolean).join(" · ");
      let html = `<div class="trg-flowmenu__entry${h.paused ? " is-paused" : ""}" data-trg-entry="${id}">`
        + `<button type="button" role="menuitemcheckbox" aria-checked="true" class="trg-flowmenu__item is-checked" data-trg-checked="${id}" data-trg-mflow="${esc(it.key)}">`
        + `<span class="trg-flowmenu__mark" aria-hidden="true">${trgIcon("check")}</span><span class="trg-flowmenu__text"><span class="trg-flowmenu__name">${esc(it.name)}</span><span class="trg-flowmenu__meta">${esc(meta)}</span></span></button>`;
      if (confirm === h.id) {
        return html + `</div><div class="trg-flowmenu__confirm-box" role="group" aria-label="${esc(`Remove ${it.name}`)}"><p class="trg-flowmenu__confirm" role="alert">${esc(trgRemoveQuestion(it.name))}</p>`
          + `<div class="trg-flowmenu__acts"><button type="button" role="menuitem" class="danger" data-trg-remove-now="${id}">Remove</button><button type="button" role="menuitem" class="secondary" data-trg-remove-cancel="${id}">Keep</button></div></div>`;
      }
      const title = esc(h.title);
      return html + `<span class="trg-flowmenu__tools">`
        + (h.paused
          ? `<button type="button" role="menuitem" class="trg-flowmenu__tool" data-trg-resume="${id}" aria-label="Resume ${title}" data-af-tip="Turn it on again">Resume</button>`
          : `<button type="button" role="menuitem" class="trg-flowmenu__tool" data-trg-pause="${id}" aria-label="Pause ${title}" data-af-tip="Pause it">Pause</button>`)
        + `<button type="button" role="menuitem" class="trg-flowmenu__tool is-link" data-trg-runs="${id}" aria-label="Runs of ${title} in Observer" data-af-tip="${TRG_RUNS_TIP}">Runs</button>`
        + `<button type="button" role="menuitem" class="trg-flowmenu__x" data-trg-remove="${id}" aria-label="${esc(`Stop handling: remove ${it.name} from ${label}`)}" data-af-tip="${TRG_STOP_HANDLING}">${trgIcon("x")}</button>`
        + `</span></div>`;
    }
    function trgRemoveQuestion(name) {
      return `Remove ${name} from this trigger? Its runs stay in Observer.`;
    }
    function trgUseLine(msg) {
      if (!msg) return "";
      if (msg.pending) return `<span class="trg-fire" role="status">${esc(msg.text)}</span>`;
      return `<span class="trg-fire ${msg.ok ? "is-ok" : "is-failed"}" role="status">${esc(msg.text)}</span>`;
    }
    // Pause / Resume / Remove of an automation that handles a trigger (the automations command
    // route; Remove is `automation.archive`: the gateway deletes no automation, its history stays).
    function trgCommandWords(verb, title, label) {
      if (verb === "pause") return { type: "automation.pause", status: "paused", pending: `Pausing ${title}...`, done: `${title} is paused.`, not: `${title} was not paused` };
      if (verb === "resume") return { type: "automation.resume", status: "active", pending: `Resuming ${title}...`, done: `${title} is on again.`, not: `${title} was not resumed` };
      return { type: "automation.archive", status: "", pending: `Removing ${title}...`, done: `${title} no longer handles ${label}.`, not: `${title} was not removed` };
    }
    function trgCommandRefusal(e, not) {
      if (e && e.status === 401) return "Your session expired: sign in again, then try again.";
      return `${not}: ${trgErr(e)}`;
    }
    // The automation a pick creates: the flow's published defaults (inputs, context, and the
    // trigger's other settings when the flow was made for this kind of trigger), with THIS trigger.
    function trgUseFlowBody(flow, target, requestId) {
      const d = flow.defaults && typeof flow.defaults === "object" ? flow.defaults : {};
      const dt = d.trigger && typeof d.trigger === "object" ? d.trigger : {};
      const same = dt.source_id === target.source_id;
      const config = Object.assign({}, same && dt.config && typeof dt.config === "object" ? dt.config : {});
      delete config.connection_id;
      delete config.account;
      const trigger = { source_id: target.source_id, source_version: target.source_version, config };
      if (target.kind === "mailbox") config.account = target.id;
      else trigger.connection_id = target.id;
      const body = { request_id: requestId, title: flow.name, target: { bundle_ref: flow.bundleRef, flow_id: flow.flowId, input_data: Object.assign({}, d.input_data || {}) }, trigger };
      if (d.context && typeof d.context === "object") body.context = d.context;
      return body;
    }
    // A refused pick, in words (the gateway's reason codes).
    function trgUseFlowRefusal(e, flowName, label) {
      const code = String((e && e.detail && e.detail.reason_code) || "");
      if (e && e.status === 401) return "Your session expired: sign in again, then try again.";
      if (code === "email_account_cannot_read") return `${flowName} cannot read ${label}: it has no incoming server. Connect it again with its incoming server (My email).`;
      if (code === "email_account_not_found") return `${label} is not connected any more: add it again in My email.`;
      if (code === "connection_not_found" || code === "connection_not_yours") return `${label} is not one of your connections any more.`;
      if (code === "workflow_refused" || code === "forbidden" || (e && e.status === 403)) return `You may not run ${flowName} on this gateway: ask its administrator.`;
      if (code === "unknown_trigger_source" || code === "unsupported_feature") return `This gateway cannot run that trigger: ${trgErr(e)}`;
      return `${flowName} was not turned on: ${trgErr(e)}`;
    }
    function trgDoingText(r, automations) {
      if (typeof r.paused !== "boolean") return "";
      return trgListeningWords(r.paused, trgUsedBy(r), r.always_listen === true, trgConnectionUsers(r, automations));
    }
    function trgListenSwitch(r) {
      const id = esc(r.connection_id);
      const on = !r.paused;
      return `<button type="button" role="switch" class="af-switch af-switch--sm" aria-checked="${on ? "true" : "false"}" data-trg-listen="${id}" data-af-tip="${on ? "Pause" : "Resume"} ${esc(r.label || r.connection_id)}">`
        + `<span class="af-switch__track" aria-hidden="true"><span class="af-switch__thumb"></span></span><span class="af-switch__text"><span class="af-switch__label">Listening</span></span></button>`;
    }
    // Under the Listening switch, the state sentence drops the word the switch already says
    // ("Listening · used by 2 automations" → "Used by 2 automations"; "Paused" stays).
    function trgDoingShort(doing) {
      const t = String(doing || "").replace(/^Listening( · )?/, "");
      return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
    }
    function trgStatusCell(r, automations) {
      const doing = trgDoingText(r, automations);
      if (!doing) return `<div class="trg-state"><div class="trg-state__row">${trgStatusChip(r.status)}</div><span class="trg-sub">listening state not reported (update the gateway)</span></div>`;
      const st = String(r.status || "").toLowerCase();
      const chip = st && st !== "active" ? trgStatusChip(r.status) : "";
      // A failing connection that is on says its problem (red) in place of the listening words.
      const problem = !r.paused ? trgErrorText(r) : "";
      const line = problem
        ? `<span class="trg-doing trg-error" role="status" data-trg-doing="${esc(r.connection_id)}">${esc(problem)}</span>`
        : `<span class="trg-doing" data-trg-doing="${esc(r.connection_id)}">${esc(trgDoingShort(doing))}</span>`;
      return `<div class="trg-state"><div class="trg-state__row">${trgListenSwitch(r)}${chip}</div>${line}${trgAdvancedMarkup(r)}</div>`;
    }
    // The operator's "Advanced" (collapsed, per connection), content-named per the console's rule (R15 D1,
    // no "Advanced" anywhere): "When nothing uses it" → keep fetching even when no automation uses it.
    function trgAdvancedMarkup(r) {
      if (typeof r.always_listen !== "boolean") return "";
      const id = esc(r.connection_id);
      return `<details class="trg-advanced"><summary>When nothing uses it</summary>`
        + `<button type="button" role="switch" class="af-switch af-switch--sm" aria-checked="${r.always_listen ? "true" : "false"}" data-trg-always="${id}">`
        + `<span class="af-switch__track" aria-hidden="true"><span class="af-switch__thumb"></span></span><span class="af-switch__text"><span class="af-switch__label">Keep fetching even when nothing uses it</span></span></button></details>`;
    }
    async function setTriggerAlwaysListen(id, on) {
      try {
        await api(`/api/gateway/triggers/connections/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify({ always_listen: on }) });
        await loadTriggers();
      } catch (e) {
        trgMessage(`Not saved: ${trgErr(e)}`, "error");
        renderTriggers();
      }
    }
    async function setTriggerPaused(id, paused) {
      try {
        await api(`/api/gateway/triggers/connections/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify({ paused }) });
        await loadTriggers();
      } catch (e) {
        trgMessage(`${paused ? "Not paused" : "Not resumed"}: ${trgErr(e)}`, "error");
        renderTriggers();
      }
    }
    // UX #9: the stored error (`last_error {code, cause, fix}`), in words and in red.
    const TRG_HTTP_WORDS = { 400: "bad request", 401: "unauthorized", 403: "forbidden", 404: "not found", 410: "gone", 429: "too many requests", 500: "server error", 502: "bad gateway", 503: "unavailable" };
    function trgErrorText(r) {
      const e = r && r.last_error;
      if (!e || typeof e !== "object") return "";
      const code = String(e.code || "");
      const cause = String(e.cause || e.message || "");
      if (r.source_id === "feed.item" || code.startsWith("feed_")) {
        const m = /HTTP (\d{3})/.exec(cause);
        if (m) return `Can't read the feed: the address answered ${m[1]}${TRG_HTTP_WORDS[m[1]] ? ` (${TRG_HTTP_WORDS[m[1]]})` : ""}. Check the feed address.`;
        if (code === "feed_unreachable") return "Can't read the feed: it could not be reached. Check the address and the network.";
        if (code === "feed_unreadable") return "Can't read the feed: the address does not answer with an RSS or Atom feed. Check the feed address.";
        return `Can't read the feed: ${cause}${e.fix ? ` ${e.fix}` : ""}`;
      }
      if (code.startsWith("webhook_")) return `Last call refused: ${webhookRefusalWords(code)}`;
      return `${cause}${e.fix ? ` ${e.fix}` : ""}`.trim();
    }
    function trgFireLine(fire) {
      if (!fire) return "";
      if (fire.pending) return `<span class="trg-fire" role="status">Sending a test event...</span>`;
      if (fire.ok) return `<span class="trg-fire is-ok" role="status">Test event #${esc(fire.sequence)} sent.</span>`;
      return `<span class="trg-fire is-failed" role="status">Test not sent: ${esc(fire.message || "")}</span>`;
    }
    // The person's mailboxes as rows (source "When an email arrives"): an email trigger reads a mail
    // account, created and managed under Account → My email (GET /me/email/accounts).
    const TRG_MAILBOX_STATE = {
      connected: ["Active", "is-ok"], receive_only: ["Can't send", "is-warn"], paused: ["Paused", "is-muted"],
      needs_reconnect: ["Needs reconnecting", "is-warn"], unavailable: ["Unavailable", "is-muted"], not_connected: ["Not connected", "is-muted"],
    };
    function trgMailboxStatusChip(m) {
      const st = String((m.mailbox && m.mailbox.state) || "").trim();
      // A healthy mailbox needs no chip: the listening words say it all.
      if (!m.enabled || st === "connected") return "";
      const known = TRG_MAILBOX_STATE[st];
      if (known) return `<span class="trg-chip ${known[1]}">${esc(known[0])}</span>`;
      return `<span class="trg-chip is-warn">${esc(st || "unknown")}</span>`;
    }
    // A mailbox row: the same three states, with the mailbox's own Active switch (My email → Mailboxes).
    function trgMailboxStatusCell(m, automations) {
      const users = trgMailboxUsers(m, automations);
      const words = trgListeningWords(!m.enabled, automations ? users.length : null, false, users);
      const id = esc(m.account_id);
      return `<div class="trg-state"><div class="trg-state__row"><button type="button" role="switch" class="af-switch af-switch--sm" aria-checked="${m.enabled ? "true" : "false"}" data-trg-mailbox-use="${id}" data-af-tip="${m.enabled ? "Pause" : "Resume"} ${esc(m.name || m.address || m.account_id)}">`
        + `<span class="af-switch__track" aria-hidden="true"><span class="af-switch__thumb"></span></span><span class="af-switch__text"><span class="af-switch__label">Listening</span></span></button>${trgMailboxStatusChip(m)}</div>`
        + `<span class="trg-doing">${esc(trgDoingShort(words))}</span></div>`;
    }
    async function setMailboxInUse(id, enabled) {
      try {
        await api(`/api/gateway/me/email/accounts/${encodeURIComponent(id)}/enabled`, { method: "PUT", body: JSON.stringify({ enabled }) });
        await loadTriggers();
      } catch (e) {
        trgMessage(`Not saved: ${trgErr(e)}`, "error");
        renderTriggers();
      }
    }
    // What automations may do with the mailbox, in My email's words (the gateway's `access`).
    function trgMailboxAccessWords(m) {
      const access = m.access || (m.can_write ? "write" : "read");
      return access === "write" ? "Read and write" : "Read only";
    }
    function mailboxRowsMarkup(items, opts) {
      const o = opts || {};
      return (items || []).filter((m) => m && m.configured).map((m) => {
        const id = esc(m.account_id);
        const w = m.watcher || {};
        const last = w.last_poll ? `Checked ${trgAgo(w.last_poll, o.now) || w.last_poll}` : "Never";
        // Named like My email: the mailbox's name (its address); the person's own mailbox from My
        // email "Main mailbox" and the access ("Read and write", "Read only") as quiet tags beside it.
        const name = m.name || m.address || m.account_id;
        return `<tr class="trg-row trg-row--mailbox" data-trg-mailbox="${id}">`
          + `<td class="trg-conn"><div class="trg-conn__head"><span class="trg-name">${esc(name)}</span>${m.primary ? `<span class="trg-tag is-accent" data-af-tip="Your own mailbox, from My email">Main mailbox</span>` : ""}<span class="trg-tag">${esc(trgMailboxAccessWords(m))}</span></div>`
          + `<span class="trg-sub">When mail arrives in ${esc(m.address || m.account_id)}</span></td>`
          + `<td class="trg-handled-cell">${trgHandledMarkup(trgMailKey(m.account_id), name, trgHandlers(o.automations, trgMailboxMatch(m), o.library), o)}</td>`
          + `<td class="trg-status">${trgMailboxStatusCell(m, o.automations)}</td>`
          + trgLastCell(last, "")
          + `<td class="trg-actions-cell"><div class="trg-actions">${trgIconButton(`data-trg-mailbox-manage="${id}"`, "mail", `Manage ${name} in My email`, "Manage in My email")}</div></td></tr>`;
      }).join("");
    }
    // An icon button: its words are the accessible name and the tooltip.
    function trgIconButton(attrs, icon, name, tip, extraClass) {
      return `<button type="button" class="trg-icon-btn${extraClass ? ` ${extraClass}` : ""}" ${attrs} aria-label="${esc(name)}" data-af-tip="${esc(tip || name)}"><span class="button-icon" aria-hidden="true">${trgIcon(icon)}</span></button>`;
    }
    function trgLastCell(when, fire) {
      return `<td class="trg-last"><span class="trg-card-label">Last event</span><span class="trg-last__when">${esc(when)}</span>${fire || ""}</td>`;
    }
    const TRG_COLS = 5;
    function triggersRowsMarkup(rows, opts) {
      const o = opts || {};
      const cols = TRG_COLS;
      const list = rows || [];
      const mail = !o.all ? mailboxRowsMarkup(o.mailboxes, o) : "";
      if (!list.length && mail) return mail;
      if (!list.length && !o.all) {
        return `<tr><td colspan="${cols}" class="trg-empty"><p class="trg-empty__title">Nothing to listen to yet.</p>`
          + `<div class="trg-empty__actions"><button type="button" class="secondary" data-trg-empty="mailbox">Add a mailbox (My email)</button>`
          + `<button type="button" class="secondary" data-trg-empty="feed.item">Add a feed</button>`
          + `<button type="button" class="secondary" data-trg-empty="webhook.received">Add a webhook</button></div></td></tr>`;
      }
      if (!list.length) {
        return `<tr><td colspan="${cols}" class="trg-empty">${o.all ? "No account has a connection yet." : "No connection yet. Create one to let your automations listen to a mailbox, a feed or a webhook."}</td></tr>`;
      }
      return list.map((r) => {
        const id = esc(r.connection_id);
        const label = esc(r.label || r.connection_id);
        const phrase = esc(trgTriggerPhrase(r, o.sources));
        const last = r.last_event_at ? trgAgo(r.last_event_at, o.now) || String(r.last_event_at) : "Never";
        const open = !!(o.expanded && o.expanded[r.connection_id]);
        const owner = o.all ? trgPrincipalText(r.principal) : "";
        const name = String(r.label || r.connection_id);
        const acts = [
          trgIconButton(`data-trg-events="${id}" aria-expanded="${open ? "true" : "false"}"`, "logs", `Events of ${name}`, `Recent events of ${name}`),
          trgIconButton(`data-trg-test="${id}"`, "send", `Test ${name}`, `Send a test event to ${name}`),
          trgIconButton(`data-trg-delete="${id}"`, "trash", `Delete ${name}`, "", "is-danger"),
        ];
        // Connection · Handled by (yours) or Account (the admin's All accounts) · Status · Last event · Actions.
        let html = `<tr class="trg-row" data-trg-row="${id}">`
          + `<td class="trg-conn"><div class="trg-conn__head"><span class="trg-name">${label}</span></div><span class="trg-sub">${phrase}</span>${r.paused && trgErrorText(r) ? `<span class="trg-error" role="status">${esc(trgErrorText(r))}</span>` : ""}</td>`
          + (o.all
            ? `<td class="trg-account"><span class="trg-card-label">Account</span>${owner ? esc(owner) : `<span class="trg-sub">owner not reported</span>`}</td>`
            : `<td class="trg-handled-cell">${trgHandledMarkup(r.connection_id, name, trgHandlers(o.automations, trgConnectionMatch(r), o.library), o)}</td>`)
          + `<td class="trg-status">${trgStatusCell(r, o.automations)}</td>`
          + trgLastCell(last, trgFireLine(o.fire && o.fire[r.connection_id]))
          + `<td class="trg-actions-cell"><div class="trg-actions">${acts.join("")}</div></td></tr>`;
        if (open) html += `<tr class="trg-detail" data-trg-detail="${id}"><td colspan="${cols}">${triggerDetailMarkup(r, o.expanded[r.connection_id])}</td></tr>`;
        return html;
      }).join("") + mail;
    }
    function trgCopyRow(label, value, key) {
      return `<div class="trg-field trg-field--wide"><span class="trg-label">${esc(label)}</span>`
        + `<div class="trg-copy-row"><code data-trg-value="${esc(key)}">${esc(value)}</code>`
        + `<button type="button" class="secondary" data-trg-copy="${esc(key)}" aria-label="Copy the ${esc(label.toLowerCase())}">Copy</button></div></div>`;
    }
    // The expanded row: a webhook's address (copy), then the recent events, newest first.
    function triggerDetailMarkup(row, detail) {
      const d = detail || {};
      let html = `<div class="trg-detail__box">`;
      if (row.ingress_url) {
        html += trgCopyRow("Webhook address", row.ingress_url, `ingress:${row.connection_id}`)
          + `<p class="trg-help">Senders sign each request with this connection's secret (Standard Webhooks). The secret was shown once, when the connection was created.</p>`;
      }
      html += `<p class="trg-detail__head">Recent events</p>`;
      if (d.loading) return html + `<p class="trg-empty">${trgLoadingMarkup("Reading the events...")}</p></div>`;
      if (d.error) return html + `<p class="message error">Could not read the events: ${esc(d.error)}</p></div>`;
      html += triggerEventsMarkup(d.events || []);
      return html + `</div>`;
    }
    // UX #10: an event as a sentence ("Test event", "New item: Release 0.13", "Call received").
    function triggerEventSentence(e) {
      const d = e && e.data && typeof e.data === "object" ? e.data : {};
      const type = String((e && e.type) || "");
      if (d.test === true) return "Test event";
      if (type.includes("feed")) return `New item: ${d.title || e.subject || "untitled"}`;
      if (type.includes("webhook")) return "Call received";
      if (type.includes("email")) return `New mail: ${e.subject || d.subject || "no subject"}`;
      return e.subject ? `${type || "Event"}: ${e.subject}` : (type || "Event");
    }
    // "just now" / "12 min ago" within the hour, else "09:00" today, else "Oct 24 · 09:00".
    function trgWhen(iso, nowMs) {
      const t = Date.parse(String(iso || ""));
      if (!Number.isFinite(t)) return "";
      const now = nowMs || Date.now();
      if (now - t < 3600 * 1000) return trgAgo(iso, now);
      const d = new Date(t), n = new Date(now);
      const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      if (d.toDateString() === n.toDateString()) return hm;
      return `${d.toLocaleString("en", { month: "short" })} ${d.getDate()} · ${hm}`;
    }
    function triggerEventsMarkup(events) {
      const list = (events || []).slice().sort((a, b) => Number(b.sequence || 0) - Number(a.sequence || 0)).slice(0, TRG_EVENTS_LIMIT);
      if (!list.length) return `<p class="trg-empty">No event yet. Send a test event to see one here.</p>`;
      const items = list.map((e) => {
        const when = e.time ? trgWhen(e.time) : "";
        return `<li class="trg-event" data-trg-event="${esc(e.id || "")}"><span class="trg-event__line">${esc(triggerEventSentence(e))}${when ? ` · ${esc(when)}` : ""}</span>`
          + `<details><summary>Details</summary><pre>${esc(JSON.stringify(e, null, 2))}</pre></details></li>`;
      }).join("");
      return `<ul class="trg-events">${items}</ul>`;
    }
    function trgMessage(text, tone) {
      const el = $("triggers-message");
      if (!el) return;
      el.textContent = text || "";
      el.className = `message trg-message${tone ? ` ${tone}` : ""}`;
    }
    function openTriggersPage() {
      if (!state.principal) return;
      if (!trg.opened) {
        trg.opened = true;
        const slot = $("triggers-all-slot");
        slot.hidden = !trgAdmin();
        if (trgAdmin()) {
          const sw = afSwitchCreate({ id: "triggers-all", label: "All accounts", description: "Admin view: every account's connections, with who owns each. Connections belong to one person; off shows only yours.", checked: false, small: true });
          slot.append(...sw.nodes);
          afSwitchBind(sw.button, async (next) => { trg.all = next; trg.expanded = {}; trg.rows = null; await loadTriggers(); return next; }, (e) => trgMessage(trgErr(e), "error"));
        }
      }
      loadTriggers();
    }
    async function loadTriggerSources() {
      try {
        const out = await api("/api/gateway/trigger-sources");
        trg.sources = (out && out.items) || [];
        trg.sourcesError = "";
      } catch (e) {
        trg.sources = null;
        trg.sourcesError = trgErr(e);
      }
    }
    // The loading state of a list (spinner + "Reading …"), shared by Triggers, Events and My email:
    // a list is never shown empty, nor as its empty state, while its answer is pending.
    function trgLoadingMarkup(text) {
      return `<span class="trg-loading" role="status" aria-busy="true"><span class="trg-spinner" aria-hidden="true"></span>${esc(text)}</span>`;
    }
    async function loadTriggers() {
      // First read (or a new view): the list shows the loading state until connections AND mailboxes answered.
      if (!trg.rows || trg.error) { trg.rows = null; trg.error = ""; if (!trg.all) trg.mailboxes = null; renderTriggers(); }
      await loadTriggerSources();
      try {
        const out = await api(`/api/gateway/triggers/connections${trg.all ? "?all=true" : ""}`);
        if (!out || !Array.isArray(out.connections)) throw new Error("the gateway's answer has no connections list.");
        trg.rows = out.connections;
        trg.error = "";
      } catch (e) {
        trg.error = trgErr(e);
      }
      if (!trg.all) await Promise.all([loadTriggerMailboxes(), loadTriggerAutomations(), loadTriggerFlows()]);
      renderTriggers();
      for (const id of Object.keys(trg.expanded)) loadTriggerEvents(id);
      if (trg.pendingNew) { const want = trg.pendingNew; trg.pendingNew = ""; openTriggerModal(want); }
    }
    async function loadTriggerAutomations() {
      try {
        // Active AND paused: Handled by lists a paused automation with "(paused)".
        const out = await api("/api/gateway/automations?status=active,paused&limit=200");
        trg.automations = out && Array.isArray(out.items) ? out.items : null;
      } catch {
        trg.automations = null;  // the rows fall back to counts ("used by 2 automations")
      }
    }
    // The flows a pick can turn on: your published triggered flows (GET /bundles).
    async function loadTriggerFlows() {
      try {
        const out = await api("/api/gateway/bundles");
        if (!out || !Array.isArray(out.items)) throw new Error("the gateway's answer has no items list.");
        trg.flows = trgTriggeredFlows(out.items);
        trg.library = trgLibraryIds(out.items);
        trg.flowsError = "";
      } catch (e) {
        trg.flows = null;
        trg.flowsError = trgErr(e);
      }
    }
    // Open an app page through the gateway's app door (POST /apps/{id}/open, a signed-in handover)
    // in a new tab; a refusal is said on the row.
    async function trgOpenApp(appId, appName, path, key) {
      const tab = typeof window !== "undefined" && window.open ? window.open("about:blank", "_blank") : null;
      try {
        const res = await api(`/api/gateway/apps/${appId}/open`, { method: "POST", body: JSON.stringify({ origin: appBrowserOrigin(), path }) });
        if (tab) tab.location = res.open_url; else location.assign(res.open_url);
      } catch (e) {
        if (tab) tab.close();
        const hint = e && e.data && e.data.hint ? ` ${e.data.hint}` : "";
        trg.useMsg[key] = { ok: false, text: `Could not open ${appName}: ${trgErr(e)}${hint}` };
        renderTriggers();
      }
    }
    // The row a key names: {kind, id, label, source_id, source_version} (a mailbox's source version
    // is the gateway's email.received descriptor).
    function trgUseTarget(key) {
      if (String(key).startsWith("mail:")) {
        const id = String(key).slice(5);
        const m = (trg.mailboxes || []).find((x) => x.account_id === id);
        const src = (trg.sources || []).find((x) => x && x.id === "email.received" && x.available);
        if (!m) return null;
        if (!src) throw new Error("this gateway has no email trigger (email.received). Update the gateway.");
        return { kind: "mailbox", id, label: String(m.name || m.address || id), source_id: "email.received", source_version: Number(src.version), match: trgMailboxMatch(m) };
      }
      const r = (trg.rows || []).find((x) => x.connection_id === key);
      return r ? { kind: "connection", id: r.connection_id, label: String(r.label || r.connection_id), source_id: r.source_id, source_version: Number(r.source_version), match: trgConnectionMatch(r) } : null;
    }
    // A pick: create the automation from that flow with this trigger (POST /automations, the
    // creation Observer's New automation and Flow's Turn it on use), turned on; then Handled by.
    async function useFlowForTrigger(key, workflowId) {
      const flow = (trg.flows || []).find((f) => f.workflowId === workflowId);
      if (!flow || (trg.useMsg[key] && trg.useMsg[key].pending)) return;
      let target;
      try { target = trgUseTarget(key); } catch (e) { trg.useMsg[key] = { ok: false, text: `${flow.name} was not turned on: ${trgErr(e)}` }; renderTriggers(); return; }
      if (!target) return;
      trg.flowMenu = "";
      trg.flowConfirm = "";
      trg.useMsg[key] = { pending: true, text: `Turning on ${flow.name}...` };
      renderTriggers();
      trgFocus(`[data-trg-useflow="${CSS.escape(key)}"]`);
      try {
        const out = await api("/api/gateway/automations", { method: "POST", body: JSON.stringify(trgUseFlowBody(flow, target, trgRequestId())) });
        if (!out || !out.automation_id) throw new Error("the gateway's answer has no automation_id.");
        trg.useMsg[key] = { ok: true, text: `${flow.name} now handles ${target.label}. It is on.` };
        await loadTriggerAutomations();
      } catch (e) {
        trg.useMsg[key] = { ok: false, text: trgUseFlowRefusal(e, flow.name, target.label) };
      }
      renderTriggers();
    }
    function trgRequestId() {
      return `console-trigger-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    }
    // The row key a control sits in (its Handled by cell's `data-trg-hb`).
    function trgRowKey(el) {
      const hb = el && el.closest ? el.closest("[data-trg-hb]") : null;
      return hb ? hb.dataset.trgHb : "";
    }
    function trgFocus(selector) {
      try { const el = document.querySelector(selector); if (el) el.focus(); } catch {}
    }
    // A re-render keeps the focus: the focused control is found again by its data-trg-* attributes.
    function trgFocusSelector(root) {
      try {
        const el = document.activeElement;
        if (!el || el === root || !root.contains(el)) return "";
        return Array.from(el.attributes).filter((a) => a.name.startsWith("data-trg-")).map((a) => `[${a.name}="${CSS.escape(a.value)}"]`).join("");
      } catch { return ""; }
    }
    function toggleFlowMenu(key) {
      trg.flowMenu = trg.flowMenu === key ? "" : key;
      trg.flowConfirm = "";
      renderTriggers();
      if (trg.flowMenu) trgFocus(`[data-trg-flowmenu="${CSS.escape(key)}"] [role^="menuitem"]`);
    }
    function closeFlowMenu(focusBack) {
      const key = trg.flowMenu;
      if (!key) return;
      trg.flowMenu = "";
      trg.flowConfirm = "";
      renderTriggers();
      if (focusBack) trgFocus(`[data-trg-useflow="${CSS.escape(key)}"]`);
    }
    // × (on a checked entry, or beside the lone flow on the face): the menu open on this trigger,
    // asking "Remove <flow> from this trigger?" under that entry, Keep focused; "" = asked no more.
    function askRemoveInMenu(key, automationId) {
      trg.flowMenu = key;
      trg.flowConfirm = automationId || "";
      renderTriggers();
      const menu = `[data-trg-flowmenu="${CSS.escape(key)}"]`;
      if (automationId) trgFocus(`${menu} [data-trg-remove-cancel="${CSS.escape(automationId)}"]`);
    }
    // Pause / Resume / Remove one automation that handles a trigger. The receipt says the command is
    // queued; the runner applies it a moment later, so the list is read again until it shows it.
    async function automationCommandForTrigger(key, automationId, verb) {
      if (trg.useMsg[key] && trg.useMsg[key].pending) return;
      const a = (trg.automations || []).find((x) => x && String(x.automation_id) === automationId);
      if (!a) return;
      let label = String(key);
      try { const t = trgUseTarget(key); if (t) label = t.label; } catch {}
      const words = trgCommandWords(verb, String(a.title || "an automation"), label);
      trg.flowMenu = "";
      trg.flowConfirm = "";
      trg.useMsg[key] = { pending: true, text: words.pending };
      renderTriggers();
      trgFocus(`[data-trg-useflow="${CSS.escape(key)}"]`);
      try {
        await api(`/api/gateway/automations/${encodeURIComponent(automationId)}/commands`, { method: "POST", body: JSON.stringify({ command_id: trgRequestId(), type: words.type, payload: {} }) });
        const applied = await trgAwaitAutomation(automationId, words.status);
        trg.useMsg[key] = applied ? { ok: true, text: words.done }
          : { ok: false, text: `${words.not} yet: the gateway took the request but has not applied it. Refresh in a moment.` };
      } catch (e) {
        trg.useMsg[key] = { ok: false, text: trgCommandRefusal(e, words.not) };
      }
      renderTriggers();
    }
    // Read the automations again (at most ~6 s) until this one has `status` ("" = gone: removed).
    async function trgAwaitAutomation(id, status) {
      for (let i = 0; i < 12; i += 1) {
        if (i) await new Promise((resolve) => setTimeout(resolve, 500));
        await loadTriggerAutomations();
        if (!trg.automations) return false;
        const a = trg.automations.find((x) => x && String(x.automation_id) === id);
        if (status ? !!a && a.status === status : !a) return true;
      }
      return false;
    }
    async function loadTriggerMailboxes() {
      try {
        const out = await api("/api/gateway/me/email/accounts");
        if (!out || !Array.isArray(out.items)) throw new Error("the gateway's answer has no items list.");
        trg.mailboxes = out.items;
        trg.mailboxesError = "";
      } catch (e) {
        trg.mailboxes = [];
        trg.mailboxesError = trgErr(e);
      }
    }
    // Account → My email: the Accounts page and your own row's Email dialog (where mailboxes live).
    function openMyEmailFromTriggers() {
      const p = state.principal || {};
      $("tab-button-users").click();
      openAccountEmail({ id: String(p.user_id || ""), tenant_id: String(p.tenant_id || "default"), kind: "human", role: p.admin ? "admin" : "user" });
    }
    function renderTriggers() {
      const body = $("triggers-table");
      if (!body) return;
      $("triggers-account-head").hidden = !trg.all;
      $("triggers-handled-head").hidden = trg.all;
      const cols = TRG_COLS;
      if (trg.error) { body.innerHTML = `<tr><td colspan="${cols}" class="trg-empty is-error" role="alert">Could not list the connections: ${esc(trg.error)}</td></tr>`; return; }
      if (!trg.rows || (!trg.all && trg.mailboxes === null)) { body.innerHTML = `<tr><td colspan="${cols}" class="trg-empty">${trgLoadingMarkup(trg.all ? "Reading the connections..." : "Reading your connections and mailboxes...")}</td></tr>`; return; }
      const keep = trgFocusSelector(body);
      body.innerHTML = triggersRowsMarkup(trg.rows, { all: trg.all, sources: trg.sources || [], expanded: trg.expanded, fire: trg.fire, mailboxes: trg.mailboxes || [], automations: trg.all ? null : trg.automations,
        flows: trg.flows, flowsError: trg.flowsError, library: trg.library, flowMenu: trg.flowMenu, flowConfirm: trg.flowConfirm, useMsg: trg.useMsg });
      if (keep) trgFocus(keep);
      if (trg.sourcesError) trgMessage(`Could not read the trigger sources: ${trg.sourcesError}`, "error");
      else if (!trg.all && trg.mailboxesError) trgMessage(`Could not read your mailboxes: ${trg.mailboxesError}`, "error");
    }
    async function loadTriggerEvents(id) {
      if (!trg.expanded[id]) return;
      trg.expanded[id] = Object.assign({}, trg.expanded[id], { loading: !trg.expanded[id].events });
      renderTriggers();
      try {
        const out = await api(`/api/gateway/triggers/connections/${encodeURIComponent(id)}/events?limit=${TRG_EVENTS_LIMIT}`);
        if (!out || !Array.isArray(out.events)) throw new Error("the gateway's answer has no events list.");
        if (trg.expanded[id]) trg.expanded[id] = { events: out.events, error: "", loading: false };
      } catch (e) {
        if (trg.expanded[id]) trg.expanded[id] = { events: null, error: trgErr(e), loading: false };
      }
      renderTriggers();
    }
    function toggleTriggerEvents(id) {
      if (trg.expanded[id]) { delete trg.expanded[id]; renderTriggers(); return; }
      trg.expanded[id] = { loading: true };
      loadTriggerEvents(id);
    }
    async function testFireTrigger(id) {
      trg.fire[id] = { pending: true };
      renderTriggers();
      try {
        const out = await api(`/api/gateway/triggers/connections/${encodeURIComponent(id)}/test-fire`, { method: "POST", body: "{}" });
        if (!out || out.sequence === undefined || !out.event_id) throw new Error("the gateway's answer has no event_id and sequence.");
        trg.fire[id] = { ok: true, sequence: out.sequence, event_id: out.event_id };
      } catch (e) {
        trg.fire[id] = { ok: false, message: trgErr(e) };
      }
      // The test event is in the connection's stream: refresh the row (last event) and its events.
      await loadTriggers();
    }
    function confirmDeleteTrigger(id) {
      const row = (trg.rows || []).find((r) => r.connection_id === id);
      const tr = document.querySelector(`[data-trg-row="${CSS.escape(id)}"]`);
      if (!row || !tr) return;
      for (const old of Array.from(document.querySelectorAll("#triggers-table .row-confirm"))) old.remove();
      const confirmRow = document.createElement("tr");
      confirmRow.className = "row-confirm";
      const td = document.createElement("td");
      td.colSpan = TRG_COLS;
      const box = document.createElement("div");
      box.className = "inline-confirm";
      box.setAttribute("role", "group");
      const span = document.createElement("span");
      span.textContent = triggerDeleteQuestion(row.label || row.connection_id);
      const yes = document.createElement("button");
      yes.type = "button";
      yes.className = "danger";
      yes.textContent = "Delete";
      const no = document.createElement("button");
      no.type = "button";
      no.className = "secondary";
      no.textContent = "Cancel";
      no.onclick = () => confirmRow.remove();
      yes.onclick = async () => {
        yes.disabled = true;
        try {
          await api(`/api/gateway/triggers/connections/${encodeURIComponent(id)}`, { method: "DELETE" });
          delete trg.expanded[id];
          delete trg.fire[id];
          trgMessage(`Deleted ${row.label || id}.`, "ok");
          await loadTriggers();
        } catch (e) {
          yes.disabled = false;
          trgMessage(`Not deleted: ${trgErr(e)}`, "error");
        }
      };
      box.append(span, yes, no);
      td.append(box);
      confirmRow.append(td);
      tr.after(confirmRow);
      try { no.focus(); } catch {}
    }
    function triggerDeleteQuestion(label) {
      return `Delete ${label}? Automations that listen to it stop receiving its events.`;
    }

    // ---- the create dialog: the form engine for a source's `connection_schema` (the JSON Schema
    // subset Flow renders for `config_schema`).
    const TRG_FORM_KEYWORDS = new Set(["type", "title", "description", "enum", "default", "pattern", "format", "minimum", "maximum", "minLength", "maxLength", "examples", "writeOnly", "enumNames"]);
    // Labels for the settings of the shipped sources whose schemas carry no `title`.
    const TRG_FIELD_LABELS = {
      subject_path: "Subject (path in the JSON body)",
      tolerance_s: "Accepted clock skew (seconds)",
      url: "Feed address",
      every: "Check every",
      max_items: "Items per check (at most)",
      initial_items: "When added",
    };
    function trgHumanize(key) {
      const words = String(key).replace(/_/g, " ").trim();
      return words ? words.charAt(0).toUpperCase() + words.slice(1) : String(key);
    }
    function trgSentence(text) {
      const t = String(text || "").trim();
      return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
    }
    function triggerFormFields(schema) {
      const props = schema && typeof schema.properties === "object" && schema.properties ? schema.properties : {};
      const required = new Set(Array.isArray(schema && schema.required) ? schema.required : []);
      return Object.keys(props).filter((key) => {
        // A secret the gateway generates (`x-secret`) is never typed here: it is shown once after Create.
        const p = props[key];
        return !(p && typeof p === "object" && p["x-secret"] === true);
      }).map((key) => {
        const p = props[key] && typeof props[key] === "object" ? props[key] : {};
        let kind = "readonly";
        if (!Object.keys(p).some((k) => !TRG_FORM_KEYWORDS.has(k) && !k.startsWith("x-"))) {
          if (Array.isArray(p.enum)) kind = "enum";
          else if (p.type === "string") kind = (p.format === "password" || p.writeOnly === true) ? "password" : "string";
          else if (p.type === "integer" || p.type === "number" || p.type === "boolean") kind = p.type;
        }
        const label = String(p.title || TRG_FIELD_LABELS[key] || trgHumanize(key));
        return { key, kind, label, description: trgSentence(p.description), required: required.has(key), schema: p };
      });
    }
    // UX #11/#12/#13: human controls (a number + unit for a duration, words for known choices), the
    // values kept across a refusal, each refusal beside its field in red, optional settings collapsed.
    const TRG_DURATION_UNITS = [["s", "seconds"], ["m", "minutes"], ["h", "hours"], ["d", "days"]];
    const TRG_ENUM_WORDS = { initial_items: { skip: "Ignore what is already there", deliver: "Also deliver the latest items" } };
    const TRG_MORE_FIELDS = new Set(["subject_path", "tolerance_s", "max_items"]);
    // An enum's shown names: the schema's `enumNames` (same length), else the console's words, else the value.
    function trgEnumNames(f) {
      const names = f.schema && f.schema.enumNames;
      return Array.isArray(names) && Array.isArray(f.schema.enum) && names.length === f.schema.enum.length ? names.map(String) : null;
    }
    // A description that only restates what the control already shows (a duration's "s, m, h or d",
    // a choice's raw values) is not shown: the control's own words say it (UX re-review #4).
    function trgControlSaysIt(f) {
      return trgIsDuration(f) || (f.kind === "enum" && !!(trgEnumNames(f) || TRG_ENUM_WORDS[f.key]));
    }
    function trgIsDuration(f) {
      return f.kind === "string" && (f.schema.format === "duration" || f.schema.pattern === "^[1-9][0-9]*[smhd]$");
    }
    function trgFieldMarkup(f, values, errors, notes) {
      const id = `trg-f-${f.key.replace(/[^A-Za-z0-9_-]/g, "-")}`;
      const label = `<label for="${id}">${esc(f.label)}${f.required ? " *" : ""}</label>`;
      const help = f.description && !trgControlSaysIt(f) ? `<p class="trg-help">${esc(f.description)}</p>` : "";
      const err = errors && errors[f.key] ? `<p class="trg-field-error" role="alert">${esc(errors[f.key])}</p>` : "";
      const note = notes && notes[f.key] ? `<p class="trg-help" data-trg-note="${esc(f.key)}">${esc(notes[f.key])}</p>` : "";
      const dflt = f.schema.default;
      const has = values && values[f.key] !== undefined;
      const cur = has ? String(values[f.key]) : (dflt === undefined ? "" : (typeof dflt === "string" ? dflt : JSON.stringify(dflt)));
      let control;
      if (trgIsDuration(f)) {
        const m = /^([1-9][0-9]*)([smhd])$/.exec(cur) || [null, "", "m"];
        control = `<span class="trg-duration"><input id="${id}" type="number" min="1" step="1" data-trg-dur-n="${esc(f.key)}" value="${esc(m[1])}" aria-label="${esc(f.label)}">`
          + `<select data-trg-dur-u="${esc(f.key)}" aria-label="${esc(f.label)} unit">${TRG_DURATION_UNITS.map(([u, w]) => `<option value="${u}"${u === m[2] ? " selected" : ""}>${w}</option>`).join("")}</select></span>`;
      } else if (f.kind === "enum") {
        const words = TRG_ENUM_WORDS[f.key] || {};
        const names = trgEnumNames(f);
        const sel = has ? cur : (dflt === undefined ? "" : JSON.stringify(dflt));
        control = `<select id="${id}" data-trg-field="${esc(f.key)}">${dflt === undefined ? `<option value="">(not set)</option>` : ""}`
          + f.schema.enum.map((v, i) => `<option value="${esc(JSON.stringify(v))}"${JSON.stringify(v) === sel ? " selected" : ""}>${esc(names ? names[i] : (words[v] || (typeof v === "string" ? v : JSON.stringify(v))))}</option>`).join("")
          + `</select>`;
      } else if (f.kind === "boolean") {
        const b = has ? cur : (dflt === undefined ? "" : String(dflt));
        control = `<select id="${id}" data-trg-field="${esc(f.key)}"><option value="">(not set)</option><option value="true"${b === "true" ? " selected" : ""}>Yes</option><option value="false"${b === "false" ? " selected" : ""}>No</option></select>`;
      } else if (f.kind === "integer" || f.kind === "number") {
        control = `<input id="${id}" type="number" step="${f.kind === "integer" ? "1" : "any"}" data-trg-field="${esc(f.key)}" value="${esc(cur)}">`;
      } else if (f.kind === "string" || f.kind === "password") {
        const ex = Array.isArray(f.schema.examples) && f.schema.examples.length ? ` placeholder="${esc(f.schema.examples[0])}"` : "";
        const v = f.kind === "password" && !has ? "" : cur;
        control = `<input id="${id}" type="${f.kind === "password" ? "password" : "text"}" autocomplete="off" data-trg-field="${esc(f.key)}" value="${esc(v)}"${ex}${err ? ' aria-invalid="true"' : ""}>`;
      } else {
        control = `<pre class="trg-help">Not editable here: ${esc(JSON.stringify(f.schema))}</pre>`;
      }
      return `<div class="trg-field trg-field--wide">${label}${control}${err}${note}${help}</div>`;
    }
    function triggerFormMarkup(fields, values, errors, notes) {
      const main = fields.filter((f) => f.required || !TRG_MORE_FIELDS.has(f.key));
      const more = fields.filter((f) => !f.required && TRG_MORE_FIELDS.has(f.key));
      let html = main.map((f) => trgFieldMarkup(f, values, errors, notes)).join("");
      if (more.length) {
        const open = more.some((f) => errors && errors[f.key]) ? " open" : "";
        html += `<details class="trg-more trg-field--wide"${open}><summary>More options</summary>${more.map((f) => trgFieldMarkup(f, values, errors, notes)).join("")}</details>`;
      }
      return html;
    }
    // Form values -> the connection's config; returns {config, problems}. Empty = not set (the
    // source applies its default); the gateway validates the whole config again on create.
    function triggerConfigFromValues(fields, values) {
      const config = {};
      const problems = [];
      const byField = {};
      const problem = (f, text) => { problems.push(text); byField[f.key] = text; };
      for (const f of fields) {
        if (f.kind === "readonly") continue;
        const raw = String(values[f.key] === undefined ? "" : values[f.key]).trim();
        if (!raw) { if (f.required) problem(f, `${f.label} is required.`); continue; }
        if (f.kind === "integer" || f.kind === "number") {
          const n = Number(raw);
          if (!Number.isFinite(n) || (f.kind === "integer" && !Number.isInteger(n))) { problem(f, `${f.label} must be ${f.kind === "integer" ? "a whole number" : "a number"}.`); continue; }
          config[f.key] = n;
        } else if (f.kind === "boolean") config[f.key] = raw === "true";
        else if (f.kind === "enum") config[f.key] = JSON.parse(raw);
        else {
          if (typeof f.schema.pattern === "string" && !new RegExp(f.schema.pattern, "u").test(raw)) { problem(f, trgFieldHint(f) || `${f.label} does not have the expected form.`); continue; }
          config[f.key] = raw;
        }
      }
      return { config, problems, byField };
    }
    // The fix for a refused field, in words (UX #12).
    function trgFieldHint(f) {
      if (f.key === "url") return "Feed address: start with https:// (e.g. https://example.org/feed.xml)";
      if (trgIsDuration(f)) return `${f.label}: a whole number of seconds, minutes, hours or days.`;
      return "";
    }
    // A gateway refusal for one field (`detail.field` "config.url") → its sentence beside that field.
    function trgRefusalByField(e, fields) {
      const d = e && e.detail;
      const key = d && typeof d.field === "string" ? d.field.replace(/^(trigger\.)?config\./, "") : "";
      const f = (fields || []).find((x) => x.key === key);
      if (!f) return null;
      return { [f.key]: trgFieldHint(f) || `${f.label}: ${trgErr(e)}` };
    }
    // ---- the feed catalogue (New connection → Feed): well-known public feeds to choose from
    // (GET /triggers/feeds/catalog: the shipped list merged with the gateway's own
    // <data_dir>/catalog/feeds.json). A pick fills the name, the address and Check every (the
    // feed's `check_every`), all still editable; a template asks for its one value and builds the
    // address; Another address is the free field.
    const TRG_FEED_SOURCE = "feed.item";
    const TRG_ANOTHER_ADDRESS = "__another";
    const TRG_EVERY_RECOMMENDED = "Recommended for this feed";
    async function loadFeedCatalog() {
      if (trg.feedCatalog && !trg.feedCatalog.error) return;
      try {
        const out = await api("/api/gateway/triggers/feeds/catalog");
        trg.feedCatalog = { feeds: Array.isArray(out && out.feeds) ? out.feeds : [] };
      } catch (e) {
        trg.feedCatalog = { feeds: [], error: trgErr(e) };
      }
    }
    function trgCatalogFeed(id) {
      return ((trg.feedCatalog && trg.feedCatalog.feeds) || []).find((f) => f.id === id) || null;
    }
    function trgSiteName(url) {
      try { return new URL(String(url)).hostname.replace(/^www\./, ""); } catch { return ""; }
    }
    function trgFeedAddress(feed, value) {
      const ph = feed.placeholder || {};
      return feed.template ? String(feed.url).split(`{${ph.key}}`).join(value) : String(feed.url);
    }
    function trgFeedName(feed, value) {
      const ph = feed.placeholder || {};
      return feed.template && value && feed.name_template ? String(feed.name_template).split(`{${ph.key}}`).join(value) : String(feed.name);
    }
    function trgFeedParamProblem(feed, value) {
      const ph = feed.placeholder || {};
      const label = ph.label || ph.key || "This value";
      if (!value) return `${label} is required.`;
      let ok = true;
      try { ok = !ph.pattern || new RegExp(ph.pattern, "u").test(value); } catch { ok = true; }
      return ok ? "" : `${label}: not the expected form (e.g. ${ph.example || ""}).`;
    }
    function trgCatalogMarkup(m) {
      const cat = trg.feedCatalog;
      if (!cat) return `<div class="trg-field trg-field--wide"><p class="trg-help">${trgLoadingMarkup("Reading the well-known feeds...")}</p></div>`;
      if (cat.error) return `<div class="trg-field trg-field--wide"><p class="trg-help">Could not read the well-known feeds (${esc(cat.error)}). Type the feed address below.</p></div>`;
      if (!cat.feeds.length) return "";
      const groups = new Map();
      for (const f of cat.feeds) {
        const c = String(f.category || "Other");
        if (!groups.has(c)) groups.set(c, []);
        groups.get(c).push(f);
      }
      const option = (f) => `<option value="${esc(f.id)}"${m.feedPick === f.id ? " selected" : ""}>${esc(f.name)}${f.template ? "…" : ` — ${esc(trgSiteName(f.site || f.url))}`}</option>`;
      const groupsHtml = Array.from(groups).map(([c, list]) => `<optgroup label="${esc(c)}">${list.map(option).join("")}</optgroup>`).join("");
      const picked = trgCatalogFeed(m.feedPick);
      let html = `<div class="trg-field trg-field--wide"><label for="trg-f-catalog">Choose a well-known feed</label>`
        + `<select id="trg-f-catalog" data-trg-catalog><option value="">Choose…</option>${groupsHtml}`
        + `<option value="${TRG_ANOTHER_ADDRESS}"${m.feedPick === TRG_ANOTHER_ADDRESS ? " selected" : ""}>Another address</option></select>`;
      if (picked) {
        const site = picked.site ? ` · <a href="${esc(picked.site)}" target="_blank" rel="noopener noreferrer">${esc(trgSiteName(picked.site))}</a>` : "";
        html += `<p class="trg-help" data-trg-catalog-about>${esc(picked.description || "")}${site}</p>`;
      } else if (m.feedPick !== TRG_ANOTHER_ADDRESS) {
        html += `<p class="trg-help">Pick one to fill in the name and the address, or choose Another address and type it.</p>`;
      }
      html += `</div>`;
      if (picked && picked.template) {
        const ph = picked.placeholder || {};
        const err = m.errors && m.errors.__feed_param;
        html += `<div class="trg-field trg-field--wide"><label for="trg-f-feed-param">${esc(ph.label || ph.key)} *</label>`
          + `<input id="trg-f-feed-param" type="text" autocomplete="off" data-trg-feed-param value="${esc(m.feedParam || "")}" placeholder="${esc(ph.example || "")}"${err ? ' aria-invalid="true"' : ""}>`
          + `${err ? `<p class="trg-field-error" role="alert">${esc(err)}</p>` : ""}</div>`;
      }
      return html;
    }
    // Re-render the open dialog keeping what is typed (name, settings, the template's value).
    function trgRenderKeeping() {
      const m = trg.modal;
      if (!m) return;
      const label = $("trg-f-label");
      if (label) m.label = String(label.value || "");
      const param = $("trg-f-feed-param");
      if (param) m.feedParam = String(param.value || "");
      if (document.querySelector("#trigger-modal-body [data-trg-field]")) m.values = trgModalValues();
      renderTriggerModal();
    }
    // A pick fills the name (unless the person wrote their own) and the address (unless they
    // typed one) and Check every (trgPickEvery); Another address empties an address the catalogue
    // filled and focuses the field.
    function pickCatalogFeed(id) {
      const m = trg.modal;
      m.values = trgModalValues();
      const typed = String($("trg-f-label").value || "");
      const nameIsOurs = !typed.trim() || typed === m.autoName;
      const url = String(m.values.url || "");
      const urlIsOurs = !url.trim() || url === m.autoUrl;
      const feed = trgCatalogFeed(id);
      m.feedPick = id;
      m.feedParam = "";
      m.errors = {};
      m.problem = "";
      m.label = typed;
      if (feed) {
        const name = trgFeedName(feed, "");
        if (nameIsOurs) { m.label = name; m.autoName = name; }
        const address = feed.template ? "" : feed.url;
        if (urlIsOurs || !feed.template) { m.values.url = address; m.autoUrl = address; }
      } else {
        if (nameIsOurs) { m.label = ""; m.autoName = ""; }
        if (urlIsOurs) { m.values.url = ""; m.autoUrl = ""; }
      }
      trgPickEvery(m, feed);
      renderTriggerModal();
      const focus = feed && feed.template ? $("trg-f-feed-param") : (id === TRG_ANOTHER_ADDRESS ? $("trg-f-url") : null);
      if (focus) { try { focus.focus(); } catch {} }
    }
    // A pick sets Check every to the feed's recommended interval (`check_every`; the form default
    // when it has none) unless the person changed it since the last pick (`m.autoEvery`: what the
    // last pick left there; null = no pick yet, so a value set before any pick is overwritten).
    function trgPickEvery(m, feed) {
      const now = m.values.every === undefined ? undefined : String(m.values.every);
      const ours = m.autoEvery == null || now === undefined || now === m.autoEvery;
      m.everyRecommended = false;
      if (!ours) return;
      const rec = feed && typeof feed.check_every === "string" && /^[1-9][0-9]*[smhd]$/.test(feed.check_every) ? feed.check_every : "";
      const field = (m.fields || []).find((f) => f.key === "every");
      const dflt = field && typeof field.schema.default === "string" ? field.schema.default : "";
      if (rec) m.values.every = rec;
      else delete m.values.every;
      m.autoEvery = rec || dflt;
      m.everyRecommended = !!rec;
    }
    // "Recommended for this feed" under Check every while it holds the picked feed's interval.
    function trgFieldNotes(m) {
      return m.everyRecommended && m.values && m.values.every === m.autoEvery ? { every: TRG_EVERY_RECOMMENDED } : {};
    }
    // Typing a template's value builds the address (and the name, while it is the catalogue's).
    function trgFeedParamTyped(value) {
      const m = trg.modal;
      const feed = trgCatalogFeed(m.feedPick);
      if (!feed || !feed.template) return;
      const v = String(value || "").trim();
      m.feedParam = v;
      const urlEl = $("trg-f-url");
      if (urlEl && (!urlEl.value.trim() || urlEl.value === m.autoUrl)) {
        const address = v ? trgFeedAddress(feed, v) : "";
        urlEl.value = address;
        m.autoUrl = address;
      }
      const nameEl = $("trg-f-label");
      if (nameEl && (!nameEl.value.trim() || nameEl.value === m.autoName)) {
        const name = trgFeedName(feed, v);
        nameEl.value = name;
        m.autoName = name;
      }
    }
    // Create with a template chosen: its value is required and of the expected form while the
    // address is still the one it built (an address the person typed over it stands on its own).
    function trgCheckFeedParam(m, byField) {
      const feed = trgCatalogFeed(m.feedPick);
      if (!feed || !feed.template) return;
      const param = $("trg-f-feed-param");
      m.feedParam = String(param ? param.value : m.feedParam || "").trim();
      const url = String((m.values && m.values.url) || "").trim();
      if (url && url !== trgFeedAddress(feed, m.feedParam)) return;
      const problem = trgFeedParamProblem(feed, m.feedParam);
      if (!problem) return;
      byField.__feed_param = problem;
      delete byField.url;
    }
    function closeTriggerModal() {
      const backdrop = $("trigger-modal-backdrop");
      if (backdrop.hidden) return;
      backdrop.hidden = true;
      $("trigger-modal-body").textContent = "";
      const release = trg.release;
      trg.release = null;
      if (release) release();
      trg.modal = null;
    }
    function renderTriggerModal() {
      const m = trg.modal;
      const body = $("trigger-modal-body");
      const note = $("trigger-modal-note");
      const actions = $("trigger-modal-actions");
      if (m.created) {
        const c = m.created;
        $("trigger-modal-title").textContent = `Connection created — ${c.label || c.connection_id}`;
        let html = `<div class="trg-form">`;
        if (c.ingress_url) html += trgCopyRow("Webhook address", c.ingress_url, "created:ingress");
        if (c.secret) {
          html += `<p class="trg-once trg-field--wide">The signing secret is shown once. Copy it now: the gateway keeps it sealed and never shows it again.</p>`
            + trgCopyRow("Signing secret", c.secret, "created:secret");
        }
        html += `<p class="trg-next trg-field--wide">Next: in Flow, + → When something arrives → ${esc(c.label || c.connection_id)}.</p>`;
        if (c.ingress_url && c.secret) html += webhookSetupMarkup(c, trg.hookTest);
        if (!c.ingress_url && !c.secret) html += `<p class="trg-help trg-field--wide">Your automations and flows can now listen to it.</p>`;
        body.innerHTML = html + `</div>`;
        note.textContent = "";
        actions.innerHTML = `<button type="button" data-trg-done="1">Done</button>`;
        return;
      }
      $("trigger-modal-title").textContent = "New connection";
      const sources = m.sources;
      if (!sources.length) {
        body.innerHTML = `<p class="trg-empty">No trigger source on this gateway needs a connection.</p>`;
        actions.innerHTML = "";
        return;
      }
      const s = sources.find((x) => `${x.id}@${x.version}` === m.sourceKey) || null;
      const options = sources.map((x) => `<option value="${esc(`${x.id}@${x.version}`)}"${s && x === s ? " selected" : ""}>${esc(x.label || x.id)}</option>`).join("");
      let html = `<div class="trg-form">`
        + `<div class="trg-field"><label for="trg-f-source">What to listen to</label><select id="trg-f-source" data-trg-source><option value="">Choose…</option>${options}</select>${trgSourceHintsMarkup(sources, s)}</div>`
        + (s && s.id === TRG_FEED_SOURCE ? trgCatalogMarkup(m) : "")
        + `<div class="trg-field"><label for="trg-f-label">Name *</label><input id="trg-f-label" type="text" autocomplete="off" data-trg-label value="${esc(m.label || "")}" placeholder="Release feed, Orders webhook…">${m.errors && m.errors.__name ? `<p class="trg-field-error" role="alert">${esc(m.errors.__name)}</p>` : ""}<p class="trg-help">How you find it in Flow and in your automations.</p></div>`;
      if (s) html += triggerFormMarkup(m.fields, m.values, m.errors, trgFieldNotes(m));
      body.innerHTML = html + `</div>`;
      note.textContent = m.problem || "";
      actions.innerHTML = `<button type="button" class="secondary" data-trg-cancel="1">Cancel</button>`
        + (s ? `<button type="button" data-trg-create="1"${m.saving ? " disabled" : ""}>Create</button>` : "");
    }
    // UX #18: one line per option, what it listens to.
    const TRG_SOURCE_HINTS = {
      "feed.item": "Runs when a feed (RSS or Atom) publishes a new item.",
      "webhook.received": "Runs when another service (GitHub, Zapier…) calls an address you give it.",
    };
    function trgSourceHintsMarkup(sources, chosen) {
      if (chosen) return TRG_SOURCE_HINTS[chosen.id] ? `<p class="trg-help">${esc(TRG_SOURCE_HINTS[chosen.id])}</p>` : "";
      const lines = sources.filter((x) => TRG_SOURCE_HINTS[x.id]).map((x) => `<li><strong>${esc(x.label || x.id)}</strong> — ${esc(TRG_SOURCE_HINTS[x.id])}</li>`).join("");
      return lines ? `<ul class="trg-hints">${lines}</ul>` : "";
    }
    async function openTriggerModal(sourceId) {
      closeTriggerModal();
      const backdrop = $("trigger-modal-backdrop");
      $("trigger-modal-title").textContent = "New connection";
      $("trigger-modal-body").innerHTML = `<p class="trg-empty">${trgLoadingMarkup("Reading the trigger sources...")}</p>`;
      $("trigger-modal-note").textContent = "";
      $("trigger-modal-actions").textContent = "";
      backdrop.hidden = false;
      trg.release = bindAccountModal(backdrop, closeTriggerModal);
      if (!trg.sources) await loadTriggerSources();
      let sources;
      try {
        if (trg.sourcesError) throw new Error(`Could not read the trigger sources: ${trg.sourcesError}`);
        sources = trgConnectableSources(trg.sources);
      } catch (e) {
        $("trigger-modal-body").innerHTML = `<p class="message error">${esc(trgErr(e))}</p>`;
        return;
      }
      const pick = sources.find((x) => x.id === sourceId || `${x.id}@${x.version}` === sourceId) || (sources.length === 1 ? sources[0] : null);
      trg.hookTest = null;
      if (pick && pick.id === TRG_FEED_SOURCE) await loadFeedCatalog();
      trg.modal = { sources, sourceKey: pick ? `${pick.id}@${pick.version}` : "", fields: pick ? triggerFormFields(pick.connection_schema) : [], label: "", problem: "", saving: false, created: null, feedPick: "", feedParam: "", autoName: "", autoUrl: "", autoEvery: null, everyRecommended: false };
      renderTriggerModal();
    }
    function trgModalValues() {
      const values = {};
      for (const el of Array.from(document.querySelectorAll("#trigger-modal-body [data-trg-field]"))) values[el.dataset.trgField] = el.value;
      for (const el of Array.from(document.querySelectorAll("#trigger-modal-body [data-trg-dur-n]"))) {
        const unit = document.querySelector(`#trigger-modal-body [data-trg-dur-u="${CSS.escape(el.dataset.trgDurN)}"]`);
        const n = String(el.value || "").trim();
        values[el.dataset.trgDurN] = n ? `${n}${unit ? unit.value : "m"}` : "";
      }
      return values;
    }
    async function createTriggerConnection() {
      const m = trg.modal;
      if (!m || m.saving) return;
      const s = m.sources.find((x) => `${x.id}@${x.version}` === m.sourceKey);
      if (!s) return;
      m.label = String($("trg-f-label").value || "").trim();
      m.values = trgModalValues();
      const { config, byField } = triggerConfigFromValues(m.fields, m.values);
      if (!m.label) byField.__name = "Name is required.";
      trgCheckFeedParam(m, byField);
      m.errors = byField;
      m.problem = "";
      if (Object.keys(byField).length) { renderTriggerModal(); return; }
      m.saving = true;
      $("trigger-modal-note").textContent = "Creating...";
      try {
        const created = await api("/api/gateway/triggers/connections", { method: "POST", body: JSON.stringify({ source_id: s.id, source_version: s.version, label: m.label, config }) });
        if (!created || !created.connection_id) throw new Error("the gateway's answer has no connection_id.");
        m.created = created;
        m.saving = false;
        renderTriggerModal();
        await loadTriggers();
      } catch (e) {
        m.saving = false;
        const one = trgRefusalByField(e, m.fields);
        if (one) { m.errors = one; m.problem = ""; }
        else m.problem = `Not created: ${trgErr(e)}`;
        renderTriggerModal();
      }
    }
    // ---- the webhook setup panel (after Create): a signed call with the REAL address and secret, the
    // GitHub / Zapier recipe, and a signed test call made in the browser (WebCrypto HMAC-SHA256).
    function webhookCurlExample(ingressUrl, secret) {
      return [
        `SECRET='${secret}'`,
        `URL='${ingressUrl}'`,
        `KEY=$(printf %s "\${SECRET#whsec_}" | base64 -d | xxd -p -c 256)`,
        `ID=msg_$(date +%s); TS=$(date +%s); BODY='{"hello": "world"}'`,
        `SIG=$(printf %s "$ID.$TS.$BODY" | openssl dgst -sha256 -mac HMAC -macopt hexkey:$KEY -binary | base64)`,
        `curl -sS -X POST "$URL" -H "webhook-id: $ID" -H "webhook-timestamp: $TS" \\`,
        `  -H "webhook-signature: v1,$SIG" -H "Content-Type: application/json" --data "$BODY"`,
      ].join("\n");
    }
    function webhookTestResultMarkup(t) {
      if (!t) return "";
      if (t.pending) return `<p class="trg-help" role="status">Sending a signed test call...</p>`;
      if (t.error) return `<p class="message error" role="status">${esc(t.error)}</p>`;
      const ok = t.status >= 200 && t.status < 300;
      const name = t.name || "The webhook";
      if (ok) {
        let html = `<p class="trg-fire is-ok" role="status">It worked: ${esc(name)} received the call · see it under Events.</p>`;
        if (t.event) html += `<details><summary>Details</summary><pre class="trg-code">${esc(JSON.stringify(t.event, null, 2))}</pre></details>`;
        return html;
      }
      return `<p class="trg-fire is-failed" role="status">The call was refused: ${esc(webhookRefusalWords(t.reason))} <span class="trg-sub" style="display:inline">(HTTP ${esc(t.status)})</span></p>`;
    }
    // Why the ingress refused a call, in words (the gateway's reason codes).
    function webhookRefusalWords(reason) {
      const r = String(reason || "");
      if (r.includes("signature")) return "the signature did not match the signing secret.";
      if (r.includes("unsigned")) return "the call was not signed.";
      if (r.includes("stale")) return "its time stamp is too far from now.";
      if (r.includes("replayed")) return "this call was already received.";
      if (r.includes("disabled") || r.includes("paused")) return "the connection is paused (turn Listening on).";
      return r || "the gateway did not say why.";
    }
    // UX #15: an address only this computer (or its network) can reach.
    function trgLocalAddress(url) {
      let host = "";
      try { host = new URL(String(url)).hostname.toLowerCase().replace(/^\[|\]$/g, ""); } catch { return false; }
      if (host === "localhost" || host === "::1" || host === "0.0.0.0" || host.endsWith(".local") || host.endsWith(".localhost")) return true;
      const m = /^(\d+)\.(\d+)\.\d+\.\d+$/.exec(host);
      if (!m) return false;
      const a = Number(m[1]), b = Number(m[2]);
      return a === 127 || a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31) || (a === 169 && b === 254);
    }
    function webhookSetupMarkup(c, test) {
      const local = trgLocalAddress(c.ingress_url);
      return `<section class="trg-field trg-field--wide trg-setup" aria-labelledby="trg-setup-title">`
        + `<h3 id="trg-setup-title" class="trg-detail__head">Set up the sender</h3>`
        + (local
          ? `<p class="trg-warn-line" role="status">GitHub can't reach this computer yet. Turn on internet access under Network first. <button type="button" class="link-button" data-trg-open-network="1">Open Network</button></p>`
          : `<p class="trg-help">GitHub, Zapier and other services: paste the webhook address as the webhook URL, the signing secret as the secret, and choose JSON as the content type.</p>`)
        + `<p class="trg-help">Any other sender signs each call per Standard Webhooks. From a shell (bash, openssl):</p>`
        + `<div class="trg-copy-row"><pre class="trg-code" data-trg-value="created:curl">${esc(webhookCurlExample(c.ingress_url, c.secret))}</pre>`
        + `<button type="button" class="secondary" data-trg-copy="created:curl" aria-label="Copy the signed call">Copy</button></div>`
        + `<p><button type="button" class="secondary" data-trg-hook-test="1">Send a signed test call</button></p>`
        + `<div data-trg-hook-result>${webhookTestResultMarkup(test)}</div>`
        + `</section>`;
    }
    function trgB64ToBytes(b64) {
      const bin = atob(b64);
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i += 1) out[i] = bin.charCodeAt(i);
      return out;
    }
    function trgBytesToB64(bytes) {
      let bin = "";
      for (const b of new Uint8Array(bytes)) bin += String.fromCharCode(b);
      return btoa(bin);
    }
    // The Standard Webhooks signature of one call: base64 HMAC-SHA256 of "<id>.<timestamp>.<body>",
    // keyed with the secret's base64 part.
    async function webhookSignature(secret, id, ts, body) {
      const subtle = typeof crypto !== "undefined" && crypto && crypto.subtle;
      if (!subtle) throw new Error("This browser cannot sign here (signing needs https or localhost): use the command above.");
      const key = await subtle.importKey("raw", trgB64ToBytes(String(secret).replace(/^whsec_/, "")), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
      const sig = await subtle.sign("HMAC", key, new TextEncoder().encode(`${id}.${ts}.${body}`));
      return `v1,${trgBytesToB64(sig)}`;
    }
    function trgIngressPath(url) {
      try { return new URL(String(url), location.href).pathname; } catch { return String(url); }
    }
    async function sendSignedTestCall() {
      const c = trg.modal && trg.modal.created;
      if (!c || !c.ingress_url || !c.secret) return;
      const box = () => document.querySelector("[data-trg-hook-result]");
      const show = () => { const el = box(); if (el) el.innerHTML = webhookTestResultMarkup(trg.hookTest); };
      trg.hookTest = { pending: true };
      show();
      try {
        const ts = Math.floor(Date.now() / 1000);
        const id = `msg_console_${ts}_${Math.random().toString(36).slice(2, 8)}`;
        const body = JSON.stringify({ test: true, from: "console", sent_at: new Date(ts * 1000).toISOString() });
        const signature = await webhookSignature(c.secret, id, ts, body);
        const res = await fetch(trgIngressPath(c.ingress_url), {
          method: "POST", credentials: "omit",
          headers: { "Content-Type": "application/json", "webhook-id": id, "webhook-timestamp": String(ts), "webhook-signature": signature },
          body,
        });
        const answer = await res.json().catch(() => ({}));
        const detail = answer && answer.detail;
        const reason = (detail && (detail.reason_code || detail.message)) || "";
        let event = null;
        if (res.ok) {
          const out = await api(`/api/gateway/triggers/connections/${encodeURIComponent(c.connection_id)}/events?limit=1`);
          event = out && Array.isArray(out.events) && out.events.length ? out.events[out.events.length - 1] : null;
        }
        trg.hookTest = { status: res.status, reason, event, name: c.label || c.connection_id };
        loadTriggers();
      } catch (e) {
        trg.hookTest = { error: `Test call not sent: ${trgErr(e)}` };
      }
      show();
    }
    async function trgCopy(key) {
      const el = document.querySelector(`[data-trg-value="${CSS.escape(key)}"]`);
      if (!el) return;
      const ok = await clipboardWrite(el.textContent || "");
      uiToast(ok ? "Copied" : "Copy failed — select and copy");
    }
    // `#triggers?new=<source_id>` (Flow's "New connection…" link): open the dialog on that source.
    function triggersNewFromHash() {
      const h = String(location.hash || "");
      const m = /^#triggers\?(.*)$/.exec(h);
      if (!m) return "";
      return String(new URLSearchParams(m[1]).get("new") || "").trim();
    }
    function bindTriggersPage() {
      $("tab-button-triggers").onclick = () => { setActiveTab("triggers"); };
      $("triggers-new").onclick = () => openTriggerModal("");
      $("triggers-refresh").onclick = () => loadTriggers();
      $("triggers-table").onclick = (e) => {
        const t = e.target && e.target.closest ? e.target.closest("button") : null;
        if (!t) return;
        if (t.dataset.trgEvents) toggleTriggerEvents(t.dataset.trgEvents);
        else if (t.dataset.trgTest) testFireTrigger(t.dataset.trgTest);
        else if (t.dataset.trgDelete) confirmDeleteTrigger(t.dataset.trgDelete);
        else if (t.dataset.trgCopy) trgCopy(t.dataset.trgCopy);
        else if (t.dataset.trgMailboxManage) openMyEmailFromTriggers();
        else if (t.dataset.trgUseflow) toggleFlowMenu(t.dataset.trgUseflow);
        else if (t.dataset.trgNewflow) { const k = t.dataset.trgNewflow; closeFlowMenu(true); trgOpenApp("flow", "Flow", trgFlowPath(k), k); }
        else if (t.dataset.trgPickflow) useFlowForTrigger(t.dataset.trgPickflow, t.dataset.trgFlow);
        else if (t.dataset.trgOpenflow) trgOpenApp("flow", "Flow", trgLibraryPath(t.dataset.trgOpenflow), trgRowKey(t));
        else if (t.dataset.trgUnhandle) askRemoveInMenu(trgRowKey(t), t.dataset.trgUnhandle);
        else if (t.dataset.trgChecked) {
          // A checked entry picked again: its own Pause (Resume), Runs and × take the focus.
          const entry = t.closest("[data-trg-entry]");
          const tool = entry && entry.querySelector(".trg-flowmenu__tools button");
          if (tool) tool.focus(); else trgFocus(`[data-trg-remove-cancel="${CSS.escape(t.dataset.trgChecked)}"]`);
        }
        else if (t.dataset.trgPause || t.dataset.trgResume || t.dataset.trgRemoveNow) {
          const menu = t.closest("[data-trg-flowmenu]");
          const verb = t.dataset.trgPause ? "pause" : t.dataset.trgResume ? "resume" : "remove";
          if (menu) automationCommandForTrigger(menu.dataset.trgFlowmenu, t.dataset.trgPause || t.dataset.trgResume || t.dataset.trgRemoveNow, verb);
        }
        else if (t.dataset.trgRemove) askRemoveInMenu(trgRowKey(t), t.dataset.trgRemove);
        else if (t.dataset.trgRemoveCancel) {
          const id = t.dataset.trgRemoveCancel;
          askRemoveInMenu(trgRowKey(t), "");
          trgFocus(`[data-trg-remove="${CSS.escape(id)}"]`);
        }
        else if (t.dataset.trgRuns) { const k = trgRowKey(t); closeFlowMenu(false); trgOpenApp("observer", "Observer", TRG_OBSERVER_PATH, k); }
        else if (t.dataset.trgEmpty === "mailbox") { mbx.openAddOnLoad = true; openMyEmailFromTriggers(); }
        else if (t.dataset.trgEmpty) openTriggerModal(t.dataset.trgEmpty);
        else if (t.dataset.trgAlways) {
          const row = (trg.rows || []).find((x) => x.connection_id === t.dataset.trgAlways);
          if (row) { t.setAttribute("aria-busy", "true"); setTriggerAlwaysListen(row.connection_id, !row.always_listen); }
        }
        else if (t.dataset.trgMailboxUse) {
          const m = (trg.mailboxes || []).find((x) => x.account_id === t.dataset.trgMailboxUse);
          if (m) { t.setAttribute("aria-busy", "true"); setMailboxInUse(m.account_id, !m.enabled); }
        }
        else if (t.dataset.trgListen) {
          const row = (trg.rows || []).find((x) => x.connection_id === t.dataset.trgListen);
          if (row) { t.setAttribute("aria-busy", "true"); setTriggerPaused(row.connection_id, !row.paused); }
        }
      };
      // The menu by keyboard: arrows, Home and End move between its items; Esc closes it and gives
      // the focus back to its "+".
      $("triggers-table").onkeydown = (e) => {
        // ArrowDown on a closed face opens its menu.
        const at0 = e.target && e.target.dataset ? e.target.dataset.trgUseflow : "";
        if (at0 && e.key === "ArrowDown" && trg.flowMenu !== at0) { e.preventDefault(); toggleFlowMenu(at0); return; }
        if (!trg.flowMenu) return;
        if (e.key === "Escape") { e.preventDefault(); closeFlowMenu(true); return; }
        if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
        const items = Array.from(document.querySelectorAll(`[data-trg-flowmenu="${CSS.escape(trg.flowMenu)}"] [role^="menuitem"]`));
        if (!items.length) return;
        e.preventDefault();
        const at = items.indexOf(document.activeElement);
        const next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1
          : e.key === "ArrowDown" ? (at + 1) % items.length : (at <= 0 ? items.length - 1 : at - 1);
        try { items[next].focus(); } catch {}
      };
      // A click anywhere else closes the menu (the console's guard for a page without a full DOM).
      if (typeof document.addEventListener === "function") {
        document.addEventListener("click", (e) => {
          if (!trg.flowMenu || !e.target || !document.contains(e.target)) return;
          if (e.target.closest && e.target.closest("[data-trg-flowmenu], .trg-dd")) return;
          closeFlowMenu(false);
        });
      }
      $("trigger-modal-close").onclick = closeTriggerModal;
      $("trigger-modal-body").onchange = (e) => {
        const t = e.target;
        if (t && trg.modal && t.dataset.trgCatalog !== undefined) { pickCatalogFeed(t.value); return; }
        if (!t || !trg.modal || t.dataset.trgSource === undefined) return;
        trg.modal.label = String($("trg-f-label").value || "");
        trg.modal.sourceKey = t.value;
        const s = trg.modal.sources.find((x) => `${x.id}@${x.version}` === t.value);
        trg.modal.fields = s ? triggerFormFields(s.connection_schema) : [];
        trg.modal.values = {};
        trg.modal.errors = {};
        trg.modal.problem = "";
        Object.assign(trg.modal, { feedPick: "", feedParam: "", autoName: "", autoUrl: "" });
        renderTriggerModal();
        if (s && s.id === TRG_FEED_SOURCE && (!trg.feedCatalog || trg.feedCatalog.error)) {
          const modal = trg.modal;
          loadFeedCatalog().then(() => { if (trg.modal === modal && !modal.created) trgRenderKeeping(); });
        }
      };
      // A field being corrected loses its refusal (UX #12: the text stays, the red goes once you edit it).
      $("trigger-modal-body").oninput = (e) => {
        const t = e.target;
        if (t && trg.modal && t.dataset.trgFeedParam !== undefined) trgFeedParamTyped(t.value);
        const key = t && t.dataset ? (t.dataset.trgField || t.dataset.trgDurN || (t.dataset.trgLabel !== undefined ? "__name" : "") || (t.dataset.trgFeedParam !== undefined ? "__feed_param" : "")) : "";
        if (!key || !trg.modal || !trg.modal.errors || !trg.modal.errors[key]) return;
        delete trg.modal.errors[key];
        t.removeAttribute("aria-invalid");
        const box = t.closest ? t.closest(".trg-field") : null;
        const msg = box && box.querySelector(".trg-field-error");
        if (msg) msg.remove();
      };
      $("trigger-modal-body").onclick = (e) => {
        const t = e.target && e.target.closest ? e.target.closest("button") : null;
        if (t && t.dataset.trgCopy) trgCopy(t.dataset.trgCopy);
        else if (t && t.dataset.trgHookTest) sendSignedTestCall();
        else if (t && t.dataset.trgOpenNetwork) { closeTriggerModal(); $("tab-button-network").click(); }
      };
      $("trigger-modal-actions").onclick = (e) => {
        const t = e.target && e.target.closest ? e.target.closest("button") : null;
        if (!t) return;
        if (t.dataset.trgCreate) createTriggerConnection();
        else if (t.dataset.trgCancel) closeTriggerModal();
        else if (t.dataset.trgDone) closeTriggerModal();
      };
    }
"""
