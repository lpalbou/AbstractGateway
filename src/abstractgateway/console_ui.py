"""Console UI layer: the page's layout pass.

What it replaces, as a fresh install rendered in Safari at 1920 px: a 760 px modal
wizard in a 1920 px window, engine tables that overflow and wrap
``http://localhost:11434`` one character per line, a raw ``uv`` log in a
nested scrolling card, downloads shown as a bare "downloading" pill, and
terminal commands on the Apps step.

This module owns the console's layout layer, spliced into the page by
``console.py`` (pure ``str.replace`` placeholders, like every other splice):

- ``CONSOLE_UI_CSS``: the full-page first-run flow (left step rail, wide
  content, sticky footer), card grids (engines, apps, starter models),
  progress bars, responsive tables (a row becomes a card when the table no
  longer fits -- never a horizontal scrollbar), ellipsis-with-hover for
  long values (ADR-0026: never character-wrap a URL or a path), and the
  "technical details" (Advanced) switch that hides CLI lines by default.
- ``CONSOLE_UI_JS``: the matching behavior. It runs INSIDE the console's
  main script (same scope: ``state``, ``api``, ``$``, ``esc``...), so its
  functions are ordinary console functions.

Colours, radii, type sizes and pill tones come from the abstractuic kit's
tokens (``theme.css``: ``--bg-*``, ``--text-*``, ``--*-subtle``,
``--*-border``, ``--ui-*``, ``--radius-*``, ``--font-size-*``), which the
page carries verbatim (``console_themes.py`` + ``console_islands.py``).
"""

from __future__ import annotations

CONSOLE_UI_CSS = r"""
    /* ================= Console UI layer ================= */
    /* ---- Technical details switch: CLI lines, route ids, commands ---- */
    .ui-advanced { display: none !important; }
    body.show-advanced .ui-advanced { display: block !important; }
    body.show-advanced span.ui-advanced, body.show-advanced code.ui-advanced { display: inline !important; }
    .acc-root .acc-cli-line, .acc-root .acc-hint { display: none; }
    body.show-advanced .acc-root .acc-cli-line, body.show-advanced .acc-root .acc-hint { display: block; }
    .acc-root .acc-job .acc-sub:has(> code) { display: none; }
    body.show-advanced .acc-root .acc-job .acc-sub:has(> code) { display: block; }
    .ui-switch { display: inline-flex; align-items: center; gap: 8px; margin: 0; cursor: pointer; text-transform: none; letter-spacing: 0; font-size: var(--font-size-sm); font-weight: 500; color: var(--text-secondary); }
    .ui-switch input { appearance: none; -webkit-appearance: none; width: 30px; height: 18px; min-height: 0; padding: 0; margin: 0; border-radius: 999px; border: 1px solid var(--ui-border-2); background: var(--ui-surface-3); position: relative; cursor: pointer; flex: 0 0 auto; transition: background-color 120ms ease; }
    .ui-switch input::after { content: ""; position: absolute; top: 2px; left: 2px; width: 12px; height: 12px; border-radius: 999px; background: var(--text-secondary); transition: transform 120ms ease; }
    .ui-switch input:checked { background: var(--accent); border-color: var(--accent); }
    .ui-switch input:checked::after { transform: translateX(12px); background: #fff; }
    .ui-switch input:focus-visible { outline: 2px solid var(--info); outline-offset: 2px; box-shadow: none; }
    .shell_sidebar_foot { padding: 10px 14px 14px; border-top: 1px solid var(--ui-border-1); }
    .shell_sidebar_foot { padding-bottom: max(14px, var(--safe-bottom, 0px)); }

    /* ---- Top bar island (kit AfTopBarActions) ---- */
    .af-topbar-island { display: flex; align-items: center; min-width: 0; }
    .af-topbar-island .af-topbar { gap: 8px; }
    .af-topbar-island button { min-height: 0; font-weight: 600; gap: 7px; filter: none; }
    .af-topbar-island .af-topbar__btn { padding: 0; }
    /* Warming up (GET /api/health `warming_up`): a quiet status pill, no action. */
    #island-warming { display: inline-flex; align-items: center; min-height: 28px; padding: 3px 12px;
      border: 1px solid var(--line); border-radius: 999px; background: var(--panel-2); color: var(--muted, var(--text));
      font-size: 14px; white-space: nowrap; }
    /* Kit dialogs rendered as islands keep the kit's own look: neutralise the
       console's global form rules inside them. */
    .af-appearance label, .af-appearance__label { display: block; margin: 0; text-transform: none; letter-spacing: 0; }
    .af-appearance button, .af-select button { min-height: 0; }
    .af-appearance .af-select-trigger { width: 100%; background: var(--ui-surface-3); color: var(--text-primary); font-weight: 500; justify-content: space-between; text-align: left; }
    .af-select-trigger { text-align: left; }
    td .actions { gap: 6px; flex-wrap: wrap; }
    .af-select-search-input { min-height: 0; }
    .af-appearance-overlay { z-index: 1200; }
    .af-select-popover { z-index: 1300; }

    /* ---- Pills (kit tone tokens) ---- */
    .ui-pill { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--muted-border, var(--ui-border-2)); background: var(--ui-pill-bg, var(--ui-surface-1)); color: var(--text-secondary); font-size: var(--font-size-xs); font-weight: 600; white-space: nowrap; line-height: 1.4; }
    .ui-pill::before { content: ""; width: 6px; height: 6px; border-radius: 999px; background: currentColor; opacity: .9; }
    .ui-pill.is-plain::before { display: none; }
    .ui-pill.tone-ok { color: var(--success); border-color: var(--success-border, var(--ui-border-2)); background: var(--success-subtle, transparent); }
    .ui-pill.tone-warn { color: var(--warning); border-color: var(--warning-border, var(--ui-border-2)); background: var(--warning-subtle, transparent); }
    .ui-pill.tone-err { color: var(--error); border-color: var(--error-border, var(--ui-border-2)); background: var(--error-subtle, transparent); }
    .ui-pill.tone-info { color: var(--info); border-color: var(--info-border, var(--ui-border-2)); background: var(--info-subtle, transparent); }
    .ui-pill.tone-busy::before { animation: ui-pulse 1.2s ease-in-out infinite; }
    @keyframes ui-pulse { 0%, 100% { opacity: .35; } 50% { opacity: 1; } }

    /* ---- Buttons used by the layer ---- */
    .ui-btn { min-height: 34px; padding: 7px 14px; border-radius: var(--radius-md); font-size: var(--font-size-md); font-weight: 600; }
    .ui-btn.is-primary { background: var(--accent); color: #fff; }
    .ui-btn.is-ghost { background: transparent; color: var(--text-primary); box-shadow: inset 0 0 0 1px var(--ui-border-2); }
    .ui-btn.is-ghost:hover:not(:disabled) { background: var(--ui-surface-2); }
    .ui-btn.is-quiet { background: transparent; color: var(--info); padding-inline: 6px; min-height: 30px; }
    .ui-btn:disabled { opacity: .5; }
    .ui-btn.is-danger { background: var(--error); color: #fff; }
    /* The two-step cancel: Keep first, in the Cancel button's own spot. */
    .ui-dl-confirm { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
    .ui-dl-confirm__q { font-size: var(--font-size-sm); color: var(--text-secondary); }
    a.ui-btn { display: inline-flex; align-items: center; text-decoration: none; }
    a.ui-link { color: var(--info); font-size: var(--font-size-sm); text-decoration: none; }
    a.ui-link:hover { text-decoration: underline; }

    /* ---- Cards ---- */
    .ui-card-grid { display: grid; gap: 16px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 330px), 1fr)); align-items: stretch; }
    .ui-card-grid.is-wide { grid-template-columns: repeat(auto-fill, minmax(min(100%, 400px), 1fr)); }
    .ui-card-grid.is-fit { grid-template-columns: repeat(auto-fit, minmax(min(100%, 300px), 1fr)); }
    .ui-card { display: flex; flex-direction: column; gap: 12px; min-width: 0; padding: 18px 18px 16px; border: 1px solid var(--ui-border-1); border-radius: var(--radius-lg); background: var(--bg-card, var(--bg-secondary)); box-shadow: 0 1px 2px rgba(0, 0, 0, .08); }
    .ui-card.is-attention { border-color: var(--error-border, var(--ui-border-2)); }
    .ui-card.is-busy { border-color: var(--info-border, var(--ui-border-2)); }
    .ui-card__head { display: flex; align-items: flex-start; gap: 12px; min-width: 0; }
    .ui-mark { flex: 0 0 40px; width: 40px; height: 40px; border-radius: var(--radius-lg); display: grid; place-items: center; font-weight: 750; font-size: 13px; letter-spacing: -.02em; color: var(--accent); background: var(--accent-subtle); border: 1px solid var(--accent-border, var(--ui-border-2)); }
    .ui-card__titles { min-width: 0; flex: 1 1 auto; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; min-height: 40px; }
    .ui-card__title { font-size: var(--font-size-lg); font-weight: 650; line-height: 1.25; color: var(--text-primary); min-width: 0; overflow-wrap: normal; }
    .ui-card__blurb { color: var(--text-secondary); font-size: var(--font-size-md); line-height: 1.45; }
    .ui-card__status { flex: 0 0 auto; margin-left: auto; }
    /* R11.3: the Apps card's status badge is the start/stop control (a pill-shaped button, state label). */
    button.ui-pill.ui-app-badge { font-family: inherit; cursor: pointer; }
    button.ui-pill.ui-app-badge:hover:not([aria-disabled="true"]):not(:disabled) { filter: brightness(1.12); box-shadow: 0 0 0 1px currentColor inset; }
    button.ui-pill.ui-app-badge:focus-visible { outline: 2px solid var(--ui-focus, var(--accent-primary, currentColor)); outline-offset: 2px; }
    button.ui-pill.ui-app-badge[aria-disabled="true"] { cursor: not-allowed; opacity: .8; }
    button.ui-pill.ui-app-badge:disabled { cursor: progress; }
    .ui-facts { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 0; padding: 0; list-style: none; color: var(--text-secondary); font-size: var(--font-size-sm); }
    .ui-facts li { display: inline-flex; gap: 5px; min-width: 0; max-width: 100%; }
    .ui-facts b { color: var(--text-primary); font-weight: 600; }
    .ui-card__note { color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.45; }
    .ui-card__actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: auto; padding-top: 2px; }
    .ui-card__actions .ui-spacer { flex: 1 1 auto; }
    .ui-confirm { display: grid; gap: 10px; padding: 12px 14px; border-radius: var(--radius-md); background: var(--ui-surface-1); border: 1px solid var(--ui-border-2); }
    .ui-confirm p { color: var(--text-primary); font-size: var(--font-size-md); }
    .ui-alert { display: grid; gap: 6px; padding: 10px 12px; border-radius: var(--radius-md); border: 1px solid var(--ui-border-2); background: var(--ui-surface-1); font-size: var(--font-size-md); line-height: 1.45; }
    .ui-alert strong { font-weight: 650; }
    .ui-alert.tone-err { border-color: var(--error-border, var(--ui-border-2)); background: var(--error-subtle, var(--ui-surface-1)); }
    .ui-alert.tone-warn { border-color: var(--warning-border, var(--ui-border-2)); background: var(--warning-subtle, var(--ui-surface-1)); }
    .ui-alert.tone-info { border-color: var(--info-border, var(--ui-border-2)); background: var(--info-subtle, var(--ui-surface-1)); }
    .ui-alert.tone-ok { border-color: var(--success-border, var(--ui-border-2)); background: var(--success-subtle, var(--ui-surface-1)); }
    details.ui-details > summary { cursor: pointer; color: var(--text-secondary); font-size: var(--font-size-sm); list-style: none; display: inline-flex; align-items: center; gap: 6px; user-select: none; }
    details.ui-details > summary::-webkit-details-marker { display: none; }
    details.ui-details > summary::before { content: "\25B8"; font-size: 10px; transition: transform 120ms ease; }
    details.ui-details[open] > summary::before { transform: rotate(90deg); }
    .ui-log { margin: 8px 0 0; max-height: 240px; overflow-y: auto; overflow-x: hidden; white-space: pre-wrap; overflow-wrap: anywhere; font: var(--font-size-xs)/1.5 var(--font-mono); color: var(--text-secondary); background: var(--ui-surface-3); border: 1px solid var(--ui-border-1); border-radius: var(--radius-md); padding: 10px 12px; }
    .ui-cmd { display: flex; align-items: center; gap: 8px; min-width: 0; }
    .ui-cmd code { min-width: 0; }
    /* ---- App cards: illustration / icon + name + pill / description /
       ONE launcher row at the same level across the grid. `.is-aligned`
       makes every app card six subgrid rows (art, head, blurb, body,
       actions, tech; other cards five, without the art) so each row's
       tracks are shared: the action rows line up even when one card has a
       progress bar or a Technical-details line and its neighbour has none.
       A command is ONE mono line with an ellipsis + Copy, never wrapped. ---- */
    /* The illustration (16:9, registry `illustration`) bleeds to the card's
       edges; empty when no card of the grid has one. */
    .ui-app-card__art { position: relative; margin: -18px -18px 12px; aspect-ratio: 16 / 9; overflow: hidden; border-radius: var(--radius-lg) var(--radius-lg) 0 0; background: var(--accent-subtle); }
    /* The picture fades into the card body (an overlay: the image is never edited). */
    .ui-app-card__art::after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 45%; background: linear-gradient(to bottom, transparent, var(--bg-card, var(--bg-secondary))); pointer-events: none; }
    .ui-app-card__art:empty { display: none; margin: 0; aspect-ratio: auto; }
    .ui-app-card__art:empty::after { display: none; }
    .ui-app-card__art > img { display: block; width: 100%; height: 100%; max-width: 100%; object-fit: cover; }
    .ui-app-card__artmark { position: absolute; inset: 0; display: grid; place-items: center; font-weight: 750; font-size: 40px; letter-spacing: -.03em; color: var(--accent); opacity: .55; }
    /* Without an illustration: a smaller, lighter mark tile in the head. */
    .ui-app-card .ui-card__head .ui-mark { flex-basis: 34px; width: 34px; height: 34px; font-size: 12px; opacity: .85; }
    .ui-app-card .ui-card__titles { min-height: 34px; }
    /* Exactly two lines of description on every card (the registry's sentences fill them). */
    .ui-app-card .ui-card__blurb { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; overflow: hidden; box-sizing: content-box; min-height: 2.9em; }
    /* A quieter status badge: text and dot, a thin border, no fill. */
    .ui-app-card .ui-card__status .ui-pill, .ui-app-member .ui-pill { background: transparent; border-color: var(--ui-border-1); font-weight: 550; }
    .ui-app-card .ui-card__status .ui-pill.tone-ok, .ui-app-member .ui-pill.tone-ok { border-color: var(--success-border, var(--ui-border-1)); }
    .ui-app-card { transition: border-color .15s ease, box-shadow .15s ease, transform .15s ease; }
    @media (hover: hover) {
      .ui-app-card:hover { border-color: var(--ui-border-2); box-shadow: 0 8px 24px rgba(0, 0, 0, .16); transform: translateY(-2px); }
    }
    @media (prefers-reduced-motion: reduce) { .ui-app-card, .ui-app-card:hover { transition: none; transform: none; } }
    /* The Apps toolbar: icon buttons at the top right of the page content. */
    .ui-apps-toolbar { justify-content: flex-end; gap: 8px; }
    /* The toolbar's line of words: it wraps inside the page however long one word of its reason is. */
    .ui-apps-note { flex: 1 1 12rem; min-width: 0; overflow-wrap: anywhere; text-align: right; }
    .ui-icon-btn.is-loading svg { animation: afspin .8s linear infinite; }
    @media (prefers-reduced-motion: reduce) { .ui-icon-btn.is-loading svg { animation: none; } }
    /* Node.js when it is ready (Technical details on): one quiet line, no card. */
    .ui-runtime-line { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; min-width: 0; color: var(--text-secondary); font-size: var(--font-size-sm); }
    .ui-runtime-line__dot { flex: 0 0 auto; width: 7px; height: 7px; border-radius: 999px; background: var(--success); }
    .ui-runtime-line > code { max-width: 100%; font-size: var(--font-size-xs); }
    /* A launcher's badge: where it opens (globe: the web browser; monitor: an app on the computer). */
    .ui-btn.ui-app-launch { display: inline-flex; align-items: center; justify-content: center; gap: 7px; }
    .ui-app-launch__icon { display: inline-flex; }
    .ui-app-launch__icon svg { width: 16px; height: 16px; }
    /* A family card's one badge: a segment per member (icon, dot, state), thin separators; it wraps, never truncates. */
    .ui-app-card .ui-card__status { max-width: 100%; min-width: 0; }
    .ui-app-badges { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 2px 6px; max-width: 100%; padding: 2px 8px; border: 1px solid var(--ui-border-1); border-radius: 999px; }
    .ui-app-badges > .ui-pill.ui-app-seg { border: 0; background: transparent; padding: 1px 2px; gap: 5px; }
    .ui-app-badges > .ui-pill.ui-app-seg::before { order: 1; }
    .ui-app-seg__icon { order: 0; display: inline-flex; }
    .ui-app-seg__icon svg { width: 14px; height: 14px; }
    .ui-app-seg__label { order: 2; white-space: nowrap; }
    .ui-app-badges__sep { align-self: stretch; width: 1px; margin-block: 3px; background: var(--ui-border-2); }
    /* A family member's launcher with its notes beside it. */
    .ui-app-member { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-width: 0; max-width: 100%; }
    .ui-app-member__line { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-width: 0; }
    .ui-app-member__notes { flex: 1 1 100%; display: grid; gap: 6px; min-width: 0; }
    /* A sentence from the gateway may hold a long path or address: it wraps inside the card. */
    .ui-app-card .ui-card__note, .ui-app-card .ui-field-msg { overflow-wrap: anywhere; }
    .ui-card__body, .ui-card__tech { display: grid; gap: 10px; min-width: 0; align-content: start; }
    .ui-card__body:empty, .ui-card__tech:empty { display: none; }
    .ui-card__tech { gap: 8px; padding-top: 10px; border-top: 1px solid var(--ui-border-1); }
    .ui-app-parts { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; font-size: var(--font-size-sm); color: var(--text-secondary); min-width: 0; }
    .ui-app-parts li { display: flex; justify-content: space-between; gap: 10px; min-width: 0; }
    .ui-app-parts li[data-state="done"] > span:last-child { color: var(--success); }
    .ui-app-parts li[data-state="failed"] > span:last-child { color: var(--error); }
    .ui-card__techline { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 4px; color: var(--text-secondary); font-size: var(--font-size-sm); min-width: 0; }
    .ui-card__sep { color: var(--text-muted, var(--text-secondary)); padding-inline: 2px; }
    .ui-card__techrow { display: flex; align-items: center; gap: 8px; min-width: 0; color: var(--text-secondary); font-size: var(--font-size-xs); }
    .ui-card__techrow > code.ui-ellip, .ui-card__techrow > .ui-cmdline { flex: 1 1 auto; min-width: 0; }
    .ui-card__techrow > code.ui-ellip { display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ui-card__techrow.is-stacked { display: grid; gap: 4px; }
    .ui-card__techrow.is-stacked > .ui-card__techlabel { max-width: 100%; }
    .ui-card__techlabel { flex: 0 0 auto; min-width: 0; max-width: 45%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: 600; }
    .ui-btn.is-text { background: transparent; color: var(--info); min-height: 26px; padding: 2px 4px; font-size: var(--font-size-sm); font-weight: 600; box-shadow: none; }
    .ui-btn.is-text:hover:not(:disabled) { text-decoration: underline; }
    .ui-btn__glyph { display: inline-block; margin-right: 7px; font: 650 11px/1 var(--font-mono); letter-spacing: -.02em; color: var(--text-secondary); }
    .ui-card__actions > .ui-btn { white-space: nowrap; }
    /* An icon button beside a text button keeps that button's height (34 px; the touch floor
       below makes both 44 px) so the action row stays one even line. */
    .ui-btn.ui-icon-btn { display: inline-flex; align-items: center; justify-content: center; width: 40px; min-width: 40px; min-height: 34px; padding: 0; }
    .ui-icon-btn .button-icon { display: inline-flex; }
    .ui-icon-btn .button-icon svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
    .ui-card-grid.is-aligned > .ui-card > .ui-card__actions:not(:empty) { min-height: 48px; }
    @supports (grid-template-rows: subgrid) {
      .ui-card-grid.is-aligned { row-gap: 0; }
      .ui-card-grid.is-aligned > .ui-card { display: grid; grid-row: span 5; grid-template-rows: subgrid; row-gap: 0; margin-bottom: 16px; }
      .ui-card-grid.is-aligned > .ui-card.ui-app-card { grid-row: span 6; grid-template-columns: minmax(0, 1fr); }
      .ui-card-grid.is-aligned > .ui-card > .ui-app-card__art:empty { display: block; }
      .ui-card-grid.is-aligned > .ui-card.ui-app-card > .ui-card__blurb { padding-top: 6px; }
      .ui-card-grid.is-aligned > .ui-card.ui-app-card > .ui-card__actions { padding-top: 12px; }
      .ui-card-grid.is-aligned > .ui-card > .ui-card__blurb { padding-top: 10px; }
      .ui-card-grid.is-aligned > .ui-card > .ui-card__body:not(:empty) { padding-top: 12px; }
      .ui-card-grid.is-aligned > .ui-card > .ui-card__body:empty, .ui-card-grid.is-aligned > .ui-card > .ui-card__tech:empty { display: block; }
      .ui-card-grid.is-aligned > .ui-card > .ui-card__actions { margin-top: 0; padding-top: 14px; align-self: start; }
      .ui-card-grid.is-aligned > .ui-card > .ui-card__tech:not(:empty) { margin-top: 12px; }
      .ui-card-grid.is-aligned > .ui-card > .ui-card__tech:empty { border-top: 0; padding: 0; }
    }
    .ui-cmdline { display: flex; align-items: center; gap: 4px; min-width: 0; padding: 3px 3px 3px 10px; border-radius: var(--radius-md); background: var(--ui-surface-3); border: 1px solid var(--ui-border-1); }
    .ui-cmdline code, .ui-cmdline code.ui-ellip { flex: 1 1 auto; min-width: 0; max-width: 100%; display: block; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: var(--font-size-xs); color: var(--text-primary); background: transparent; border: 0; padding: 0; box-shadow: none; }
    .ui-cmdline .ui-btn { flex: 0 0 auto; min-height: 28px; padding: 4px 8px; font-size: var(--font-size-sm); }
    .ui-console-tui { display: grid; gap: 8px; min-width: 0; margin: 0; max-width: 100%; }
    .ui-console-tui__line { margin: 0; color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.45; }
    .ui-console-tui .ui-cmdline { max-width: 72ch; }
    .ui-section-title { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
    .ui-section-title h3 { font-size: var(--font-size-lg); font-weight: 650; }
    .ui-section-title .ui-sub { color: var(--text-secondary); font-size: var(--font-size-sm); }
    .ui-toolbar { display: flex; align-items: center; gap: 10px 14px; flex-wrap: wrap; color: var(--text-secondary); font-size: var(--font-size-sm); }
    .ui-empty { padding: 28px; text-align: center; color: var(--text-secondary); border: 1px dashed var(--ui-border-2); border-radius: var(--radius-lg); }

    /* ---- Progress (downloads and installs) ---- */
    .ui-progress { display: grid; gap: 6px; min-width: 0; }
    .ui-progress__head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; font-size: var(--font-size-sm); }
    .ui-progress__label { color: var(--text-primary); font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .ui-progress__pct { font-variant-numeric: tabular-nums; color: var(--text-primary); font-weight: 650; }
    .ui-progress__bar { position: relative; height: 8px; border-radius: 999px; overflow: hidden; background: var(--ui-surface-3); box-shadow: inset 0 0 0 1px var(--ui-border-1); }
    .ui-progress__bar > span { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px; background: linear-gradient(90deg, color-mix(in srgb, var(--info) 75%, var(--accent)), var(--info)); transition: width .45s ease; }
    .ui-progress__bar.is-indeterminate > span { width: 32% !important; animation: ui-indeterminate 1.4s ease-in-out infinite; }
    @keyframes ui-indeterminate { 0% { left: -32%; } 100% { left: 100%; } }
    .ui-progress[data-state="stalled"] .ui-progress__bar > span { background: var(--warning); }
    .ui-progress[data-state="failed"] .ui-progress__bar > span { background: var(--error); }
    .ui-progress[data-state="done"] .ui-progress__bar > span { background: var(--success); }
    .ui-progress__meta { display: flex; flex-wrap: wrap; gap: 4px 14px; color: var(--text-secondary); font-size: var(--font-size-xs); font-variant-numeric: tabular-nums; }
    .ui-progress__msg { color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.4; }
    .ui-files { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 6px; }
    .ui-files li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 10px; font-size: var(--font-size-xs); color: var(--text-secondary); }
    .ui-files .ui-progress__bar { grid-column: 1 / -1; height: 4px; }
    @media (prefers-reduced-motion: reduce) { .ui-progress__bar > span, .ui-pill.tone-busy::before { transition: none; animation: none; } }

    /* ---- Long values: ellipsis + full value on hover, click to copy ---- */
    .ui-ellip, td code, .acc-root td code {
      display: inline-block; max-width: min(100%, 38ch); overflow: hidden; text-overflow: ellipsis;
      white-space: nowrap; overflow-wrap: normal; word-break: normal; vertical-align: bottom;
    }
    /* In a table cell a percentage would let the cell shrink the value: cap
       in characters, and let a stacked (card) row use the full width. */
    td code, td .ui-ellip, .acc-root td code { max-width: 38ch; }
    code { font-family: var(--font-mono); }
    .ui-ellip.is-block { display: block; max-width: 100%; }
    .ui-facts .ui-ellip { max-width: min(100%, 44ch); }
    .is-truncated { cursor: copy; }
    #ui-toast { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%) translateY(12px); z-index: 1400; padding: 8px 14px; border-radius: 999px; background: var(--text-primary); color: var(--bg-primary); font-size: var(--font-size-sm); font-weight: 600; opacity: 0; pointer-events: none; transition: opacity 160ms ease, transform 160ms ease; }
    #ui-toast.is-on { opacity: 1; transform: translateX(-50%) translateY(0); }

    /* ---- Responsive tables: a row becomes a card when the table no longer
       fits its box (measured by the layer, per table) ---- */
    .table-scroll, .acc-root .acc-table-scroll { overflow-x: hidden; }
    /* Grid/flex items default to min-width:auto and GROW to a wide table's
       min-content -- the table then "fits" a box that itself overflows the
       page. Every layout box shrinks to its track instead, so a table that
       does not fit is measured as such (and stacks). */
    .workspace-shell > *, .tab-panel, .tab-panel > *, .tab-grid > *, .tab-stack > *, .providers-workspace > *, .shell_content section, .core-console-root, .acc-root, .acc-section { min-width: 0; }
    /* :not(#ui-none) lifts these rules above any class-based table styling
       (the console's and AbstractCore's) without !important. */
    table.ui-stacked:not(#ui-none), table.ui-stacked:not(#ui-none) > tbody { display: block; width: 100%; }
    table.ui-stacked:not(#ui-none) > thead { display: none; }
    table.ui-stacked:not(#ui-none) > tbody > tr { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 190px), 1fr)); gap: 10px 18px; padding: 14px 14px; border-bottom: 1px solid var(--ui-border-1); }
    table.ui-stacked:not(#ui-none) > tbody > tr > td { display: block; min-width: 0; width: auto !important; padding: 0; border: 0; white-space: normal; text-align: left; background: transparent; }
    table.ui-stacked:not(#ui-none) > tbody > tr > td::before { content: attr(data-label); display: block; margin-bottom: 3px; font-size: 10.5px; font-weight: 650; letter-spacing: .05em; text-transform: uppercase; color: var(--text-muted); }
    table.ui-stacked:not(#ui-none) > tbody > tr > td:not([data-label])::before, table.ui-stacked:not(#ui-none) > tbody > tr > td[data-label=""]::before { display: none; }
    table.ui-stacked:not(#ui-none) > tbody > tr > td:first-child, table.ui-stacked:not(#ui-none) > tbody > tr > td[colspan], table.ui-stacked:not(#ui-none) > tbody > tr > td[data-ui-role="actions"] { grid-column: 1 / -1; }
    table.ui-stacked:not(#ui-none) > tbody > tr > td:first-child::before { display: none; }
    table.ui-stacked:not(#ui-none) > tbody > tr > td:empty { display: none; }
    table.ui-stacked:not(#ui-none) > tbody > tr > td[data-ui-role="actions"] .actions, table.ui-stacked:not(#ui-none) > tbody > tr > td[data-ui-role="actions"] .acc-actions { flex-wrap: wrap; }
    /* An actions cell that IS the .actions row (users table) keeps its flex
       row when stacked (display:block above made its buttons touch). */
    table.ui-stacked:not(#ui-none) > tbody > tr > td.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
    table.ui-stacked:not(#ui-none) > tbody > tr > td.actions::before { flex: 1 0 100%; margin-bottom: 0; }
    table.ui-stacked:not(#ui-none) td code, table.ui-stacked:not(#ui-none) .ui-ellip { max-width: 100%; }
    .acc-root table.ui-stacked:not(#ui-none) > tbody > tr.acc-group-start { border-top: 1px solid var(--ui-border-2); }

    /* Resources: the meters and the memory breakdown use the card's width
       (they were capped at 640 px inside 1500 px cards). */
    .meter-stack, .mem-breakdown { max-width: min(100%, 1080px); }

    /* ---- AbstractCore's embedded Models screen: host-level polish ---- */
    .acc-root label { display: inline-flex; align-items: center; gap: 6px; margin: 0; text-transform: none; letter-spacing: 0; font-size: var(--font-size-sm); font-weight: 500; color: var(--text-secondary); }
    .acc-root .acc-toolbar { gap: 10px 16px; }
    .acc-root .acc-toolbar select { width: auto; min-width: 140px; }
    .acc-root .acc-toolbar input[type=search] { flex: 1 1 280px; min-width: min(280px, 100%); width: auto; }
    .acc-root .acc-btn { min-height: 32px; }
    .acc-root .acc-job pre { white-space: pre-wrap; overflow-wrap: anywhere; overflow-x: hidden; }
    .acc-root .acc-job-title { overflow-wrap: normal; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
    .acc-root .acc-jobs { grid-template-columns: repeat(auto-fill, minmax(min(100%, 340px), 1fr)); }
    .acc-root .acc-host-line { font-size: var(--font-size-md); }
    .acc-root td > span.acc-sub:only-child { display: inline-block; max-width: 44ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; overflow-wrap: normal; }
    table.ui-stacked td > span.acc-sub:only-child { max-width: 100%; }
    .acc-root [data-acc="catalog-table"] td:nth-child(4), .acc-root td.acc-num { white-space: nowrap; }

    /* ---- Mission L2: downloads group, stalls, locations, logs, runtime, network ---- */
    .ui-stall { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; padding: 6px 10px; border-radius: var(--radius-md); border: 1px solid var(--warning-border, var(--ui-border-2)); background: var(--warning-subtle, var(--ui-surface-1)); color: var(--warning); font-size: var(--font-size-sm); }
    .ui-stall strong { font-weight: 700; }
    .ui-stall span::before { content: "\00B7"; margin-right: 8px; opacity: .7; }
    .ui-stall-inline { color: var(--warning); }
    .ui-dl-group .ui-mark { font-size: 18px; }
    .ui-dl-count { color: var(--text-secondary); font-size: var(--font-size-sm); }
    .ui-dl-children { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 260px), 1fr)); }
    .ui-dl-child { display: grid; gap: 6px; min-width: 0; padding: 10px 12px; border-radius: var(--radius-md); border: 1px solid var(--ui-border-1); background: var(--ui-surface-1); }
    .ui-dl-child[data-state="stalled"] { border-color: var(--warning-border, var(--ui-border-2)); }
    .ui-dl-child[data-state="failed"] { border-color: var(--error-border, var(--ui-border-2)); }
    .ui-dl-child[data-state="stalled"] .ui-progress__bar > span { background: var(--warning); }
    .ui-dl-child[data-state="failed"] .ui-progress__bar > span { background: var(--error); }
    .ui-dl-child[data-state="done"] .ui-progress__bar > span { background: var(--success); }
    .ui-dl-child__head { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-width: 0; }
    .ui-dl-child__name { font-size: var(--font-size-sm); font-weight: 600; color: var(--text-primary); max-width: 100%; min-width: 0; }
    .ui-dl-child__meta { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; color: var(--text-secondary); font-size: var(--font-size-xs); font-variant-numeric: tabular-nums; min-height: 30px; }
    .ui-dl-child__meta .ui-btn { margin-left: auto; }
    .ui-choice-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 8px; color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.45; }
    .ui-choice-list li { display: grid; gap: 4px; padding: 8px 10px; border-radius: var(--radius-md); background: var(--bg-card, var(--bg-secondary)); border: 1px solid var(--ui-border-1); }
    .ui-choice-list b { color: var(--text-primary); }
    .ui-working::before { content: ""; display: inline-block; width: 8px; height: 8px; margin-right: 8px; border-radius: 999px; background: var(--info); animation: ui-pulse 1.2s ease-in-out infinite; vertical-align: middle; }
    .ui-btn[aria-busy="true"] { cursor: progress; opacity: .85; }
    .ui-logpanel { display: grid; gap: 8px; min-width: 0; padding: 12px; border-radius: var(--radius-md); border: 1px solid var(--ui-border-1); background: var(--ui-surface-1); }
    .ui-logpanel__head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: var(--font-size-sm); }
    .ui-logpanel__head .ui-spacer { flex: 1 1 auto; }
    .ui-logpanel__foot { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; color: var(--text-secondary); font-size: var(--font-size-xs); min-width: 0; }
    .ui-logpanel__foot code { max-width: 100%; }
    .ui-log.ui-log--tall { margin: 0; max-height: 360px; }
    /* An open log needs the row's full width: its card spans the grid. */
    .ui-card-grid > .ui-card:has(.ui-logpanel) { grid-column: 1 / -1; }
    .ui-runtime-row { gap: 10px; padding-block: 14px; }
    .ui-runtime-row__main { display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; min-width: 0; }
    .ui-runtime-row__text { flex: 1 1 320px; min-width: 0; display: grid; gap: 4px; }
    .ui-runtime-row__text .ui-card__titles { min-height: 0; }
    .ui-runtime-row__actions { display: flex; flex-wrap: wrap; gap: 8px; margin-left: auto; }
    #network-root, .ui-net-root { display: grid; gap: 18px; min-width: 0; }
    .ui-net-other { display: grid; gap: 8px; min-width: 0; }
    .first-run-network [data-net-openai-pointer] { display: none; }
    /* ---- OpenAI API page ---- */
    #openai-root { display: grid; gap: 18px; min-width: 0; }
    .oai-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 18px; min-width: 0; }
    .oai-card { display: grid; align-content: start; gap: 12px; min-width: 0; }
    .oai-field { display: grid; gap: 8px; min-width: 0; }
    .oai-field__title { margin: 0; font-size: var(--font-size-sm); font-weight: 650; color: var(--text-primary); }
    .oai-controls { align-items: center; }
    .oai-checks, .oai-links { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
    .oai-check { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 8px; align-items: baseline; font-size: var(--font-size-sm); color: var(--text-secondary); }
    .oai-seg .ui-seg__opt { justify-items: start; justify-content: stretch; text-align: left; }
    .oai-links a { font-weight: 600; }
    .oai-supports { display: grid; gap: 4px; }
    .oai-support { margin: 0; font-size: var(--font-size-sm); line-height: 1.5; color: var(--text-secondary); }
    .oai-support b { color: var(--text-primary); font-weight: 650; }
    .ui-log.oai-snippet { margin: 0; max-height: none; max-width: 100%; min-width: 0; overflow-x: auto; color: var(--text-primary); }
    .oai-table { min-width: 0; }
    .oai-table table { width: 100%; }
    .oai-client, .oai-ip, .oai-keyname { display: block; }
    .oai-keyname { font-size: var(--font-size-xs); color: var(--text-secondary); }
    /* Stacked on a phone: two columns per request, not one cell per line. */
    .oai-table table.ui-stacked:not(#ui-none) > tbody > tr { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 14px; padding: 12px 4px; }
    .oai-ip { font-size: var(--font-size-xs); color: var(--text-muted); }
    .oai-key { font-family: var(--font-mono); letter-spacing: .02em; }
    .oai-key.is-masked { color: var(--text-secondary); letter-spacing: .12em; }
    .oai-keys { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; min-width: 0; }
    .oai-keyrow { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 10px 12px; border: 1px solid var(--ui-border-2); border-radius: var(--radius-md); min-width: 0; }
    .oai-keyrow__text { flex: 1 1 240px; display: grid; gap: 2px; min-width: 0; }
    .oai-keyrow__label { font-weight: 650; color: var(--text-primary); overflow-wrap: anywhere; }
    .oai-keyrow__text .ui-card__note { overflow-wrap: anywhere; }
    .oai-keyrow__side { margin-left: auto; }
    .oai-keyrow__confirm { flex: 1 1 100%; }
    .oai-keyform { display: grid; gap: 8px; min-width: 0; }
    .oai-keyform input { width: 100%; max-width: 420px; }
    .oai-made { display: grid; gap: 8px; min-width: 0; }
    .oai-made code { overflow-wrap: anywhere; white-space: normal; }
    #oai-open-account { max-width: 100%; min-height: 40px; }
    .oai-toggle { display: inline-flex; align-items: center; gap: 8px; min-height: 32px; padding: 0 6px 0 0; border: 0; background: transparent; color: var(--text-primary); font: inherit; cursor: pointer; box-shadow: none; text-align: left; }
    .oai-toggle:hover:not(:disabled) { filter: none; color: var(--accent); }
    .oai-toggle__chev { width: 8px; height: 8px; border-right: 2px solid currentColor; border-bottom: 2px solid currentColor; transform: rotate(-45deg); transition: transform .15s; flex: 0 0 8px; }
    .oai-toggle[aria-expanded="true"] .oai-toggle__chev { transform: rotate(45deg); }
    .oai-row.is-open > td { border-bottom-color: transparent; }
    tr.oai-detail > td { padding: 4px 12px 16px; background: var(--ui-surface-1); }
    .oai-table table.ui-stacked:not(#ui-none) > tbody > tr.oai-detail { display: block; padding: 8px 4px 14px; }
    .oai-table table.ui-stacked:not(#ui-none) > tbody > tr.oai-detail > td::before { content: none; }
    .oai-records { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 360px), 1fr)); gap: 12px; min-width: 0; margin: 8px 0 10px; }
    .oai-record { display: grid; align-content: start; grid-template-rows: auto 1fr; gap: 6px; min-width: 0; }
    .oai-record__head { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; }
    .oai-record__head h4 { margin: 0; font-size: var(--font-size-sm); font-weight: 650; color: var(--text-primary); }
    .oai-record__head .ui-btn { margin-left: auto; }
    .oai-record__facts { margin: 6px 0 0; overflow-wrap: anywhere; }
    .ui-log.oai-json { margin: 0; max-height: 420px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; color: var(--text-primary); font-size: var(--font-size-xs); }
    .first-run-network { display: grid; gap: 18px; min-width: 0; padding-top: 6px; border-top: 1px solid var(--ui-border-1); }
    .ui-seg { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr)); gap: 4px; padding: 4px; border: 1px solid var(--ui-border-2); border-radius: var(--radius-lg); background: var(--ui-surface-1); }
    .ui-seg__opt { display: grid; align-content: start; gap: 6px; min-width: 0; min-height: 0; padding: 12px 14px; border: 0; border-radius: var(--radius-md); background: transparent; color: var(--text-secondary); text-align: left; font-weight: 500; white-space: normal; box-shadow: none; cursor: pointer; }
    .ui-seg__opt:hover:not(:disabled) { background: var(--ui-surface-2); filter: none; }
    .ui-seg__opt.is-on { background: var(--accent-subtle); box-shadow: inset 0 0 0 2px var(--accent); color: var(--text-primary); }
    .ui-seg__opt:disabled { cursor: default; opacity: 1; }
    .ui-seg__opt:disabled:not(.is-on) { opacity: .7; }
    .ui-seg__title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: var(--font-size-md); font-weight: 650; color: var(--text-primary); }
    .ui-seg__title::before { content: ""; width: 14px; height: 14px; flex: 0 0 14px; border-radius: 999px; border: 2px solid var(--ui-border-2); background: var(--bg-primary); }
    .ui-seg__opt.is-on .ui-seg__title::before { border-color: var(--accent); background: radial-gradient(circle, var(--accent) 0 3px, var(--bg-primary) 4px); }
    .ui-seg__lock { font-size: var(--font-size-xs); font-weight: 600; color: var(--warning); padding: 1px 8px; border-radius: 999px; border: 1px solid var(--warning-border, var(--ui-border-2)); background: var(--warning-subtle, transparent); }
    .ui-seg__text { font-size: var(--font-size-sm); line-height: 1.45; color: var(--text-secondary); }
    .ui-addr-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
    .ui-addr { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; min-width: 0; padding: 10px 14px; border-radius: var(--radius-md); border: 1px solid var(--ui-border-1); background: var(--bg-card, var(--bg-secondary)); }
    .ui-addr.is-primary { border-color: var(--accent-border, var(--ui-border-2)); box-shadow: inset 3px 0 0 var(--accent); }
    .ui-addr__text { flex: 1 1 280px; min-width: 0; display: grid; gap: 3px; }
    .ui-addr__label { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; font-size: var(--font-size-xs); font-weight: 650; letter-spacing: .04em; text-transform: uppercase; color: var(--text-muted); }
    .ui-addr__text code { font-size: var(--font-size-md); color: var(--text-primary); background: transparent; border: 0; padding: 0; box-shadow: none; }
    .ui-addr__note { font-size: var(--font-size-xs); color: var(--text-secondary); line-height: 1.4; }
    .ui-addr__side { display: flex; align-items: center; gap: 10px; margin-left: auto; }
    .ui-addr__copy { min-width: 72px; }
    .ui-warn-list { margin: 8px 0 0; padding-left: 20px; display: grid; gap: 6px; color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.5; }
    .ui-net-confirm { border-color: var(--warning-border, var(--ui-border-2)); background: var(--warning-subtle, var(--ui-surface-1)); }
    /* ---- Network: origins and proxy trust (inside "Reached through another address?") ---- */
    .ui-net-proxy { min-width: 0; }
    .ui-net-proxy__env { margin: 0; }
    .ui-net-proxy__body { display: grid; gap: 14px; padding: 0; min-width: 0; }
    .ui-net-proxy__grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 16px; min-width: 0; }
    .ui-net-proxy__field { display: grid; align-content: start; gap: 10px; min-width: 0; padding-top: 14px; }
    .ui-net-proxy__head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
    .ui-net-proxy__head h4 { margin: 0; font-size: var(--font-size-md); font-weight: 650; color: var(--text-primary); }
    .ui-net-proxy__text { margin: 0; color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.5; }
    .ui-net-proxy__danger { margin: 0; display: flex; gap: 8px; align-items: baseline; color: var(--warning); font-size: var(--font-size-sm); line-height: 1.45; }
    .ui-net-proxy__danger::before { content: "!"; flex: 0 0 16px; height: 16px; display: inline-grid; place-items: center; border-radius: 999px; border: 1px solid var(--warning-border, var(--ui-border-2)); font-size: 11px; font-weight: 800; }
    .ui-chips { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }
    .ui-chip { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; min-width: 0; padding: 3px 4px 3px 12px; border-radius: 999px; border: 1px solid var(--ui-border-2); background: var(--ui-surface-1); color: var(--text-primary); font-family: var(--font-mono); font-size: var(--font-size-sm); }
    .ui-chip.is-warn { border-color: var(--warning-border, var(--ui-border-2)); background: var(--warning-subtle, var(--ui-surface-1)); }
    .ui-chip.is-muted { color: var(--text-secondary); padding-right: 12px; border-style: dashed; }
    .ui-chip__text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
    .ui-chip__x { display: inline-grid; place-items: center; width: 22px; height: 22px; min-height: 0; padding: 0; border: 0; border-radius: 999px; background: transparent; color: var(--text-secondary); font-size: 15px; line-height: 1; box-shadow: none; cursor: pointer; }
    .ui-chip__x:hover:not(:disabled) { background: var(--ui-surface-3); color: var(--text-primary); filter: none; }
    .ui-chip__x:focus-visible { outline: 2px solid var(--info); outline-offset: 1px; box-shadow: none; }
    .ui-net-proxy__add { display: flex; flex-wrap: wrap; gap: 8px; min-width: 0; }
    .ui-net-proxy__add input { flex: 1 1 240px; min-width: 0; margin: 0; font-family: var(--font-mono); }
    .ui-net-proxy__add input[aria-invalid="true"] { border-color: var(--error); box-shadow: 0 0 0 1px var(--error); }
    .ui-field-msg { margin: 0; font-size: var(--font-size-sm); line-height: 1.45; }
    .ui-field-msg.tone-err { color: var(--error); }
    .ui-field-msg.tone-warn { color: var(--warning); }
    .ui-net-proxy__switch { font-size: var(--font-size-md); color: var(--text-primary); font-weight: 600; }
    .ui-net-proxy__switch input { width: 38px; height: 22px; }
    .ui-net-proxy__switch input::after { width: 16px; height: 16px; }
    .ui-net-proxy__switch input:checked::after { transform: translateX(16px); }
    .ui-net-proxy__saved { margin: 0; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding-top: 12px; border-top: 1px solid var(--ui-border-1); color: var(--text-secondary); font-size: var(--font-size-sm); }
    .ui-net-proxy__saved b { color: var(--text-primary); }
    .ui-net-proxy__saved.tone-ok b { color: var(--success); }
    .ui-net-proxy__saved.tone-warn b { color: var(--warning); }
    .ui-net-proxy__saved.tone-err b { color: var(--error); }
    .ui-net-proxy .ui-alert { font-size: var(--font-size-sm); }
    /* ---- Apps settings (apps.* runtime-config keys) ---- */
    .ui-agent-defaults { display: grid; gap: 10px; min-width: 0; }
    .ui-agent-defaults select { width: 100%; min-width: 0; margin: 0; }
    .ui-apps-settings__rows { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 14px 18px; min-width: 0; }
    .ui-apps-setting { display: grid; align-content: start; gap: 6px; min-width: 0; }
    .ui-apps-setting__head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
    .ui-apps-setting__head label { margin: 0; font-size: var(--font-size-md); font-weight: 600; color: var(--text-primary); text-transform: none; letter-spacing: 0; }
    .ui-apps-setting input { width: 100%; min-width: 0; margin: 0; font-family: var(--font-mono); }
    .ui-row-saved { font-size: var(--font-size-sm); color: var(--text-secondary); }
    .ui-row-saved.tone-ok { color: var(--success); }
    .ui-row-saved.tone-err { color: var(--error); flex-basis: 100%; }
    .ui-backlog-settings { display: grid; gap: 18px; min-width: 0; }
    .ui-backlog-settings .af-switch--row { width: 100%; max-width: none; color: var(--text-primary); }
    /* Focus: every control the layer draws shows where the keyboard is. */
    .ui-btn:focus-visible, .ui-seg__opt:focus-visible, .first-run-step:focus-visible, details.ui-details > summary:focus-visible, .ui-log:focus-visible, a.ui-link:focus-visible { outline: 2px solid var(--info); outline-offset: 2px; box-shadow: none; }
    .ui-seg__opt:focus-visible { outline-offset: 1px; }
    #first-run-step-title:focus { outline: none; }

    /* ---- First run: a full-page guided flow ---- */
    .first-run-page { position: fixed; inset: 0; z-index: 800; display: flex; background: var(--bg-primary); color: var(--text-primary); }
    .first-run-shell { display: grid; grid-template-columns: clamp(248px, 19vw, 320px) minmax(0, 1fr); width: 100%; height: 100%; min-height: 0; }
    .first-run-rail { display: flex; flex-direction: column; gap: 22px; min-height: 0; overflow-y: auto; padding: 26px 18px 18px; background: var(--bg-secondary); border-right: 1px solid var(--ui-border-1); }
    .first-run-brand { display: flex; align-items: center; gap: 10px; padding: 0 8px; font-weight: 700; font-size: var(--font-size-md); letter-spacing: .01em; }
    .first-run-brand .shell_brand_mark { font-size: 20px; }
    .first-run-intro { display: grid; gap: 6px; padding: 0 8px; }
    .first-run-intro h2 { font-size: calc(19px * var(--font-scale)); font-weight: 700; letter-spacing: -.01em; }
    .first-run-intro p { color: var(--text-secondary); font-size: var(--font-size-sm); line-height: 1.5; }
    .first-run-steps { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; }
    .first-run-step { display: grid; grid-template-columns: 30px minmax(0, 1fr); column-gap: 12px; align-items: center; width: 100%; min-height: 0; padding: 10px 10px; border-radius: var(--radius-md); background: transparent; color: var(--text-secondary); text-align: left; font-weight: 500; white-space: normal; box-shadow: none; }
    .first-run-step:hover:not(:disabled) { background: var(--ui-surface-2); filter: none; }
    .first-run-step__num { grid-row: span 2; width: 30px; height: 30px; border-radius: 999px; display: grid; place-items: center; font-size: 12px; font-weight: 700; border: 1px solid var(--ui-border-2); color: var(--text-secondary); background: var(--ui-surface-1); }
    .first-run-step__title { color: var(--text-primary); font-weight: 600; font-size: var(--font-size-md); }
    .first-run-step__hint { font-size: var(--font-size-xs); color: var(--text-muted); line-height: 1.35; }
    .first-run-step.is-active { background: var(--accent-subtle); }
    .first-run-step.is-active .first-run-step__num { background: var(--accent); border-color: var(--accent); color: #fff; }
    .first-run-step.is-done .first-run-step__num { color: var(--success); border-color: var(--success-border, var(--ui-border-2)); background: var(--success-subtle, transparent); }
    .first-run-rail-foot { margin-top: auto; display: grid; gap: 10px; padding: 12px 8px 0; border-top: 1px solid var(--ui-border-1); }
    .first-run-rail-foot .subtle { font-size: var(--font-size-xs); color: var(--text-muted); line-height: 1.45; }
    .first-run-main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
    .first-run-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden; }
    .first-run-content { width: 100%; max-width: 1560px; margin: 0 auto; padding: clamp(24px, 4vh, 44px) clamp(20px, 3.4vw, 60px) 36px; display: grid; gap: 24px; }
    .first-run-head { display: grid; grid-template-columns: minmax(0, 1fr) auto; column-gap: 24px; row-gap: 8px; }
    .first-run-head > :not(.first-run-head__actions) { grid-column: 1; max-width: 920px; }
    .first-run-head__actions { grid-column: 2; grid-row: 1 / span 3; align-self: end; }
    .first-run-head__actions:empty { display: none; }
    .dm-badge--loading { cursor: default; opacity: .72; }
    .dm-badge--loading .dm-badge__state { color: var(--text-muted, var(--text-secondary)); }
    .first-run-kicker { color: var(--accent); font-size: var(--font-size-xs); font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
    .first-run-head h3 { font-size: calc(26px * var(--font-scale)); font-weight: 700; letter-spacing: -.02em; line-height: 1.2; }
    .first-run-head p { color: var(--text-secondary); font-size: calc(15px * var(--font-scale)); line-height: 1.55; }
    .first-run-panel { display: grid; gap: 22px; min-width: 0; border: 0; background: transparent; padding: 0; box-shadow: none; border-radius: var(--radius-sm); }
    .first-run-panel.hidden { display: none !important; }
    /* 1069: the Default models table. The table scrolls inside its wrap on a narrow screen; the
       actions wrap inside their cell instead of pushing the table past the panel. */
    .first-run-default-models { width: 100%; border-collapse: collapse; }
    .first-run-default-models th, .first-run-default-models td { vertical-align: top; padding: 10px 8px; text-align: left; }
    .first-run-default-models td.actions { width: 1%; }
    .first-run-default-models .dm-actions { display: flex; flex-direction: column; align-items: stretch; gap: 6px; min-width: 9.5em; }
    .first-run-default-models .chip { white-space: nowrap; }
    #first-run-default-models .ui-section-title .ui-sub { white-space: normal; }
    /* 1069 Simple mode: the guide's model step shows only the hero and the badges (Advanced shows
       the table, the download cards and the catalog). */
    #first-run-model-body.dm-simple > :not(#first-run-default-models) { display: none; }
    .dm-mode { display: inline-flex; gap: 2px; padding: 3px; border-radius: 999px; background: var(--ui-overlay-bg, rgba(127,127,127,.12)); justify-self: end; }
    .dm-mode button { border: 0; background: transparent; color: var(--text-secondary); padding: 6px 14px; border-radius: 999px; font-weight: 600; cursor: pointer; }
    .dm-mode button[aria-pressed="true"] { background: var(--bg-card, var(--bg-secondary)); color: var(--text-primary); box-shadow: var(--ui-shadow-1); }
    #first-run-default-models { display: grid; gap: 20px; }
    .dm-hero { display: flex; align-items: center; justify-content: space-between; gap: 18px 28px; flex-wrap: wrap; padding: 22px 24px; border-radius: var(--radius-md);
      background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 22%, transparent), color-mix(in srgb, #6366f1 16%, transparent));
      border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); }
    .dm-hero__text { flex: 1 1 340px; min-width: 0; }
    .dm-hero h3 { margin: 0 0 6px; font-size: var(--font-size-xl); }
    .dm-hero p { margin: 0; color: var(--text-secondary); }
    .dm-hero__btn { font-size: var(--font-size-lg); padding: 12px 26px; }
    .dm-groups { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 420px), 1fr)); gap: 18px; }
    .dm-group h4 { margin: 0 0 10px; font-size: var(--font-size-md); text-transform: uppercase; letter-spacing: .06em; }
    .dm-group h4 span { text-transform: none; letter-spacing: 0; font-weight: 400; color: var(--text-secondary); margin-left: 6px; }
    .dm-badges { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 190px), 1fr)); gap: 10px; min-width: 0; }
    .dm-group { min-width: 0; }
    .dm-badge { --dm-hue: #6366f1; display: flex; align-items: flex-start; justify-content: flex-start; gap: 10px; text-align: left; white-space: normal; min-width: 0; width: 100%; padding: 12px; min-height: 84px; border-radius: var(--radius-md); cursor: pointer;
      background: color-mix(in srgb, var(--dm-hue) 13%, var(--bg-card, transparent)); border: 1px solid color-mix(in srgb, var(--dm-hue) 38%, transparent); color: var(--text-primary); }
    .dm-badge:hover, .dm-badge:focus-visible { border-color: var(--dm-hue); box-shadow: 0 0 0 2px color-mix(in srgb, var(--dm-hue) 35%, transparent); outline: none; }
    .dm-badge__mark { flex: 0 0 auto; display: grid; place-items: center; width: 36px; height: 36px; border-radius: var(--radius-sm); background: var(--dm-hue); color: #fff; }
    .dm-badge__icon { width: 20px; height: 20px; }
    .dm-badge__text { display: grid; gap: 2px; min-width: 0; flex: 1 1 auto; }
    .dm-badge__label { font-weight: 650; }
    .dm-badge__state { font-size: var(--font-size-sm); font-weight: 600; color: color-mix(in srgb, var(--dm-hue) 75%, var(--text-primary)); }
    .dm-badge--none .dm-badge__state { color: var(--text-secondary); }
    .dm-badge--none .dm-badge__mark { background: color-mix(in srgb, var(--dm-hue) 45%, var(--text-secondary)); }
    .dm-badge__model { font-size: var(--font-size-sm); color: var(--text-secondary); overflow-wrap: anywhere; white-space: normal; }
    .dm-progress { min-width: 0; }
    .dm-choice { width: min(640px, 100%); max-height: calc(100vh - 48px); overflow: auto; }
    .dm-choice__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .dm-choice__head h2 { margin: 0; font-size: var(--font-size-lg); }
    .dm-choice__body { display: grid; gap: 18px; margin-top: 12px; }
    .dm-choice__part h3 { margin: 0 0 8px; font-size: var(--font-size-md); }
    .dm-choice__pick { display: grid; gap: 2px; }
    .dm-choice__list { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; max-height: 260px; overflow: auto; }
    .dm-choice__list li { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 10px; border-radius: var(--radius-sm); background: var(--ui-overlay-bg, rgba(127,127,127,.08)); }
    .first-run-footer { flex: 0 0 auto; display: flex; align-items: center; gap: 10px; padding: 14px clamp(20px, 3.4vw, 60px); border-top: 1px solid var(--ui-border-1); background: var(--bg-secondary); }
    .first-run-footer .message { flex: 1 1 auto; margin: 0; min-width: 0; font-size: var(--font-size-md); }
    .first-run-footer button { min-width: 96px; }
    .first-run-footer #first-run-skip { background: transparent; color: var(--text-secondary); box-shadow: none; min-width: 0; }
    .first-run-footer #first-run-skip:hover:not(:disabled) { color: var(--text-primary); background: var(--ui-surface-2); }
    .first-run-footer #first-run-next, .first-run-footer #first-run-finish { background: var(--accent); color: #fff; }
    #first-run-host-summary, #first-run-engines-body, #first-run-apps-body, #first-run-done-body, #first-run-model-recommended, #engines-core-root, #apps-root { display: grid; gap: 18px; min-width: 0; }
    .first-run-tiles { display: grid; gap: 14px; margin: 0; grid-template-columns: repeat(auto-fill, minmax(min(100%, max(240px, calc((100% - 28px) / 3))), 1fr)); }
    .first-run-tile code { font-weight: 500; font-size: var(--font-size-sm); }
    .first-run-tile { display: grid; gap: 6px; align-content: start; padding: 16px 18px; min-width: 0; border-radius: var(--radius-lg); border: 1px solid var(--ui-border-1); background: var(--bg-card, var(--bg-secondary)); }
    .first-run-tile dt { color: var(--text-muted); font-size: var(--font-size-xs); font-weight: 650; letter-spacing: .06em; text-transform: uppercase; }
    .first-run-tile dd { margin: 0; font-size: calc(15px * var(--font-scale)); font-weight: 600; color: var(--text-primary); min-width: 0; }
    .first-run-tile .ui-sub { color: var(--text-secondary); font-size: var(--font-size-sm); font-weight: 400; }
    .first-run-note { margin: 0; color: var(--text-secondary); line-height: 1.5; }
    .first-run-default-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 12px 16px; border-radius: var(--radius-lg); border: 1px dashed var(--ui-border-2); color: var(--text-secondary); }
    .first-run-default-bar code { max-width: min(100%, 48ch); }
    #first-run-model-catalog .acc-root { display: grid; gap: 4px; }
    .first-run-table { width: 100%; border-collapse: collapse; }
    /* Below md the step rail becomes the top row (DESIGN §5.2: no docked
       side column under 1024 px); it was a 216 px column down to 860 px. */
    @media (max-width: 1023.98px) {
      .first-run-shell { grid-template-columns: 1fr; grid-template-rows: auto minmax(0, 1fr); }
      .first-run-rail { flex-direction: row; align-items: center; gap: 12px; padding: 10px 14px; overflow-x: auto; overflow-y: hidden; border-right: 0; border-bottom: 1px solid var(--ui-border-1); }
      .first-run-intro, .first-run-rail-foot, .first-run-step__hint { display: none; }
      .first-run-steps { grid-auto-flow: column; }
      .first-run-step { grid-template-columns: 26px auto; padding: 6px 8px; }
      .first-run-step__num { width: 26px; height: 26px; grid-row: auto; }
    }
    /* ================= Responsive layer (DESIGN.md, ui-kit 0.3.0 tokens) =================
       Last in the sheet so it refines everything above. Desktop (fine pointer,
       >= 1024 px) is untouched: every rule sits under a query. */
    .first-run-page { height: var(--vh-full, 100vh); }
    .first-run-rail { padding-left: max(18px, var(--safe-left, 0px)); }
    .first-run-footer { padding-bottom: max(14px, var(--safe-bottom, 0px)); flex-wrap: wrap; }
    @media (max-width: 767.98px) {
      .first-run-content { padding: 20px var(--gutter, 16px) 28px; gap: 18px; }
      .first-run-head h3 { font-size: calc(22px * var(--font-scale)); }
      .first-run-head { grid-template-columns: minmax(0, 1fr); }
      .first-run-head__actions { grid-column: 1; grid-row: auto; justify-self: start; }
      .first-run-footer { padding-left: var(--gutter, 16px); padding-right: var(--gutter, 16px); }
      .first-run-footer .message { flex-basis: 100%; order: 3; }
    }
    @media (max-width: 479.98px) {
      .first-run-brand { display: none; }
    }
    @media (max-height: 500px) {
      .first-run-rail { padding-top: 6px; padding-bottom: 6px; }
      .first-run-content { padding-top: 14px; }
      .first-run-footer { padding-top: 8px; padding-bottom: max(8px, var(--safe-bottom, 0px)); }
    }
    /* Touch (pointer: coarse): 44 px targets, 16 px inputs (iOS never zooms a
       focused field), 14 px reading text. The visual glyphs keep their size;
       the boxes grow. The target floor is !important on purpose: it is a
       floor, and several control recipes (.ui-btn.is-quiet, #sandbox-reasoning,
       later in this sheet) pin a desktop height with a more specific selector.
       Exceptions (DESIGN §3.2): inline text links in prose, disabled controls,
       the kit About dialog's link list, and the kit's pills (af-chip--button,
       the filter bar's scope buttons): they keep their pill geometry and the
       kit grows an invisible 44 px hit area instead. */
    @media (pointer: coarse) {
      button:not(.af-chip--button):not(.af-filterbar__scope-btn), .ui-btn, .af-topbar__btn, .af-topbar__pill, .entity-subtab,
      .first-run-step, .tab-button.shell_nav_item, .af-select-trigger, summary, .ui-card__actions a.ui-link,
      .acc-root .acc-btn, .acc-root .acc-tabs button { min-height: var(--tap-min, 44px) !important; }
      .ui-card__actions a.ui-link { display: inline-flex; align-items: center; }
      .mc-art .mc-id { min-height: var(--tap-min, 44px); display: flex; align-items: center; }
      .af-topbar__btn, .icon-only, .sandbox-speak, .sandbox-mode, .shell_nav_toggle, .shell_nav_close { min-width: var(--tap-min, 44px) !important; }
      .sandbox-speak { height: var(--tap-min, 44px); }
      input:not([type="checkbox"]):not([type="radio"]), select, textarea { font-size: var(--font-size-input, 16px) !important; min-height: var(--tap-min, 44px) !important; }
      input[type="checkbox"], input[type="radio"] { width: 20px; height: 20px; }
      .ui-switch, label.entity-checkbox, .af-gateway-signin__checkbox { min-height: var(--tap-min, 44px); }
      .ui-switch input { width: 38px; height: 22px; min-height: 22px !important; }
      .ui-switch input::after { width: 16px; height: 16px; }
      .ui-switch input:checked::after { transform: translateX(16px); }
      .shell_nav { gap: 4px; }
      .actions, td .actions, .section-actions, .entity-btn-row, .list-toolbar { gap: 8px; }
      body :is(.section-note, .field-help, .message, td, .mc-note, .mc-card__meta, .first-run-note, .ui-sub, .ui-field-msg,
        .ui-net-proxy__text, .ui-net-proxy__saved, .ui-net-proxy__danger, .provider-preset span, .ui-card__note, .ui-warn-list li,
        .ui-alert, .ui-seg__text, .assistant-msg, .acc-table, .acc-host-line, .acc-muted) { font-size: var(--font-size-body, 14px); }
      /* Reading surfaces whose desktop rule is more specific (review B): the
         first-run tile sub-lines, card blurbs, disclosure hints, the
         Network address notes and alert text. Dense data (ids, sizes,
         chips, pills) stays at its desktop size. */
      body .first-run-tile .ui-sub, body .ui-card .ui-card__blurb, body summary .entity-config-hint,
      body .ui-addr__text .ui-addr__note, body .ui-alert > span, body .ui-alert > strong { font-size: var(--font-size-body, 14px); }
    }
"""

CONSOLE_UI_JS = r"""
    // ================= Console UI layer =================
    // Layout behavior for console_ui.CONSOLE_UI_CSS: the Advanced switch,
    // responsive tables, ellipsis+copy, progress markup, the engines cards,
    // the kit islands (top bar + appearance). Same scope as the console.
    const UI_ADVANCED_KEY = "abstractgateway_show_advanced_v1";
    function uiShowAdvanced() {
      try { return String(document.body.className || "").split(/\s+/).includes("show-advanced"); } catch { return false; }
    }
    function uiSetAdvanced(on) {
      const next = !!on;
      try { document.body.classList.toggle("show-advanced", next); } catch { /* no body (tests) */ }
      writeStringSetting(UI_ADVANCED_KEY, next ? "1" : "0");
      for (const id of ["first-run-advanced", "sidebar-advanced"]) {
        const box = $(id);
        if (box) box.checked = next;
      }
      // The Apps cards and the Done step's terminal note RENDER their
      // technical parts only when the switch is on: re-render.
      try { appRender(); consoleTuiRender(); } catch { /* not initialised yet */ }
    }
    function uiInitAdvanced() {
      uiSetAdvanced(readStringSetting(UI_ADVANCED_KEY, "0") === "1");
      for (const id of ["first-run-advanced", "sidebar-advanced"]) {
        const box = $(id);
        if (box) box.onchange = () => uiSetAdvanced(!!box.checked);
      }
    }
    function uiNum(n) { return typeof n === "number" && isFinite(n); }
    // Progress sizes in DECIMAL units (MB, GB): the gateway's job messages
    // ("Downloading Ollama (50 of 120 MB)") use them, so the bar's numbers
    // and the sentence under it agree.
    function uiBytes(n) {
      if (!uiNum(n)) return "";
      const units = ["B", "kB", "MB", "GB", "TB"];
      let v = n; let i = 0;
      while (v >= 1000 && i < units.length - 1) { v /= 1000; i++; }
      return i === 0 ? `${Math.round(v)} B` : `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
    }
    function uiDuration(s) {
      if (!uiNum(s) || s < 0) return "";
      if (s < 60) return `${Math.max(1, Math.round(s))} s`;
      if (s < 3600) return `${Math.round(s / 60)} min`;
      const h = Math.floor(s / 3600);
      const m = Math.round((s - h * 3600) / 60);
      return m ? `${h} h ${m} min` : `${h} h`;
    }
    function uiPill(label, tone, title) {
      return `<span class="ui-pill tone-${esc(tone || "muted")}"${title ? ` title="${esc(title)}"` : ""}>${esc(label)}</span>`;
    }
    // ---- <details> that SURVIVE a re-render ----
    // A running download re-renders its card every <= 0.5 s. A plain
    // <details> closed itself on each paint, so "Files (8 of 9 done)" snapped
    // shut under the pointer and the "Cancel download" button right below it
    // jumped up into the place the file list had been: the next click landed
    // on Cancel. A keyed <details> keeps its open state across paints.
    const uiOpenDetails = new Set();
    function uiDetails(key, summary, inner) {
      const open = key && uiOpenDetails.has(key);
      return `<details class="ui-details"${key ? ` data-ui-open-key="${esc(key)}"` : ""}${open ? " open" : ""}><summary>${summary}</summary>${inner}</details>`;
    }
    if (typeof document !== "undefined" && document && typeof document.addEventListener === "function") {
      // `toggle` does not bubble: listen in the capture phase.
      document.addEventListener("toggle", (event) => {
        const t = event && event.target;
        const key = t && t.dataset ? t.dataset.uiOpenKey : "";
        if (!key) return;
        if (t.open) uiOpenDetails.add(key); else uiOpenDetails.delete(key);
      }, true);
    }
    // ---- Progress: one renderer for every download/install job ----
    // Reads the host_job_v1 progress contract (state, bytes_done/bytes_total,
    // bytes_per_second, eta_s, files, current_file, size_unknown, size_note,
    // message) and the older gateway job fields (downloaded_bytes,
    // total_bytes, percent, message) -- whichever the job carries.
    function uiJobBytes(job) {
      const j = job || {};
      const done = uiNum(j.bytes_done) ? j.bytes_done : (uiNum(j.downloaded_bytes) ? j.downloaded_bytes : null);
      const total = uiNum(j.bytes_total) && j.bytes_total > 0 ? j.bytes_total : (uiNum(j.total_bytes) && j.total_bytes > 0 ? j.total_bytes : null);
      return { done, total };
    }
    function uiJobPercent(job) {
      const j = job || {};
      if (uiNum(j.percent)) return Math.max(0, Math.min(100, j.percent));
      const { done, total } = uiJobBytes(j);
      if (uiNum(done) && uiNum(total) && total > 0) return Math.max(0, Math.min(100, (done / total) * 100));
      return null;
    }
    function uiJobPhase(job) {
      const j = job || {};
      const st = String(j.state || "").toLowerCase();
      if (st) return st === "done" ? "done" : st;
      const s = String(j.status || "").toLowerCase();
      if (s === "completed") return "done";
      if (s === "failed" || s === "cancelled" || s === "queued") return s;
      return "running";
    }
    const UI_PHASE_LABELS = {
      queued: "Waiting to start", resolving: "Preparing", downloading: "Downloading", verifying: "Checking files",
      installing: "Installing", running: "Working", stalled: "Stalled", done: "Done", failed: "Failed", cancelled: "Cancelled",
    };
    function uiProgressMarkup(job, label) {
      const j = job || {};
      const phase = uiJobPhase(j);
      const pct = uiJobPercent(j);
      const active = !["done", "failed", "cancelled"].includes(phase);
      const indeterminate = pct === null && active;
      const { done, total } = uiJobBytes(j);
      const meta = [];
      if (uiNum(done) && uiNum(total)) meta.push(`${uiBytes(done)} of ${uiBytes(total)}`);
      else if (uiNum(done) && done > 0) meta.push(`${uiBytes(done)}${j.size_unknown ? " (total size unknown)" : ""}`);
      if (active && uiNum(j.bytes_per_second) && j.bytes_per_second > 0) meta.push(`${uiBytes(j.bytes_per_second)}/s`);
      if (active && uiNum(j.eta_s) && j.eta_s > 0) meta.push(`about ${uiDuration(j.eta_s)} left`);
      // A stall is its own line, in the warning tone, above the bar's numbers:
      // the download is alive and retrying, not failed (N: `stalled` turns
      // back to `downloading` by itself when data flows again).
      const stall = phase === "stalled"
        ? `<div class="ui-stall" role="status"><strong>Stalled</strong><span>${esc(uiNum(j.stalled_for_s) ? `no data for ${uiDuration(j.stalled_for_s)}` : "no data right now")}</span><span>still trying</span></div>`
        : "";
      const files = Array.isArray(j.files) ? j.files : [];
      const fileRows = files.map((f) => {
        const fd = uiNum(f && f.bytes_done) ? f.bytes_done : null;
        const ft = uiNum(f && f.bytes_total) && f.bytes_total > 0 ? f.bytes_total : null;
        const fp = uiNum(fd) && uiNum(ft) ? Math.max(0, Math.min(100, (fd / ft) * 100)) : (String((f && f.state) || "") === "done" ? 100 : 0);
        const size = uiNum(fd) && uiNum(ft) ? `${uiBytes(fd)} / ${uiBytes(ft)}` : (uiNum(ft) ? uiBytes(ft) : String((f && f.state) || ""));
        return `<li><span class="ui-ellip" title="${esc((f && f.name) || "")}">${esc((f && f.name) || "file")}</span><span>${esc(size)}</span>`
          + `<div class="ui-progress__bar"><span style="width:${fp.toFixed(1)}%"></span></div></li>`;
      }).join("");
      const doneFiles = files.filter((f) => String((f && f.state) || "") === "done").length;
      const message = String(j.message || "").trim();
      return `<div class="ui-progress" data-state="${esc(phase)}" role="group" aria-label="${esc(label || "Progress")}">`
        + `<div class="ui-progress__head"><span class="ui-progress__label">${esc(label || UI_PHASE_LABELS[phase] || "Working")}</span>`
        + `<span class="ui-progress__pct">${pct === null ? esc(UI_PHASE_LABELS[phase] || "") : `${pct.toFixed(pct < 10 ? 1 : 0)}%`}</span></div>`
        + `<div class="ui-progress__bar${indeterminate ? " is-indeterminate" : ""}" role="progressbar" aria-label="${esc(label || UI_PHASE_LABELS[phase] || "Progress")}" aria-valuemin="0" aria-valuemax="100"${pct === null ? "" : ` aria-valuenow="${pct.toFixed(0)}"`}><span style="width:${pct === null ? 0 : pct.toFixed(1)}%"></span></div>`
        + stall
        + (meta.length ? `<div class="ui-progress__meta">${meta.map((m) => `<span>${esc(m)}</span>`).join("")}</div>` : "")
        + (message ? `<div class="ui-progress__msg">${esc(message)}</div>` : "")
        + (j.size_note ? `<div class="ui-progress__msg">${esc(j.size_note)}</div>` : "")
        + (files.length ? uiDetails(j.job_id || j.job || j.id ? `files:${j.job_id || j.job || j.id}` : "", `Files (${doneFiles} of ${files.length} done)`, `<ul class="ui-files">${fileRows}</ul>`) : "")
        + `</div>`;
    }
    // A reload must not lose a running download's bar: re-attach to every
    // running job this gateway knows (GET /models/downloads, newest first),
    // the "Download all" parent (`kind: download_group`) included.
    async function uiRestoreDownloads() {
      let res = null;
      try { res = await api("/api/gateway/models/downloads"); } catch { return; }
      for (const job of (res && Array.isArray(res.jobs) ? res.jobs : [])) {
        if (!job || !dlJobId(job) || !dlActive(job)) continue;
        const known = dlFind(dlJobId(job));
        if (known && dlActive(known)) continue;
        trackDownloadJob(job);
      }
    }

    // ---- Downloads: one live feed ----
    // The downloads contract (docs/model-downloads.md): GET /models/downloads/stream is
    // SSE (`event: downloads`, data {jobs:[...]}, on every change, <= 0.5 s),
    // the same dicts as the polling routes; parents (`kind:
    // download_group`, `grp_...`) are listed with their `children`, and each
    // child names its `parent_job`. The stream is the primary feed; polling
    // (GET /models/download/{id}, 1.5 s) runs whenever the stream is not
    // OPEN (not yet connected, reconnecting, refused, no EventSource), so a
    // dropped stream never strands a bar mid-way.
    const dlFeed = { es: null, errors: 0, disabled: false, ids: new Set(), group: null, finished: new Set(), cancelling: new Set(), confirm: new Map(), polling: new Set(), lastEventAt: 0, streamError: "" };
    function dlJobId(job) { return String((job && (job.job || job.job_id)) || ""); }
    function dlActive(job) { return !!job && (job.status === "running" || job.status === "queued"); }
    function dlStreamOpen() { return !!(dlFeed.es && dlFeed.es.readyState === 1); }
    function dlFind(id) {
      if (!id) return null;
      if (dlFeed.group && dlJobId(dlFeed.group) === id) return dlFeed.group;
      for (const j of state.downloadJobs.values()) if (dlJobId(j) === id) return j;
      return null;
    }
    function dlAnyActive() {
      if (dlActive(dlFeed.group)) return true;
      for (const j of state.downloadJobs.values()) if (dlActive(j)) return true;
      return false;
    }
    function dlRender() {
      if (Array.isArray(state.defaults) && state.defaults.length) renderDefaultRows(state.defaults);
      renderFirstRunModel();
      mcOnDownloads();  // the catalog cards' rows (console_catalog.py)
    }
    // Store one job (a group stores its children too). `ended` collects the
    // jobs that went from active to finished with this update.
    function dlApply(job, ended) {
      if (!job || typeof job !== "object") return;
      const id = dlJobId(job);
      if (!id) return;
      const prev = dlFind(id);
      if (job.kind === "download_group") {
        dlFeed.group = job;
        for (const child of (Array.isArray(job.children) ? job.children : [])) {
          if (child && typeof child === "object") dlApply(Object.assign({}, child, { parent_job: id }), ended);
        }
      } else {
        const key = downloadJobKey(job.provider, job.artifact);
        const known = state.downloadJobs.get(key);
        // An older finished job for the same model never hides the live one.
        if (known && dlJobId(known) !== id && dlActive(known) && !dlActive(job)) return;
        state.downloadJobs.set(key, job);
      }
      dlFeed.ids.add(id);
      if (prev && dlActive(prev) && !dlActive(job) && ended) ended.push(job);
    }
    function dlFinished(job) {
      const id = dlJobId(job);
      if (!id || dlFeed.finished.has(id)) return;
      dlFeed.finished.add(id);
      dlFeed.cancelling.delete(id);
      if (job.kind !== "download_group" && job.status === "failed") {
        const result = job.result || {};
        const msg = $("defaults-message");
        if (msg) {
          msg.textContent = job.ended_reason
            ? `${job.artifact}: ${job.ended_reason}`
            : `${job.provider} ${job.artifact}: ${job.message || "download failed"}${result.instruction ? " — " + result.instruction : ""}`;
          msg.className = "message error";
        }
      }
      clearTimeout(dlFinished.timer);
      dlFinished.timer = setTimeout(() => { refreshAvailability(); }, 250);
    }
    function dlIngest(jobs) {
      // Oldest first, so the newest job per model wins.
      const list = (Array.isArray(jobs) ? jobs : []).slice().reverse();
      const ended = [];
      for (const job of list) {
        const id = dlJobId(job);
        if (!id) continue;
        if (!dlFeed.ids.has(id) && !dlActive(job)) continue;  // history this page never showed
        dlApply(job, ended);
      }
      ended.forEach(dlFinished);
    }
    function dlCloseFeed() {
      if (dlFeed.es) { try { dlFeed.es.close(); } catch { /* closed */ } }
      dlFeed.es = null;
    }
    function dlEnsureFeed() {
      if (dlFeed.es || dlFeed.disabled) return;
      if (typeof EventSource !== "function") { dlFeed.disabled = true; dlFeed.streamError = "this browser has no EventSource"; return; }
      let es = null;
      try { es = new EventSource("/api/gateway/models/downloads/stream", { withCredentials: true }); }
      catch (err) { dlFeed.disabled = true; dlFeed.streamError = String((err && err.message) || err); return; }
      dlFeed.es = es;
      es.addEventListener("downloads", (ev) => {
        dlFeed.errors = 0;
        dlFeed.lastEventAt = Date.now();
        let data = null;
        try { data = JSON.parse(ev.data); } catch { return; }
        dlIngest(data && data.jobs);
        dlRender();
        if (!dlAnyActive()) dlCloseFeed();
      });
      es.addEventListener("error", (ev) => {
        // `event: error` with data = the gateway said what broke (the stream
        // then ends); a bare error = the connection dropped (the browser
        // reconnects by itself; polling covers the gap). Three drops in a
        // row without one update: polling alone, and the reason is kept.
        let said = "";
        try { said = ev && ev.data ? String((JSON.parse(ev.data) || {}).message || "") : ""; } catch { said = String(ev.data || ""); }
        dlFeed.errors += 1;
        if (said) dlFeed.streamError = said;
        if (said || dlFeed.errors >= 3) {
          if (!said) dlFeed.streamError = "the live download stream kept dropping";
          dlFeed.disabled = true;
          dlCloseFeed();
          console.warn(`AbstractGateway console: download stream off (${dlFeed.streamError}); polling instead.`);
        }
      });
    }
    function dlTrack(job) {
      const id = dlJobId(job);
      if (!id) return;
      const ended = [];
      dlApply(job, ended);
      ended.forEach(dlFinished);
      dlRender();
      if (dlActive(job)) {
        dlEnsureFeed();
        dlPoll(id);
      } else {
        dlFinished(job);
      }
    }
    async function dlPoll(jobId) {
      if (!jobId || dlFeed.polling.has(jobId)) return;
      dlFeed.polling.add(jobId);
      try {
        for (;;) {
          await new Promise((resolve) => setTimeout(resolve, 1500));
          let job = null;
          if (dlStreamOpen()) {
            job = dlFind(jobId);        // the stream keeps it current
            if (!job) return;
          } else {
            let res = null;
            try {
              res = await api(`/api/gateway/models/download/${encodeURIComponent(jobId)}`);
            } catch (err) {
              // 404 after a Gateway restart: jobs are in-process. The weights
              // may well have landed, so re-probe rather than report a failure
              // we cannot substantiate.
              await refreshAvailability();
              return;
            }
            job = (res && res.job) || null;
            if (!job) return;
            const ended = [];
            dlApply(job, ended);
            ended.forEach(dlFinished);
            dlRender();
          }
          if (!dlActive(job)) { dlFinished(job); return; }
        }
      } finally {
        dlFeed.polling.delete(jobId);
      }
    }
    // CANCEL IS TWO STEPS. A download card re-renders every
    // <= 0.5 s and its "Cancel download" button sits where "Download" was
    // and right under the file list, so one stray or repeated click stopped
    // a download its owner never meant to stop. The first click only ASKS
    // ("Stop this download?" with "Keep downloading" in the very spot the
    // Cancel button was); only "Stop download", clicked at least 0.4 s later,
    // posts the cancel. The question goes away by itself after 8 s.
    const DL_CONFIRM_MIN_MS = 400;
    const DL_CONFIRM_TTL_MS = 8000;
    function dlConfirming(jobId) {
      const at = dlFeed.confirm.get(jobId);
      if (at === undefined) return false;
      if (Date.now() - at > DL_CONFIRM_TTL_MS) { dlFeed.confirm.delete(jobId); return false; }
      return true;
    }
    // The cancel control for one job (or a `grp_…` parent): the button, the
    // question, or the disabled "Cancelling..." -- the same markup in the
    // guide's tiles, the "Download all" card and the catalog cards. `attrs`
    // adds the host's own dispatch attributes (the catalog's data-mc-action).
    function dlCancelMarkup(jobId, label, opts) {
      const o = opts || {};
      const attrs = o.attrs || "";
      const cls = o.cls || "is-ghost";
      const id = esc(jobId);
      if (dlFeed.cancelling.has(jobId)) return `<button type="button" class="ui-btn ${cls} ui-dl-cancel" data-dl-cancel="${id}"${attrs} disabled>Cancelling...</button>`;
      if (dlConfirming(jobId)) {
        return `<span class="ui-dl-confirm" role="group" aria-label="Stop this download?">`
          + `<button type="button" class="ui-btn ${cls} ui-dl-cancel" data-dl-cancel="${id}" data-dl-step="keep"${attrs}>Keep downloading</button>`
          + `<span class="ui-dl-confirm__q">Stop this download?</span>`
          + `<button type="button" class="ui-btn is-danger ui-dl-cancel" data-dl-cancel="${id}" data-dl-step="confirm"${attrs}>Stop download</button>`
          + `</span>`;
      }
      return `<button type="button" class="ui-btn ${cls} ui-dl-cancel" data-dl-cancel="${id}"${attrs}>${esc(label || "Cancel download")}</button>`;
    }
    async function dlCancel(jobId, button, step) {
      if (!jobId) return;
      if (step === "keep") { dlFeed.confirm.delete(jobId); dlRender(); return; }
      if (step !== "confirm") {
        // First click: ask. Nothing is sent.
        dlFeed.confirm.set(jobId, Date.now());
        setTimeout(() => { if (dlFeed.confirm.has(jobId) && !dlConfirming(jobId)) dlRender(); }, DL_CONFIRM_TTL_MS + 50);
        dlRender();
        return;
      }
      const armed = dlFeed.confirm.get(jobId);
      if (armed === undefined || !dlConfirming(jobId)) { dlRender(); return; }  // the question expired
      if (Date.now() - armed < DL_CONFIRM_MIN_MS) return;  // a double click is not an answer
      dlFeed.confirm.delete(jobId);
      dlFeed.cancelling.add(jobId);
      if (button) { button.disabled = true; button.textContent = "Cancelling..."; }
      try {
        // slow: the cancel goes through the core host, one call per running
        // member of a `grp_…` group, on a host that is busy downloading; the
        // 60 s default would report a failure the gateway did not have.
        // `via: console` records that a person clicked it (the job's final
        // state then says who cancelled it and when).
        const res = await api(`/api/gateway/models/download/${encodeURIComponent(jobId)}/cancel`, { slow: true, method: "POST", body: JSON.stringify({ via: "console" }) });
        const ended = [];
        dlApply(res && res.job, ended);
        ended.forEach(dlFinished);
      } catch (err) {
        dlFeed.cancelling.delete(jobId);
        const msg = $("first-run-message");
        if (msg) { msg.textContent = `Could not cancel: ${String((err && err.message) || err)}`; msg.className = "message error"; }
      }
      dlRender();
    }
    const DL_STATE_PILLS = {
      queued: ["Waiting", "info tone-busy"], resolving: ["Preparing", "info tone-busy"], downloading: ["Downloading", "info tone-busy"],
      verifying: ["Checking files", "info tone-busy"], installing: ["Installing", "info tone-busy"], stalled: ["Stalled", "warn"],
      done: ["Ready", "ok"], failed: ["Failed", "err"], cancelled: ["Cancelled", "muted"], pending: ["Waiting", "muted"],
    };
    function dlStatePill(job) {
      const phase = uiJobPhase(job);
      if (dlFeed.cancelling.has(dlJobId(job)) && dlActive(job)) return uiPill("Cancelling", "warn tone-busy");
      const [label, tone] = DL_STATE_PILLS[phase] || [UI_PHASE_LABELS[phase] || phase || "Working", "info"];
      return uiPill(label, tone);
    }
    // The "Download all" parent: ONE card with the overall bar (bytes, speed,
    // ETA, N's own sentence), then one row per model with its own bar and
    // Cancel, and "Cancel all" for the parent (POST .../grp_.../cancel
    // cancels every running child server-side).
    function dlGroupMarkup(group) {
      const g = group || {};
      const id = dlJobId(g);
      const children = Array.isArray(g.children) ? g.children.filter((c) => c && typeof c === "object") : [];
      const active = dlActive(g);
      const cancelling = dlFeed.cancelling.has(id) && active;
      const rows = children.map((c) => {
        const cid = dlJobId(c);
        const live = dlFind(cid) || c;
        const provider = state.providerLabels.get(live.provider) || live.provider || "";
        const name = `${provider} ${live.artifact || ""}`.trim();
        const pct = uiJobPercent(live);
        const { done, total } = uiJobBytes(live);
        const size = uiNum(done) && uiNum(total) ? `${uiBytes(done)} of ${uiBytes(total)}` : (uiNum(done) && done > 0 ? uiBytes(done) : "");
        const phase = uiJobPhase(live);
        const stall = phase === "stalled" ? `<span class="ui-stall-inline">no data for ${esc(uiDuration(live.stalled_for_s) || "a while")}</span>` : "";
        const canCancel = dlActive(live);
        return `<li class="ui-dl-child" data-dl-child="${esc(cid)}" data-state="${esc(phase)}">`
          + `<div class="ui-dl-child__head"><span class="ui-ellip ui-dl-child__name" title="${esc(name)}">${esc(name)}</span>${dlStatePill(live)}</div>`
          + `<div class="ui-progress__bar${pct === null && dlActive(live) ? " is-indeterminate" : ""}" role="progressbar" aria-label="${esc(name)}" aria-valuemin="0" aria-valuemax="100"${pct === null ? "" : ` aria-valuenow="${pct.toFixed(0)}"`}><span style="width:${pct === null ? 0 : pct.toFixed(1)}%"></span></div>`
          + `<div class="ui-dl-child__meta"><span>${esc(size)}</span>${stall}${pct === null ? "" : `<span>${esc(pct.toFixed(pct < 10 ? 1 : 0))}%</span>`}`
          + (canCancel ? dlCancelMarkup(cid, "Cancel", { cls: "is-quiet" }) : "")
          + `</div>`
          + ((live.ended_reason || live.message) && !dlActive(live) && phase !== "done" ? `<div class="ui-progress__msg">${esc(live.ended_reason || live.message)}</div>` : "")
          + `</li>`;
      }).join("");
      const doneCount = children.filter((c) => uiJobPhase(dlFind(dlJobId(c)) || c) === "done").length;
      const head = uiProgressMarkup(Object.assign({}, g, { files: [] }), "All models");
      const phase = uiJobPhase(g);
      const title = { done: "The recommended models are ready", failed: "Some recommended models did not download", cancelled: "Download all was cancelled" }[phase] || "Downloading the recommended models";
      const errorBox = g.error && !active ? uiDetails(`err:${id}`, "Show details", `<pre class="ui-log">${esc(g.error)}</pre>`) : "";
      return `<article class="ui-card ui-dl-group${active ? " is-busy" : (g.state === "failed" ? " is-attention" : "")}" data-dl-group="${esc(id)}">`
        + `<div class="ui-card__head"><span class="ui-mark" aria-hidden="true">&#8595;</span><div class="ui-card__titles"><div class="ui-card__title">${esc(title)}</div>`
        + `<span class="ui-card__status">${cancelling ? uiPill("Cancelling", "warn tone-busy") : dlStatePill(g)}</span></div></div>`
        + head
        + (/\bready\b/.test(String(g.message || "")) ? "" : `<div class="ui-sub ui-dl-count">${esc(`${doneCount} of ${children.length} ready`)}</div>`)
        + (rows ? `<ul class="ui-dl-children">${rows}</ul>` : "")
        + errorBox
        + (active ? `<div class="ui-card__actions">${dlCancelMarkup(id, "Cancel all")}</div>` : "")
        + `</article>`;
    }
    // ---- Toast + ellipsis copy ----
    function uiToast(text) {
      let el = $("ui-toast");
      if (!el && typeof document.createElement === "function" && document.body && typeof document.body.append === "function") {
        el = document.createElement("div");
        el.id = "ui-toast";
        el.setAttribute("role", "status");
        document.body.append(el);
      }
      if (!el) return;
      el.textContent = text;
      el.classList.add("is-on");
      clearTimeout(uiToast.timer);
      uiToast.timer = setTimeout(() => el.classList.remove("is-on"), 1600);
    }
    // Over plain http (LAN / Tailscale) the Clipboard API is withheld: fall back
    // to a hidden textarea + execCommand("copy") before giving up (DESIGN §11).
    function uiExecCopy(text) {
      try {
        const el = document.createElement("textarea");
        el.value = text;
        el.setAttribute("readonly", "");
        el.style.position = "fixed"; el.style.top = "0"; el.style.left = "-9999px"; el.style.opacity = "0";
        document.body.appendChild(el);
        let ok = false;
        try { el.select(); el.setSelectionRange(0, text.length); ok = document.execCommand("copy") === true; }
        finally { document.body.removeChild(el); }
        return ok;
      } catch { return false; }
    }
    function uiCopy(text) {
      const fallback = () => uiToast(uiExecCopy(text) ? "Copied" : "Copy failed — select and copy");
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(() => uiToast("Copied"), fallback);
          return;
        }
      } catch { /* fall through */ }
      fallback();
    }
    const UI_ELLIP_SELECTOR = "td code, .ui-ellip, .acc-root td code, .acc-root td > span.acc-sub:only-child";
    const UI_NO_STACK = ".entity-matrix, .af-matrix, [data-ui-no-stack]";
    function uiMarkTruncation(root) {
      if (!root || typeof root.querySelectorAll !== "function") return;
      root.querySelectorAll(UI_ELLIP_SELECTOR).forEach((el) => {
        const full = String(el.textContent || "").trim();
        if (!full) return;
        const cut = el.scrollWidth > el.clientWidth + 1;
        el.classList.toggle("is-truncated", cut);
        if (cut) { if (!el.title) { el.title = full; el.dataset.uiTitle = "1"; } }
        else if (el.dataset.uiTitle === "1") { el.removeAttribute("title"); delete el.dataset.uiTitle; }
      });
    }
    // A single long token in a cell (an id, a model name, a path, a URL) is
    // ellipsized with its full value on hover -- never broken at hyphens or
    // characters (ADR-0026). Prose (anything with spaces) wraps normally.
    const UI_TOKEN_SKIP = /(^|\s)(ui-ellip|badge|state-pill|pill|acc-badge|acc-chip|ui-pill|chip)(\s|$)/;
    function uiEllipTokens(root) {
      const cells = root.tagName === "TD" ? [root] : Array.from(root.querySelectorAll("td"));
      cells.forEach((td) => {
        if (td.closest(UI_NO_STACK)) return;
        const targets = td.childElementCount === 0 ? [td] : Array.from(td.children).filter((c) => c.childElementCount === 0 && (c.tagName === "DIV" || c.tagName === "SPAN"));
        for (const el of targets) {
          if (UI_TOKEN_SKIP.test(String(el.className || ""))) continue;
          const text = String(el.textContent || "").trim();
          if (text.length < 8 || /\s/.test(text) || !/[\/\-_.:]/.test(text)) continue;
          if (el === td) td.innerHTML = `<span class="ui-ellip">${esc(text)}</span>`;
          else el.classList.add("ui-ellip");
        }
      });
    }
    // ---- Responsive tables ----
    function uiLabelTable(table) {
      const head = table.tHead && table.tHead.rows && table.tHead.rows[0];
      if (!head) return;
      const labels = [];
      for (const th of Array.from(head.cells)) {
        const text = String(th.textContent || "").trim();
        const span = Math.max(1, Number(th.colSpan) || 1);
        for (let i = 0; i < span; i++) labels.push(text);
      }
      for (const body of Array.from(table.tBodies || [])) {
        for (const tr of Array.from(body.rows)) {
          let col = 0;
          for (const td of Array.from(tr.cells)) {
            const label = labels[col] || "";
            if (td.dataset.label !== label) td.dataset.label = label;
            const role = /^(actions?)?$/i.test(label) && col === labels.length - 1 ? "actions" : "";
            if (role) td.dataset.uiRole = role; else if (td.dataset.uiRole) delete td.dataset.uiRole;
            col += Math.max(1, Number(td.colSpan) || 1);
          }
        }
      }
    }
    function uiFitTable(table) {
      const box = table.parentElement;
      if (!box || !box.clientWidth) return;  // hidden tab: measured when shown
      const avail = box.clientWidth;
      if (table.classList.contains("ui-stacked")) {
        // RE-MEASURE, never trust the width recorded when it stacked: that
        // width can be a transient one (a row rendered before its data, a
        // long message since gone), and a table judged against it stayed as
        // cards after the viewport grew back. Unstacking and measuring in the
        // same task paints nothing in between.
        table.classList.remove("ui-stacked");
        if (table.scrollWidth > box.clientWidth + 1) {
          table.dataset.uiNatural = String(table.scrollWidth);
          table.classList.add("ui-stacked");
        }
      } else if (table.scrollWidth > avail + 1) {
        table.dataset.uiNatural = String(table.scrollWidth);
        table.classList.add("ui-stacked");
      }
    }
    const uiTables = { resize: null, seen: new WeakSet(), scheduled: false };
    function uiEnhance() {
      uiTables.scheduled = false;
      if (typeof document.querySelectorAll !== "function") return;
      uiEllipTokens(document);
      document.querySelectorAll("table").forEach((table) => {
        if (table.closest && table.closest(UI_NO_STACK)) return;
        uiLabelTable(table);
        if (!uiTables.seen.has(table)) {
          uiTables.seen.add(table);
          if (uiTables.resize && table.parentElement) uiTables.resize.observe(table.parentElement);
        }
        uiFitTable(table);
      });
      uiMarkTruncation(document);
    }
    function uiScheduleEnhance() {
      if (uiTables.scheduled) return;
      uiTables.scheduled = true;
      (typeof requestAnimationFrame === "function" ? requestAnimationFrame : (fn) => setTimeout(fn, 16))(uiEnhance);
    }
    function uiInitLayout() {
      if (typeof MutationObserver !== "function" || typeof document.querySelectorAll !== "function") return;
      if (typeof ResizeObserver === "function") uiTables.resize = new ResizeObserver(() => uiScheduleEnhance());
      // Token cells are ellipsized in the observer itself (a microtask, before
      // the next paint), so a re-rendered row never shows one hyphen-wrapped
      // frame; the measuring pass (stacking) follows on the next frame.
      new MutationObserver((records) => {
        const seen = new Set();
        for (const r of records) {
          const t = r.target && r.target.nodeType === 1 ? r.target : (r.target && r.target.parentElement);
          const host = t && (t.tagName === "TD" ? t : (t.closest ? t.closest("td") : null)) || t;
          if (host && !seen.has(host) && typeof host.querySelectorAll === "function") { seen.add(host); uiEllipTokens(host); }
        }
        uiScheduleEnhance();
      }).observe(document.body, { childList: true, subtree: true, characterData: true });
      if (typeof window !== "undefined" && window.addEventListener) window.addEventListener("resize", uiScheduleEnhance);
      document.addEventListener("click", (event) => {
        const el = event.target && event.target.closest ? event.target.closest(".is-truncated") : null;
        if (!el) return;
        if (event.target.closest("button, a, input, select, textarea, [data-acc-action]")) return;
        uiCopy(String(el.getAttribute("title") || el.textContent || "").trim());
      });
      uiScheduleEnhance();
    }

    // ---- Local engines as cards (wizard step + the Providers tab's Local providers) ----
    // Contract gateway_engines_v2 (routes/engines.py, docs/engines.md):
    // GET /engines?probe=1 -> {schema, engines:[row], install_allowed, ...};
    // row.actions [{id: install|open_page|recheck|start|stop|docs, label,
    // enabled, reason, method, path, url}], row.active_job; jobs
    // (engine_install_job_v1) on /engines/jobs/{id}, with
    // /continue {approve_admin|install_tools|recheck} and /cancel. The
    // job's `message` is already one plain sentence; `details` is the log.
    // An engine's (or cloud provider's) mark: the brand's official logo from the kit (islands
    // `brandMarks`, ui-kit 0.9.9: brand_icons.tsx inlines each mark with its source, licence and
    // date; a brand whose terms forbid its logo keeps a readable text badge there). A bundle without
    // brandMarks is a vendoring defect: logged once, and the card shows the name's initials.
    let uiBrandMarksMissingLogged = false;
    function uiKitBrandMarks() {
      try {
        const w = typeof window !== "undefined" ? window : null;
        const lib = w && w.AfConsoleIslands;
        return lib && lib.brandMarks && typeof lib.brandMarks.html === "function" ? lib.brandMarks : null;
      } catch { return null; }
    }
    function uiBrandMark(id, name, size) {
      const marks = uiKitBrandMarks();
      if (marks) return marks.html(String(id || ""), String(name || id || ""), size);
      if (!uiBrandMarksMissingLogged) {
        uiBrandMarksMissingLogged = true;
        console.error("AbstractGateway console: the abstractuic islands bundle has no brandMarks (ui-kit 0.9.9+ required); engine cards show initials instead of logos.");
      }
      return `<span class="ui-mark" aria-hidden="true">${esc(String(name || id || "?").slice(0, 2))}</span>`;
    }
    const ENGINE_DOWNLOAD_LINKS = [
      { id: "ollama", name: "Ollama", url: "https://ollama.com/download" },
      { id: "lmstudio", name: "LM Studio", url: "https://lmstudio.ai/download" },
    ];
    const ENGINE_WAITING = ["needs_admin", "needs_tools"];
    const engineStore = { data: null, error: "", loading: false, jobs: new Map(), confirm: "", views: new Map(), polling: false, message: "", busy: new Set(), pending: new Map(), notices: new Map(), plans: new Map(), extras: new Map() };
    // A view may add to every card (the Providers tab: the provider's connection
    // and an always-present "Browse models"): `extras.get(viewKey)(engine)` ->
    // {body, actions, browse}. The engine card itself is never forked.
    // Where an app engine (Ollama, LM Studio on macOS) goes: the row is
    // planned with `location: auto`, so the console asks the gateway for the
    // two real plans (POST /engines/{id}/install {dry_run: true, location:
    // user|system}; a dry run runs nothing and needs no install permission)
    // and offers them truthfully: "Install" = just for you (~/Applications,
    // never a password), "Install for all users" = /Applications, marked
    // "(administrator)" only when that plan says `needs_admin`.
    async function engineLoadPlans(id) {
      const cur = engineStore.plans.get(id);
      if (cur && (cur.loading || cur.user)) return;
      engineStore.plans.set(id, { loading: true });
      engineRender();
      const one = (location) => api(`/api/gateway/engines/${encodeURIComponent(id)}/install`, { slow: true, method: "POST", body: JSON.stringify({ dry_run: true, location }) });
      try {
        const [user, system] = await Promise.all([one("user"), one("system")]);
        if (!user || !user.plan || !system || !system.plan) throw new Error("the dry run returned no `plan`");
        engineStore.plans.set(id, { user: user.plan, system: system.plan });
      } catch (err) {
        engineStore.plans.set(id, { error: String((err && err.message) || err), data: err && err.data });
      }
      engineRender();
    }
    function engineLocationChoice(e) {
      const p = engineStore.plans.get(e.id);
      if (!p || p.loading) return `<p class="ui-card__note" role="status">${loadingMarkup(`Checking where ${e.name || e.id} can go on this computer…`)}</p>`;
      if (p.error) return `<div class="ui-alert tone-warn"><strong>Could not check the install locations.</strong><span>${esc(p.error)}</span>`
        + `<span>Install still works: the gateway picks /Applications when the account it runs as can write it, else that account's own Applications folder.</span></div>`;
      const sys = p.system || {};
      const user = p.user || {};
      return `<ul class="ui-choice-list">`
        + `<li><b>Install</b> puts it in the Applications folder of the account the gateway runs as: no password needed, and the gateway serves it to every user.<code class="ui-advanced ui-ellip is-block" title="${esc(user.target || "")}">${esc(user.target || "")}</code></li>`
        + `<li><b>${esc(sys.needs_admin ? "Install for all users (administrator)" : "Install for all users")}</b> puts it in /Applications for every account on this computer.`
        + (sys.needs_admin ? ` ${esc(sys.admin_reason || "The account the gateway runs as cannot write there, so an administrator password is asked first.")}` : "")
        + `<code class="ui-advanced ui-ellip is-block" title="${esc(sys.target || "")}">${esc(sys.target || "")}</code></li></ul>`;
    }
    function engineLocationButtons(e) {
      const p = engineStore.plans.get(e.id);
      if (!p || p.loading) return engineBtn("install-go", e, "Install", true, ' data-location="user" disabled');
      if (p.error) return engineBtn("install-go", e, "Install", true, ' data-location="auto"');
      const sys = p.system || {};
      return engineBtn("install-go", e, "Install", true, ' data-location="user"')
        + engineBtn("install-go", e, sys.needs_admin ? "Install for all users (administrator)" : "Install for all users", false, ' data-location="system"');
    }
    function engineNoticeMarkup(e) {
      const n = engineStore.notices.get(e.id);
      if (!n) return "";
      return `<div class="ui-alert tone-${esc(n.tone || "info")}"${n.tone === "err" ? ' role="alert"' : ' role="status"'}><strong>${esc(n.text)}</strong>${n.hint ? `<span>${esc(n.hint)}</span>` : ""}</div>`
        + (n.details ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(n.details)}</pre></details>` : "");
    }
    // The full reason behind a failed call: the gateway's own words, then
    // the whole response body (never a tail) for "Show details".
    function uiErrorDetails(err) {
      const data = err && err.data;
      if (!data || typeof data !== "object") return "";
      const d = data.detail && typeof data.detail === "object" ? data.detail : data;
      const parts = [];
      for (const k of ["details", "hint", "fix", "log", "log_tail"]) {
        const v = d[k];
        if (typeof v === "string" && v.trim()) parts.push(v.trim());
        else if (Array.isArray(v) && v.length) parts.push(v.join("\n"));
      }
      parts.push(JSON.stringify(data, null, 2));
      return parts.join("\n\n");
    }
    function engineById(id) { return ((engineStore.data && engineStore.data.engines) || []).find((e) => e && e.id === id) || null; }
    function engineJobActive(job) { return !!job && ["queued", "downloading", "installing", "needs_admin", "needs_tools"].includes(String(job.state || "")); }
    function engineJobOf(e) {
      const tracked = engineStore.jobs.get(e.id);
      return tracked || e.active_job || null;
    }
    function engineAction_(e, id) { return (Array.isArray(e.actions) ? e.actions : []).find((a) => a && a.id === id) || null; }
    function engineState(e, job) {
      if (job && job.state === "needs_admin") return { key: "waiting", pill: uiPill("Needs your approval", "warn") };
      // Apple's command-line tools only on a Mac; anywhere else the job names its own prerequisite.
      if (job && job.state === "needs_tools") return { key: "waiting", pill: uiPill((job.tools_prompt && job.tools_prompt.action && job.tools_prompt.action.kind === "xcode_select_install") ? "Needs Apple tools" : "Needs a prerequisite", "warn") };
      if (engineJobActive(job)) return { key: "installing", pill: uiPill("Installing", "info tone-busy") };
      if (e.supported === false) return { key: "unsupported", pill: uiPill("Not for this computer", "muted") };
      if (e.installed !== true) return { key: "absent", pill: uiPill("Not installed", "muted") };
      if (e.running === null || e.running === undefined) return { key: "ready", pill: uiPill("Ready", "ok") };
      if (e.running === true && e.reachable !== false) return { key: "running", pill: uiPill("Running", "ok") };
      if (e.running === true) return { key: "starting", pill: uiPill("Not answering", "warn") };
      return { key: "stopped", pill: uiPill("Installed, stopped", "warn") };
    }
    function engineBtn(action, e, text, primary, extra) {
      const busy = engineStore.busy.has(e.id);
      // The clicked button names what is happening ("Starting...") until the
      // gateway answers; the others wait disabled.
      const p = busy ? engineStore.pending.get(e.id) : null;
      const mine = p && p.action === action && (!p.location || String(extra || "").includes(`data-location="${p.location}"`));
      // Callers append a bare " disabled" last (never inside a quoted value).
      const off = / disabled$/.test(String(extra || ""));
      const attrs = String(extra || "").replace(/ disabled$/, "");
      return `<button type="button" class="ui-btn ${primary ? "is-primary" : "is-ghost"}" data-engine-action="${esc(action)}" data-engine="${esc(e.id)}"${attrs}${busy || off ? " disabled" : ""}${mine ? ' aria-busy="true"' : ""}>${esc(mine ? p.label : text)}</button>`;
    }
    function engineCardMarkup(e, extra) {
      const more = (typeof extra === "function" && extra(e)) || {};
      const job = engineJobOf(e);
      const view = engineState(e, job);
      const install = (e.install && typeof e.install === "object") ? e.install : {};
      const admin = !!(state.principal && state.principal.admin);
      const act = (id) => engineAction_(e, id);
      const facts = [];
      if (e.version) facts.push(`<li>Version <b>${esc(e.version)}</b></li>`);
      if (uiNum(e.models_count)) facts.push(`<li><b>${esc(e.models_count)}</b> model${e.models_count === 1 ? "" : "s"}</li>`);
      if (e.base_url) facts.push(`<li class="ui-advanced">Address <code class="ui-ellip" title="${esc(e.base_url)}">${esc(e.base_url)}</code></li>`);
      if (e.install_location) facts.push(`<li class="ui-advanced">Location <code class="ui-ellip" title="${esc(e.install_location)}">${esc(e.install_location)}</code></li>`);
      let body = "";
      let actions = "";
      const failed = job && ["failed", "cancelled"].includes(String(job.state || "")) && e.installed !== true;
      if (job && job.state === "needs_admin") {
        const p = job.admin_prompt || {};
        body += `<div class="ui-alert tone-warn" role="alert"><strong>${esc(job.message || p.reason || "This step needs an administrator.")}</strong>`
          + (p.command ? `<span>It will run, as administrator:</span><code class="ui-ellip is-block" title="${esc(p.command)}">${esc(p.command)}</code>` : "")
          + (p.where ? `<span>${esc(p.where)}</span>` : "") + `</div>`;
        if (admin && (job.continue_actions || []).includes("approve_admin")) actions += engineBtn("continue:approve_admin", e, p.button || "Continue with administrator password", true);
        if (admin && (job.continue_actions || []).includes("recheck")) actions += engineBtn("continue:recheck", e, "Re-check", false);
      } else if (job && job.state === "needs_tools") {
        const p = job.tools_prompt || {};
        const a = p.action || {};
        body += `<div class="ui-alert tone-warn" role="alert"><strong>${esc(job.message || p.reason || "This install needs extra tools.")}</strong>`
          + (p.started ? `<span>Apple's installer is open on this computer's screen; this continues by itself when it finishes.</span>` : "") + `</div>`;
        if (admin && (job.continue_actions || []).includes("install_tools") && a.available !== false) actions += engineBtn("continue:install_tools", e, a.button || "Install tools", true);
        if (admin && (job.continue_actions || []).includes("recheck")) actions += engineBtn("continue:recheck", e, "Re-check", false);
      } else if (view.key === "installing") {
        body += uiProgressMarkup(job, `Installing ${e.name || e.id}`);
      } else if (view.key === "unsupported") {
        body += `<p class="ui-card__note">${esc(e.support_reason || "This engine does not run on this computer.")}</p>`;
      } else if (engineStore.confirm === e.id) {
        const steps = Array.isArray(install.steps) ? install.steps : [];
        body += `<div class="ui-confirm"><p>Install ${esc(e.name || e.id)} on <strong>${esc(CORE_CONSOLE.hostName || "this computer")}</strong>?</p>`
          + (install.notes && install.method !== "app" ? `<p class="ui-card__note">${esc(install.notes)}</p>` : "")
          + (steps.length && install.method !== "app" ? `<p class="ui-card__note">${steps.map((x) => esc(x)).join(" · ")}</p>` : "")
          + (install.needs_admin && install.method !== "app" ? `<p class="ui-card__note">${esc(install.admin_reason || "One step needs an administrator password; you will be asked first.")}</p>` : "")
          + (install.method === "app" ? engineLocationChoice(e) : "")
          + (Array.isArray(install.command_preview) && install.command_preview.length && install.method !== "app" ? `<div class="ui-advanced"><pre class="ui-log">${esc(install.command_preview.join("\n"))}</pre></div>` : "")
          + `<div class="ui-card__actions">${install.method === "app" ? engineLocationButtons(e) : engineBtn("install-go", e, install.needs_admin ? "Install (administrator)" : "Install now", true, ' data-location="auto"')}${engineBtn("install-cancel", e, "Not now", false)}</div></div>`;
      } else {
        if (failed) {
          const msg = (job.error && job.error.message) || job.message || "The install did not finish.";
          body += `<div class="ui-alert tone-err" role="alert"><strong>${esc(msg)}</strong></div>`;
        }
        // A failed UPDATE leaves the installed engine as it was (OVH 8080, 2026-10-29): the card
        // stays Ready and says why the update did not happen, in the job's one sentence.
        if (job && job.state === "failed" && e.installed === true) {
          const msg = (job.error && job.error.message) || job.message || "The update did not finish; the installed version is unchanged.";
          body += `<div class="ui-alert tone-warn" role="status" data-engine-update-failed><strong>${esc(msg)}</strong></div>`;
        }
        // Install / Start / Stop are an admin's actions: a non-admin's card does
        // not render them (UX rule: unavailable actions are not shown); Browse
        // models and Learn more stay.
        const inst = admin ? act("install") : null;
        if (inst) {
          const title = inst.enabled ? `Install ${e.name || e.id} on this computer` : (inst.reason || "Installing is not available right now");
          actions += engineBtn("install", e, failed ? "Try again" : (install.needs_admin ? "Install (administrator)" : "Install"), true, ` title="${esc(title)}"${inst.enabled ? "" : " disabled"}`);
          if (!inst.enabled && inst.reason) body += `<p class="ui-card__note">${esc(inst.reason)}</p>`;
        }
        const start = admin ? act("start") : null;
        if (start && view.key !== "running") actions += engineBtn("start", e, start.label || "Start", !inst, ` title="${esc(start.reason || `Start ${e.name || e.id}`)}"${start.enabled ? "" : " disabled"}`);
        if (((view.key === "running" || view.key === "ready" || view.key === "starting") && e.installed) || more.browse) actions += engineBtn("models", Object.assign({}, e, { id: e.provider || e.id }), "Browse models", false);
        const stop = admin ? act("stop") : null;
        if (stop) actions += engineBtn("stop", e, stop.label || "Stop", false, ` title="${esc(stop.reason || `Stop ${e.name || e.id}`)}"${stop.enabled ? "" : " disabled"}`);
        const page = act("open_page");
        if (page && page.url && (!inst || !inst.enabled)) actions += `<a class="ui-btn is-ghost" href="${esc(page.url)}" target="_blank" rel="noopener noreferrer">Download page</a>`;
        if (page && act("recheck") && (!inst || !inst.enabled)) actions += engineBtn("refresh", e, "I installed it, check again", false);
        if (view.key === "stopped" && !start) body += `<p class="ui-card__note">Installed but not running. Start it from its app.</p>`;
        if (view.key === "ready") body += `<p class="ui-card__note">Built in: models run inside the gateway when a workflow needs them.</p>`;
      }
      if (job && job.can_cancel && engineJobActive(job) && admin) actions += engineBtn("cancel", e, "Cancel", false);
      const log = job ? String(job.details || (Array.isArray(job.log_tail) ? job.log_tail.join("\n") : "") || "") : "";
      const details = log ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(log)}</pre></details>` : "";
      const docs = act("docs");
      const learn = docs && docs.url ? `<span class="ui-spacer"></span><a class="ui-link" href="${esc(docs.url)}" target="_blank" rel="noopener noreferrer">Learn more</a>` : "";
      const tone = view.key === "installing" ? " is-busy" : (failed || view.key === "waiting" ? " is-attention" : "");
      return `<article class="ui-card engine-card${tone}" data-engine-card="${esc(e.id)}">`
        + `<div class="ui-card__head">${uiBrandMark(e.id, e.name)}`
        + `<div class="ui-card__titles"><div class="ui-card__title">${esc(e.name || e.id)}</div>`
        + `<span class="ui-card__status">${view.pill}</span></div></div>`
        + `<div class="ui-card__blurb">${esc(e.description || "")}</div>`
        // Mission GG: the same five rows as the app cards (head, blurb, body,
        // action row, technical) so `.is-aligned` puts every action row of a
        // grid row at the same level, even a "Learn more"-only one.
        + `<div class="ui-card__body">${facts.length ? `<ul class="ui-facts">${facts.join("")}</ul>` : ""}${engineNoticeMarkup(e)}${body}${details}${more.body || ""}</div>`
        + `<div class="ui-card__actions">${actions}${more.actions || ""}${learn}</div>`
        + `<div class="ui-card__tech"></div>`
        + `</article>`;
    }
    // ---- Who installs engines (operator ruling 2026-10-29): engines are installed ONCE per
    // computer by the gateway's administrator and shared by every user; there is no switch here.
    // An account that is not an admin reads one sentence; an admin sees the install actions.
    function engineInstallSettingMarkup() {
      const admin = !!(state.principal && state.principal.admin);
      if (admin) return "";
      return `<div class="ui-alert tone-info" data-engine-install-note><span>An administrator installs engines for this computer.</span></div>`;
    }
    function engineViewMarkup(key) {
      const extra = engineStore.extras.get(key);
      if (engineStore.error && !engineStore.data) {
        // The gateway could not report its engines: say so plainly, and still
        // offer the two desktop engines' own downloads (never a dead end).
        const upgrade = CORE_CONSOLE.available ? "" : ` ${coreConsoleUnavailableText()}`;
        // A view's extras (the Providers tab: the server connection) still apply.
        const links = ENGINE_DOWNLOAD_LINKS.map((d) => { const more = (typeof extra === "function" && extra({ id: d.id, name: d.name })) || {}; return `<article class="ui-card"><div class="ui-card__head">${uiBrandMark(d.id, d.name)}`
          + `<div class="ui-card__titles"><div class="ui-card__title">${esc(d.name)}</div></div></div>`
          + (more.body ? `<div class="ui-card__body">${more.body}</div>` : "")
          + `<div class="ui-card__actions"><a class="ui-btn is-ghost" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">Download ${esc(d.name)}</a>${more.actions || ""}</div></article>`; }).join("");
        return `<div class="ui-alert tone-warn" role="alert"><strong>This gateway cannot list its engines right now.</strong><span>${esc(engineStore.error)}${esc(upgrade)}</span></div>`
          + `<div class="ui-card-grid">${links}</div>`;
      }
      if (!engineStore.data) return uiLoading("Looking at this computer's engines…");
      const engines = (engineStore.data.engines || []).filter(Boolean);
      const rank = (e) => (e.supported === false ? 3 : e.installed === true ? 0 : 1);
      const ordered = engines.slice().sort((a, b) => rank(a) - rank(b));
      const installed = engines.filter((e) => e.installed === true).length;
      const running = engines.filter((e) => e.running === true).length;
      const when = engineStore.data.generated_at ? new Date(engineStore.data.generated_at).toLocaleTimeString() : "";
      const policy = engineInstallSettingMarkup();
      const summary = `<div class="ui-toolbar"><span>${installed} of ${engines.length} installed${running ? `, ${running} running` : ""}${when ? ` · checked ${esc(when)}` : ""}</span>`
        + `<button type="button" class="ui-btn is-quiet" data-engine-action="refresh">${engineStore.loading ? "Checking..." : "Check again"}</button>`
        + `<span class="ui-advanced ui-sub">CLI: <code>abstractgateway engines status --probe</code></span></div>`;
      const msg = engineStore.message ? `<div class="ui-alert tone-err" role="alert">${esc(engineStore.message)}</div>` : "";
      return summary + policy + msg + (ordered.length ? `<div class="ui-card-grid is-aligned">${ordered.map((e) => engineCardMarkup(e, extra)).join("")}</div>` : `<div class="ui-empty">No engines reported by this gateway.</div>`);
    }
    function engineRender() {
      for (const [key, el] of engineStore.views.entries()) {
        if (el) el.innerHTML = engineViewMarkup(key);
      }
    }
    async function engineRefresh() {
      engineStore.loading = true;
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!engineStore.data) engineStore.error = "";
      engineRender();
      try {
        const data = await api("/api/gateway/engines?probe=1", { slow: true });
        if (!data || data.schema !== "gateway_engines_v2") throw new Error(`unexpected engines payload (schema ${String((data && data.schema) || "none")}, expected gateway_engines_v2)`);
        engineStore.data = data;
        engineStore.error = "";
        for (const e of data.engines || []) if (e && e.active_job && !engineStore.jobs.has(e.id)) engineStore.jobs.set(e.id, e.active_job);
      } catch (err) {
        engineStore.error = String((err && err.message) || err);
      }
      engineStore.loading = false;
      engineRender();
      enginePoll();
    }
    async function engineRestoreJobs() {
      // The newest job per engine (a failure stays visible after a reload
      // until the engine is installed or retried).
      let res = null;
      try { res = await api("/api/gateway/engines/jobs"); } catch { return; }
      for (const job of (res && Array.isArray(res.jobs) ? res.jobs : [])) {
        if (!job || !job.engine || engineStore.jobs.has(job.engine)) continue;
        engineStore.jobs.set(job.engine, job);
      }
      engineRender();
      enginePoll();
    }
    async function enginePoll() {
      if (engineStore.polling) return;
      engineStore.polling = true;
      try {
        while (engineStore.views.size && Array.from(engineStore.jobs.values()).some(engineJobActive)) {
          const waiting = Array.from(engineStore.jobs.values()).every((j) => !engineJobActive(j) || ENGINE_WAITING.includes(j.state));
          await new Promise((resolve) => setTimeout(resolve, waiting ? 3000 : 1000));
          let finished = false;
          for (const [engine, job] of Array.from(engineStore.jobs.entries())) {
            if (!engineJobActive(job)) continue;
            try {
              const next = await api(`/api/gateway/engines/jobs/${encodeURIComponent(job.job_id)}`);
              const got = next && next.job_id ? next : ((next && next.job) || job);
              engineStore.jobs.set(engine, got);
              if (!engineJobActive(got)) {
                finished = true;
                const nm = (engineById(engine) || {}).name || engine;
                if (got.state === "done") engineStore.notices.set(engine, { tone: "ok", text: got.message || `${nm} is installed.` });
                if (got.state === "cancelled") engineStore.notices.set(engine, { tone: "info", text: got.message || `The ${nm} install was cancelled.` });
              }
            } catch (err) {
              if (err && err.status === 404) { engineStore.jobs.delete(engine); finished = true; }
            }
          }
          engineRender();
          if (finished) await engineRefresh();
        }
      } finally {
        engineStore.polling = false;
      }
    }
    // Every engine action shows its progress on the clicked button
    // (`pending`) and its result on the card (`notices`): a success sentence,
    // or the gateway's reason with the full response behind "Show details".
    async function enginePost(id, path, body, what, pending) {
      engineStore.busy.add(id);
      if (pending) engineStore.pending.set(id, pending);
      engineStore.notices.delete(id);
      engineStore.message = "";
      engineRender();
      let out = null;
      try {
        out = await api(path, { slow: true, method: "POST", body: JSON.stringify(body || {}) });
      } catch (err) {
        engineStore.notices.set(id, { tone: "err", text: `${what}: ${String((err && err.message) || err)}`, details: uiErrorDetails(err) });
      }
      engineStore.busy.delete(id);
      engineStore.pending.delete(id);
      return out;
    }
    const ENGINE_PENDING = {
      "install-go": "Starting the install...", start: "Starting...", stop: "Stopping...", cancel: "Cancelling...",
      "continue:approve_admin": "Waiting for the password...", "continue:install_tools": "Opening Apple's installer...", "continue:recheck": "Checking...",
    };
    async function engineAction(action, id, button) {
      if (action === "refresh") { engineStore.message = ""; engineStore.notices.clear(); await engineRefresh(); return; }
      // "Browse models": the catalog cards, filtered to this engine's builds.
      if (action === "models") { closeFirstRunWizard(); openCatalogTab(MC_ENGINE_PROVIDER[id] ? { provider: MC_ENGINE_PROVIDER[id] } : {}); return; }
      const e = engineById(id) || { id, name: id };
      if (action === "install") {
        engineStore.confirm = id;
        engineStore.message = "";
        engineStore.notices.delete(id);
        engineRender();
        if (e.install && e.install.method === "app") engineLoadPlans(id);
        return;
      }
      if (action === "install-cancel") { engineStore.confirm = ""; engineRender(); return; }
      const name = e.name || id;
      if (action === "install-go") {
        const location = (button && button.dataset && button.dataset.location) || "auto";
        const job = await enginePost(id, `/api/gateway/engines/${encodeURIComponent(id)}/install`, { dry_run: false, location }, `Could not start installing ${name}`, { action, location, label: ENGINE_PENDING[action] });
        engineStore.confirm = "";
        const tracked = job && job.job_id ? job : ((job && job.job) || null);
        if (tracked) engineStore.jobs.set(id, tracked);
        engineRender();
        enginePoll();
        return;
      }
      if (action === "start" || action === "stop") {
        const res = await enginePost(id, `/api/gateway/engines/${encodeURIComponent(id)}/${action}`, {}, `Could not ${action} ${name}`, { action, label: ENGINE_PENDING[action] });
        if (res) {
          const ok = action === "start" ? res.running !== false : res.running !== true;
          const text = action === "start"
            ? (ok ? `${name} is running.` : `${name} was started but is not answering yet.`)
            : (ok ? `${name} is stopped.` : `${name} is still running.`);
          engineStore.notices.set(id, { tone: ok ? "ok" : "warn", text, hint: res.message || "" });
        }
        await engineRefresh();
        return;
      }
      const job = engineStore.jobs.get(id);
      if (!job) return;
      if (action === "cancel") {
        const next = await enginePost(id, `/api/gateway/engines/jobs/${encodeURIComponent(job.job_id)}/cancel`, {}, "Could not cancel", { action, label: ENGINE_PENDING[action] });
        if (next && next.job_id) engineStore.jobs.set(id, next);
        engineRender();
        enginePoll();
        return;
      }
      if (action.startsWith("continue:")) {
        const next = await enginePost(id, `/api/gateway/engines/jobs/${encodeURIComponent(job.job_id)}/continue`, { action: action.slice("continue:".length) }, "Could not continue", { action, label: ENGINE_PENDING[action] || "Working..." });
        if (next && next.job_id) engineStore.jobs.set(id, next);
        engineRender();
        enginePoll();
      }
    }
    function mountEngineCards(key, el, opts) {
      if (!el) return;
      const fresh = !engineStore.views.has(key);
      engineStore.views.set(key, el);
      if (opts && typeof opts.extra === "function") engineStore.extras.set(key, opts.extra);
      el.onclick = (event) => {
        const b = event && event.target && event.target.closest ? event.target.closest("[data-engine-action]") : null;
        // A view's own controls inside the cards (the Providers tab's connection buttons).
        if (!b && opts && typeof opts.onClick === "function") { opts.onClick(event); return; }
        if (!b || b.disabled) return;
        engineAction(b.dataset.engineAction, b.dataset.engine || "", b);
      };
      engineRender();
      engineRefresh();
      if (fresh) engineRestoreJobs();
    }
    function unmountEngineCards(key) { engineStore.views.delete(key); }

    // ---- Browser apps as cards (wizard step + Apps tab) ----
    // Contract: GET /api/gateway/apps (apps_manager.overview), POST
    // /apps/{id}/install {} (installs, starts nothing: the browser app AND,
    // when row.install_parts has "tui", its terminal app, one job whose
    // `parts` are the two child rows), /launch, /stop, /update, /open
    // (one-time signed-in link), jobs on /apps/jobs/{id} (state queued|
    // running|succeeded|failed|cancelled, percent, indeterminate,
    // bytes_done/_total, message, steps, parts, error{reason,message,hint},
    // details, log_tail). A row of kind "desktop" (the Assistant)
    // has no address: `desktop` {location, launch_command, install_command,
    // launch_available, launch_blocked_reason}; Open = POST /apps/{id}/launch.
    // A card's words and picture (name, description, mark, illustration)
    // come from the gateway's app registry (overview `cards[]`, docs/apps.md
    // "Registering an app"): the console holds no per-app copy. A launcher's
    // badge says WHERE it opens: in the web browser (globe), as an app on
    // the gateway's computer (monitor), in a terminal (the `>_` glyph).
    const APP_LAUNCH_ICON = { browser: "globe", desktop: "monitor" };
    function appLaunchIcon(kind) {
      const icon = APP_LAUNCH_ICON[kind];
      if (!icon) return "";
      if (!ICONS[icon]) throw new Error(`AbstractGateway console: ICONS.${icon} is missing (the apps launcher badge)`);
      return `<span class="button-icon ui-app-launch__icon" data-app-launch-badge="${esc(kind)}" aria-hidden="true">${ICONS[icon]}</span>`;
    }
    // An app that holds nothing yet on this gateway opens where its first
    // thing is made. Keyed by app id; `when` reads the row's
    // content_summary (apps_manager.content_summary): a count of exactly 0,
    // never an unknown (null) one. `path` rides POST /open {path} and the
    // handover lands the browser there, signed in.
    const APP_FIRST_RUN = {
      entity: { when: (s) => !!s && s.entities_count === 0, label: "Create your first entity", path: "/#new", title: (name) => `Open ${name} on the form that creates your first entity, signed in` },
    };
    function appFirstRun(app) {
      const f = APP_FIRST_RUN[app && app.id];
      return f && f.when(app.content_summary || null) ? f : null;
    }
    const APP_STATUS = {
      not_installed: ["Not installed", "muted"], stopped: ["Stopped", "muted"], starting: ["Starting", "info tone-busy"],
      running: ["Running", "ok"], stopping: ["Stopping", "info tone-busy"], crashed: ["Stopped unexpectedly", "err"], crash_loop: ["Keeps crashing", "err"],
    };
    const appStore = { data: null, error: "", loading: false, checking: false, checkError: null, refreshing: null, refreshNext: null, views: new Map(), jobs: new Map(), polling: false, message: "", busy: new Set(), pending: new Map(), notices: new Map(), logs: new Map(), linkHandled: false };
    const APP_PENDING = { install: "Starting the install...", launch: "Starting...", stop: "Stopping...", update: "Starting the update...", cancel: "Cancelling...", open: "Opening...", "runtime-install": "Starting...", "tui-open": "Opening the terminal...", "tui-install": "Starting the install...", "tui-cancel": "Cancelling...", "desktop-open": "Opening..." };
    const APP_LOG_TAIL = 200;
    const APP_LOG_MAX = 5000;  // the route's own ceiling (routes/apps.py), said out loud in the panel
    function appNoticeMarkup(key) {
      const n = appStore.notices.get(key);
      if (!n) return "";
      return `<div class="ui-alert tone-${esc(n.tone || "info")}"${n.tone === "err" ? ' role="alert"' : ' role="status"'}><strong>${esc(n.text)}</strong>${n.hint ? `<span>${esc(n.hint)}</span>` : ""}${n.cmd ? appCmdLine(n.cmd) : ""}</div>`
        + (n.details ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(n.details)}</pre></details>` : "");
    }
    // ---- Terminal versions: interfaces[] on each app row ----
    // {kind: "web"|"tui", installed, version, install_available,
    // install_method: npm|release_binary|cargo, install_blocked_reason,
    // launch_available, launch_blocked_reason, launch_mode: terminal|copy,
    // command, install_command, signin_command, local_terminal, active_job}. Nothing here is
    // shown for an app whose row has no "tui" entry (browser-only apps).
    function appTuiOf(app) {
      return (Array.isArray(app && app.interfaces) ? app.interfaces : []).find((i) => i && i.kind === "tui") || null;
    }
    // One mono line, ellipsis + full value on hover, and Copy: a command is
    // never wrapped (ADR-0026), and never typed by hand.
    function appCmdLine(cmd, label) {
      return `<div class="ui-cmdline"><code class="ui-ellip" title="${esc(cmd)}">${esc(cmd)}</code>`
        + `<button type="button" class="ui-btn is-quiet" data-app-action="tui-copy" data-cmd="${esc(cmd)}" aria-label="${esc(label || `Copy: ${cmd}`)}">Copy</button></div>`;
    }
    // A card is illustration / icon + name + pill / its description / ONE
    // launcher row, pinned at the same level across the grid
    // (`.ui-card-grid.is-aligned`: six subgrid rows). The launcher row holds
    // the primary action for the state and, right next to it, the other
    // launchers (the terminal, a family's desktop app). Stop, Show log, Update, versions, commands,
    // the address and the log panel exist only with "Technical details" ON
    // (not rendered at all otherwise; uiSetAdvanced re-renders the cards).
    // Result boxes are transient (APP_NOTICE_MS) unless they report an error.
    const APP_NOTICE_MS = 6000;
    function appNotify(key, notice) {
      const n = Object.assign({}, notice, { at: Date.now() + Math.random() });
      appStore.notices.set(key, n);
      if (n.tone !== "err" && typeof setTimeout === "function") {
        setTimeout(() => {
          if (appStore.notices.get(key) !== n) return;
          appStore.notices.delete(key);
          appRender();
        }, APP_NOTICE_MS);
      }
    }
    function appTechSep(items) {
      return items.filter(Boolean).join(`<span class="ui-card__sep" aria-hidden="true">·</span>`);
    }
    // The terminal version in three parts: the action-row button, what the
    // card's body says (install progress, a failure), and the technical line.
    function appTuiParts(app, techOn) {
      const out = { button: "", body: "", tech: [], lines: "" };
      const t = appTuiOf(app);
      if (!t) return out;
      const admin = !!(state.principal && state.principal.admin);
      const key = `tui:${app.id}`;
      const job = appStore.jobs.get(key) || t.active_job || null;
      const busy = appStore.busy.has(key);
      const pend = busy ? appStore.pending.get(key) : null;
      const name = app.name || app.id;
      const glyph = `<span class="ui-btn__glyph" aria-hidden="true">&gt;_</span>`;
      const btn = (action, text, cls, title, withGlyph) => {
        const mine = pend && pend.action === action;
        return `<button type="button" class="ui-btn ${cls}" data-app-action="${esc(action)}" data-app="${esc(app.id)}" data-app-tui="${esc(app.id)}"${title ? ` data-af-tip="${esc(title)}"` : ""}${busy ? " disabled" : ""}${mine ? ' aria-busy="true"' : ""}>${withGlyph ? glyph : ""}${esc(mine ? pend.label : text)}</button>`;
      };
      if (appJobActive(job)) {
        out.body += uiProgressMarkup(appJobAsProgress(job), job.title || `Installing ${name} for the terminal`);
        if (admin) out.button = btn("tui-cancel", "Cancel terminal install", "is-quiet", `Stop installing ${name}'s terminal app`);
      } else if (t.installed && t.launch_available && app.installed) {
        // Mission LL: the plain view only ever OPENS the terminal app; the
        // card's one Install installs it together with the browser app.
        out.button = btn("tui-open", "Open in Terminal", "is-ghost", `The same ${name}, in a terminal window on this computer, signed in`, true);
      }
      // Typed in a terminal on this computer, the app signs in by itself
      // (the gateway's local terminal credential): said plainly, always.
      // An admin's card only (it names the admin account); the path, when it is not on PATH, as
      // every path on a card: one line, ellipsis, the whole value on hover.
      if (t.local_terminal) out.body += `<p class="ui-card__note" data-app-tui-local>${esc(t.local_terminal.sentence)}`
        + (t.local_terminal.path ? ` It is not on this computer's PATH; it is here:</p><code class="ui-ellip is-block" title="${esc(t.local_terminal.path)}">${esc(t.local_terminal.path)}</code>` : `</p>`);
      if (job && job.state === "failed" && !appJobActive(job)) {
        const err = (job.error && typeof job.error === "object") ? job.error : { message: String(job.error || job.message || "") };
        const tail = job.details || (Array.isArray(job.log_tail) ? job.log_tail.join("\n") : "");
        out.body += `<div class="ui-alert tone-err" role="alert"><strong>${esc(err.message || `${name}'s terminal app did not install.`)}</strong>${err.hint ? `<span>${esc(err.hint)}</span>` : ""}</div>`
          + (tail ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(tail)}</pre></details>` : "");
      }
      out.body += appNoticeMarkup(key);
      if (!techOn) return out;
      // Technical details: the terminal version's facts, its update, and the
      // exact commands (one line each, Copy) for every case the plain view
      // leaves out (the Rust toolchain, a browser on another computer).
      if (t.installed && t.version) out.tech.push(`<span>Terminal ${esc(t.version)}</span>`);
      if (t.installed && t.update_available && t.install_available && admin && !appJobActive(job)) out.tech.push(btn("tui-install", t.latest_version ? `Update terminal app to ${t.latest_version}` : "Update terminal app", "is-text", `Install the newest ${name} terminal app`));
      // The browser app is there but its terminal app is not (a failed or
      // older install): installing it alone is a technical action.
      if (!t.installed && t.install_available && app.installed && admin && !appJobActive(job)) out.tech.push(btn("tui-install", "Install terminal app", "is-text", `Install ${name}'s terminal app: a ready-made download from ${name}'s release, checked against its published checksums`));
      let lines = "";
      if (!t.installed && !t.install_available && t.install_method === "cargo") {
        lines += `<div class="ui-card__techrow is-stacked" data-app-tui-tech="toolchain"><span class="ui-card__techlabel" title="${esc(t.install_blocked_reason || "")}">Terminal version: needs the Rust toolchain</span>${appCmdLine(t.install_command, `Copy the install command for ${name}'s terminal app`)}</div>`;
      } else if (!t.installed && !t.install_available) {
        lines += `<div class="ui-card__techrow"><span class="ui-card__techlabel">Terminal version: ${esc(t.install_blocked_reason || "installing is not available right now")}</span></div>`;
      } else if (t.installed && !t.launch_available) {
        lines += `<div class="ui-card__techrow is-stacked" data-app-tui-tech="remote"><span class="ui-card__techlabel" title="${esc(t.launch_blocked_reason || "")}">Terminal version, on the other computer</span>${appCmdLine(t.command, `Copy the command that opens ${name} in a terminal`)}</div>`;
        if (t.signin_command) lines += `<div class="ui-card__techrow is-stacked"><span class="ui-card__techlabel">First time there, sign in once with your token, or with your account name and password (--account instead of --token)</span>${appCmdLine(t.signin_command, "Copy the sign-in command")}</div>`;
      } else if (t.installed && t.command) {
        lines += `<div class="ui-card__techrow is-stacked"><span class="ui-card__techlabel">Terminal</span>${appCmdLine(t.command)}</div>`;
      }
      out.lines = lines;
      return out;
    }
    // The console's own terminal app (crates.io only: never installable from
    // here), said once on the guide's Done step: one quiet line; the install
    // and open commands only with "Technical details" ON.
    let consoleTuiState = { el: null, ct: null };
    function consoleTuiMarkup(ct) {
      if (!ct || !ct.command) return "";
      const techOn = uiShowAdvanced();
      const state_ = ct.installed ? (ct.version ? `installed, ${ct.version}` : "installed") : "needs the Rust toolchain";
      const line = `<p class="ui-console-tui__line">This console also exists as a terminal app${techOn ? ` <span class="ui-sub">(${esc(state_)}; it asks for your admin token on its Connection screen)</span>` : ""}.</p>`;
      const cmds = techOn
        ? (ct.installed ? "" : appCmdLine(ct.install_command, "Copy the install command")) + appCmdLine(ct.command, "Copy the command that opens the terminal console")
        : "";
      return `<div class="ui-console-tui" role="group" data-console-tui aria-label="Terminal console">${line}${cmds}</div>`;
    }
    function consoleTuiRender() {
      const { el, ct } = consoleTuiState;
      if (el) el.innerHTML = consoleTuiMarkup(ct);
    }
    async function mountConsoleTuiNote(el) {
      if (!el) return;
      el.onclick = (event) => {
        const b = event && event.target && event.target.closest ? event.target.closest("[data-app-action='tui-copy']") : null;
        if (b) uiCopy(b.dataset.cmd || "");
      };
      consoleTuiState = { el, ct: (appStore.data && appStore.data.console_tui) || null };
      consoleTuiRender();
      if (consoleTuiState.ct) return;
      try {
        const d = await api("/api/gateway/apps?latest=false");
        consoleTuiState = { el, ct: (d && d.console_tui) || null };
        consoleTuiRender();
      } catch { el.innerHTML = ""; }
    }
    // "Show log": GET /apps/{id}/logs?tail=N -> {path, lines}. The panel says
    // how much it shows ("last 200 lines" / "the whole log, 37 lines") and
    // "Show more" asks for 4x as many, up to the route's 5000-line ceiling,
    // where it names the log file for the rest (ADR-0026: never a silent cut).
    function appLogMarkup(app) {
      const L = appStore.logs.get(app.id);
      if (!L || !L.open) return "";
      const lines = Array.isArray(L.lines) ? L.lines : [];
      let head;
      if (L.loading && !lines.length) head = "Reading the log…";
      else if (L.error) head = "Could not read the log";
      else if (!lines.length) head = "The log is empty";
      else if (lines.length < L.tail) head = `The whole log · ${lines.length} line${lines.length === 1 ? "" : "s"}`;
      else head = `The last ${lines.length} lines`;
      const more = !L.error && lines.length >= L.tail && L.tail < APP_LOG_MAX;
      const capped = !L.error && lines.length >= APP_LOG_MAX;
      return `<section class="ui-logpanel" data-app-log="${esc(app.id)}" aria-label="${esc(app.name || app.id)} log">`
        + `<div class="ui-logpanel__head"><strong>${L.loading && !lines.length ? loadingMarkup(head) : esc(head)}</strong><span class="ui-spacer"></span>`
        + `<button type="button" class="ui-btn is-quiet" data-app-action="log-refresh" data-app="${esc(app.id)}"${L.loading ? " disabled" : ""}>${L.loading ? "Reading..." : "Refresh"}</button>`
        + (more ? `<button type="button" class="ui-btn is-quiet" data-app-action="log-more" data-app="${esc(app.id)}"${L.loading ? " disabled" : ""}>Show more</button>` : "")
        + (lines.length ? `<button type="button" class="ui-btn is-quiet" data-app-action="log-copy" data-app="${esc(app.id)}">Copy</button>` : "")
        + `</div>`
        + (L.error ? `<div class="ui-alert tone-err" role="alert"><strong>${esc(L.error)}</strong></div>` : "")
        + (lines.length ? `<pre class="ui-log ui-log--tall" tabindex="0">${esc(lines.join("\n"))}</pre>` : "")
        + (capped || L.path ? `<div class="ui-logpanel__foot">${capped ? `<span>Older lines are in the log file.</span>` : ""}${L.path ? `<span>Log file</span><code class="ui-ellip" title="${esc(L.path)}">${esc(L.path)}</code>` : ""}</div>` : "")
        + `</section>`;
    }
    async function appLoadLog(id, tail) {
      const L = appStore.logs.get(id) || { open: true, tail: APP_LOG_TAIL, lines: [] };
      L.open = true;
      L.loading = true;
      L.tail = Math.min(APP_LOG_MAX, tail || L.tail || APP_LOG_TAIL);
      appStore.logs.set(id, L);
      appRender();
      try {
        const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/logs?tail=${L.tail}`);
        L.lines = Array.isArray(res && res.lines) ? res.lines : [];
        L.path = (res && res.path) || "";
        L.error = "";
      } catch (err) {
        L.error = String((err && err.message) || err);
      }
      L.loading = false;
      appRender();
      if (typeof document.querySelector === "function") {
        const pre = document.querySelector(`[data-app-log="${id}"] pre`);
        if (pre) pre.scrollTop = pre.scrollHeight;  // newest lines in view
      }
    }
    // Node.js: a card ONLY when it needs the user — missing (its Install,
    // POST /apps/runtime/install, the same job bar as the apps), installing,
    // or a failed install (the reason, and Install again). Ready, it is one
    // quiet line under the toolbar, with Technical details on only: version,
    // where it was found, the path.
    function appRuntimeMarkup(d) {
      const node = ((d && d.runtime) || {}).node || {};
      const admin = !!(state.principal && state.principal.admin);
      const job = appStore.jobs.get("__node__") || node.active_job || null;
      const busy = appStore.busy.has("__node__");
      const SOURCES = { system: "found on this computer", managed: "installed by the gateway", none: "" };
      if (node.available && !appJobActive(job)) {
        if (!uiShowAdvanced()) return appNoticeMarkup("__node__");
        const facts = [`Node.js${node.version ? ` ${esc(node.version)}` : ""}`];
        if (SOURCES[node.source]) facts.push(esc(SOURCES[node.source]));
        return `<div class="ui-runtime-line" data-app-runtime="node" data-runtime-state="ready" role="status">`
          + `<span class="ui-runtime-line__dot" aria-hidden="true"></span><span class="ui-runtime-line__text">${facts.join(" · ")}</span>`
          + (node.path ? `<code class="ui-ellip" title="${esc(node.path)}">${esc(node.path)}</code>` : "")
          + `</div>` + appNoticeMarkup("__node__");
      }
      let pill;
      let body = "";
      let buttons = "";
      if (appJobActive(job)) {
        pill = uiPill("Installing", "info tone-busy");
        body = uiProgressMarkup(appJobAsProgress(job), "Installing Node.js");
        if (admin) buttons += `<button type="button" class="ui-btn is-ghost" data-app-action="cancel" data-app="__node__"${busy ? " disabled" : ""}>${busy && appStore.pending.get("__node__") ? esc(appStore.pending.get("__node__")) : "Cancel"}</button>`;
      } else {
        pill = uiPill("Not installed", "muted");
        body = `<p class="ui-card__note">Node.js will be installed for you: the gateway puts it in its own folder (about 56 MB, no password, no terminal) the first time you install an app, or now.</p>`
          + (node.message ? `<p class="ui-card__note ui-advanced">${esc(node.message)}</p>` : "");
        if (node.install_available !== false) {
          buttons += admin
            ? `<button type="button" class="ui-btn is-primary" data-app-action="runtime-install" data-app="__node__"${busy ? ' disabled aria-busy="true"' : ""}>${esc(busy ? APP_PENDING["runtime-install"] : "Install Node.js")}</button>`
            : `<button type="button" class="ui-btn is-primary" disabled title="Only an admin can install Node.js">Install Node.js</button>`;
        }
      }
      const facts = [];
      if (node.version) facts.push(`<li>Version <b>${esc(node.version)}</b></li>`);
      if (SOURCES[node.source]) facts.push(`<li>${esc(SOURCES[node.source])}</li>`);
      if (node.path) facts.push(`<li class="ui-advanced">Path <code class="ui-ellip" title="${esc(node.path)}">${esc(node.path)}</code></li>`);
      return `<article class="ui-card ui-runtime-row${appJobActive(job) ? " is-busy" : ""}" data-app-runtime="node" data-runtime-state="${appJobActive(job) ? "installing" : "missing"}">`
        + `<div class="ui-runtime-row__main"><span class="ui-mark" aria-hidden="true">JS</span>`
        + `<div class="ui-runtime-row__text"><div class="ui-card__titles"><div class="ui-card__title">Node.js</div><span class="ui-card__status">${pill}</span></div>`
        + `<div class="ui-card__blurb">The engine the browser apps run on.</div>${facts.length ? `<ul class="ui-facts">${facts.join("")}</ul>` : ""}</div>`
        + (buttons ? `<div class="ui-runtime-row__actions">${buttons}</div>` : "")
        + `</div>`
        + appNoticeMarkup("__node__")
        + body
        + `</article>`;
    }
    function appJobActive(job) { return !!job && ["queued", "running"].includes(String(job.state || "")); }
    function appJobAsProgress(job) {
      const j = job || {};
      const state = j.state === "succeeded" ? "done" : (j.state === "running" ? "installing" : j.state);
      return Object.assign({}, j, { state, percent: j.indeterminate ? null : j.percent, bytes_total: j.bytes_total || null, bytes_done: j.bytes_total ? j.bytes_done : null });
    }
    function appRowById(id) { return ((appStore.data && appStore.data.apps) || []).find((a) => a && a.id === id) || null; }
    // One Install, two child rows: the job's `parts`, e.g. "Code
    // in the browser · Installed" / "Code in the terminal · Installing...".
    const APP_PART_WORDS = { waiting: "Waiting", running: "Installing...", done: "Installed", failed: "Did not install", cancelled: "Cancelled", skipped: "Not started" };
    function appPartsMarkup(job) {
      const parts = Array.isArray(job && job.parts) ? job.parts : [];
      if (!parts.length) return "";
      return `<ul class="ui-app-parts" data-app-parts>${parts.map((p) => `<li data-part="${esc(p.id)}" data-state="${esc(p.state)}"><span class="ui-ellip" title="${esc(p.label)}">${esc(p.label)}</span><span>${esc(APP_PART_WORDS[p.state] || p.state)}</span></li>`).join("")}</ul>`;
    }
    // R11.3: the card's status badge IS the start/stop control, one click as
    // Install is. The gateway sends it (row.status_control: label, tone,
    // busy, action stop|launch, enabled, tip) so the terminal console says the
    // same words: Running → POST /stop, Stopped → POST /launch (the Assistant:
    // its Open); disabled (aria-disabled, still focusable, kit tooltip = the
    // reason) for an app started outside the gateway or a non-admin. A plain
    // pill when tip is null (not installed, starting, stopping).
    const APP_BADGE_PENDING = { stop: "Stopping…", launch: "Starting…", open: "Starting…", "desktop-open": "Starting…" };
    // `seg` (a launcher kind: "browser" | "desktop"): this badge is one
    // SEGMENT of a family card's single badge (appFamilyBadgeMarkup): the
    // kind's icon, the state dot, the label; `data-member` names the app it
    // stops/starts (R11.3, per segment).
    function appBadgeMarkup(app, job, pend, seg) {
      const cls = seg ? " ui-app-seg" : "";
      const member = seg ? ` data-member="${esc(app.id)}"` : "";
      const body = (label) => seg ? `${appLaunchIcon(seg).replace("ui-app-launch__icon", "ui-app-seg__icon")}<span class="ui-app-seg__label">${esc(label)}</span>` : esc(label);
      const pill = (label, tone) => seg ? `<span class="ui-pill tone-${esc(tone)}${cls}"${member}>${body(label)}</span>` : uiPill(label, tone);
      if (appJobActive(job)) return pill("Installing", "info tone-busy");
      if (pend && APP_BADGE_PENDING[pend.action] && (pend.action !== "open" || !app.running)) {
        return `<button type="button" class="ui-pill tone-info tone-busy ui-app-badge${cls}"${member} data-app-badge="${esc(app.id)}" disabled aria-busy="true">${body(APP_BADGE_PENDING[pend.action])}</button>`;
      }
      const sc = app.status_control;
      if (!sc || typeof sc !== "object") throw new Error(`AbstractGateway console: the apps row "${app.id}" has no status_control (gateway older than the console?)`);
      const tone = `${sc.tone || "muted"}${sc.busy ? " tone-busy" : ""}`;
      if (!sc.tip) return pill(sc.label, tone);
      const off = !sc.enabled;
      return `<button type="button" class="ui-pill tone-${esc(tone)} ui-app-badge${cls}"${member} data-app-action="badge" data-app="${esc(app.id)}" data-app-badge="${esc(app.id)}"`
        + `${sc.action ? ` data-badge-action="${esc(sc.action)}"` : ""} data-af-tip="${esc(sc.tip)}" aria-label="${esc(sc.tip)}"${off ? ' aria-disabled="true"' : ""}>${body(sc.label)}</button>`;
    }
    // A family card's ONE status badge: every member's state, in member
    // order, each segment with its launcher's icon and its own dot, a thin
    // separator between them. Its name says each place: "Browser: Running.
    // This Mac: Stopped."
    function appFamilyBadgeMarkup(rows, parts) {
      const where = (r) => r.kind === "desktop" ? ((r.desktop && r.desktop.where_label) || "This computer") : "Browser";
      const said = (r) => {
        const job = appStore.jobs.get(r.id) || r.active_job || null;
        if (appJobActive(job)) return "Installing";
        const pend = appStore.busy.has(r.id) ? appStore.pending.get(r.id) : null;
        if (pend && APP_BADGE_PENDING[pend.action] && (pend.action !== "open" || !r.running)) return APP_BADGE_PENDING[pend.action];
        return (r.status_control && r.status_control.label) || "";
      };
      const name = rows.map((r) => `${where(r)}: ${said(r)}.`).join(" ");
      return `<span class="ui-app-badges" role="group" aria-label="${esc(name)}">`
        + rows.map((r) => parts.get(r.id).segment).join(`<span class="ui-app-badges__sep" aria-hidden="true"></span>`)
        + `</span>`;
    }
    // One member of a card (an apps row), in parts: its status badge, its
    // body (progress, a failure, notes), its launcher (the state's one
    // action: Install, Cancel, Open...), Update, the terminal parts, the
    // settings gear and its technical details. `lead`: the card's lead (its
    // launcher is the card's primary button); any other member's launcher is
    // a ghost button with its own badge and notes beside it. `shared`: the
    // card has more than one member, so Install says what it installs.
    function appMemberParts(app, techOn, lead, shared) {
      const admin = !!(state.principal && state.principal.admin);
      const job = appStore.jobs.get(app.id) || app.active_job || null;
      const actions = Array.isArray(app.actions) ? app.actions : [];
      const busy = appStore.busy.has(app.id);
      const name = app.name || app.id;
      const crashed = (app.status === "crashed" || app.status === "crash_loop");
      const main = lead ? "is-primary" : "is-ghost";
      // The body: only what the user must see now (progress, a failure, a
      // result they just caused). Never a box that restates the pill.
      let body = appNoticeMarkup(app.id);
      const desk = app.kind === "desktop" ? (app.desktop || {}) : null;
      const kind = desk ? "desktop" : "browser";
      if (appJobActive(job)) {
        body += uiProgressMarkup(appJobAsProgress(job), job.title || `Installing ${name}`) + appPartsMarkup(job);
      } else if (job && job.state === "failed") {
        const err = (job.error && typeof job.error === "object") ? job.error : { message: String(job.error || job.message || "") };
        const tail = job.details || (Array.isArray(job.log_tail) ? job.log_tail.join("\n") : "");
        body += `<div class="ui-alert tone-err" role="alert"><strong>${esc(err.message || "The install did not finish.")}</strong>${err.hint ? `<span>${esc(err.hint)}</span>` : ""}</div>`
          + appPartsMarkup(job)
          + (tail ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(tail)}</pre></details>` : "");
      } else if (crashed) {
        body += `<div class="ui-alert tone-err" role="alert"><strong>${esc(name)} stopped unexpectedly.</strong><span>Open starts it again.</span></div>`
          + (app.last_error ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(app.last_error)}</pre></details>` : "");
      }
      if (!app.installed && !appJobActive(job) && app.install_blocked_reason) body += `<p class="ui-card__note">${esc(app.install_blocked_reason)}</p>`;
      // The Assistant opens on the gateway computer's screen: from another
      // computer the card says so, with no button.
      if (desk && app.installed && desk.launch_blocked === "other_computer") body += `<p class="ui-card__note" data-app-desktop-remote="${esc(app.id)}">${esc(desk.launch_blocked_reason || "")}</p>`;
      // R10.5: another Assistant (the other artifact: a leftover app bundle,
      // another install) is running. Its own sentence, from the gateway's one
      // probe; Open stays enabled and starts the installed one.
      if (desk && app.installed && desk.other_running && desk.other_running.sentence) body += `<p class="ui-card__note" data-app-desktop-other="${esc(app.id)}">${esc(desk.other_running.sentence)}</p>`;
      // R10.6: a newer version of an app started outside the gateway, or of an
      // Assistant installed from a source checkout, is SHOWN with where to
      // update it (the row has no update action); an update that left a
      // running Assistant alone says how to run the new version.
      const updateElsewhere = app.source === "external" || !!(desk && desk.source_checkout);
      if (desk && desk.source_checkout && desk.version_reason) body += `<p class="ui-card__note" data-app-version-reason="${esc(app.id)}">${esc(desk.version_reason)}</p>`;
      if (updateElsewhere && app.update_available && app.latest_version) body += `<p class="ui-card__note" data-app-update-external="${esc(app.id)}">Latest ${esc(app.latest_version)} · ${esc(app.update_tip || "")}</p>`;
      if (desk && app.installed && desk.restart_note) body += `<p class="ui-card__note" data-app-desktop-restart="${esc(app.id)}">${esc(desk.restart_note)}</p>`;
      // An app older than a release's pin (the gateway's one sentence): an action to take.
      if (app.installed && app.pin_warning) body += `<p class="ui-field-msg tone-warn" data-app-pin-warning="${esc(app.id)}">${esc(app.pin_warning)}</p>`;
      const tui = appTuiParts(app, techOn);
      body += tui.body;
      const pend = busy ? appStore.pending.get(app.id) : null;
      // `launch`: a launcher kind ("browser" | "desktop") puts its badge on the button.
      const b = (action, text, cls, title, appPath, launch) => {
        const mine = pend && pend.action === action;
        // The tooltip is the kit's (data-af-tip, bound once by islands bindTooltips), never a native title.
        return `<button type="button" class="ui-btn ${cls}${launch ? " ui-app-launch" : ""}" data-app-action="${esc(action)}" data-app="${esc(app.id)}"${launch ? ` data-app-launch="${esc(launch)}"` : ""}${appPath ? ` data-app-path="${esc(appPath)}"` : ""}${title ? ` data-af-tip="${esc(title)}"` : ""}${busy ? " disabled" : ""}${mine ? ' aria-busy="true"' : ""}>${launch ? appLaunchIcon(launch) : ""}${esc(mine ? pend.label : text)}</button>`;
      };
      const first = appFirstRun(app);
      const off = (text, title, launch) => `<button type="button" class="ui-btn ${main}${launch ? " ui-app-launch" : ""}"${launch ? ` data-app-launch="${esc(launch)}"` : ""} disabled title="${esc(title)}">${launch ? appLaunchIcon(launch) : ""}${esc(text)}</button>`;
      // The launcher: ONE action for the state.
      const openWeb = "Open in browser";
      const openDesk = (desk && desk.open_label) || "Open";
      let launch = "";
      if (appJobActive(job)) {
        launch = admin ? b("cancel", "Cancel", "is-ghost", `Stop installing ${name}`) : "";
      } else if (!app.installed) {
        // ONE button, "Install". It
        // installs the browser app and, when the app has one for this
        // computer, its terminal app too; it starts nothing.
        const withTui = Array.isArray(app.install_parts) && app.install_parts.includes("tui");
        const what = desk ? `Install the ${name} on the gateway's computer (into the gateway's own Python)`
          : `Install ${name}${withTui ? " for the browser and the terminal" : ""}${app.needs_node_install ? " (Node.js is installed for you first: about 56 MB, no password needed)" : ""}`;
        const label = shared ? (desk ? "Install desktop app" : "Install browser app") : "Install";
        launch = actions.includes("install") && admin
          ? b("install", label, main, what)
          : off(label, app.install_blocked_reason || (admin ? "Installing is not available right now" : "Only an admin can install apps"));
      } else if (desk) {
        // A desktop app: Open starts it on the gateway computer (or brings it
        // forward); from another computer there is no button (note above).
        if (desk.launch_available) launch = b("desktop-open", openDesk, main, app.running ? `Bring the ${name} to the front on this computer` : `Start the ${name} on this computer`, "", kind);
        else if (desk.launch_blocked === "admin") launch = off(openDesk, desk.launch_blocked_reason || "Only an admin can start apps", kind);
      } else if (app.running) {
        launch = first ? b("open", first.label, main, first.title(name), first.path, kind)
          : b("open", openWeb, main, `Open ${name} in a new browser tab, signed in`, "", kind);
      } else {
        // Installed but stopped (or crashed): Open starts it, then opens it.
        launch = actions.includes("launch") && admin
          ? (first ? b("open", first.label, main, `Start ${name}, then ${first.title(name).charAt(0).toLowerCase()}${first.title(name).slice(1)}`, first.path, kind)
            : b("open", openWeb, main, `Start ${name} and open it in a new browser tab, signed in`, "", kind))
          : off(openWeb, admin ? "Starting is not available right now" : "Only an admin can start apps", kind);
      }
      // Round 8: an app's own settings sit behind a gear beside Open (admin only),
      // opening the settings modal (APP_SETTINGS_DOORS); never a disclosure on the page.
      const gear = admin && APP_SETTINGS_DOORS[app.id]
        ? `<button type="button" class="ui-btn is-ghost ui-icon-btn" data-app-action="settings" data-app="${esc(app.id)}" aria-label="${esc(`${name} settings`)}" data-af-tip="${esc(`${name} settings`)}"><span class="button-icon" aria-hidden="true">${ICONS.gear}</span></button>`
        : "";
      // R10.6: an available update is ONE click on the card, beside Open (as
      // Install is for a missing app); label and tooltip are the gateway's
      // (update_label / update_tip), the same words as the terminal console.
      const update = app.update_available && actions.includes("update") && admin && !appJobActive(job)
        ? b("update", app.update_label || "Update", "is-ghost", app.update_tip || "")
        : "";
      // Technical details ON: the secondary line (text buttons + facts), the
      // terminal commands, the address, the npx line, the logs.
      let tech = "";
      if (techOn && desk) {
        const items = [];
        if (app.version) items.push(`<span>Version ${esc(app.version)}</span>`);
        if (app.update_available && app.latest_version) items.push(`<span>Latest ${esc(app.latest_version)}</span>`);
        if (desk.latest_error) items.push(`<span data-app-latest-error="${esc(app.id)}">${esc(desk.latest_error)}</span>`);
        if (app.running && app.pid) items.push(`<span>Running (process ${esc(app.pid)})</span>`);
        tech = (items.length ? `<div class="ui-card__techline" data-app-tech="${esc(app.id)}">${appTechSep(items)}</div>` : "")
          + (desk.location ? `<div class="ui-card__techrow"><span class="ui-card__techlabel">Location</span><code class="ui-ellip" title="${esc(desk.location)}">${esc(desk.location)}</code></div>` : "")
          + (desk.launch_command ? `<div class="ui-card__techrow is-stacked"><span class="ui-card__techlabel">Launch command</span>${appCmdLine(desk.launch_command, `Copy the command that starts the ${name}`)}</div>` : "")
          + (!app.installed && desk.install_command ? `<div class="ui-card__techrow is-stacked"><span class="ui-card__techlabel">Install command</span>${appCmdLine(desk.install_command, `Copy the command that installs the ${name}`)}</div>` : "");
      } else if (techOn) {
        const items = [];
        // Not started by this gateway: the gateway's row says what it is
        // (`external.detail`: started outside the gateway — the dev stack,
        // npx, a service — and the row offers Open only; or left running by
        // a previous gateway run, which the badge stops). The badge's
        // tooltip says why it does or does not stop from here.
        const ext = app.source === "external" && app.external ? app.external : null;
        if (ext) items.push(`<span data-app-external="${esc(app.id)}">${esc(ext.detail || `Not started by this gateway (port ${ext.port})`)}</span>`);
        // R11.3: Stop / Start are the status badge (one control per action).
        const logOpen = !!(appStore.logs.get(app.id) || {}).open;
        if (actions.includes("logs") && admin) items.push(`<button type="button" class="ui-btn is-text" data-app-action="logs" data-app="${esc(app.id)}" aria-expanded="${logOpen ? "true" : "false"}">${logOpen ? "Hide log" : "Show log"}</button>`);
        if (app.version) items.push(`<span>Version ${esc(app.version)}</span>`);
        else if (app.update_available && app.latest_version) items.push(`<span>Latest ${esc(app.latest_version)}</span>`);
        items.push(...tui.tech);
        const doneLog = job && job.state === "succeeded" && (job.details || (Array.isArray(job.log_tail) && job.log_tail.length)) ? (job.details || job.log_tail.join("\n")) : "";
        tech = (items.length ? `<div class="ui-card__techline" data-app-tech="${esc(app.id)}">${appTechSep(items)}</div>` : "")
          + tui.lines
          + (app.app_path ? `<div class="ui-card__techrow"><span class="ui-card__techlabel">Address</span><code class="ui-ellip" title="${esc(appBrowserOrigin() + app.app_path)}">${esc(appBrowserOrigin() + app.app_path)}</code></div>` : "")
          + (app.url ? `<div class="ui-card__techrow"><span class="ui-card__techlabel">${app.app_path ? "On this machine" : "Address"}</span><code class="ui-ellip" title="${esc(app.url)}">${esc(app.url)}</code></div>` : "")
          + `<div class="ui-card__techrow"><span class="ui-card__techlabel">npm</span><code class="ui-ellip" title="npx ${esc(app.package || "")}">npx ${esc(app.package || "")}</code></div>`
          + (doneLog ? `<details class="ui-details"><summary>Install log</summary><pre class="ui-log">${esc(doneLog)}</pre></details>` : "")
          + appLogMarkup(app);
      }
      const attention = (job && job.state === "failed") || app.status === "crash_loop";
      return { badge: appBadgeMarkup(app, job, pend), segment: appBadgeMarkup(app, job, pend, kind), body, launch, update, tui, gear, tech, kind, busy: appJobActive(job), attention };
    }
    // A card (overview `cards[]`): illustration, mark + title + the
    // identity's status badge, the description, then ONE launcher row
    // built from `launchers[]` (by member kind: browser, desktop, terminal),
    // then the lead's body and every member's technical details. The lead
    // (members[0]) is the first installed member (apps_manager.app_cards);
    // every other member keeps its own status badge and notes beside its own
    // launcher (data-app-member). A family card is `data-app-card="family:<id>"`
    // (never an app id: the desktop Assistant's id is also "assistant"). `withArt`: some card of the
    // grid has an illustration, so a card without one shows its mark there.
    function appCardMarkup(card, withArt) {
      const techOn = uiShowAdvanced();
      const rows = (Array.isArray(card.members) ? card.members : []).map((id) => {
        const r = appRowById(id);
        if (!r) throw new Error(`AbstractGateway console: the apps card "${card.id}" names "${id}", which the apps overview does not list`);
        return r;
      });
      if (!rows.length) throw new Error(`AbstractGateway console: the apps card "${card.id}" has no members`);
      const lead = rows[0];
      const shared = rows.length > 1;
      const parts = new Map(rows.map((r, i) => [r.id, appMemberParts(r, techOn, i === 0, shared)]));
      const head = parts.get(lead.id);
      let row = "";
      let leadDone = false;
      for (const l of (Array.isArray(card.launchers) ? card.launchers : [])) {
        const p = parts.get(l.app);
        if (!p) throw new Error(`AbstractGateway console: the apps card "${card.id}" has a launcher for "${l.app}", not one of its members`);
        if (l.app === lead.id) {
          row += l.kind === "terminal" ? p.tui.button : p.launch + p.update;
          continue;
        }
        if (!leadDone) { row += head.gear; leadDone = true; }
        if (l.kind === "terminal") { row += p.tui.button; continue; }
        // Its state is a segment of the card's one badge; its notes stay here, beside its button.
        row += `<div class="ui-app-member" data-app-member="${esc(l.app)}"><div class="ui-app-member__line">${p.launch}${p.update}${p.gear}</div>`
          + (p.body ? `<div class="ui-app-member__notes">${p.body}</div>` : "")
          + `</div>`;
      }
      if (!leadDone) row += head.gear;
      let tech = shared ? "" : head.tech;
      if (shared) for (const r of rows) {
        const t = parts.get(r.id).tech;
        if (t) tech += `<div class="ui-card__techrow" data-app-member-tech="${esc(r.id)}"><span class="ui-card__techlabel">${r.kind === "desktop" ? "Desktop app" : "Browser app"}</span></div>` + t;
      }
      const all = Array.from(parts.values());
      const tint = all.some((p) => p.busy) ? " is-busy" : (all.some((p) => p.attention) ? " is-attention" : "");
      // The mark: never on an illustration; the large mark in its place when
      // the card has none but a neighbour has, a tile in the head only when no
      // card of the grid has an illustration.
      const art = card.illustration_url
        ? `<img src="${esc(card.illustration_url)}" alt="" width="768" height="432" loading="lazy" decoding="async">`
        : (withArt ? `<span class="ui-app-card__artmark" aria-hidden="true">${esc(card.mark || "")}</span>` : "");
      const desc = card.description || "";
      return `<article class="ui-card ui-app-card${tint}" data-app-card="${esc(card.family ? `family:${card.family}` : card.id)}"${card.family ? ` data-app-family="${esc(card.family)}"` : ""}>`
        + `<div class="ui-app-card__art">${art}</div>`
        + `<div class="ui-card__head">${art ? "" : `<span class="ui-mark" aria-hidden="true">${esc(card.mark || "")}</span>`}`
        + `<div class="ui-card__titles"><div class="ui-card__title">${esc(card.name || lead.name || lead.id)}</div><span class="ui-card__status">${shared ? appFamilyBadgeMarkup(rows, parts) : head.badge}</span></div></div>`
        + `<div class="ui-card__blurb">${esc(desc)}</div>`
        + `<div class="ui-card__body">${head.body}</div>`
        + `<div class="ui-card__actions">${row}</div>`
        + `<div class="ui-card__tech">${tech}</div>`
        + `</article>`;
    }
    function appViewMarkup() {
      const url = gatewayBaseUrl();
      // No overview: the error only. Every app's words and pictures come
      // from the gateway's registry, so the console has none of its own.
      if (appStore.error && !appStore.data) {
        return `<div class="ui-alert tone-warn" role="alert"><strong>This gateway cannot manage apps right now.</strong><span>${esc(appStore.error)}</span></div>`;
      }
      if (!appStore.data) return uiLoading("Looking for the apps…");
      const d = appStore.data;
      const node = ((d.runtime || {}).node) || {};
      // ONE line, top right, as on every list page: Refresh (spinning while it
      // reads) and the Apps settings gear. Nothing explanatory.
      // The newest versions come from the registries (npm, GitHub): asked AFTER the page is drawn
      // (appRefresh), and said here, in their own place, while the answer is on its way.
      let intro = `<div class="ui-toolbar ui-apps-toolbar">`
        + (appStore.checking ? `<span class="ui-apps-note" role="status" data-apps-checking>${loadingMarkup("Checking for updates…")}</span>`
          // What is true: the list was just read and only the newest versions are missing, or the
          // whole read failed (the gateway did not answer) and what is shown is what was read before.
          : appStore.checkError ? `<span class="ui-apps-note" role="status" data-apps-check-failed>${appStore.checkError.stale
            ? "This list could not be refreshed: what is shown may be out of date."
            : "Could not check for updates."} ${esc(appStore.checkError.reason)}</span>` : "")
        + `<button type="button" class="ui-btn is-ghost ui-icon-btn${appStore.loading ? " is-loading" : ""}" data-app-action="refresh" aria-label="Refresh" data-af-tip="Check installed apps and updates again"${appStore.loading ? ' disabled aria-busy="true"' : ""}><span class="button-icon" aria-hidden="true">${ICONS.refresh}</span></button>`
        + (state.principal && state.principal.admin ? `<button type="button" class="ui-btn is-ghost ui-icon-btn" data-app-action="apps-settings" aria-label="Apps settings" data-af-tip="Settings shared by every app (Node.js, ports, registries)"><span class="button-icon" aria-hidden="true">${ICONS.gear}</span></button>` : "")
        + `</div>`;
      intro += appRuntimeMarkup(d);
      if (d.registry && d.registry.reachable === false) intro += `<div class="ui-alert tone-warn" role="alert"><strong>The app store (npm) is not reachable.</strong><span>Installed apps keep working; installing needs the internet.</span></div>`;
      const msg = appStore.message ? `<div class="ui-alert tone-err" role="alert">${esc(appStore.message)}</div>` : "";
      // The gateway groups the rows into cards (apps_manager.app_cards).
      if (!Array.isArray(d.cards)) throw new Error("AbstractGateway console: the apps overview has no cards (a gateway older than the console?)");
      const withArt = d.cards.some((c) => c && c.illustration_url);
      return intro + msg + `<div class="ui-card-grid is-aligned">${d.cards.map((c) => appCardMarkup(c, withArt)).join("")}</div>`;
    }
    function appRender() { for (const el of appStore.views.values()) if (el) el.innerHTML = appViewMarkup(); }
    function appBrowserOrigin() {
      try { return String(location.origin || ""); } catch { return ""; }
    }
    // `/console#apps?open=<id>&path=<p>`: where the gateway sends a page load
    // of /apps/<id>/... that has no app session (app_proxy.py). Once signed
    // in, open the app through the usual one-time handover IN THIS TAB,
    // landing on the page that was asked for. Once per page load.
    async function appOpenFromLink(id, appPath) {
      if (appStore.linkHandled) return;
      appStore.linkHandled = true;
      try {
        const body = { origin: appBrowserOrigin() };
        if (appPath && appPath !== "/") body.path = appPath;
        const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/open`, { method: "POST", body: JSON.stringify(body) });
        location.replace(res.open_url);
      } catch (err) {
        appNotify(id, { tone: "err", text: `Could not open ${appName(id)}: ${String((err && err.message) || err)}`, hint: (err && err.data && err.data.hint) || "", details: uiErrorDetails(err) });
        appRender();
      }
    }
    function appOverviewApply(data) {
      appStore.data = data;
      appStore.error = "";
      for (const app of (appStore.data.apps || [])) {
        if (app && app.active_job) appStore.jobs.set(app.id, app.active_job);
        const t = appTuiOf(app);
        if (t && t.active_job) appStore.jobs.set(`tui:${app.id}`, t.active_job);
      }
      const nodeJob = ((appStore.data.runtime || {}).node || {}).active_job;
      if (nodeJob && !appStore.jobs.has("__node__")) appStore.jobs.set("__node__", nodeJob);
    }
    // One refresh at a time. The page's own load (`join`) rides on a refresh already on its way (a
    // direct load of `#apps` mounts the tab twice: it used to run two interleaved chains, four
    // requests). A refresh asked after an action waits for the one on its way and then reads again
    // (once, with every other refresh asked meanwhile), so it never shows what was read before the action.
    async function appRefresh(opts) {
      const running = appStore.refreshing;
      if (running) {
        if (opts && opts.join) return running;
        // Everyone who asks while one is on its way shares ONE read after it (five asked at once
        // used to read five times in a row).
        if (!appStore.refreshNext) {
          appStore.refreshNext = running.then(() => {
            appStore.refreshNext = null;
            if (appStore.refreshing === running) appStore.refreshing = null;
            return appRefresh();
          });
        }
        return appStore.refreshNext;
      }
      const run = appRefreshRun();
      appStore.refreshing = run;
      try { await run; } finally { if (appStore.refreshing === run) appStore.refreshing = null; }
    }
    async function appRefreshRun() {
      appStore.loading = true;
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!appStore.data) appStore.error = "";
      appRender();
      // The first draw never waits for the internet (owner report 2026-11-29, "the apps page was
      // very slow to load"): what is installed and running is read on this computer
      // (`latest=false`, milliseconds) and drawn at once; the newest versions are then asked of the
      // registries (`latest=true`: npm, GitHub, up to several seconds on a slow or absent network)
      // while the page says "Checking for updates…" in the toolbar.
      let justRead = false;  // the list itself was read in this refresh: only the update check can be missing
      if (!appStore.data) {
        try {
          appOverviewApply(await api("/api/gateway/apps?latest=false"));
          justRead = true;
          appStore.checking = true;
          appRender();
        } catch (err) {
          appStore.error = String((err && err.message) || err);
        }
      }
      try {
        appOverviewApply(await api("/api/gateway/apps?latest=true", { slow: true }));
        appStore.checkError = null;
      } catch (err) {
        appStore.error = String((err && err.message) || err);
        // With the cards on screen the failure is said in the toolbar (appViewMarkup); without
        // them the whole page is the error.
        appStore.checkError = { stale: !justRead, reason: appStore.error };
      }
      appStore.checking = false;
      appStore.loading = false;
      appRender();
      appPoll();
    }
    async function appPoll() {
      if (appStore.polling) return;
      appStore.polling = true;
      try {
        while (appStore.views.size && Array.from(appStore.jobs.values()).some(appJobActive)) {
          await new Promise((resolve) => setTimeout(resolve, 1000));
          let finished = false;
          for (const [id, job] of Array.from(appStore.jobs.entries())) {
            if (!appJobActive(job)) continue;
            try {
              const res = await api(`/api/gateway/apps/jobs/${encodeURIComponent(job.id)}`);
              const next = (res && res.job) || job;
              appStore.jobs.set(id, next);
              if (!appJobActive(next)) { finished = true; appJobResult(id, next); }
            } catch (err) {
              if (err && err.status === 404) { appStore.jobs.delete(id); finished = true; }
            }
          }
          appRender();
          if (finished) await appRefresh();
        }
      } finally {
        appStore.polling = false;
      }
    }
    function appName(id) {
      if (id === "__node__") return "Node.js";
      if (String(id).startsWith("tui:")) return `${appName(String(id).slice(4))} (terminal)`;
      const app = ((appStore.data && appStore.data.apps) || []).find((a) => a && a.id === id);
      return (app && app.name) || id;
    }
    // A finished job leaves its result on the card: what is installed/running
    // now (with Open for a launched app: a click, so popup-safe), or the
    // reason + hint + the whole log behind "Show details".
    function appJobResult(id, job) {
      const name = appName(id);
      const r = (job && job.result) || {};
      if (job.state === "succeeded" && String(id).startsWith("tui:")) {
        const base = appName(String(id).slice(4));
        appNotify(id, { tone: "ok", text: `${base}'s terminal app ${r.version || ""} is installed.`.replace("  ", " "), hint: "" });
      } else if (job.state === "succeeded") {
        const verb = job.kind === "update" ? "updated" : "installed";
        const text = id === "__node__"
          ? `Node.js ${r.version || ""} is installed.`.replace("  ", " ")
          : (r.url ? `${name} ${r.version || ""} is ${verb} and running.` : (r.terminal ? `${name} ${r.version || ""} is ${verb}, for the browser and the terminal.` : `${name} ${r.version || ""} is ${verb}.`)).replace("  ", " ");
        appNotify(id, { tone: "ok", text });
      } else if (job.state === "failed") {
        const err = (job.error && typeof job.error === "object") ? job.error : { message: String(job.error || job.message || "") };
        appStore.notices.delete(id);  // the card's own failure box shows it (message, hint, Show details)
        if (id === "__node__") appNotify(id, { tone: "err", text: err.message || "Node.js did not install.", hint: err.hint || "", details: job.details || (Array.isArray(job.log_tail) ? job.log_tail.join("\n") : "") });
      } else if (job.state === "cancelled") {
        appNotify(id, { tone: "info", text: `${name}: cancelled. Nothing was changed.` });
      }
    }
    async function appAction(action, id, button) {
      if (action === "refresh") { appStore.message = ""; appStore.notices.clear(); await appRefresh(); return; }
      if (action === "settings") { appSettingsModalOpen(id); return; }
      if (action === "apps-settings") { appSettingsModalOpen("apps"); return; }
      if (action === "logs") {
        const L = appStore.logs.get(id);
        if (L && L.open) { L.open = false; appRender(); return; }
        await appLoadLog(id, (L && L.tail) || APP_LOG_TAIL);
        return;
      }
      if (action === "log-refresh") { await appLoadLog(id); return; }
      if (action === "log-more") { const L = appStore.logs.get(id) || {}; await appLoadLog(id, Math.min(APP_LOG_MAX, (L.tail || APP_LOG_TAIL) * 4)); return; }
      if (action === "log-copy") { const L = appStore.logs.get(id) || {}; uiCopy((L.lines || []).join("\n")); return; }
      if (action === "tui-copy") { uiCopy((button && button.dataset && button.dataset.cmd) || ""); return; }
      if (action === "tui-open" || action === "tui-install" || action === "tui-cancel") { await appTuiAction(action, id); return; }
      if (action === "badge") {
        // R11.3: the status badge: stop (Running) / start (Stopped). The
        // Assistant starts through its Open (POST /launch, signed in).
        const verb = (button && button.dataset && button.dataset.badgeAction) || "";
        if (!verb || (button && button.getAttribute && button.getAttribute("aria-disabled") === "true")) return;
        const row = appRowById(id);
        await appAction(row && row.kind === "desktop" && verb === "launch" ? "desktop-open" : verb, id, button);
        return;
      }
      if (action === "desktop-open") {
        // The Assistant (a desktop app): POST /launch opens it on the gateway
        // computer's screen (or brings it forward); no tab, no link.
        appStore.busy.add(id);
        appStore.pending.set(id, { action, label: APP_PENDING["desktop-open"] });
        appStore.notices.delete(id);
        appRender();
        try {
          const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/launch`, { slow: true, method: "POST", body: JSON.stringify({}) });
          appNotify(id, { tone: "ok", text: (res && res.message) || `${appName(id)} is starting.` });
        } catch (err) {
          appNotify(id, { tone: "err", text: `Could not open ${appName(id)}: ${String((err && err.message) || err)}`, hint: (err && err.data && err.data.hint) || "", details: uiErrorDetails(err) });
        }
        appStore.busy.delete(id);
        appStore.pending.delete(id);
        await appRefresh();
        return;
      }
      if (action === "cancel") {
        const job = appStore.jobs.get(id);
        appStore.busy.add(id);
        appStore.pending.set(id, { action, label: APP_PENDING.cancel });
        appRender();
        if (job) {
          try {
            const res = await api(`/api/gateway/apps/jobs/${encodeURIComponent(job.id)}/cancel`, { method: "POST", body: JSON.stringify({}) });
            if (res && res.job) appStore.jobs.set(id, res.job);
          } catch (err) {
            appNotify(id, { tone: "err", text: `Could not cancel: ${String((err && err.message) || err)}`, details: uiErrorDetails(err) });
          }
        }
        appStore.busy.delete(id);
        appStore.pending.delete(id);
        appRender();
        appPoll();
        return;
      }
      if (action === "runtime-install") {
        appStore.busy.add("__node__");
        appStore.notices.delete("__node__");
        appRender();
        try {
          const res = await api("/api/gateway/apps/runtime/install", { slow: true, method: "POST", body: JSON.stringify({}) });
          if (res && res.job) appStore.jobs.set("__node__", res.job);
          else if (res && res.message) appNotify("__node__", { tone: "ok", text: res.message });
        } catch (err) {
          appNotify("__node__", { tone: "err", text: `Could not install Node.js: ${String((err && err.message) || err)}`, details: uiErrorDetails(err) });
        }
        appStore.busy.delete("__node__");
        await appRefresh();
        return;
      }
      if (action === "open") {
        // The tab opens synchronously on the click (popup blockers), then
        // goes to the one-time signed-in link once the gateway minted it. A
        // stopped (or crashed) app is started first: Open is the one action
        // a plain user needs (POST /launch, then POST /open).
        const row = appRowById(id);
        const start = !!(row && row.installed && !row.running);
        const tab = typeof window !== "undefined" && window.open ? window.open("about:blank", "_blank") : null;
        if (start) {
          try { if (tab && tab.document) { tab.document.title = `Starting ${appName(id)}`; tab.document.body.textContent = `Starting ${appName(id)}...`; } } catch { /* cross-origin or closed */ }
          appStore.busy.add(id);
          appStore.pending.set(id, { action, label: APP_PENDING.launch });
          appStore.notices.delete(id);
          appRender();
        }
        try {
          if (start) {
            const st = await api(`/api/gateway/apps/${encodeURIComponent(id)}/launch`, { slow: true, method: "POST", body: JSON.stringify({}) });
            if (st && st.app && st.app.running === false) {
              const e = new Error(`${appName(id)} did not start (${APP_STATUS[st.app.status] ? APP_STATUS[st.app.status][0].toLowerCase() : String(st.app.status || "unknown")}).`);
              e.data = { hint: st.app.last_error || "" };
              throw e;
            }
          }
          // A first-run button lands inside the app (data-app-path, e.g.
          // Entity's "/#new"); the gateway validates it as a same-app path.
          const appPath = (button && button.dataset && button.dataset.appPath) || "";
          const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/open`, { method: "POST", body: JSON.stringify(Object.assign({ origin: appBrowserOrigin() }, appPath ? { path: appPath } : {})) });
          if (tab) tab.location = res.open_url; else if (typeof location !== "undefined") location.assign(res.open_url);
          appNotify(id, { tone: "ok", text: tab ? `${appName(id)} opened in a new tab.` : `Opening ${appName(id)}...` });
        } catch (err) {
          if (tab) tab.close();
          appNotify(id, { tone: "err", text: `Could not open ${appName(id)}: ${String((err && err.message) || err)}`, hint: (err && err.data && err.data.hint) || "", details: uiErrorDetails(err) });
        }
        if (start) {
          appStore.busy.delete(id);
          appStore.pending.delete(id);
          await appRefresh();
        } else {
          appRender();
        }
        return;
      }
      const path = { install: "install", launch: "launch", stop: "stop", update: "update" }[action];
      if (!path) return;
      const name = appName(id);
      appStore.busy.add(id);
      appStore.pending.set(id, { action, label: APP_PENDING[action] });
      appStore.notices.delete(id);
      appStore.message = "";
      appRender();
      try {
        const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/${path}`, { slow: true, method: "POST", body: JSON.stringify({}) });
        if (res && res.job) appStore.jobs.set(id, res.job);
        if (action === "launch" && res && res.app) appNotify(id, { tone: "ok", text: `${name} is ${res.app.running ? "running" : String(res.app.status || "starting")}.` });
        if (action === "stop" && res && res.app) appNotify(id, { tone: "ok", text: `${name} is stopped.` });
        if ((action === "update" || action === "install") && res && res.job && res.created === false) appNotify(id, { tone: "info", text: `${name}: already in progress; showing that job.` });
      } catch (err) {
        const verb = { install: "install", launch: "start", stop: "stop", update: "update" }[action];
        appNotify(id, { tone: "err", text: `Could not ${verb} ${name}: ${String((err && err.message) || err)}`, hint: (err && err.data && err.data.hint) || "", details: uiErrorDetails(err) });
      }
      appStore.busy.delete(id);
      appStore.pending.delete(id);
      await appRefresh();
    }
    // "Open in Terminal" (POST /launch-tui: a new terminal window on the
    // gateway machine, signed in through a one-time code), "Install for
    // Terminal" (POST /install-tui: a job) and its Cancel. A refusal keeps
    // the gateway's words and, when it sent one, the command to copy.
    async function appTuiAction(action, id) {
      const key = `tui:${id}`;
      const name = appName(id);
      appStore.busy.add(key);
      appStore.pending.set(key, { action, label: APP_PENDING[action] });
      appStore.notices.delete(key);
      appRender();
      try {
        if (action === "tui-open") {
          const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/launch-tui`, { method: "POST", body: JSON.stringify({}) });
          appNotify(key, { tone: "ok", text: (res && res.message) || `${name} is opening in a terminal window on this computer's screen.` });
        } else if (action === "tui-install") {
          const res = await api(`/api/gateway/apps/${encodeURIComponent(id)}/install-tui`, { slow: true, method: "POST", body: JSON.stringify({}) });
          if (res && res.job) appStore.jobs.set(key, res.job);
        } else {
          const job = appStore.jobs.get(key);
          if (job) {
            const res = await api(`/api/gateway/apps/jobs/${encodeURIComponent(job.id)}/cancel`, { method: "POST", body: JSON.stringify({}) });
            if (res && res.job) appStore.jobs.set(key, res.job);
          }
        }
      } catch (err) {
        const data = (err && err.data) || {};
        const verb = { "tui-open": "open", "tui-install": "install", "tui-cancel": "cancel" }[action];
        appNotify(key, { tone: "err", text: `Could not ${verb} ${name} for the terminal: ${String((err && err.message) || err)}`, hint: data.hint || "", cmd: data.command || "", details: uiErrorDetails(err) });
      }
      appStore.busy.delete(key);
      appStore.pending.delete(key);
      appRender();
      appPoll();
    }
    function mountAppCards(key, el) {
      if (!el) return;
      appStore.views.set(key, el);
      el.onclick = (event) => {
        const b = event && event.target && event.target.closest ? event.target.closest("[data-app-action]") : null;
        if (!b || b.disabled || b.getAttribute("aria-disabled") === "true") return;
        appAction(b.dataset.appAction, b.dataset.app || "", b);
      };
      appRender();
      appRefresh({ join: true });
    }
    function unmountAppCards(key) { appStore.views.delete(key); }

    // ---- Network: who can reach this gateway ----
    // Contract gateway_network_v1 (network_exposure.py, routes/network.py):
    // GET /network -> {schema, writable, configured{mode,label,port,...},
    // effective{mode,label,bind_host,port,overridden_by_cli,...},
    // restart_required, restart{available,applies,reason,how,...},
    // auth{ok_for_mode,will_enable_user_auth,reason,fix,...},
    // modes[{id,label,selected,allowed,reason,fix}], addresses[{kind:
    // loopback|lan|hostname|public, url, host, port, reachable, note,
    // interface_label}], copy_hint, warnings[]}; POST /network {mode, port?,
    // acknowledge_internet?} -> 200 | 409 {reason_code, refused_reason, fix,
    // warnings}; POST /network/restart -> 200 {next} | 409 {refused_reason}.
    // Every address comes from the gateway (discovered there); the console
    // never guesses an IP.
    const NET_MODE_TEXT = {
      localhost: "Only this computer can connect: apps and browsers running here. Nothing on your network sees the gateway.",
      lan: "Phones, tablets and other computers on the same Wi-Fi or office network can connect. Everyone signs in with their own account.",
      internet: "Reachable from anywhere, through a secure proxy or tunnel that you set up. The gateway itself speaks plain HTTP and never touches your router.",
    };
    const NET_KIND_LABEL = { loopback: "This computer", lan: "Local network", hostname: "Network name", tailscale: "Tailscale", public: "Public address" };
    const netStore = { data: null, error: "", loading: false, views: new Map(), busy: "", confirm: null, refused: null, notice: null, restarting: false, publicLoading: false,
      // Origins and proxy trust: the origin being typed, its
      // validation message, which field is saving, the last save's result line.
      proxy: { draft: "", error: "", saving: "", saved: null } };
    // The top bar's "Gateway address": on an https page (behind `tailscale serve`
    // or a reverse proxy) the address the person is using — the network page's
    // plain-http LAN/tailnet address is not a secure context. Otherwise the
    // address other devices use (GET /network `copy_hint`).
    function netPrimaryUrl() {
      // GET /network `browser_url` (fix/apps-behind-proxy) is the caller's address when the gateway says it.
      try { if (location.protocol === "https:") return String((netStore.data && netStore.data.browser_url) || location.origin); } catch { /* not a browser */ }
      return (netStore.data && netStore.data.copy_hint) || "";
    }
    function netAddressRow(a, primary) {
      const url = a.url || "";
      const label = a.kind === "lan" && a.interface_label ? `${NET_KIND_LABEL.lan} · ${a.interface_label}` : (NET_KIND_LABEL[a.kind] || a.kind || "Address");
      let pill;
      if (a.reachable === true) pill = uiPill("Works now", "ok");
      else if (a.reachable === false) pill = uiPill("Not in this mode", "muted");
      else pill = uiPill(a.kind === "public" ? "Through your proxy only" : "Unknown", "muted");
      return `<li class="ui-addr${url && url === primary ? " is-primary" : ""}" data-net-address="${esc(a.kind || "")}">`
        + `<div class="ui-addr__text"><span class="ui-addr__label">${esc(label)}${url && url === primary ? ` ${uiPill("Primary", "info")}` : ""}</span>`
        + (url ? `<code class="ui-ellip is-block" title="${esc(url)}">${esc(url)}</code>` : `<span class="ui-card__note">${esc(a.note || "No address")}</span>`)
        + (a.note && url ? `<span class="ui-addr__note">${esc(a.note)}</span>` : "")
        + `</div><div class="ui-addr__side">${pill}`
        // Copy on every address a client can use (not on the ones this mode
        // does not serve: `reachable: false`).
        + (url && a.reachable !== false ? `<button type="button" class="ui-btn ${url === primary ? "is-primary" : "is-ghost"} ui-addr__copy" data-net-copy="${esc(url)}" aria-label="Copy ${esc(url)}">Copy</button>` : "")
        + `</div></li>`;
    }
    function netViewMarkup() {
      if (netStore.error && !netStore.data) {
        return `<div class="ui-alert tone-err" role="alert"><strong>Could not read this gateway's network settings.</strong><span>${esc(netStore.error)}</span></div>`
          + `<div class="ui-toolbar"><button type="button" class="ui-btn is-ghost" data-net-action="refresh">${netStore.loading ? "Checking..." : "Try again"}</button></div>`;
      }
      if (!netStore.data) return uiLoading("Looking at this computer's network…");
      const d = netStore.data;
      const conf = d.configured || {};
      const eff = d.effective || {};
      const admin = !!d.writable;
      const primary = d.copy_hint || "";
      const modes = Array.isArray(d.modes) ? d.modes : [];
      const opts = modes.map((m) => {
        const on = m.id === conf.mode;
        const busy = netStore.busy === m.id;
        const locked = m.allowed === false;
        return `<button type="button" role="radio" class="ui-seg__opt${on ? " is-on" : ""}${locked ? " is-locked" : ""}" data-net-mode="${esc(m.id)}" aria-checked="${on ? "true" : "false"}" tabindex="${on ? "0" : "-1"}"${admin && !netStore.busy && !netStore.restarting ? "" : " disabled"}${busy ? ' aria-busy="true"' : ""}>`
          + `<span class="ui-seg__title">${esc(busy ? "Saving..." : (m.label || m.id))}${locked ? `<span class="ui-seg__lock">Needs accounts</span>` : ""}</span>`
          + `<span class="ui-seg__text">${esc(NET_MODE_TEXT[m.id] || "")}</span></button>`;
      }).join("");
      let out = `<div class="ui-section-title"><h3>Who can reach this gateway</h3><span class="ui-sub">Running now: <b>${esc(eff.label || "unknown")}</b>${eff.port ? ` · port ${esc(eff.port)}` : ""}</span></div>`
        + `<div class="ui-seg" role="radiogroup" aria-label="Who can reach this gateway">${opts}</div>`;
      if (!admin) out += `<p class="ui-card__note">Only an admin can change who can reach this gateway.</p>`;
      if ((eff.overridden_by_cli || eff.pinned_by_cli) && eff.bind_host) {
        // The saved (or default) choice above does not apply: a launch flag decides.
        out += `<div class="ui-alert tone-warn" role="status" data-net-pinned><strong>${esc(conf.source === "stored" ? "Saved" : "Default")}: ${esc(conf.label || conf.mode)}. This gateway listens on ${esc(eff.label || eff.bind_host)} because it was started with <code>--host ${esc(eff.bind_host)}</code>.</strong>`
          + `<span>It keeps that address until it is started without the flag; a restart from here keeps it too.</span></div>`;
      }
      if (netStore.refused) {
        const r = netStore.refused;
        out += `<div class="ui-alert tone-warn" role="alert"><strong>${esc(r.reason || "This mode is not available right now.")}</strong>`
          + (r.fix ? `<span><b>How to fix it:</b> ${esc(r.fix)}</span>` : "") + `</div>`
          + (r.details ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(r.details)}</pre></details>` : "");
      }
      if (netStore.confirm) {
        const c = netStore.confirm;
        out += `<div class="ui-confirm ui-net-confirm" role="alertdialog" aria-label="Confirm Internet mode"><p><strong>Before you open the gateway to the internet</strong></p>`
          + (c.reason ? `<p class="ui-card__note">${esc(c.reason)}</p>` : "")
          + `<ul class="ui-warn-list">${(c.warnings || []).map((w) => `<li>${esc(w)}</li>`).join("")}</ul>`
          + `<div class="ui-card__actions"><button type="button" class="ui-btn is-primary" data-net-action="ack-internet"${netStore.busy ? " disabled" : ""}>${netStore.busy ? "Saving..." : "I understand, use Internet mode"}</button>`
          + `<button type="button" class="ui-btn is-ghost" data-net-action="ack-cancel">Keep ${esc(conf.label || "the current mode")}</button></div></div>`;
      }
      if (netStore.notice) {
        const n = netStore.notice;
        out += `<div class="ui-alert tone-${esc(n.tone || "info")}"${n.tone === "err" ? ' role="alert"' : ' role="status"'}><strong>${esc(n.text)}</strong>${n.hint ? `<span>${esc(n.hint)}</span>` : ""}</div>`
          + (n.details ? `<details class="ui-details"><summary>Show details</summary><pre class="ui-log">${esc(n.details)}</pre></details>` : "");
      }
      if (d.restart_required) {
        const rs = d.restart || {};
        const can = rs.available && rs.applies;
        // R: "Restart to apply" only when a restart CAN apply it (restart_required
        // && restart.applies && restart.available); otherwise say why not.
        out += `<div class="ui-alert tone-${can ? "info" : "warn"} ui-net-restart" role="status"><strong>${can
            ? `Restart to apply: ${esc(conf.label || conf.mode)} on port ${esc(conf.port)}.`
            : `Saved: ${esc(conf.label || conf.mode)} on port ${esc(conf.port)}, not applied yet.`}</strong>`
          + `<span>The gateway keeps running as ${esc(eff.label || "before")}${eff.bind_host ? ` (${esc(eff.bind_host)}:${esc(eff.port)})` : ""} until it restarts.</span>`
          + (!can && (rs.reason || rs.unavailable_reason || rs.how) ? `<span>${esc(rs.reason || rs.unavailable_reason || "")}${(rs.reason || rs.unavailable_reason) && rs.how ? " " : ""}${esc(rs.how || "")}</span>` : "")
          + (can && admin ? `<div class="ui-card__actions"><button type="button" class="ui-btn is-primary" data-net-action="restart"${netStore.restarting ? ' disabled aria-busy="true"' : ""}>${netStore.restarting ? "Restarting..." : "Restart now"}</button></div>` : "")
          + `</div>`;
      }
      if (d.auth && d.auth.ok_for_mode === false && !netStore.refused) {
        out += `<div class="ui-alert tone-warn" role="alert"><strong>${esc(d.auth.reason || "This mode's sign-in requirement is not met.")}</strong>${d.auth.fix ? `<span><b>How to fix it:</b> ${esc(d.auth.fix)}</span>` : ""}</div>`;
      } else if (d.auth && d.auth.will_enable_user_auth && conf.mode !== "localhost") {
        out += `<p class="ui-card__note">Sign-in with accounts stays on for this mode: every person uses their own account (Users tab).</p>`;
      }
      const addrs = Array.isArray(d.addresses) ? d.addresses : [];
      out += `<div class="ui-section-title"><h3>Addresses</h3><span class="ui-sub">Other devices use one of these to connect.</span></div>`
        + (addrs.length ? `<ul class="ui-addr-list">${addrs.map((a) => netAddressRow(a, primary)).join("")}</ul>` : `<div class="ui-empty">The gateway found no address to show.</div>`);
      const tools = [];
      if (admin && (conf.mode === "internet" || eff.mode === "internet") && !addrs.some((a) => a.kind === "public")) {
        tools.push(`<button type="button" class="ui-btn is-ghost" data-net-action="lookup-public"${netStore.publicLoading ? ' disabled aria-busy="true"' : ""}>${netStore.publicLoading ? "Looking up..." : "Look up my public address"}</button>`);
      }
      tools.push(`<button type="button" class="ui-btn is-quiet" data-net-action="refresh">${netStore.loading ? "Checking..." : "Check again"}</button>`);
      if (d.checked_at) tools.push(`<span>checked ${esc(new Date(d.checked_at).toLocaleTimeString())}</span>`);
      tools.push(`<span class="ui-advanced ui-sub">CLI: <code>abstractgateway network status</code></span>`);
      out += `<div class="ui-toolbar">${tools.join("")}</div>`;
      const warnings = Array.isArray(d.warnings) ? d.warnings : [];
      if (warnings.length) {
        out += `<details class="ui-details ui-net-warnings"${d.restart_required || conf.mode === "internet" ? " open" : ""}><summary>What to know about ${esc(conf.label || "this mode")} (${warnings.length})</summary>`
          + `<ul class="ui-warn-list">${warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul></details>`;
      }
      out += netOtherAddressMarkup(d);
      out += `<p class="ui-card__note" data-net-openai-pointer>The OpenAI-compatible API has its own page: <button type="button" class="ui-btn is-quiet" data-net-action="goto-openai">OpenAI API</button></p>`;
      return out;
    }
    // ---- Reached through another address? (Tailscale, a reverse proxy) ----
    // gateway_network_v1 `tailscale` ({dns_name, ips[]} | null, from
    // `tailscale status --json`) and the addresses list: the gateway accepts
    // the origins of every address it detects (network_exposure.detected_hosts)
    // and believes a proxy on THIS computer for the client address, so LAN and
    // Tailscale need no manual origin and no nginx.
    function netOtherAddressMarkup(d) {
      const ts = d.tailscale;
      let out = `<section class="ui-net-other" data-net-other aria-labelledby="net-other-h"><div class="ui-section-title"><h3 id="net-other-h">Reached through another address?</h3><span class="ui-sub">Tailscale, a reverse proxy</span></div>`
        + `<p class="ui-card__note">Nothing to set up: the gateway accepts every address above${ts && ts.dns_name ? ", including its Tailscale name" : ""}, and a proxy on this computer passes the real client address.</p>`;
      // tailscale_https (tailscale_https.py): the gateway serves https on its
      // Tailscale name itself while it runs; this says whether it does, and why
      // not. Tailscale is OPTIONAL and never a dependency: without it, one muted
      // line offers it as the easy way to https on a machine with no domain name
      // (voice and camera on phones need https); with it, the state and the next step.
      const th = d.tailscale_https;
      if (th && th.installed === false) {
        out += `<p class="ui-card__note" data-net-tailscale-https="not-installed">No domain name for this computer? <a href="https://tailscale.com/download" target="_blank" rel="noopener">Tailscale</a> (open-source client) gives it an https address for voice and camera on phones; once installed, the gateway serves it by itself.</p>`;
      } else if (th && th.state === "active" && th.url) {
        out += `<p class="ui-card__note" data-net-tailscale-https="active">HTTPS (voice and camera on phones and other computers): <a href="${esc(th.url)}">${esc(th.url)}</a>, served by the gateway while it runs.</p>`;
      } else if (th && th.state) {
        const NET_TS_HTTPS_WORD = { off: "off", starting: "starting", taken: "set up outside the gateway", unavailable: "not available yet" };
        out += `<p class="ui-card__note" data-net-tailscale-https="${esc(th.state)}">HTTPS on the Tailscale name: ${esc(NET_TS_HTTPS_WORD[th.state] || "not served")}.${th.reason ? ` ${esc(th.reason)}` : ""}</p>`;
      }
      // R15 D1: allowed origins and proxy trust are shown IN this card (they
      // used to sit behind an "Advanced" disclosure below the page).
      return out + netProxyMarkup(d) + `</section>`;
    }
    // ---- Manual origins + proxies on other machines (inside "Reached through another address?") ----
    // gateway_network_v1 `reverse_proxy`: {allowed_origins: {value[],
    // source: setting|env|default, overridden_by_env, env_name?, env_value?,
    // effective[], builtin[], self_origins[], applies: "live", warnings[],
    // note?}, trust_proxy: {value, source, overridden_by_env, effective,
    // applies, note?, warning?}}. Saved through the same door as the mode:
    // POST /network {allowed_origins} | {trust_proxy} -> 200 {changed{field:
    // {applies: live|restart|overridden_by_env}}} | 400 {errors[{value, error}]}.
    // Validation lives in ONE place, the gateway (network_exposure.
    // normalize_origin): the console, the TUI and the CLI show its words
    // verbatim (identical semantics and messages on every door).
    function netProxySourceText(f) {
      if (!f) return "";
      if (f.overridden_by_env) return uiPill("Set by the environment", "warn", `This gateway was started with ${f.env_name || "an environment value"}: it decides until the gateway starts without it.`);
      if (f.source === "setting") return uiPill("Saved setting", "info");
      return uiPill("Default", "muted");
    }
    function netProxyMarkup(d) {
      const rp = d && d.reverse_proxy;
      if (!rp || !rp.allowed_origins || !rp.trust_proxy) return "";
      const o = rp.allowed_origins, t = rp.trust_proxy;
      const admin = !!d.writable;
      const conf = d.configured || {};
      const p = netStore.proxy;
      const value = Array.isArray(o.value) ? o.value : [];
      const busy = !!p.saving || !admin;
      const chipWarn = (x) => x === "*" || x.includes("://*.") || /:\*$/.test(x) || (/^http:\/\//.test(x) && !/^http:\/\/(localhost|127\.|\[::1\])/.test(x));
      let out = `<div class="ui-net-proxy" data-net-proxy>`
        + (o.overridden_by_env || t.overridden_by_env ? `<p class="ui-net-proxy__env">${uiPill("Environment override", "warn")}</p>` : "")
        + `<div class="ui-net-proxy__body"><div class="ui-net-proxy__grid">`;
      // Browser origins.
      out += `<section class="ui-net-proxy__field" aria-labelledby="net-origins-h"><div class="ui-net-proxy__head"><h4 id="net-origins-h">Allowed origins</h4>${netProxySourceText(o)}</div>`
        + `<p class="ui-net-proxy__text">Other web addresses whose pages may use this gateway: a proxy or tunnel with its own name, for example <code>https://gateway.example.com</code>. The addresses above need no entry.</p>`;
      if (o.overridden_by_env) {
        out += `<div class="ui-alert tone-warn" role="status" data-net-proxy-env="origins"><strong>This gateway was started with ${esc(o.env_name || "an origins list")} in its environment, so that list decides:</strong>`
          + `<span>${esc((o.env_value || []).join(", ") || "none")}. The origins below are saved and apply once the gateway is started without it.</span></div>`;
      }
      out += `<ul class="ui-chips" aria-label="Allowed browser origins">`
        + (value.length ? value.map((x) => `<li class="ui-chip${chipWarn(x) ? " is-warn" : ""}" data-net-origin="${esc(x)}"><span class="ui-chip__text" title="${esc(x)}">${esc(x)}</span>`
          + `<button type="button" class="ui-chip__x" data-net-origin-remove="${esc(x)}" aria-label="Remove ${esc(x)}"${busy ? " disabled" : ""}>&times;</button></li>`).join("")
          : `<li class="ui-chip is-muted">${o.overridden_by_env ? "None saved" : "None yet: only this computer's own pages"}</li>`)
        + `</ul>`;
      if (admin) {
        out += `<div class="ui-net-proxy__add"><input type="text" id="net-origin-input" data-net-origin-input inputmode="url" autocomplete="off" spellcheck="false" placeholder="https://gateway.example.com" value="${esc(p.draft)}" aria-label="Origin to allow" aria-describedby="net-origin-msg"${p.error ? ' aria-invalid="true"' : ""}${busy ? " disabled" : ""}>`
          + `<button type="button" class="ui-btn is-ghost" data-net-action="origin-add"${busy ? " disabled" : ""}${p.saving === "allowed_origins" ? ' aria-busy="true"' : ""}>${p.saving === "allowed_origins" ? "Saving..." : "Add origin"}</button></div>`;
      }
      out += `<p class="ui-field-msg${p.error ? " tone-err" : ""}" id="net-origin-msg" role="${p.error ? "alert" : "status"}">${esc(p.error || "")}</p>`;
      for (const w of (o.warnings || [])) out += `<p class="ui-field-msg tone-warn">${esc(w)}</p>`;
      const always = [...(o.builtin || []), ...(o.self_origins || [])];
      if (always.length && !o.overridden_by_env) out += `<p class="ui-net-proxy__text">Always allowed: ${always.map((x) => `<code>${esc(x)}</code>`).join(" ")}</p>`;
      out += `</section>`;
      // Trust proxy.
      out += `<section class="ui-net-proxy__field" aria-labelledby="net-trust-h"><div class="ui-net-proxy__head"><h4 id="net-trust-h">Client address</h4>${netProxySourceText(t)}</div>`
        + `<label class="ui-switch ui-net-proxy__switch"><input type="checkbox" role="switch" data-net-trust${t.value ? " checked" : ""}${busy ? " disabled" : ""} aria-describedby="net-trust-text net-trust-danger"><span>${p.saving === "trust_proxy" ? "Saving..." : "Trust proxies on other machines"}</span></label>`
        + `<p class="ui-net-proxy__text" id="net-trust-text">A proxy on this computer always names the real client (X-Forwarded-For), for sign-in lockouts and the audit log. On: a proxy on another machine may too.</p>`
        + `<p class="ui-net-proxy__danger" id="net-trust-danger">Only when your own proxy on that machine sits in front of every request: otherwise anyone can choose the address the gateway sees.</p>`;
      if (t.overridden_by_env) {
        out += `<div class="ui-alert tone-warn" role="status" data-net-proxy-env="trust"><strong>This gateway was started with ${esc(t.env_name || "a proxy setting")} in its environment: trust is ${t.effective ? "on" : "off"}.</strong>`
          + `<span>The switch is saved and applies once the gateway is started without it.</span></div>`;
      }
      out += `</section></div>`;
      if (p.saved) out += `<p class="ui-net-proxy__saved tone-${esc(p.saved.tone)}" role="status" data-net-proxy-saved><b>${esc(p.saved.head)}</b><span>${esc(p.saved.text)}</span></p>`;
      else if (!admin) out += `<p class="ui-net-proxy__saved" role="status"><span>Only an admin can change these.</span></p>`;
      else out += `<p class="ui-net-proxy__saved" role="status"><span>Changes apply to the next request: no restart.</span><span class="ui-advanced ui-sub">CLI: <code>abstractgateway network set --allowed-origins … --trust-proxy on|off</code></span></p>`;
      out += `</div></div>`;
      return out;
    }
    async function netProxySave(field, body) {
      const p = netStore.proxy;
      p.saving = field;
      p.saved = null;
      netRender();
      try {
        const res = await api("/api/gateway/network", { method: "POST", body: JSON.stringify(body) });
        const ch = ((res && res.changed) || {})[field];
        const label = field === "trust_proxy" ? "Trust proxy" : "Origins";
        if (!ch) p.saved = { tone: "ok", head: "Saved", text: `${label}: no change.` };
        else if (ch.applies === "overridden_by_env") p.saved = { tone: "warn", head: "Saved · not in effect", text: "The environment this gateway was started with decides until it starts without it." };
        else if (ch.applies === "restart") p.saved = { tone: "warn", head: "Saved · restart required", text: `${label} applies when the gateway restarts.` };
        else p.saved = { tone: "ok", head: "Saved · applies now", text: `${label} applies to the next request.` };
        if (field === "allowed_origins") { p.draft = ""; p.error = ""; }
      } catch (err) {
        const data = (err && err.data) || {};
        if (err && err.status === 400 && field === "allowed_origins" && data.refused_reason) {
          // The gateway's sentence verbatim: the TUI and the CLI print the same one.
          p.error = String(data.refused_reason);
        } else {
          p.saved = { tone: "err", head: "Not saved", text: String((data && data.refused_reason) || (err && err.message) || err) };
        }
      }
      p.saving = "";
      await netRefresh({ quiet: true });
      if (field === "allowed_origins" && p.error) netFocusOriginInput();
    }
    function netFocusOriginInput() {
      for (const el of netStore.views.values()) {
        const i = el && el.querySelector ? el.querySelector("[data-net-origin-input]") : null;
        if (i && i.offsetParent !== null) { i.focus(); try { i.setSelectionRange(i.value.length, i.value.length); } catch { /* not a text input */ } return; }
      }
    }
    async function netOriginAdd() {
      const p = netStore.proxy;
      const d = netStore.data;
      if (!d || !d.reverse_proxy || p.saving) return;
      const typed = String(p.draft || "").trim();
      if (!typed) { p.error = "Type an origin, for example https://gateway.example.com."; netRender(); netFocusOriginInput(); return; }
      const cur = (d.reverse_proxy.allowed_origins.value || []).slice();
      if (cur.includes(typed)) { p.error = `${typed} is already allowed.`; netRender(); netFocusOriginInput(); return; }
      p.error = "";
      await netProxySave("allowed_origins", { allowed_origins: [...cur, typed] });
    }
    async function netOriginRemove(origin) {
      const d = netStore.data;
      if (!d || !d.reverse_proxy || netStore.proxy.saving) return;
      const cur = (d.reverse_proxy.allowed_origins.value || []).filter((x) => x !== origin);
      await netProxySave("allowed_origins", { allowed_origins: cur });
    }
    function netRender() {
      for (const el of netStore.views.values()) if (el) el.innerHTML = netViewMarkup();
      renderIslands();
    }
    async function netRefresh(opts) {
      const o = opts || {};
      netStore.loading = true;
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!netStore.data) netStore.error = "";
      if (!o.quiet) netRender();
      try {
        const data = await api(`/api/gateway/network${o.lookupPublic ? "?lookup_public=1" : ""}`, { slow: !!o.lookupPublic });
        if (!data || data.schema !== "gateway_network_v1") throw new Error(`unexpected network payload (schema ${String((data && data.schema) || "none")}, expected gateway_network_v1)`);
        netStore.data = data;
        netStore.error = "";
      } catch (err) {
        netStore.error = err && err.status === 404
          ? "This gateway has no network settings yet (GET /api/gateway/network answered 404): it needs the version with network exposure."
          : String((err && err.message) || err);
      }
      netStore.loading = false;
      netRender();
    }
    async function netChoose(mode) {
      const d = netStore.data;
      if (!d || netStore.busy || netStore.restarting) return;
      const row = (d.modes || []).find((m) => m && m.id === mode) || {};
      netStore.notice = null;
      netStore.refused = null;
      netStore.confirm = null;
      if (mode === (d.configured || {}).mode) { netRender(); return; }
      if (row.allowed === false) {
        // Refused by the gateway's own check (modes[].reason/fix): say why and
        // how to fix it; nothing is sent.
        netStore.refused = { mode, reason: row.reason, fix: row.fix };
        netRender();
        return;
      }
      await netPost({ mode }, mode);
    }
    async function netPost(body, mode) {
      netStore.busy = mode;
      netRender();
      try {
        const res = await api("/api/gateway/network", { method: "POST", body: JSON.stringify(body) });
        const conf = (res && res.configured) || {};
        netStore.confirm = null;
        // Pending a restart, the restart box below says it (with the button
        // or the reason); otherwise the change is already live.
        const pinned = !!(res && res.effective && (res.effective.pinned_by_cli || res.effective.overridden_by_cli));
        netStore.notice = res && (res.restart_required || pinned) ? null : { tone: "ok", text: `Saved: ${conf.label || mode}. The gateway already runs this way.` };
      } catch (err) {
        const data = (err && err.data) || {};
        if (err && err.status === 409 && data.reason_code === "acknowledgement_required") {
          netStore.confirm = { mode, reason: data.refused_reason || "", warnings: Array.isArray(data.warnings) ? data.warnings : [] };
        } else if (err && err.status === 409) {
          netStore.refused = { mode, reason: data.refused_reason || String(err.message || err), fix: data.fix || "", details: uiErrorDetails(err) };
        } else {
          netStore.notice = { tone: "err", text: `Could not change who can reach this gateway: ${String((err && err.message) || err)}`, details: uiErrorDetails(err) };
        }
      }
      netStore.busy = "";
      await netRefresh();
    }
    async function netRestart() {
      netStore.restarting = true;
      netStore.notice = { tone: "info", text: "Restarting the gateway... this page reconnects by itself." };
      netRender();
      let res = null;
      try {
        res = await api("/api/gateway/network/restart", { method: "POST", body: JSON.stringify({}) });
      } catch (err) {
        netStore.restarting = false;
        netStore.notice = { tone: "err", text: `The gateway did not restart: ${String((err && err.message) || err)}`, details: uiErrorDetails(err) };
        netRender();
        return;
      }
      const next = (res && res.next) || {};
      const deadline = Date.now() + 90000;
      await new Promise((r) => setTimeout(r, 2000));
      while (Date.now() < deadline) {
        try {
          const d = await api("/api/gateway/network", { timeoutMs: 4000 });
          if (d && d.schema === "gateway_network_v1" && !d.restart_required) {
            netStore.data = d;
            netStore.restarting = false;
            netStore.notice = { tone: "ok", text: `Restarted: ${(d.effective || {}).label || "the new setting"} on port ${(d.effective || {}).port || ""} is live.` };
            netRender();
            return;
          }
        } catch { /* still restarting */ }
        await new Promise((r) => setTimeout(r, 1500));
      }
      netStore.restarting = false;
      netStore.notice = { tone: "warn", text: "The gateway has not answered on this address yet.", hint: next.reconnect_url ? `If the port changed, open ${next.reconnect_url}/console.` : "Check the gateway window or its icon (menu bar on macOS, notification area on Windows)." };
      netRender();
    }
    async function netAction(action) {
      if (action === "refresh") { netStore.notice = null; netStore.refused = null; await netRefresh(); return; }
      if (action === "ack-cancel") { netStore.confirm = null; netRender(); return; }
      if (action === "ack-internet") { const m = (netStore.confirm && netStore.confirm.mode) || "internet"; await netPost({ mode: m, acknowledge_internet: true }, m); return; }
      if (action === "restart") { await netRestart(); return; }
      if (action === "origin-add") { await netOriginAdd(); return; }
      if (action === "goto-openai") { setActiveTab("openai"); openCoreTab("openai"); return; }
      if (action === "lookup-public") { netStore.publicLoading = true; netRender(); await netRefresh({ lookupPublic: true }); netStore.publicLoading = false; netRender(); }
    }
    function mountNetworkPanel(key, el) {
      if (!el) return;
      netStore.views.set(key, el);
      el.onclick = (event) => {
        const t = event && event.target && event.target.closest ? event.target : null;
        if (!t) return;
        const copy = t.closest("[data-net-copy]");
        if (copy) { uiCopy(copy.dataset.netCopy); return; }
        const mode = t.closest("[data-net-mode]");
        if (mode && !mode.disabled) { netChoose(mode.dataset.netMode); return; }
        const rm = t.closest("[data-net-origin-remove]");
        if (rm && !rm.disabled) { netOriginRemove(rm.dataset.netOriginRemove); return; }
        const act = t.closest("[data-net-action]");
        if (act && !act.disabled) netAction(act.dataset.netAction);
      };
      // Reverse proxy: the typed origin (no re-render per key), the trust
      // switch, and the disclosure's open state (kept across re-renders).
      el.oninput = (event) => {
        const i = event && event.target && event.target.matches && event.target.matches("[data-net-origin-input]") ? event.target : null;
        if (!i) return;
        netStore.proxy.draft = i.value;
        if (netStore.proxy.error) {
          netStore.proxy.error = "";
          i.removeAttribute("aria-invalid");
          const msg = el.querySelector("#net-origin-msg");
          if (msg) { msg.textContent = ""; msg.className = "ui-field-msg"; msg.setAttribute("role", "status"); }
        }
      };
      el.onchange = (event) => {
        const c = event && event.target && event.target.matches && event.target.matches("[data-net-trust]") ? event.target : null;
        if (!c || c.disabled) return;
        netProxySave("trust_proxy", { trust_proxy: !!c.checked });
      };
      // Arrow keys move through the three modes (radio-group convention);
      // Enter/Space choose one (native buttons).
      el.onkeydown = (event) => {
        if (event && event.key === "Enter" && event.target && event.target.matches && event.target.matches("[data-net-origin-input]")) {
          event.preventDefault();
          netOriginAdd();
          return;
        }
        const cur = event && event.target && event.target.closest ? event.target.closest("[data-net-mode]") : null;
        if (!cur || !["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(event.key)) return;
        const all = Array.from(el.querySelectorAll("[data-net-mode]"));
        const i = all.indexOf(cur);
        const next = all[(i + (event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : all.length - 1)) % all.length];
        if (next) { event.preventDefault(); all.forEach((b) => b.setAttribute("tabindex", b === next ? "0" : "-1")); next.focus(); }
      };
      netRender();
      netRefresh();
    }
    function unmountNetworkPanel(key) { netStore.views.delete(key); }
    // ---- OpenAI API page (sidebar MODELS, after Providers) ----
    // Contract gateway_openai_api_v1 (routes/core_endpoint.py): GET
    // /openai-api -> everyone: {role: admin|user, writable, enabled, running,
    // base_url, key{own_token, user_id, fingerprint, allowed}, docs{openai_api,
    // abstractcore}, support, example_model}; an admin also gets {access:
    // token|open, reach, reach_options[{id,label,selected,available,reason?,
    // shown?}], open_account, open_account_options[{id,label,available,
    // selected,reason?}], warnings[{id,tone,text}], listener, tailscale,
    // open_requests}. GET /openai-api/logs -> {rows[], scope: all|own}; GET
    // /openai-api/logs/{request_id} -> {row{..., request, response}} (keys and
    // tokens removed when recorded). Admin: POST /admin/core-endpoint
    // {enabled?|access?|reach?|open_account?|owner_reveal?} applies immediately; POST
    // /admin/core-endpoint/restart; POST /admin/core-endpoint/check. Every
    // sentence about access comes from the gateway; the page lays it out.
    //
    // API keys (round 16, backlog 1000): named keys of the signed-in account, valid
    // at /v1 only. GET /me/openai-keys -> {keys: [{label, fingerprint, created_at,
    // created_by, last_used_at, last_client, revealable}]}; POST /me/openai-keys
    // {label} -> {key, item}: the new key is copied to the clipboard at once and
    // stays shown (Copy, Hide) until Hide -- a re-render, a resize or leaving the
    // page never loses it. POST /me/openai-keys/{fp}/reveal -> {key, item}: the
    // OWNER's key again (each reveal audited), offered while `owner_reveal` (the
    // admin setting "API keys can be revealed by their owner", default on) is on
    // and the key is `revealable`; off = show-once. The examples carry the shown
    // key (`<your key>` until one is made or revealed).
    // DELETE /me/openai-keys/{fingerprint} revokes at once. The gateway token is
    // not offered as a key any more (it still works at /v1 for compatibility).
    // Sign-in still keeps the typed token in this browser (operator ruling 1001
    // Q5 "Keep as today": sessionStorage; localStorage with "Remember this
    // browser"); this page no longer shows it.
    const OAI_KEY_STORE = "abstractgateway.console.openai.key";
    const OAI_AUTH = [
      { id: "token", label: "Protected (API key)", text: "Apps send an API key made on this page." },
      { id: "open", label: "Open (no key)", text: "Apps connect without a key. Cloud providers still need one." },
    ];
    const OAI_REACH_TEXT = {
      machine: "Apps on this computer.",
      network: "Also phones and computers on your Wi-Fi or office network.",
      tailnet: "Also your devices on Tailscale.",
      anywhere: "Also the internet, through your proxy or tunnel.",
    };
    const OAI_SNIPPETS = [["curl", "curl"], ["python", "Python"], ["js", "JavaScript"]];
    const OAI_LOG_REFRESH_MS = 5000;
    const OAI_KEY_PLACEHOLDER = "<your key>";
    const OAI_COPIED_MS = 2000;
    const oaiStore = { data: null, error: "", loading: false, busy: "", notice: null, checks: null, logs: null, logsScope: "", logsError: "",
      snippet: "curl", views: new Map(), confirmKey: false, timer: null, reveal: false, keyCheck: "", keyNotice: null,
      open: new Set(), details: new Map(),
      // Named API keys: the list, the New key form (label), the key shown (made or revealed:
      // {key, item, kind: "made"|"revealed", copied}; kept until Hide), the revoke being confirmed,
      // the Copy button showing "Copied" (its id) and its timer.
      keys: null, keysError: "", keyForm: false, keyLabel: "", made: null, confirmRevoke: "", copied: "", copiedTimer: null };
    function oaiStorages() {
      const out = [];
      try { if (typeof sessionStorage !== "undefined" && sessionStorage) out.push(sessionStorage); } catch {}
      try { if (typeof localStorage !== "undefined" && localStorage) out.push(localStorage); } catch {}
      return out;
    }
    // Called by sign-in (console.py login) and by New key: this person's token, kept in this browser only.
    function oaiKeepToken(user, token, remember) {
      const value = JSON.stringify({ u: String(user || ""), t: String(token || "") });
      try { sessionStorage.setItem(OAI_KEY_STORE, value); } catch {}
      try { if (remember) localStorage.setItem(OAI_KEY_STORE, value); else localStorage.removeItem(OAI_KEY_STORE); } catch {}
      oaiStore.keyCheck = "";
    }
    function oaiForgetToken() {
      for (const s of oaiStorages()) { try { s.removeItem(OAI_KEY_STORE); } catch {} }
      oaiStore.keyCheck = "";
      oaiStore.reveal = false;
    }
    // The example request with the key shown on this page (made or revealed) in clear, else
    // <your key>; what Copy example puts on the clipboard is exactly what is shown.
    function oaiSnippet(kind, d) {
      const base = String(d.base_url || "");
      const made = oaiStore.made && oaiStore.made.key ? String(oaiStore.made.key) : "";
      const open = d.access === "open" && !made;
      const key = open ? "not-needed" : (made || OAI_KEY_PLACEHOLDER);
      const model = d.example_model || "provider/model";
      if (kind === "python") {
        return `from openai import OpenAI\n\nclient = OpenAI(base_url="${base}", api_key="${key}")\nreply = client.chat.completions.create(\n    model="${model}",\n    messages=[{"role": "user", "content": "Hello"}],\n)\nprint(reply.choices[0].message.content)`;
      }
      if (kind === "js") {
        return `import OpenAI from "openai";\n\nconst client = new OpenAI({ baseURL: "${base}", apiKey: "${key}" });\nconst reply = await client.chat.completions.create({\n  model: "${model}",\n  messages: [{ role: "user", content: "Hello" }],\n});\nconsole.log(reply.choices[0].message.content);`;
      }
      return `curl ${base}/chat/completions \\\n  -H "Authorization: Bearer ${key}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"model": "${model}", "messages": [{"role": "user", "content": "Hello"}]}'`;
    }
    function oaiSeg(name, label, options, current, opts) {
      return `<div class="ui-seg oai-seg" role="radiogroup" aria-label="${esc(label)}">` + options.map((o) => {
        const on = o.id === current;
        const busy = oaiStore.busy === `${name}:${o.id}`;
        const locked = o.available === false;
        const off = !opts.writable || !!oaiStore.busy || (locked && !on);
        return `<button type="button" role="radio" class="ui-seg__opt${on ? " is-on" : ""}${locked ? " is-locked" : ""}" data-oai-${name}="${esc(o.id)}" aria-checked="${on ? "true" : "false"}" tabindex="${on ? "0" : "-1"}"${off ? " disabled" : ""}${busy ? ' aria-busy="true"' : ""}${locked && o.reason ? ` title="${esc(o.reason)}"` : ""}>`
          + `<span class="ui-seg__title">${esc(busy ? "Saving..." : o.label)}</span>`
          + `<span class="ui-seg__text">${esc(locked && o.reason ? o.reason : (o.text || ""))}</span></button>`;
      }).join("") + `</div>`;
    }
    function oaiCopyButton(value, label) {
      return `<button type="button" class="ui-btn is-ghost ui-addr__copy" data-oai-copy="${esc(value)}" aria-label="Copy ${esc(label)}">Copy</button>`;
    }
    // A Copy button's label: "Copied" for 2 s after its copy succeeded.
    function oaiCopyLabel(id) { return oaiStore.copied === id ? "Copied" : "Copy"; }
    // Copy `text`; on success the button `id` says Copied for 2 s. Resolves true/false.
    async function oaiCopyText(text, id) {
      let ok = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(String(text)); ok = true; }
      } catch { ok = false; }
      if (!ok) ok = uiExecCopy(String(text));
      if (!ok) { uiToast("Copy failed — select and copy"); return false; }
      if (id) {
        oaiStore.copied = id;
        if (oaiStore.copiedTimer) clearTimeout(oaiStore.copiedTimer);
        oaiStore.copiedTimer = setTimeout(() => { oaiStore.copied = ""; oaiStore.copiedTimer = null; oaiRender(); }, OAI_COPIED_MS);
        oaiRender();
      }
      return true;
    }
    function oaiStatusCard(d) {
      const admin = d.role === "admin";
      const off = !admin || !!oaiStore.busy;
      let out = `<article class="ui-card oai-card" data-oai-card="status"><div class="ui-card__head"><div class="ui-card__titles"><h3 class="ui-card__title">Status</h3>`
        + `<p class="ui-card__note">One address for every OpenAI-compatible app.</p></div>${uiPill(d.running ? "Running" : "Stopped", d.running ? "ok" : "muted")}</div>`
        + `<ul class="ui-addr-list"><li class="ui-addr"><div class="ui-addr__text"><span class="ui-addr__label">Base URL</span><code class="ui-ellip is-block" data-oai-base title="${esc(d.base_url)}">${esc(d.base_url)}</code></div>`
        + `<div class="ui-addr__side">${oaiCopyButton(d.base_url, "base URL")}</div></li></ul>`;
      if (!admin) {
        return out + `<p class="ui-card__note" data-oai-user-status>${d.running ? "Apps can connect now." : "Stopped: apps can't connect."} Only an admin can start or stop it.</p></article>`;
      }
      out += `<div class="ui-toolbar oai-controls"><label class="ui-switch" title="Answer OpenAI API requests at the base URL"><input type="checkbox" role="switch" data-oai-enabled aria-describedby="oai-enabled-help"${d.enabled ? " checked" : ""}${off ? " disabled" : ""}><span>${oaiStore.busy === "enabled" ? "Saving..." : "Endpoint"}</span></label>`
        + `<button type="button" class="ui-btn is-ghost" data-oai-action="restart" title="End open requests and keep serving"${off || !d.enabled ? " disabled" : ""}${oaiStore.busy === "restart" ? ' aria-busy="true"' : ""}>${oaiStore.busy === "restart" ? "Restarting..." : "Restart"}</button>`
        + `<button type="button" class="ui-btn is-ghost" data-oai-action="check" title="Check settings, Core and models"${oaiStore.busy ? " disabled" : ""}${oaiStore.busy === "check" ? ' aria-busy="true"' : ""}>${oaiStore.busy === "check" ? "Checking..." : "Check setup"}</button>`
        + `</div><p class="ui-card__note" id="oai-enabled-help">Endpoint: answers apps at this address. Restart ends open requests.</p>`;
      if (Array.isArray(oaiStore.checks)) {
        out += `<ul class="oai-checks" data-oai-checks>${oaiStore.checks.map((c) => `<li class="oai-check tone-${c.ok === true ? "ok" : c.ok === false ? "err" : "warn"}">${uiPill(c.ok === true ? "OK" : c.ok === false ? "Fix" : "Note", c.ok === true ? "ok" : c.ok === false ? "err" : "warn")}<span>${esc(c.text)}</span></li>`).join("")}</ul>`;
      }
      return out + `</article>`;
    }
    function oaiWhen(ts) {
      if (!ts) return "";
      try { const t = new Date(ts); return isNaN(t.getTime()) ? String(ts) : t.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }); } catch { return String(ts); }
    }
    function oaiKeyRow(d) {
      const k = d.key || {};
      const out = `<li class="ui-addr" data-oai-key><div class="ui-addr__text"><span class="ui-addr__label">API keys</span>`;
      if (!k.named_keys) {
        return out + `<span>The gateway admin token</span><span class="ui-addr__note">The token this gateway was started with. Named keys belong to an account: sign in with one to make them.</span></div></li>`;
      }
      return out + `<span class="ui-addr__note">One key can serve every app. Separate keys are optional: make one per app only to revoke an app on its own. A key works only at this base URL and acts as you.</span></div>`
        + `<div class="ui-addr__side"><button type="button" class="ui-btn is-ghost" data-oai-action="new-key"${oaiStore.busy || oaiStore.keyForm ? " disabled" : ""}>New key</button></div></li>`;
    }
    function oaiKeyFormMarkup() {
      const busy = oaiStore.busy === "new-key";
      return `<form class="oai-keyform" data-oai-key-form autocomplete="off"><label class="oai-field__title" for="oai-key-label">Name</label>`
        + `<input id="oai-key-label" data-oai-key-label maxlength="80" placeholder="For example: laptop Cursor" value="${esc(oaiStore.keyLabel)}" aria-describedby="oai-key-label-help"${busy ? " disabled" : ""}>`
        + `<p class="ui-card__note" id="oai-key-label-help">Name it after the app that will use it, so the request log shows which app called.</p>`
        + `<div class="ui-toolbar"><button type="submit" class="ui-btn is-primary" data-oai-key-make${busy ? ' disabled aria-busy="true"' : ""}>${busy ? "Making..." : "Make key"}</button>`
        + `<button type="button" class="ui-btn is-ghost" data-oai-action="new-key-no"${busy ? " disabled" : ""}>Cancel</button></div></form>`;
    }
    // The key shown on the page (made or revealed): the sentence, the key, Copy (kit tooltip,
    // "Copied" for 2 s) and Hide. Kept in oaiStore until Hide: re-renders and resizes never lose it.
    function oaiMadeMarkup(d) {
      const m = oaiStore.made;
      const label = esc(m.item.label);
      let head;
      if (m.kind === "revealed") head = `Key “${label}”. Each reveal is noted in the audit log.`;
      else if (m.copied) head = `Key “${label}” made and copied to the clipboard.`;
      else head = `Key “${label}” made. Use Copy to put it on the clipboard.`;
      const policy = m.kind === "revealed" ? ""
        : (d.owner_reveal !== false && m.item.revealable
          ? `<span data-oai-made-policy>You can reveal it again any time under Your API keys.</span>`
          : `<span data-oai-made-policy>Keep it somewhere safe: this gateway shows a key only once.</span>`);
      return `<div class="ui-alert tone-ok oai-made" role="status" data-oai-made="${esc(m.kind)}"><strong>${head}</strong>${policy}`
        + `<code class="ui-ellip is-block oai-key" data-oai-made-key>${esc(m.key)}</code>`
        + `<div class="ui-toolbar"><button type="button" class="ui-btn is-ghost ui-addr__copy" data-oai-action="copy-made" aria-label="Copy the API key" data-af-tip="Copy the API key">${oaiCopyLabel("made")}</button>`
        + `<button type="button" class="ui-btn is-ghost" data-oai-action="made-done">Hide</button></div></div>`;
    }
    // Why a key can't be revealed (or copied) now, or "" when it can.
    function oaiRevealRefusal(d, key) {
      if (d.owner_reveal === false) return "Revealing keys is turned off on this gateway: make a new key if you lost this one.";
      if (key.reveal_unavailable) return key.reveal_unavailable;  // the gateway's sentence (round 16: key moved off the keychain)
      if (!key.revealable) return "Made while revealing was off: the gateway keeps only its hash. Make a new key if you lost it.";
      return "";
    }
    function oaiKeysMarkup(d) {
      if (!(d.key || {}).named_keys) return "";
      let out = "";
      if (oaiStore.keyForm) out += oaiKeyFormMarkup();
      if (oaiStore.made) out += oaiMadeMarkup(d);
      if (oaiStore.keysError) out += `<div class="ui-alert tone-err" role="alert"><strong>Could not read your API keys.</strong><span>${esc(oaiStore.keysError)}</span></div>`;
      const keys = Array.isArray(oaiStore.keys) ? oaiStore.keys : null;
      if (!keys) return out + (oaiStore.keysError ? "" : uiLoading("Reading your API keys…"));
      if (!keys.length) return out + `<div class="ui-empty" data-oai-keys-empty>No API keys yet. Make one with New key: one key can serve every app.</div>`;
      out += `<ul class="oai-keys" data-oai-keys aria-label="Your API keys">`;
      for (const key of keys) {
        const fp = String(key.fingerprint || "");
        const used = key.last_used_at ? `Last used ${oaiWhen(key.last_used_at)}${key.last_client ? ` from ${key.last_client}` : ""}` : "Never used";
        const confirming = oaiStore.confirmRevoke === fp;
        const busy = oaiStore.busy === `revoke:${fp}`;
        out += `<li class="oai-keyrow" data-oai-keyrow="${esc(fp)}"><div class="oai-keyrow__text"><span class="oai-keyrow__label">${esc(key.label)}</span>`
          + `<span class="ui-card__note">Created ${esc(oaiWhen(key.created_at))} · ${esc(used)} · <code title="Fingerprint: the first 12 hex digits of the key's SHA-256">${esc(fp)}</code></span></div>`
          + `<div class="oai-keyrow__side ui-toolbar">${oaiKeyRowButtons(d, key, fp)}<button type="button" class="ui-btn is-ghost" data-oai-revoke="${esc(fp)}" data-af-tip="Revoke this key: apps using it stop working at once"${oaiStore.busy || confirming ? " disabled" : ""}>Revoke</button></div>`;
        if (confirming) {
          out += `<div class="ui-confirm oai-keyrow__confirm" role="alertdialog" aria-label="Revoke ${esc(key.label)}"><p>Revoke “${esc(key.label)}”? Apps using it stop working at once. This can't be undone; you can make a new key.</p>`
            + `<div class="ui-toolbar"><button type="button" class="ui-btn is-danger" data-oai-revoke-yes="${esc(fp)}"${busy ? ' disabled aria-busy="true"' : ""}>${busy ? "Revoking..." : "Revoke"}</button><button type="button" class="ui-btn is-ghost" data-oai-action="revoke-no"${busy ? " disabled" : ""}>Cancel</button></div></div>`;
        }
        out += `</li>`;
      }
      return out + `</ul>`;
    }
    // Reveal (eye icon) and Copy for one of the caller's keys. A key that can't be revealed keeps
    // both buttons, aria-disabled with the reason as the kit tooltip (a press says it).
    function oaiKeyRowButtons(d, key, fp) {
      const why = oaiRevealRefusal(d, key);
      const busy = oaiStore.busy === `reveal:${fp}` || oaiStore.busy === `copy:${fp}`;
      const off = why ? ' aria-disabled="true"' : "";
      const revealTip = why || "Reveal this key: only you can, and each reveal is noted in the audit log";
      const copyTip = why || "Copy this key to the clipboard (a reveal, noted in the audit log)";
      return `<button type="button" class="ui-btn is-ghost ui-icon-btn" data-oai-reveal="${esc(fp)}" aria-label="Reveal ${esc(key.label)}" data-af-tip="${esc(revealTip)}"${off}${busy || oaiStore.busy ? " disabled" : ""}><span class="button-icon" aria-hidden="true">${ICONS.eye}</span></button>`
        + `<button type="button" class="ui-btn is-ghost" data-oai-copy-key="${esc(fp)}" aria-label="Copy ${esc(key.label)}" data-af-tip="${esc(copyTip)}"${off}${busy || oaiStore.busy ? " disabled" : ""}>${oaiCopyLabel(`key:${fp}`)}</button>`;
    }
    function oaiConnectCard(d) {
      const k = d.key || {};
      let out = `<article class="ui-card oai-card" data-oai-card="connect"><div class="ui-card__head"><div class="ui-card__titles"><h3 class="ui-card__title">Connect your app</h3>`
        + `<p class="ui-card__note">Paste these two values into any OpenAI SDK or app.</p></div></div>`;
      if (k.allowed === false) {
        out += `<div class="ui-alert tone-warn" role="status" data-oai-off-for-you><strong>The OpenAI API is off for your account.</strong><span>An admin can turn it on in Accounts.</span></div>`;
      }
      out += `<ul class="ui-addr-list"><li class="ui-addr"><div class="ui-addr__text"><span class="ui-addr__label">Base URL</span><code class="ui-ellip is-block" title="${esc(d.base_url)}">${esc(d.base_url)}</code></div>`
        + `<div class="ui-addr__side">${oaiCopyButton(d.base_url, "base URL")}</div></li>${oaiKeyRow(d)}</ul>`;
      out += oaiKeysMarkup(d);
      if (oaiStore.keyNotice) {
        const n = oaiStore.keyNotice;
        out += `<div class="ui-alert tone-${esc(n.tone)}" role="${n.tone === "err" ? "alert" : "status"}" data-oai-key-notice><strong>${esc(n.text)}</strong></div>`;
      }
      if (d.access === "open") out += `<p class="ui-card__note" data-oai-open-note>Open mode: SDKs still ask for a key; any text works, for example <code>not-needed</code>.</p>`;
      return out + `<p class="ui-card__note">Model names are <code>provider/model</code>, as listed at <code>/v1/models</code>.</p></article>`;
    }
    function oaiOpenAccountField(d) {
      const opts = Array.isArray(d.open_account_options) ? d.open_account_options : [];
      const busy = oaiStore.busy === "open_account";
      const options = opts.map((o) => `<option value="${esc(o.id)}"${o.selected ? " selected" : ""}${o.available === false && !o.selected ? " disabled" : ""}>${esc(o.label)}${o.available === false ? ` — ${esc(o.reason || "unavailable")}` : ""}</option>`).join("");
      return `<div class="oai-field" data-oai-open-account-field><label class="oai-field__title" for="oai-open-account">Requests without a key run as</label>`
        + `<select id="oai-open-account" data-oai-open-account aria-describedby="oai-open-account-help"${busy || oaiStore.busy ? " disabled" : ""}>${options}</select>`
        + `<p class="ui-card__note" id="oai-open-account-help">Guest may use the models (chat, embeddings, speech, images) with no tools, files or attachments. An account brings its own models and providers, and its requests show in its log. Never an admin.</p></div>`;
    }
    function oaiAccessCard(d) {
      const reach = (Array.isArray(d.reach_options) ? d.reach_options : []).filter((o) => o.shown !== false)
        .map((o) => ({ ...o, text: OAI_REACH_TEXT[o.id] || "" }));
      let out = `<article class="ui-card oai-card oai-card--wide" data-oai-card="access"><div class="ui-card__head"><div class="ui-card__titles"><h3 class="ui-card__title">Access</h3>`
        + `<p class="ui-card__note">Changes apply immediately. Who may use the API with their own key: the OpenAI API switch of each account, in Accounts.</p></div></div>`
        + `<div class="oai-field"><h4 class="oai-field__title" id="oai-auth-h">Authentication</h4>${oaiSeg("access", "Authentication", OAI_AUTH, d.access, { writable: true })}</div>`;
      if (d.access === "open") out += oaiOpenAccountField(d);
      out += `<div class="oai-field"><h4 class="oai-field__title" id="oai-reach-h">Who can connect</h4>${oaiSeg("reach", "Who can connect", reach, d.reach, { writable: true })}</div>`;
      for (const w of (Array.isArray(d.warnings) ? d.warnings : [])) {
        out += `<div class="ui-alert tone-${esc(w.tone === "warn" ? "warn" : "info")}" role="status" data-oai-warning="${esc(w.id)}"><strong>${esc(w.text)}</strong>`
          + (w.id === "listener" ? `<div class="ui-card__actions"><button type="button" class="ui-btn is-ghost" data-oai-action="goto-network">Network</button></div>` : "") + `</div>`;
      }
      const revealBusy = oaiStore.busy === "owner_reveal";
      out += `<div class="oai-field" data-oai-owner-reveal-field><h4 class="oai-field__title">API keys</h4>`
        + `<label class="ui-switch"><input type="checkbox" role="switch" data-oai-owner-reveal aria-describedby="oai-owner-reveal-help"${d.owner_reveal !== false ? " checked" : ""}${oaiStore.busy ? " disabled" : ""}><span>${revealBusy ? "Saving..." : "API keys can be revealed by their owner"}</span></label>`
        + `<p class="ui-card__note" id="oai-owner-reveal-help">On: each person can reveal their own keys again (kept encrypted, with the key in the data folder; each reveal is audited). Off: a key is shown once, when it is made, and the gateway keeps only its hash; turning it off erases the stored keys.</p></div>`;
      if (oaiStore.notice) {
        const n = oaiStore.notice;
        out += `<div class="ui-alert tone-${esc(n.tone)}" role="${n.tone === "err" ? "alert" : "status"}" data-oai-notice><strong>${esc(n.text)}</strong></div>`;
      }
      return out + `</article>`;
    }
    function oaiDocsCard(d) {
      const docs = d.docs || {};
      const tabs = OAI_SNIPPETS.map(([id, label]) => `<button type="button" role="tab" class="ui-btn ${oaiStore.snippet === id ? "is-primary" : "is-ghost"}" data-oai-snippet="${id}" aria-selected="${oaiStore.snippet === id ? "true" : "false"}">${label}</button>`).join("");
      const kept = !!(oaiStore.made && oaiStore.made.key);
      return `<article class="ui-card oai-card" data-oai-card="docs"><div class="ui-card__head"><div class="ui-card__titles"><h3 class="ui-card__title">Docs</h3>`
        + `<p class="ui-card__note">What is supported, and a first request with your base URL and key.</p></div></div>`
        + `<ul class="oai-links"><li><a href="${esc(docs.openai_api || "#")}" target="_blank" rel="noopener">OpenAI API compatibility</a> <span class="ui-card__note">endpoints and parameters this gateway supports</span></li>`
        + `<li><a href="${esc(docs.abstractcore || "#")}" target="_blank" rel="noopener">AbstractCore server</a> <span class="ui-card__note">the engine behind it</span></li></ul>`
        + oaiSupportMarkup(d.support)
        + `<div class="ui-toolbar oai-tabs" role="tablist" aria-label="Example">${tabs}</div>`
        + `<pre class="ui-log oai-snippet" data-oai-code>${esc(oaiSnippet(oaiStore.snippet, d))}</pre>`
        + `<div class="ui-toolbar"><button type="button" class="ui-btn is-ghost" data-oai-copy-snippet data-af-tip="Copy this example, key included">${oaiStore.copied === "snippet" ? "Copied" : "Copy example"}</button>`
        + (kept ? `<span class="ui-card__note" data-oai-snippet-note>The examples use your key “${esc(oaiStore.made.item.label)}”.</span>`
          : (d.access === "open" ? "" : `<span class="ui-card__note" data-oai-snippet-note>&lt;your key&gt; is filled in when you make or reveal a key under Your API keys.</span>`)) + `</div></article>`;
    }
    function oaiSupportMarkup(sp) {
      if (!sp) return "";
      const row = (label, items, cls) => (Array.isArray(items) && items.length
        ? `<p class="oai-support ${cls}"><b>${esc(label)}</b> ${items.map((x) => esc(x)).join(" · ")}</p>` : "");
      return `<div class="oai-supports" data-oai-support>${row("Supported:", sp.tested, "is-ok")}${row("Also served, with an engine set up:", sp.served, "")}${row("Not yet:", sp.not_yet, "is-muted")}</div>`;
    }
    function oaiTime(ts) {
      try { const t = new Date(ts); return isNaN(t.getTime()) ? String(ts || "") : t.toLocaleTimeString(); } catch { return String(ts || ""); }
    }
    function oaiJson(side) {
      if (!side) return "Not recorded.";
      if (side.body !== undefined) return JSON.stringify(side.body, null, 2);
      if (typeof side.text === "string") return side.text;
      if (side.omitted) return `Not kept: ${side.omitted} (${side.bytes} bytes).`;
      return side.bytes === 0 ? "Empty." : "Not recorded.";
    }
    function oaiSideMarkup(label, side, rid, which) {
      const size = side && typeof side.bytes === "number" ? `${side.bytes} bytes` : "";
      const note = side && side.truncated ? " · first 256 KB shown" : "";
      const stream = which === "response" && side && side.body && side.body.assembled_from_stream ? ` · assembled from ${side.body.assembled_from_stream} stream events` : "";
      return `<section class="oai-record"><div class="oai-record__head"><h4>${esc(label)}</h4><span class="ui-card__note">${esc(size + note + stream)}</span>`
        + `<button type="button" class="ui-btn is-ghost" data-oai-copy-record="${esc(rid)}" data-oai-side="${which}">Copy</button></div>`
        + `<pre class="ui-log oai-json" data-oai-json="${which}">${esc(oaiJson(side))}</pre></section>`;
    }
    function oaiDetailMarkup(r) {
      const det = oaiStore.details.get(r.request_id);
      let body;
      if (!det) body = uiLoading("Reading the request…");
      else if (det.error) body = `<div class="ui-alert tone-err" role="alert"><strong>Could not read this request.</strong><span>${esc(det.error)}</span></div>`;
      else {
        const row = det.row;
        const facts = [`${row.method || ""} ${row.path || ""}`.trim(), row.client ? `as ${row.client}` : "", row.key_label ? `key “${row.key_label}”` : "", row.ip || "", row.user_agent || ""].filter(Boolean).join(" · ");
        body = `<p class="ui-card__note oai-record__facts">${esc(facts)}. Keys and tokens were removed when this was recorded.</p>`
          + `<div class="oai-records">${oaiSideMarkup("Request", row.request, r.request_id, "request")}${oaiSideMarkup("Response", row.response, r.request_id, "response")}</div>`
          + `<div class="ui-toolbar">${row.observer_path
            ? `<a class="ui-btn is-ghost" href="${esc(row.observer_path)}" target="_blank" rel="noopener" data-oai-observer>Open in Observer</a>`
            : `<button type="button" class="ui-btn is-ghost" disabled title="This request was not part of a run" data-oai-observer>Open in Observer</button><span class="ui-card__note">Not part of a run: Observer shows the requests that a run made.</span>`}</div>`;
      }
      return `<tr class="oai-detail" data-oai-detail="${esc(r.request_id)}"><td colspan="7" data-label="">${body}</td></tr>`;
    }
    function oaiLogsCard() {
      const rows = Array.isArray(oaiStore.logs) ? oaiStore.logs : null;
      let out = `<article class="ui-card oai-card oai-card--wide" data-oai-card="logs"><div class="ui-card__head"><div class="ui-card__titles"><h3 class="ui-card__title">Recent requests</h3>`
        + `<p class="ui-card__note">${oaiStore.logsScope === "own" ? "Your requests, newest first." : "Every account's requests, newest first."} Open a row to see the request and the response. Refreshes every 5 s; kept as long as the audit log.</p></div></div>`;
      if (oaiStore.logsError) out += `<div class="ui-alert tone-err" role="alert"><strong>Could not read the request log.</strong><span>${esc(oaiStore.logsError)}</span></div>`;
      if (!rows) return out + uiLoading("Reading the log…") + `</article>`;
      if (!rows.length) return out + `<div class="ui-empty" data-oai-logs-empty>No requests yet.</div></article>`;
      out += `<div class="oai-table"><table data-oai-logs><thead><tr><th>Time</th><th>Client</th><th>Model</th><th>Tokens</th><th>Latency</th><th>Status</th><th>Run</th></tr></thead><tbody>`;
      for (const r of rows) {
        const tokens = [r.prompt_tokens == null ? "" : `${r.prompt_tokens} in`, r.completion_tokens == null ? "" : `${r.completion_tokens} out`].filter(Boolean).join(" · ") || "—";
        const ok = Number(r.status) >= 200 && Number(r.status) < 300;
        const rid = String(r.request_id || "");
        const open = rid && oaiStore.open.has(rid);
        out += `<tr class="oai-row${open ? " is-open" : ""}"${rid ? ` data-oai-row="${esc(rid)}"` : ""}>`
          + `<td data-label="Time" title="${esc(r.ts || "")}">${rid ? `<button type="button" class="oai-toggle" data-oai-toggle="${esc(rid)}" aria-expanded="${open ? "true" : "false"}" aria-label="${open ? "Hide" : "Show"} the request and response of ${esc(oaiTime(r.ts))}"><span class="oai-toggle__chev" aria-hidden="true"></span>${esc(oaiTime(r.ts))}</button>` : esc(oaiTime(r.ts))}</td>`
          + `<td data-label="Client"><span class="oai-client">${esc(r.client || "")}</span>${r.key_label ? `<span class="oai-keyname" data-oai-key-label-cell title="The API key that made this request">${esc(r.key_label)}</span>` : ""}<span class="oai-ip">${esc(r.ip || "")}</span></td>`
          + `<td data-label="Model">${esc(r.model || "—")}</td><td data-label="Tokens">${esc(tokens)}</td><td data-label="Latency">${r.duration_ms == null ? "—" : `${esc(r.duration_ms)} ms`}</td>`
          + `<td data-label="Status">${uiPill(String(r.status || "—"), ok ? "ok" : "err")}</td>`
          + `<td data-label="Run">${r.observer_path ? `<a class="ui-btn is-ghost" href="${esc(r.observer_path)}" target="_blank" rel="noopener" title="Open in Observer">Open</a>` : "—"}</td></tr>`;
        if (open) out += oaiDetailMarkup(r);
      }
      return out + `</tbody></table></div></article>`;
    }
    function oaiViewMarkup() {
      if (oaiStore.error && !oaiStore.data) {
        return `<div class="ui-alert tone-err" role="alert"><strong>Could not read the OpenAI API settings.</strong><span>${esc(oaiStore.error)}</span></div>`
          + `<div class="ui-toolbar"><button type="button" class="ui-btn is-ghost" data-oai-action="refresh">Try again</button></div>`;
      }
      const d = oaiStore.data;
      if (!d) return uiLoading("Reading the OpenAI API settings…");
      const admin = d.role === "admin";
      return `<div class="oai-grid">${oaiStatusCard(d)}${oaiConnectCard(d)}</div>${admin ? oaiAccessCard(d) : ""}<div class="oai-grid">${oaiDocsCard(d)}</div>${oaiLogsCard()}`;
    }
    function oaiRender() {
      for (const el of oaiStore.views.values()) if (el) el.innerHTML = oaiViewMarkup();
    }
    async function oaiRefresh() {
      oaiStore.loading = true;
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!oaiStore.data) { oaiStore.error = ""; oaiRender(); }
      try { oaiStore.data = await api("/api/gateway/openai-api"); oaiStore.error = ""; }
      catch (err) { oaiStore.error = String((err && err.message) || err); }
      oaiStore.loading = false;
      oaiRender();
      if (oaiStore.data && oaiStore.data.key && oaiStore.data.key.named_keys) await oaiKeysRefresh();
    }
    async function oaiKeysRefresh() {
      try {
        const res = await api("/api/gateway/me/openai-keys");
        if (!res || !Array.isArray(res.keys)) throw new Error("GET /me/openai-keys answered without keys[] (round-16 seam).");
        oaiStore.keys = res.keys;
        oaiStore.keysError = "";
      } catch (err) { oaiStore.keysError = String((err && err.message) || err); }
      oaiRender();
    }
    async function oaiMakeKey() {
      const label = String(oaiStore.keyLabel || "").trim();
      if (oaiStore.busy) return;
      if (!label) { oaiStore.keyNotice = { tone: "err", text: "Give the key a name, for example the app that will use it." }; oaiRender(); return; }
      oaiStore.busy = "new-key";
      oaiStore.keyNotice = null;
      oaiRender();
      try {
        const res = await api("/api/gateway/me/openai-keys", { method: "POST", body: JSON.stringify({ label }) });
        if (!res || !res.key || !res.item) throw new Error("The gateway answered without the new key.");
        oaiStore.made = { key: String(res.key), item: res.item, kind: "made", copied: null };
        oaiStore.keyForm = false;
        oaiStore.keyLabel = "";
        // Straight to the clipboard; the sentence says whether that worked.
        const made = oaiStore.made;
        made.copied = await oaiCopyText(made.key, "made");
      } catch (err) {
        oaiStore.keyNotice = { tone: "err", text: `No new key: ${String((err && err.message) || err)}` };
      }
      oaiStore.busy = "";
      await oaiKeysRefresh();
    }
    // Reveal (show: true) or Copy (show: false) one of the caller's keys: POST .../reveal, audited.
    async function oaiRevealKey(fp, show) {
      if (oaiStore.busy) return;
      const key = (oaiStore.keys || []).find((k) => k.fingerprint === fp);
      if (!key || !oaiStore.data) return;
      const why = oaiRevealRefusal(oaiStore.data, key);
      if (why) { oaiStore.keyNotice = { tone: "err", text: why }; oaiRender(); return; }
      oaiStore.busy = `${show ? "reveal" : "copy"}:${fp}`;
      oaiStore.keyNotice = null;
      oaiRender();
      try {
        const res = await api(`/api/gateway/me/openai-keys/${encodeURIComponent(fp)}/reveal`, { method: "POST" });
        if (!res || !res.key || !res.item) throw new Error("The gateway answered without the key.");
        oaiStore.busy = "";
        if (show) oaiStore.made = { key: String(res.key), item: res.item, kind: "revealed", copied: null };
        else await oaiCopyText(String(res.key), `key:${fp}`);
      } catch (err) {
        oaiStore.keyNotice = { tone: "err", text: `Not revealed: ${String((err && err.message) || err)}` };
      }
      oaiStore.busy = "";
      oaiRender();
    }
    async function oaiRevokeKey(fp) {
      if (oaiStore.busy) return;
      const key = (oaiStore.keys || []).find((k) => k.fingerprint === fp) || { label: fp };
      oaiStore.busy = `revoke:${fp}`;
      oaiStore.keyNotice = null;
      oaiRender();
      try {
        await api(`/api/gateway/me/openai-keys/${encodeURIComponent(fp)}`, { method: "DELETE" });
        oaiStore.keyNotice = { tone: "ok", text: `Revoked “${key.label}”: apps using it are refused from now on.` };
        if (oaiStore.made && oaiStore.made.item && oaiStore.made.item.fingerprint === fp) oaiStore.made = null;
      } catch (err) {
        oaiStore.keyNotice = { tone: "err", text: `Not revoked: ${String((err && err.message) || err)}` };
      }
      oaiStore.busy = "";
      oaiStore.confirmRevoke = "";
      await oaiKeysRefresh();
    }
    function oaiRedrawLogs() {
      // Only the log card is redrawn: a poll never resets a choice, a revealed key or a confirmation.
      for (const el of oaiStore.views.values()) {
        const card = el && el.querySelector ? el.querySelector('[data-oai-card="logs"]') : null;
        if (card) card.outerHTML = oaiLogsCard(); else if (el) el.innerHTML = oaiViewMarkup();
      }
    }
    async function oaiLogsRefresh() {
      try {
        const res = await api("/api/gateway/openai-api/logs?limit=25");
        oaiStore.logs = Array.isArray(res && res.rows) ? res.rows : [];
        oaiStore.logsScope = String((res && res.scope) || "");
        oaiStore.logsError = "";
      } catch (err) { oaiStore.logsError = String((err && err.message) || err); }
      oaiRedrawLogs();
    }
    async function oaiToggleRow(rid) {
      if (oaiStore.open.has(rid)) { oaiStore.open.delete(rid); oaiRedrawLogs(); return; }
      oaiStore.open.add(rid);
      oaiRedrawLogs();
      if (oaiStore.details.has(rid) && !oaiStore.details.get(rid).error) return;
      try {
        const res = await api(`/api/gateway/openai-api/logs/${encodeURIComponent(rid)}`);
        oaiStore.details.set(rid, { row: res.row });
      } catch (err) { oaiStore.details.set(rid, { error: String((err && err.message) || err) }); }
      oaiRedrawLogs();
    }
    const OAI_SAVED = {
      enabled: (d) => d.enabled ? "Running: apps can connect now." : "Stopped: open requests ended.",
      access: (d) => `Saved: ${d.access === "open" ? "Open (no key)" : "Protected (API key)"}. Applies now.`,
      reach: (d) => `Saved: ${((d.reach_options || []).find((o) => o.id === d.reach) || {}).label || d.reach}. Applies now.`,
      open_account: (d) => `Saved: requests without a key run as ${((d.open_account_options || []).find((o) => o.id === d.open_account) || {}).label || d.open_account}.`,
      owner_reveal: (d) => d.owner_reveal ? "Saved: owners can reveal their API keys." : "Saved: API keys are shown once; stored keys were erased.",
    };
    async function oaiChange(field, value) {
      if (oaiStore.busy) return;
      oaiStore.busy = field === "enabled" || field === "open_account" || field === "owner_reveal" ? field : `${field}:${value}`;
      oaiStore.notice = null;
      oaiRender();
      try {
        oaiStore.data = await api("/api/gateway/admin/core-endpoint", { method: "POST", body: JSON.stringify({ [field]: value }) });
        oaiStore.notice = { tone: "ok", text: OAI_SAVED[field](oaiStore.data) };
        // A shown key that can no longer be revealed stays shown (it is the person's); the list
        // re-reads so each row's Reveal says what is possible now.
        if (field === "owner_reveal" && oaiStore.data && oaiStore.data.key && oaiStore.data.key.named_keys) oaiKeysRefresh();
      } catch (err) {
        oaiStore.notice = { tone: "err", text: `Not saved: ${String((err && err.message) || err)}` };
      }
      oaiStore.busy = "";
      oaiRender();
    }
    async function oaiAction(action) {
      if (action === "goto-network") { setActiveTab("network"); openCoreTab("network"); return; }
      if (action === "refresh") { await oaiRefresh(); return; }
      if (action === "new-key" || action === "new-key-no") {
        oaiStore.keyForm = action === "new-key";
        oaiStore.keyLabel = "";
        oaiStore.keyNotice = null;
        oaiRender();
        if (oaiStore.keyForm) { for (const el of oaiStore.views.values()) { const i = el && el.querySelector ? el.querySelector("[data-oai-key-label]") : null; if (i && i.focus) { i.focus(); break; } } }
        return;
      }
      if (action === "copy-made") { if (oaiStore.made) oaiCopyText(oaiStore.made.key, "made"); return; }
      if (action === "made-done") { oaiStore.made = null; oaiRender(); return; }
      if (action === "revoke-no") { oaiStore.confirmRevoke = ""; oaiRender(); return; }
      if (oaiStore.busy) return;
      oaiStore.busy = action;
      oaiStore.notice = null;
      oaiStore.keyNotice = null;
      oaiRender();
      try {
        if (action === "restart") {
          const res = await api("/api/gateway/admin/core-endpoint/restart", { method: "POST" });
          oaiStore.data = res;
          const n = Number(res.ended_requests || 0);
          oaiStore.notice = { tone: "ok", text: `Restarted: ${n ? `${n} open request${n === 1 ? "" : "s"} ended` : "no request was open"}.` };
        } else if (action === "check") {
          const res = await api("/api/gateway/admin/core-endpoint/check", { method: "POST", slow: true });
          oaiStore.checks = Array.isArray(res.checks) ? res.checks : [];
        }
      } catch (err) {
        const text = String((err && err.message) || err);
        if (action === "check") oaiStore.checks = [{ id: "error", ok: false, text }];
        else oaiStore.notice = { tone: "err", text: `Not restarted: ${text}` };
      }
      oaiStore.busy = "";
      oaiRender();
    }
    function oaiWire(el) {
      el.onclick = (event) => {
        const t = event && event.target && event.target.closest ? event.target : null;
        if (!t) return;
        const copy = t.closest("[data-oai-copy]");
        if (copy) { uiCopy(copy.dataset.oaiCopy); return; }
        if (t.closest("[data-oai-copy-snippet]") && oaiStore.data) { oaiCopyText(oaiSnippet(oaiStore.snippet, oaiStore.data), "snippet"); return; }
        const reveal = t.closest("[data-oai-reveal]");
        if (reveal && !reveal.disabled) { oaiRevealKey(reveal.dataset.oaiReveal, true); return; }
        const copyKey = t.closest("[data-oai-copy-key]");
        if (copyKey && !copyKey.disabled) { oaiRevealKey(copyKey.dataset.oaiCopyKey, false); return; }
        const rec = t.closest("[data-oai-copy-record]");
        if (rec) { const det = oaiStore.details.get(rec.dataset.oaiCopyRecord); if (det && det.row) uiCopy(oaiJson(det.row[rec.dataset.oaiSide])); return; }
        const toggle = t.closest("[data-oai-toggle]");
        if (toggle) { oaiToggleRow(toggle.dataset.oaiToggle); return; }
        const tab = t.closest("[data-oai-snippet]");
        if (tab) { oaiStore.snippet = tab.dataset.oaiSnippet; oaiRender(); return; }
        const act = t.closest("[data-oai-action]");
        if (act && !act.disabled) { oaiAction(act.dataset.oaiAction); return; }
        const revoke = t.closest("[data-oai-revoke]");
        if (revoke && !revoke.disabled) { oaiStore.confirmRevoke = revoke.dataset.oaiRevoke; oaiStore.keyNotice = null; oaiRender(); return; }
        const revokeYes = t.closest("[data-oai-revoke-yes]");
        if (revokeYes && !revokeYes.disabled) { oaiRevokeKey(revokeYes.dataset.oaiRevokeYes); return; }
        const access = t.closest("[data-oai-access]");
        if (access && !access.disabled && access.getAttribute("aria-checked") !== "true") { oaiChange("access", access.dataset.oaiAccess); return; }
        const reach = t.closest("[data-oai-reach]");
        if (reach && !reach.disabled && reach.getAttribute("aria-checked") !== "true") { oaiChange("reach", reach.dataset.oaiReach); return; }
      };
      el.onchange = (event) => {
        const target = event && event.target;
        if (!target || target.disabled || !target.matches) return;
        if (target.matches("[data-oai-enabled]")) oaiChange("enabled", !!target.checked);
        else if (target.matches("[data-oai-open-account]")) oaiChange("open_account", String(target.value || ""));
        else if (target.matches("[data-oai-owner-reveal]")) oaiChange("owner_reveal", !!target.checked);
      };
      // The label field keeps what is typed across re-renders (the log poll redraws only its card).
      el.oninput = (event) => {
        const target = event && event.target;
        if (target && target.matches && target.matches("[data-oai-key-label]")) oaiStore.keyLabel = String(target.value || "");
      };
      el.onsubmit = (event) => {
        const form = event && event.target && event.target.closest ? event.target.closest("[data-oai-key-form]") : null;
        if (!form) return;
        if (event.preventDefault) event.preventDefault();
        const input = form.querySelector("[data-oai-key-label]");
        if (input) oaiStore.keyLabel = String(input.value || "");
        oaiMakeKey();
      };
    }
    function mountOpenAIPanel(key, el) {
      if (!el) return;
      oaiStore.views.set(key, el);
      oaiWire(el);
      oaiRender();
      oaiRefresh();
      oaiLogsRefresh();
      if (oaiStore.timer) clearInterval(oaiStore.timer);
      // The log refreshes while this page is the active tab; leaving it stops the poll.
      oaiStore.timer = setInterval(() => {
        if (state.activeTab !== "openai" || !state.principal) { clearInterval(oaiStore.timer); oaiStore.timer = null; return; }
        oaiLogsRefresh();
      }, OAI_LOG_REFRESH_MS);
    }
    function unmountOpenAIPanel(key) {
      oaiStore.views.delete(key);
      if (!oaiStore.views.size) {
        oaiStore.confirmKey = false; oaiStore.reveal = false; oaiStore.keyNotice = null;
        // The shown key (made or revealed) stays until Hide: leaving the page and coming back,
        // a re-render or a resize never loses it (operator feedback 2026-10-09). Sign-out reloads.
        oaiStore.keyForm = false; oaiStore.keyLabel = ""; oaiStore.confirmRevoke = "";
        if (oaiStore.timer) { clearInterval(oaiStore.timer); oaiStore.timer = null; }
      }
    }


    // ---- Apps settings: the apps.* runtime-config keys ----
    // GET /api/gateway/admin/runtime-config -> apps{name: {key, label, help,
    // placeholder, default, env_name, value, source: stored|env|default,
    // note?, env_shadowed?, invalid_stored?, invalid_env?}} (registry
    // runtime_config.APPS_SETTINGS: rendered as listed, never a hardcoded
    // list). Round 8: no disclosure, no Save button. The rows live in the
    // "Apps settings" modal (the gear in the Apps toolbar); each field applies
    // on blur / Enter (POST {"apps.<name>": value}, only that key; an emptied
    // field clears back to the default) and says "Saved" beside itself. The
    // gateway validates; its sentence (400 detail) is shown verbatim.
    const appsSetStore = { data: null, error: "", busy: null, rows: {}, draft: {}, views: new Map() };
    function appsSettingsMarkup() {
      const st = appsSetStore;
      if (st.error && !st.data) return `<div class="ui-alert tone-err" role="alert"><strong>Could not read the apps settings.</strong><span>${esc(st.error)}</span></div>`;
      if (!st.data) return uiLoading("Reading the apps settings…");
      // A deprecated row shows only while it still holds a stored value to clear.
      const rows = Object.entries(st.data.apps || {}).filter(([, r]) => !r.deprecated || r.source === "stored");
      if (!rows.length) return "";
      const admin = !!st.data.writable;
      let out = `<div class="ui-apps-settings__rows" data-apps-settings>`;
      for (const [name, r] of rows) {
        const stored = r.source === "stored" ? String(r.value ?? "") : "";
        const val = Object.prototype.hasOwnProperty.call(st.draft, name) ? st.draft[name] : stored;
        const now = String(r.value ?? "") || String(r.default ?? "") || "(none)";
        const note = st.rows[name];
        const busy = st.busy === name;
        out += `<div class="ui-apps-setting" data-apps-setting="${esc(name)}"><div class="ui-apps-setting__head"><label for="apps-set-${esc(name)}">${esc(r.label || r.key || name)}</label>`
          + (r.source === "env" ? uiPill("From the environment", "warn", r.note || "") : "")
          + (note ? `<span class="ui-row-saved tone-${esc(note.tone)}" role="status" data-apps-setting-saved>${esc(note.text)}</span>` : "")
          + `</div>`
          + `<input type="text" id="apps-set-${esc(name)}" data-apps-input="${esc(name)}" autocomplete="off" spellcheck="false" value="${esc(val)}" placeholder="${esc(now)}" title="${esc(r.help || "")}"${admin && !busy ? "" : " disabled"}${busy ? ' aria-busy="true"' : ""}>`
          + `<p class="ui-net-proxy__text">${esc(r.help || "")}</p>`
          + (r.invalid_stored || r.invalid_env ? `<p class="ui-field-msg tone-warn">Set aside: ${esc(r.invalid_stored || r.invalid_env)}</p>` : "")
          + `</div>`;
      }
      out += `</div>`;
      if (!admin) out += `<p class="ui-net-proxy__text">Only an admin can change these.</p>`;
      return out;
    }
    function appsSettingsRender() { for (const el of appsSetStore.views.values()) if (el) el.innerHTML = appsSettingsMarkup(); }
    async function appsSettingsRefresh() {
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!appsSetStore.data) { appsSetStore.error = ""; appsSettingsRender(); }
      try {
        appsSetStore.data = await api("/api/gateway/admin/runtime-config");
        appsSetStore.error = "";
      } catch (err) {
        appsSetStore.error = String((err && err.message) || err);
      }
      appsSettingsRender();
    }
    // One field, applied on its own (blur / Enter). Unchanged = nothing sent.
    async function appsSettingApply(name) {
      const st = appsSetStore;
      if (!st.data || st.busy || !Object.prototype.hasOwnProperty.call(st.draft, name)) return;
      const r = (st.data.apps || {})[name];
      if (!r) return;
      const was = r.source === "stored" ? String(r.value ?? "") : "";
      const now = String(st.draft[name] || "").trim();
      if (now === was) { delete st.draft[name]; return; }
      st.busy = name;
      st.rows[name] = null;
      appsSettingsRender();
      try {
        st.data = await api("/api/gateway/admin/runtime-config", { method: "POST", body: JSON.stringify({ [r.key || `apps.${name}`]: now }) });
        delete st.draft[name];
        st.rows[name] = { tone: "ok", text: "Saved" };
      } catch (err) {
        const data = (err && err.data) || {};
        st.rows[name] = { tone: "err", text: `Not saved: ${String((data && data.detail) || (err && err.message) || err)}` };
      }
      st.busy = null;
      appsSettingsRender();
    }
    function mountAppsSettings(key, el) {
      if (!el) return;
      appsSetStore.views.set(key, el);
      appsSetStore.rows = {};
      el.oninput = (event) => {
        const i = event && event.target && event.target.matches && event.target.matches("[data-apps-input]") ? event.target : null;
        if (i) appsSetStore.draft[i.dataset.appsInput] = i.value;
      };
      el.onkeydown = (event) => {
        if (event && event.key === "Enter" && event.target && event.target.matches && event.target.matches("[data-apps-input]")) { event.preventDefault(); appsSettingApply(event.target.dataset.appsInput); }
      };
      // blur does not bubble: listen in the capture phase.
      el.addEventListener("blur", (event) => {
        const i = event && event.target;
        if (i && i.matches && i.matches("[data-apps-input]")) appsSettingApply(i.dataset.appsInput);
      }, true);
      appsSettingsRender();
      appsSettingsRefresh();
    }
    function unmountAppsSettings(key) { appsSetStore.views.delete(key); }

    // ---- Settings modal (round 8): one af-modal for the Apps page. The gear in
    // the Apps toolbar opens "Apps settings" (the rows above); a gear on an app
    // card opens that app's own settings. APP_SETTINGS_DOORS lists the apps that
    // have some: Continuum = the backlog folder, the exec runner and the process
    // manager (mountBacklogSettings). No disclosure stays on the page.
    const APP_SETTINGS_DOORS = {
      continuum: { title: "Continuum settings", mount: (el) => mountBacklogSettings(el), unmount: () => unmountBacklogSettings() },
    };
    const appSettingsModal = { open: null, release: null };
    function appSettingsModalOpen(which) {
      const backdrop = $("app-settings-backdrop");
      const body = $("app-settings-body");
      if (!backdrop || !body) { console.error("AbstractGateway console: the app settings modal markup is missing (#app-settings-backdrop)."); return; }
      appSettingsModalClose();
      const door = which === "apps" ? null : APP_SETTINGS_DOORS[which];
      if (which !== "apps" && !door) { console.error(`AbstractGateway console: no settings door for app ${which}.`); return; }
      $("app-settings-title").textContent = door ? door.title : "Apps settings";
      body.textContent = "";
      const host = document.createElement("div");
      host.className = "core-console-root";
      body.append(host);
      if (door) door.mount(host);
      else mountAppsSettings("modal", host);
      appSettingsModal.open = which;
      backdrop.hidden = false;
      appSettingsModal.release = bindAccountModal(backdrop, appSettingsModalClose);
    }
    function appSettingsModalClose() {
      const backdrop = $("app-settings-backdrop");
      if (!backdrop || !appSettingsModal.open) return;
      // A field being edited applies on blur: move focus out first.
      const active = typeof document !== "undefined" ? document.activeElement : null;
      if (active && active.blur && backdrop.contains && backdrop.contains(active)) active.blur();
      const which = appSettingsModal.open;
      const door = APP_SETTINGS_DOORS[which];
      if (door) door.unmount(); else unmountAppsSettings("modal");
      appSettingsModal.open = null;
      backdrop.hidden = true;
      const release = appSettingsModal.release;
      appSettingsModal.release = null;
      if (release) release();
    }

    // ---- Default agent workflow (agents.default_workflow) ----
    // GET /api/gateway/admin/runtime-config -> agents{default_workflow:
    // {interface: {value, source: stored|default, available, reason,
    // resolved{workflow_id, name, ...}|null, key, default, eligible[]}}}.
    // One row per agent interface: a select of the entrypoints that declare
    // it (the gateway lists them; nothing is filtered here), the source pill,
    // and what it runs now or why it cannot. Save = POST {"agents":
    // {"default_workflow": {interface: value | ""}}} with the changed rows
    // only; "" goes back to the built-in default. The gateway validates and
    // its sentence is shown verbatim on refusal.
    const agentDefStore = { data: null, error: "", saving: false, saved: null, draft: {}, views: new Map(), streamSaving: false, streamSaved: null, iterSaving: false, iterSaved: null, iterDraft: null, rowSaved: {} };
    function agentDefaultsBody(block, draft) {
      const body = {};
      for (const [iface, r] of Object.entries((block && block.default_workflow) || {})) {
        if (!Object.prototype.hasOwnProperty.call(draft || {}, iface)) continue;
        const was = r.source === "stored" ? String(r.value || "") : "";
        const now = String(draft[iface] || "").trim();
        if (now !== was) body[iface] = now;
      }
      return Object.keys(body).length ? { agents: { default_workflow: body } } : null;
    }
    // DESIGN-v2 §4.2: one row per interface with the gateway's PLAIN name (the
    // interface table in agent_defaults.py, read from the API: label, app, help,
    // group, state, value, reason), the interface id small, a (?) with the help,
    // and a select that applies at once ("Saved"). "Gateway default: x" is
    // neutral; a warning appears ONLY when the row is broken.
    // Interfaces no app asks for fold under "Other workflow types".
    function agentDefaultRowMarkup(iface, r, admin, st) {
      for (const k of ["label", "help", "group", "state"]) {
        if (typeof r[k] !== "string" || !r[k]) throw new Error(`GET /admin/runtime-config agent-default row ${iface} has no ${k} (gateway-api seam, DESIGN-v2 §6).`);
      }
      const stored = r.source === "stored" ? String(r.value || "") : "";
      const val = Object.prototype.hasOwnProperty.call(st.draft, iface) ? st.draft[iface] : stored;
      const eligible = Array.isArray(r.eligible) ? r.eligible : [];
      // The gateway ALWAYS resolves a default when a workflow declares the interface
      // (0.11.2: no "Clients choose"): the empty value follows that default.
      const label = (e) => `${e.name || e.flow_id} ${e.bundle_version || ""}`.trim() + (e.show_scope ? ` (${e.registry_scope === "private" ? "this gateway" : "catalog"})` : "");
      const def = r.default ? eligible.find((e) => String(e.value) === String(r.default)) : null;
      let options = `<option value="">${esc(r.default ? `Gateway default: ${def ? label(def) : r.default.split(":")[0]}` : "No workflow available")}</option>`;
      const values = new Set(eligible.map((e) => String(e.value)));
      if (stored && !values.has(stored)) options += `<option value="${esc(stored)}" selected>${esc(stored)} (not installed)</option>`;
      for (const e of eligible) {
        const v = String(e.value);
        options += `<option value="${esc(v)}"${v === val ? " selected" : ""}>${esc(label(e))}</option>`;
      }
      let now;
      if (r.state === "broken") now = `<p class="ui-field-msg tone-warn agent-default__state" data-agent-default-now>${esc(r.reason || "")}</p>`;
      else if (r.state === "set" && r.resolved) now = `<p class="agent-default__state" data-agent-default-now>Runs ${esc(`${r.resolved.name || r.resolved.flow_id} ${r.resolved.bundle_version || ""}`.trim())}</p>`;
      // "Gateway default: x" already reads in the select: no second line, never a warning.
      else now = "";
      const saved = st.rowSaved && st.rowSaved[iface];
      const savedLine = saved ? `<span class="inline-state${saved.tone === "ok" ? " ok" : " error"}" role="status" data-agent-default-saved="${esc(iface)}">${esc(saved.text)}</span>` : "";
      return `<div class="agent-default" data-agent-default="${esc(iface)}">`
        + `<div class="agent-default__head"><label class="agent-default__name" for="agent-def-${esc(iface)}">${esc(r.label)}</label>`
        + `<details class="help-q"><summary aria-label="What is “${esc(r.label)}”?">?</summary><p class="help-q__text">${esc(r.help)}</p></details>`
        + `<code class="agent-default__iface">${esc(iface)}</code></div>`
        + `<div class="agent-default__control"><select id="agent-def-${esc(iface)}" data-agent-default-select="${esc(iface)}"${admin && !st.saving ? "" : " disabled"}>${options}</select>${savedLine}</div>`
        + now + `</div>`;
    }
    function agentDefaultsMarkup() {
      const st = agentDefStore;
      if (st.error && !st.data) return `<div class="ui-alert tone-err" role="alert"><strong>Could not read the default workflows.</strong><span>${esc(st.error)}</span></div>`;
      if (!st.data) return uiLoading("Reading the default workflows…");
      const block = st.data.agents || {};
      if (block.error) return `<div class="ui-alert tone-err" role="alert"><strong>Could not read the default workflows.</strong><span>${esc(block.error)}</span></div>`;
      const rows = Object.entries(block.default_workflow || {});
      const admin = !!st.data.writable;
      let apps = ""; let other = ""; let nOther = 0;
      try {
        for (const [iface, r] of rows) {
          const html = agentDefaultRowMarkup(iface, r, admin, st);
          if (r.group === "other") { other += html; nOther += 1; } else apps += html;
        }
      } catch (err) {
        console.error(`AbstractGateway console: ${err.message}`);
        return `<div class="ui-alert tone-err" role="alert"><strong>Could not show the default workflows.</strong><span>${esc(err.message)}</span></div>`;
      }
      let out = `<div class="agent-defaults" data-agent-defaults>${apps}`;
      // R15 D1: no disclosure; the other workflow types are a visible, named group.
      if (nOther) out += `<section class="agent-defaults__other" aria-labelledby="agent-defaults-other-h"><h3 id="agent-defaults-other-h" class="section-subtitle">Other workflow types</h3>${other}</section>`;
      if (!admin) out += `<p class="section-note">Only an admin can change these.</p>`;
      return out + `</div>`;
    }
    // ---- Stream replies by default (agents.streaming_default) ----
    // GET /api/gateway/admin/runtime-config -> agents.streaming_default
    // {key, value: bool, source: stored|default, default, label, help}.
    // The switch POSTs {"agents": {"streaming_default": true|false}} at once
    // (the gateway answers with the new read). A gateway whose read lacks the
    // key says so -- the switch is never silently hidden.
    // A gateway-wide runtime setting, so it sits under a small "Settings" subheading after the
    // per-app defaults, as a kit af-switch row labelled by the feature (never a verb) with one
    // sentence; it applies at once.
    const STREAMING_DEFAULT_LABEL = "Streamed replies";
    const STREAMING_DEFAULT_DESC = "New interactive runs show the model's reply as it is written, unless the app asks for it whole; scheduled runs, bridges and entities always get whole replies.";
    function streamingDefaultMarkup(data, st) {
      const block = (data && data.agents) || {};
      const r = block.streaming_default;
      const head = `<div class="workflows-settings" data-streaming-default-row><h3 class="section-subtitle">Settings</h3>`;
      if (!r || typeof r !== "object" || typeof r.value !== "boolean") {
        return head + `<p class="ui-field-msg tone-warn" data-streaming-default-missing>${esc(STREAMING_DEFAULT_LABEL)}: not available on this gateway — its settings read has no agents.streaming_default.</p></div>`;
      }
      const admin = !!(data && data.writable);
      const busy = !!(st && st.streamSaving);
      const why = admin ? "" : "Only an admin can change this.";
      let out = head
        + `<button type="button" role="switch" id="agent-streaming-default" class="af-switch af-switch--row" data-streaming-default aria-checked="${r.value ? "true" : "false"}"${busy ? ` aria-busy="true"` : ""}${why ? ` aria-disabled="true" title="${esc(why)}"` : ""} aria-describedby="agent-streaming-default-desc"><span class="af-switch__track" aria-hidden="true"><span class="af-switch__thumb"></span></span><span class="af-switch__text"><span class="af-switch__label">${esc(STREAMING_DEFAULT_LABEL)}</span><span class="af-switch__desc" id="agent-streaming-default-desc">${esc(STREAMING_DEFAULT_DESC)}</span></span></button>`
        + (why ? `<span class="af-switch__reason">${esc(why)}</span>` : "")
        // R15 D1: the CLI line is a plain sub-line (it was hidden behind the
        // technical-details switch).
        + `<span class="ui-sub" data-streaming-default-cli>CLI: <code>abstractgateway config set ${esc(r.key || "agents.streaming_default")} true|false</code></span>`;
      if (st && st.streamSaved) out += `<p class="inline-state${st.streamSaved.tone === "ok" ? " ok" : " error"}" role="status" data-streaming-default-saved>${esc(st.streamSaved.head)}: ${esc(st.streamSaved.text)}</p>`;
      return out + `</div>`;
    }
    // ---- Iteration limit (agents.max_iterations) ----
    // GET /api/gateway/admin/runtime-config -> agents.max_iterations {key, value: int|null,
    // source: stored|default, label, help, warn_above, warning?}. Save POSTs
    // {"agents": {"max_iterations": n | null}}, then READS the setting back and says what the
    // gateway kept; a refusal shows the gateway's sentence. Past warn_above a warning line,
    // never a wall.
    const ITERATION_LIMIT_LABEL = "Iteration limit";
    const ITERATION_LIMIT_DESC = "How many cycles an agent run may take when the app does not set its own limit. Empty: the framework default.";
    function iterationLimitMarkup(data, st) {
      const block = (data && data.agents) || {};
      const r = block.max_iterations;
      const head = `<div class="workflows-settings" data-iteration-limit-row>`;
      if (!r || typeof r !== "object" || !("value" in r) || (r.value !== null && !Number.isInteger(r.value))) {
        return head + `<p class="ui-field-msg tone-warn" data-iteration-limit-missing>${esc(ITERATION_LIMIT_LABEL)}: not available on this gateway — its settings read has no agents.max_iterations.</p></div>`;
      }
      const admin = !!(data && data.writable);
      const busy = !!(st && st.iterSaving);
      const draft = st && typeof st.iterDraft === "string" ? st.iterDraft : (r.value === null ? "" : String(r.value));
      const warnAbove = Number.isInteger(r.warn_above) ? r.warn_above : 200;
      const warn = iterationLimitWarning(draft, warnAbove);
      const fallback = Number.isInteger(r.default) ? `the framework default (${r.default})` : "the framework default";
      const now = r.value === null ? `Not set: ${fallback}` : `${r.value} (saved on this gateway)`;
      let out = head
        + `<div class="ui-apps-setting" data-iteration-limit><div class="ui-apps-setting__head"><label for="agent-iteration-limit">${esc(ITERATION_LIMIT_LABEL)}</label></div>`
        + `<div class="ui-toolbar" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center"><input type="number" min="1" step="1" inputmode="numeric" id="agent-iteration-limit" data-iteration-limit-input value="${esc(draft)}" placeholder="${Number.isInteger(r.default) ? `Default (${r.default})` : "Default"}" aria-describedby="agent-iteration-limit-desc" style="width:9rem;flex:0 0 auto"${admin && !busy ? "" : " disabled"}${busy ? ' aria-busy="true"' : ""}>`
        + `<button type="button" class="ui-btn" data-iteration-limit-save${admin && !busy ? "" : " disabled"}>${busy ? "Saving..." : "Save"}</button>`
        + (r.value !== null ? `<button type="button" class="ui-btn secondary" data-iteration-limit-clear${admin && !busy ? "" : " disabled"}>Use the default</button>` : "")
        + `</div>`
        + `<p class="ui-net-proxy__text" id="agent-iteration-limit-desc">${esc(ITERATION_LIMIT_DESC)} Now: ${esc(now)}.</p>`
        + `<p class="ui-field-msg tone-warn" data-iteration-limit-warning${warn ? "" : " hidden"}>${esc(warn)}</p>`
        + (admin ? "" : `<p class="ui-net-proxy__text">Only an admin can change this.</p>`)
        + `<span class="ui-sub" data-iteration-limit-cli>CLI: <code>abstractgateway config set ${esc(r.key || "agents.max_iterations")} 30</code></span>`;
      if (st && st.iterSaved) out += `<p class="inline-state${st.iterSaved.tone === "ok" ? " ok" : " error"}" role="status" data-iteration-limit-saved>${esc(st.iterSaved.head)}: ${esc(st.iterSaved.text)}</p>`;
      return out + `</div></div>`;
    }
    function iterationLimitWarning(raw, warnAbove) {
      const t = String(raw ?? "").trim();
      const n = /^\d+$/.test(t) ? Number(t) : null;
      return n !== null && n > warnAbove ? `${n} iterations is a lot: one run can take hours and use many model calls. It is allowed.` : "";
    }
    // "" = clear (the framework default); a whole number >= 1; anything else = a sentence, no request.
    function iterationLimitBody(raw) {
      const t = String(raw ?? "").trim();
      if (!t) return { agents: { max_iterations: null } };
      if (!/^\d+$/.test(t) || Number(t) < 1) return { error: "Enter a whole number of 1 or more, or leave it empty to use the default." };
      return { agents: { max_iterations: Number(t) } };
    }
    async function iterationLimitSave(raw) {
      const st = agentDefStore;
      if (!st.data || st.iterSaving) return;
      const body = iterationLimitBody(raw);
      st.iterDraft = String(raw ?? "");
      if (body.error) { st.iterSaved = { tone: "err", head: "Not saved", text: body.error }; agentDefaultsRender(); return; }
      st.iterSaving = true;
      st.iterSaved = null;
      agentDefaultsRender();
      try {
        await api("/api/gateway/admin/runtime-config", { method: "POST", body: JSON.stringify(body) });
        // Verified by a read: the row says what the gateway KEPT, not what was sent.
        const next = await api("/api/gateway/admin/runtime-config");
        const prevAgents = (st.data && st.data.agents) || {};
        st.data = { ...next, agents: { ...prevAgents, ...((next && next.agents) || {}) } };
        const kept = st.data.agents.max_iterations && st.data.agents.max_iterations.value;
        const want = body.agents.max_iterations;
        st.iterDraft = null;
        st.iterSaved = kept === want
          ? { tone: "ok", head: "Saved", text: want === null ? "Agent runs use the framework default unless the app sets their own limit." : `Agent runs get ${want} iterations unless the app sets its own limit.` }
          : { tone: "err", head: "Not saved", text: `The gateway reports ${kept === null || kept === undefined ? "no limit" : kept} after the save.` };
      } catch (err) {
        const data = (err && err.data) || {};
        st.iterSaved = { tone: "err", head: "Not saved", text: String((data && data.detail) || (err && err.message) || err) };
      }
      st.iterSaving = false;
      agentDefaultsRender();
    }
    function streamingDefaultBody(on) { return { agents: { streaming_default: !!on } }; }
    async function streamingDefaultSave(on) {
      const st = agentDefStore;
      if (!st.data || st.streamSaving) return;
      st.streamSaving = true;
      st.streamSaved = null;
      agentDefaultsRender();
      try {
        const next = await api("/api/gateway/admin/runtime-config", { method: "POST", body: JSON.stringify(streamingDefaultBody(on)) });
        // Keep the default-workflow block (and its draft) as it was when the
        // write answers without it; take the new streaming row either way.
        const prevAgents = (st.data && st.data.agents) || {};
        st.data = { ...next, agents: { ...prevAgents, ...((next && next.agents) || {}) } };
        st.streamSaved = { tone: "ok", head: "Saved", text: on ? "New interactive runs stream their replies unless the client says otherwise." : "New interactive runs send their replies whole unless the client asks to stream." };
      } catch (err) {
        const data = (err && err.data) || {};
        st.streamSaved = { tone: "err", head: "Not saved", text: String((data && data.detail) || (err && err.message) || err) };
      }
      st.streamSaving = false;
      agentDefaultsRender();
    }
    function agentDefaultsRender() {
      // The streaming switch sits right under the default-workflow block,
      // from the same settings read (it shows even when the workflow rows
      // cannot be read: the switch is a separate setting).
      for (const el of agentDefStore.views.values()) if (el) el.innerHTML = agentDefaultsMarkup() + (agentDefStore.data ? streamingDefaultMarkup(agentDefStore.data, agentDefStore) + iterationLimitMarkup(agentDefStore.data, agentDefStore) : "");
      // The Workflows table's "Used by" names come from the same interface table.
      if (agentDefStore.data && state.workflows && state.workflows.length && typeof renderWorkflows === "function") renderWorkflows();
    }
    async function agentDefaultsRefresh() {
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!agentDefStore.data) { agentDefStore.error = ""; agentDefaultsRender(); }
      try {
        agentDefStore.data = await api("/api/gateway/admin/runtime-config");
        agentDefStore.error = "";
      } catch (err) {
        agentDefStore.error = String((err && err.message) || err);
      }
      agentDefaultsRender();
    }
    async function agentDefaultsPost(body, okText) {
      const st = agentDefStore;
      st.saving = true;
      st.saved = null;
      agentDefaultsRender();
      try {
        st.data = await api("/api/gateway/admin/runtime-config", { method: "POST", body: JSON.stringify(body) });
        st.draft = {};
        st.saved = { tone: "ok", head: "Saved", text: okText };
      } catch (err) {
        const data = (err && err.data) || {};
        st.saved = { tone: "err", head: "Not saved", text: String((data && data.detail) || (err && err.message) || err) };
      }
      st.saving = false;
      agentDefaultsRender();
      return st.saved.tone === "ok";
    }
    async function agentDefaultsSave() {
      const st = agentDefStore;
      if (!st.data || st.saving) return;
      const body = agentDefaultsBody(st.data.agents, st.draft);
      if (!body) { st.saved = { tone: "ok", head: "Nothing changed", text: "" }; agentDefaultsRender(); return; }
      await agentDefaultsPost(body, "Clients that choose \"Gateway default\" run it from their next new turn.");
    }
    async function agentDefaultsMake(iface, value) {
      const body = { agents: { default_workflow: { [iface]: value } } };
      return agentDefaultsPost(body, `${value} is now the gateway default for ${iface}.`);
    }
    async function agentDefaultApply(iface, value) {
      // A select change IS the save (§4.2): one row, "Saved" beside it, the API's sentence on refusal.
      const st = agentDefStore;
      st.draft[iface] = value;
      const ok = await agentDefaultsPost({ agents: { default_workflow: { [iface]: value } } }, "Saved");
      st.rowSaved = { [iface]: ok ? { tone: "ok", text: "Saved" } : { tone: "err", text: (st.saved && st.saved.text) || "Not saved." } };
      st.saved = null;
      agentDefaultsRender();
      if (typeof setTimeout === "function" && ok) setTimeout(() => { if (st.rowSaved[iface] && st.rowSaved[iface].tone === "ok") { st.rowSaved = {}; agentDefaultsRender(); } }, 2500);
    }
    function mountAgentDefaults(key, el) {
      if (!el) return;
      agentDefStore.views.set(key, el);
      el.onclick = (event) => {
        const sw = event && event.target && event.target.closest ? event.target.closest("[data-streaming-default]") : null;
        if (sw) {
          if (sw.getAttribute("aria-disabled") === "true" || sw.getAttribute("aria-busy") === "true") return;
          streamingDefaultSave(sw.getAttribute("aria-checked") !== "true");
          return;
        }
        const it = event && event.target && event.target.closest ? event.target.closest("[data-iteration-limit-save],[data-iteration-limit-clear]") : null;
        if (it && !it.disabled) {
          const input = el.querySelector("[data-iteration-limit-input]");
          iterationLimitSave(it.hasAttribute("data-iteration-limit-clear") ? "" : (input ? input.value : ""));
          return;
        }
        const b = event && event.target && event.target.closest ? event.target.closest("[data-agent-defaults-save]") : null;
        if (b && !b.disabled) agentDefaultsSave();
      };
      el.onchange = (event) => {
        const t = event && event.target && event.target.matches ? event.target : null;
        const i = t && t.matches("[data-agent-default-select]") ? t : null;
        if (i) agentDefaultApply(i.dataset.agentDefaultSelect, i.value);
        // The iteration field keeps what was typed WITHOUT a re-render (a re-render on blur would
        // swallow the Save click that caused the blur).
        if (t && t.matches("[data-iteration-limit-input]")) agentDefStore.iterDraft = t.value;
      };
      el.oninput = (event) => {
        const t = event && event.target && event.target.matches ? event.target : null;
        if (!t || !t.matches("[data-iteration-limit-input]")) return;
        const r = agentDefStore.data && agentDefStore.data.agents && agentDefStore.data.agents.max_iterations;
        const line = el.querySelector("[data-iteration-limit-warning]");
        const warn = iterationLimitWarning(t.value, r && Number.isInteger(r.warn_above) ? r.warn_above : 200);
        if (line) { line.textContent = warn; line.hidden = !warn; }
      };
      el.onkeydown = (event) => {
        const t = event && event.target && event.target.matches ? event.target : null;
        if (t && event.key === "Enter" && t.matches("[data-iteration-limit-input]")) iterationLimitSave(t.value);
      };
      agentDefaultsRender();
      agentDefaultsRefresh();
    }

    // ---- Skills shelf (skills.shelf) ----
    // GET /api/gateway/admin/runtime-config -> skills.shelf {key, label, help,
    // value, source: stored|env|seeded|checkout|none, resolved, available,
    // reason, default_path, bundled_version, warnings?}. Save = POST
    // {"skills.shelf": path | ""} ("" = back to the gateway's own copy);
    // "Refresh the curated shelf" = POST /api/gateway/admin/skills/reseed.
    const skillsShelfStore = { data: null, error: "", saving: false, saved: null, draft: null, views: new Map(), inventory: null };
    // How many skills the shelf holds, from GET /api/gateway/skills
    // ({skills: [...], shelf, shelf_source, bundled_version, warnings}).
    // null = not read yet; {error} = the read failed (said, never a "0").
    function skillsShelfCountText(inv) {
      if (!inv) return "Counting the skills on this shelf...";
      if (inv.error) return `Could not count the skills on this shelf: ${inv.error}`;
      const n = Array.isArray(inv.skills) ? inv.skills.length : null;
      if (n === null) return "This gateway did not list its skills.";
      return `${n} skill${n === 1 ? "" : "s"} on this shelf`;
    }
    function skillsShelfSourcePill(r) {
      if (r.source === "stored") return uiPill("Saved setting", "info");
      if (r.source === "env") return uiPill("Environment (legacy)", "warn", "Set by the environment this gateway was started with; saving a folder here replaces it");
      if (r.source === "seeded") return uiPill("The gateway's own copy", "muted");
      if (r.source === "checkout") return uiPill("Framework checkout", "warn");
      return uiPill("None", "err");
    }
    function skillsShelfMarkup() {
      // Round 8: ONE inline row under the Skills list (no disclosure): the folder field
      // (auto-saves on blur / Enter, says "Saved"), "Refresh curated shelf", and the
      // status. The why-not and the warnings show below only when they say something.
      const st = skillsShelfStore;
      if (st.error && !st.data) return `<div class="ui-alert tone-err" role="alert"><strong>Could not read the skills shelf setting.</strong><span>${esc(st.error)}</span></div>`;
      if (!st.data) return uiLoading("Reading the skills shelf setting…");
      const r = ((st.data.skills || {}).shelf) || null;
      if (!r) return `<div class="ui-alert tone-err" role="alert"><strong>This gateway did not report its skills shelf.</strong></div>`;
      const admin = !!st.data.writable;
      const stored = r.source === "stored" ? String(r.value || "") : "";
      const val = st.draft !== null ? st.draft : stored;
      const help = `Empty: the gateway's own copy of the curated shelf${r.bundled_version ? ` (version ${r.bundled_version})` : ""}, refreshed at each start.`;
      let out = `<div class="skmcp-shelf-row" data-skills-shelf><label for="skills-shelf-input">Shelf folder</label>`
        + `<input type="text" id="skills-shelf-input" data-skills-shelf-input autocomplete="off" spellcheck="false" value="${esc(val)}" placeholder="${esc(r.default_path || "")}" title="${esc(help)}" aria-label="Shelf folder. ${esc(help)}"${admin && !st.saving ? "" : " readonly"}>`
        + (r.source === "seeded" ? "" : skillsShelfSourcePill(r));
      if (admin) {
        out += `<button type="button" class="ui-btn" data-skills-shelf-reseed${st.saving ? " disabled" : ""}>${st.saving ? "Working..." : "Refresh curated shelf"}</button>`;
      }
      out += (st.saved ? `<span class="ui-row-saved tone-${esc(st.saved.tone)}" role="status" data-skills-shelf-saved>${esc(st.saved.head)}${st.saved.text ? ` · ${esc(st.saved.text)}` : ""}</span>` : "")
        + `</div>`
        + (!r.available ? `<p class="ui-field-msg tone-warn" data-skills-shelf-now>Not available: ${esc(r.reason || "")}</p>` : "")
        + (r.warnings || []).map((w) => `<p class="ui-field-msg tone-warn">${esc(w)}</p>`).join("");
      return out;
    }
    function skillsShelfRender() { for (const el of skillsShelfStore.views.values()) if (el) el.innerHTML = skillsShelfMarkup(); }
    async function skillsShelfRefresh() {
      // Nothing read yet (the first read, or a new try after a failed one): the loading visual, now.
      if (!skillsShelfStore.data) { skillsShelfStore.error = ""; skillsShelfRender(); }
      try {
        skillsShelfStore.data = await api("/api/gateway/admin/runtime-config");
        skillsShelfStore.error = "";
      } catch (err) {
        skillsShelfStore.error = String((err && err.message) || err);
      }
      skillsShelfRender();
      await skillsShelfCount();
    }
    async function skillsShelfCount() {
      try {
        skillsShelfStore.inventory = await api("/api/gateway/skills");
      } catch (err) {
        skillsShelfStore.inventory = { error: String((err && err.message) || err) };
      }
      skillsShelfRender();
    }
    function seedReportText(rep) {
      const n = (k) => (Array.isArray(rep && rep[k]) ? rep[k].length : 0);
      const kept = rep && rep.kept ? Object.keys(rep.kept).length : 0;
      return `Curated shelf ${rep && rep.bundled_version ? rep.bundled_version : "?"}: ${n("added")} added, ${n("updated")} updated, ${n("unchanged")} unchanged, ${kept} kept as they are (your edits are never overwritten).`;
    }
    async function skillsShelfAction(kind) {
      const st = skillsShelfStore;
      if (!st.data || st.saving) return;
      st.saving = true;
      st.saved = null;
      skillsShelfRender();
      try {
        if (kind === "reseed") {
          const rep = await api("/api/gateway/admin/skills/reseed", { method: "POST", body: "{}" });
          st.saved = { tone: "ok", head: "Refreshed", text: seedReportText(rep) };
          st.data = await api("/api/gateway/admin/runtime-config");
        } else {
          const r = ((st.data.skills || {}).shelf) || {};
          const was = r.source === "stored" ? String(r.value || "") : "";
          const now = String(st.draft !== null ? st.draft : was).trim();
          if (now === was) { st.saving = false; skillsShelfRender(); return; }
          st.data = await api("/api/gateway/admin/runtime-config", { method: "POST", body: JSON.stringify({ "skills.shelf": now }) });
          st.draft = null;
          st.saved = { tone: "ok", head: "Saved", text: "" };
        }
      } catch (err) {
        const data = (err && err.data) || {};
        st.saved = { tone: "err", head: kind === "reseed" ? "Not refreshed" : "Not saved", text: String((err && err.message) || (data && data.detail) || err) };
      }
      st.saving = false;
      skillsShelfRender();
      if (st.saved && st.saved.tone === "ok") {
        await skillsShelfCount();
        loadSkillsList();  // the Skills & MCP page's table reads the new shelf (console_skills_mcp.py)
      }
    }
    function mountSkillsShelf(key, el) {
      if (!el) return;
      skillsShelfStore.views.set(key, el);
      el.onclick = (event) => {
        const t = event && event.target && event.target.closest ? event.target : null;
        if (!t) return;
        if (t.closest("[data-skills-shelf-reseed]")) skillsShelfAction("reseed");
      };
      // Auto-save when the field loses focus (no Save button).
      el.addEventListener("focusout", (event) => {
        const i = event && event.target && event.target.matches && event.target.matches("[data-skills-shelf-input]") ? event.target : null;
        if (i && !i.readOnly && skillsShelfStore.draft !== null) skillsShelfAction("save");
      });
      el.oninput = (event) => {
        const i = event && event.target && event.target.matches && event.target.matches("[data-skills-shelf-input]") ? event.target : null;
        if (i) skillsShelfStore.draft = i.value;
      };
      el.onkeydown = (event) => {
        const i = event && event.key === "Enter" && event.target && event.target.matches && event.target.matches("[data-skills-shelf-input]") ? event.target : null;
        if (i && !i.readOnly && skillsShelfStore.draft !== null) { event.preventDefault(); skillsShelfAction("save"); }
      };
      skillsShelfRender();
      skillsShelfRefresh();
    }

    // ---- The kit islands: AfTopBarActions + AfAppearanceDialog ----
    const islands = { lib: null, topbar: null, appearance: null, appearanceOpen: false, phase: "loading", signingOut: false, about: null, warming: false };
    function islandsLib() {
      try {
        const w = typeof window !== "undefined" ? window : null;
        const lib = w && w.AfConsoleIslands;
        return lib && typeof lib.mountTopBar === "function" ? lib : null;
      } catch { return null; }
    }
    function kitAppearance(value) {
      const v = value || {};
      const header = String(v.header_density || "standard");
      return {
        theme: String(v.theme || "dark"),
        font_scale: String(v.font_scale || "md"),
        header_density: header === "large" ? "spacious" : header,
      };
    }
    // About (kit 0.7.0 compact About, islands API 2): the kit's About
    // dialog, owned by the top-bar cluster. Identity from the kit's vendored
    // descriptor (`appIdentity("abstractgateway", <served version>)`);
    // versions = framework + gateway as the server read them from GET /about
    // (GATEWAY_ABOUT, templated by console_about_config). No package list.
    // A bundle without appIdentity is a vendoring defect: logged, never
    // papered over.
    function consoleAboutProps(lib, about) {
      if (!lib || typeof lib.appIdentity !== "function") {
        console.error("AbstractGateway console: the islands bundle has no appIdentity (kit 0.1.12+ required); About is unavailable.");
        return null;
      }
      const cfg = (about && typeof about === "object") ? about : {};
      const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : null);
      const versions = { framework: text(cfg.framework), gateway: text(cfg.gateway) };
      if (text(cfg.framework_note)) versions.frameworkNote = text(cfg.framework_note);
      if (!versions.gateway) versions.gatewayNote = text(cfg.gateway_note) || "unavailable (the console page carries no gateway version)";
      return {
        identity: lib.appIdentity("abstractgateway", String(cfg.version || "version not reported")),
        versions,
        label: "About AbstractGateway",
      };
    }
    function topBarIslandProps() {
      const p = state.principal;
      return {
        docs: p ? { open: !!assistantState.open, onToggle: () => toggleAssistant(), label: "Docs assistant" } : null,
        appearance: { onOpen: openAppearance, label: "Appearance" },
        about: null, // Gateway About includes host update controls.
        extras: [
          { id: "gateway-about-open", label: "About AbstractGateway", icon: "info", onClick: openGatewayAbout },
          warmingExtra(islands.warming),
          // R10.3: no address here any more — the top bar's left of the
          // cluster carries the memory/compute widget (#topbar-resources);
          // the addresses, with Copy, live on the Network page.
          // Setup lives at the bottom of the sidebar (#open-setup, DESIGN-v2 §1): one labelled entry point.
        ],
        // The kit's ONE account widget (ui-kit 0.9.6): person icon, name and
        // status light; its menu says who and which gateway, Copy user id and
        // Disconnect (which calls onDisconnect below). It reads the console's
        // own GET /api/gateway/me body (connection.me, held by renderAccount);
        // no "Signed in as" text extra beside the pill any more.
        identity: "menu",
        connection: {
          phase: islands.phase,
          signingOut: islands.signingOut,
          me: state.me || null,
          onConnect: () => { const t = $("login-token"); if (t && t.focus) t.focus(); },
          onDisconnect: () => { islands.signingOut = true; renderIslands(); signOut(); },
        },
      };
    }
    function appearanceIslandProps() {
      return {
        open: islands.appearanceOpen,
        value: kitAppearance(state.appearance),
        onChange: (next) => {
          state.appearance = kitAppearance(next);
          applyAppearanceSettings();
          saveAppearanceSettings();
          renderIslands();
        },
        onClose: () => { islands.appearanceOpen = false; renderIslands(); },
        title: "Appearance",
        note: "Saved in this browser for the gateway console.",
      };
    }
    // Warming up (boot-time lane 2026-10-01): GET /api/health answers
    // `warming_up: true` while the gateway builds a service (the default model
    // client). A quiet top-bar pill says so, with the reason as its tooltip;
    // it disappears when the flag is false. No toast, no modal.
    const WARMING_REASON = "Building the default model client; some pages wait until it is ready.";
    function warmingExtra(warming) {
      return { id: "island-warming", label: WARMING_REASON, text: "Warming up…", hidden: !warming };
    }
    function applyHealthWarming(body) {
      const next = !!(body && body.warming_up === true);
      const changed = next !== islands.warming;
      islands.warming = next;
      if (changed) renderIslands();
      return next;
    }
    async function pollWarming() {
      let warming = islands.warming;
      try {
        const r = await fetch("/api/health", { cache: "no-store" });
        if (r.ok) warming = applyHealthWarming(await r.json());
      } catch (_) { /* unreachable gateway: the connection pill says so */ }
      setTimeout(pollWarming, warming ? 3000 : 20000);
    }
    // ---- The top bar's memory/compute widget (R10.3) ----
    // The tray's discreet realtime line, in the console: memory used/total
    // (%) · GPU busy % · models loaded. It reads the RESOURCES data
    // (GET /host/state, `state.hostState` — the same snapshot the Resources
    // page renders; no second store), refreshed every few seconds while
    // signed in. Its kit tooltip lists the real values; a click opens the
    // Resources page. Every figure comes from the snapshot: an unknown one is
    // "—", never an invented zero.
    const TOPBAR_RES_POLL_MS = 5000;
    function topbarResourcesView(data, error) {
      if (!data || typeof data !== "object") {
        const why = error ? `Host resources unavailable: ${error}` : "Reading host resources…";
        return { machine: "Host", mem: "—", memShort: "—", memFrac: null, gpu: "—", gpuFrac: null, models: "—", tip: `${why}\nClick to open Resources.`, label: `${why}. Open Resources.` };
      }
      const num = (v) => (typeof v === "number" && isFinite(v) && v >= 0) ? v : null;
      const mem = (data.memory && typeof data.memory === "object") ? data.memory : {};
      const ram = (mem.ram && typeof mem.ram === "object") ? mem.ram : {};
      const used = num(ram.used_bytes), total = num(ram.total_bytes);
      const pct = num(ram.percent) !== null ? num(ram.percent) : (used !== null && total ? (used / total) * 100 : null);
      const gpuBlock = (data.gpu && typeof data.gpu === "object") ? data.gpu : {};
      const gpuPct = gpuBlock.supported === true ? num(gpuBlock.utilization_gpu_pct) : null;
      const machines = [...new Set((Array.isArray(gpuBlock.gpus) ? gpuBlock.gpus : []).map(g => String(g && g.name || "").trim()).filter(Boolean))];
      const machine = machines.join(" / ") || String((data.host || {}).host_name || "Host");
      const totals = (data.totals && typeof data.totals === "object") ? data.totals : {};
      const loaded = num(totals.models_resident);
      const memText = used !== null && total !== null ? `${_fmtBytes(used)} / ${_fmtBytes(total)} (${_fmtPct(pct)})` : (pct !== null ? _fmtPct(pct) : "—");
      const modelsText = loaded === null ? "— models" : `${loaded} model${loaded === 1 ? "" : "s"}`;
      // The tooltip: the real values, one per line, from the same pure
      // functions the Resources page uses (deviceMeterView, memoryBreakdown).
      const lines = [];
      lines.push(`RAM: ${used !== null && total !== null ? `${_fmtBytes(used)} of ${_fmtBytes(total)} (${_fmtPct(pct)})` : (pct !== null ? _fmtPct(pct) : "unknown")}`);
      const dev = deviceMeterView(mem.device);
      lines.push(`Accelerator heap: ${dev.value}${dev.used !== null ? ` (${dev.scope})` : ""}`);
      const view = memoryBreakdown(data);
      const weights = view.references.find((r) => r.key === "sum_model_weights");
      lines.push(`Model weights: ${weights ? _fmtBytes(weights.bytes) : "unknown"} · ${loaded === null ? "models loaded unknown" : `${loaded} model${loaded === 1 ? "" : "s"} loaded`}`);
      const kv = view.items.filter((i) => i.key === "model_caches" || i.key === "session_caches");
      lines.push(`KV caches: ${kv.length ? kv.map((i) => `${_fmtBytes(i.bytes)} ${i.key === "model_caches" ? "for models" : "in sessions"}`).join(" · ") : "unknown"}`);
      lines.push(`GPU load: ${gpuPct === null ? (gpuBlock.supported === true ? "unknown" : "not measured on this host") : `${_fmtPct(gpuPct)}${gpuBlock.source ? ` (via ${gpuBlock.source})` : ""}`}`);
      lines.push(`Machine: ${machine}`);
      if (error) lines.push(`Last refresh failed: ${error}`);
      lines.push("Click to open Resources.");
      return {
        machine,
        mem: memText,
        memShort: pct === null ? "—" : _fmtPct(pct),
        memFrac: pct === null ? null : Math.min(1, pct / 100),
        gpu: gpuPct === null ? "—" : _fmtPct(gpuPct),
        gpuFrac: gpuPct === null ? null : Math.min(1, gpuPct / 100),
        models: modelsText,
        tip: lines.join("\n"),
        label: `Memory ${memText}, GPU ${gpuPct === null ? "unknown" : _fmtPct(gpuPct)} busy, ${modelsText} loaded. Machine: ${machine}. Open Resources.`,
      };
    }
    function renderTopbarResources(data, error) {
      const btn = $("topbar-resources");
      if (!btn) throw new Error("AbstractGateway console: #topbar-resources is missing from the header (R10.3 markup).");
      btn.classList.toggle("hidden", !state.principal);
      const v = topbarResourcesView(data, error);
      const set = (id, text) => { const el = $(id); if (!el) throw new Error(`AbstractGateway console: #${id} is missing from the top-bar widget.`); el.textContent = text; };
      set("topbar-res-machine", v.machine);
      set("topbar-res-mem", v.mem);
      set("topbar-res-mem-short", v.memShort);
      set("topbar-res-gpu", v.gpu);
      set("topbar-res-models", v.models);
      const bar = (id, frac) => { const el = $(id); if (!el) throw new Error(`AbstractGateway console: #${id} is missing from the top-bar widget.`); el.style.height = `${frac === null ? 0 : Math.round(frac * 100)}%`; };
      bar("topbar-res-mem-bar", v.memFrac);
      bar("topbar-res-gpu-bar", v.gpuFrac);
      btn.classList.toggle("is-stale", !data || !!error);
      btn.dataset.afTip = v.tip;  // data-af-tip: the kit tooltip (islands bindTooltips)
      btn.ariaLabel = v.label;
    }
    function topbarResourcesTick(token) {
      if (token !== state.topbarResPollToken || !state.principal) return;
      const hidden = typeof document !== "undefined" && document.visibilityState === "hidden";
      // On the Resources page its own 5 s chain refreshes the same snapshot
      // (and repaints this widget); elsewhere this chain does, widget only.
      if (!hidden && state.activeTab !== "models" && !state.hostStateInflight) {
        loadHostState({ quiet: true, widgetOnly: true }).catch(() => {});
      }
      setTimeout(() => topbarResourcesTick(token), TOPBAR_RES_POLL_MS);
    }
    function startTopbarResourcesPoll() {
      state.topbarResPollToken = (state.topbarResPollToken || 0) + 1;
      renderTopbarResources(state.hostState, null);
      if (typeof setTimeout === "undefined") return;
      topbarResourcesTick(state.topbarResPollToken);
    }
    function stopTopbarResourcesPoll() {
      state.topbarResPollToken = (state.topbarResPollToken || 0) + 1;
      const btn = $("topbar-resources");
      if (btn) btn.classList.add("hidden");
    }
    function openResourcesFromTopbar() {
      // The same door as the sidebar's Resources entry.
      $("tab-button-models").click();
    }
    function renderIslands() {
      if (islands.topbar) islands.topbar.update(topBarIslandProps());
      if (islands.appearance) islands.appearance.update(appearanceIslandProps());
      // The Docs assistant island follows the session (connected) and its open state.
      if (typeof renderDocsAssistant === "function") renderDocsAssistant();
    }
    function islandsSetConnection(ok) {
      islands.phase = ok ? "connected" : "disconnected";
      renderIslands();
    }
    function mountConsoleIslands() {
      const lib = islandsLib();
      if (!lib) {
        if (typeof window !== "undefined" && window.document && window.document.getElementById("af-console-islands")) {
          console.error("AbstractGateway console: the abstractuic islands bundle did not load; showing the static top bar.");
        }
        return;
      }
      islands.lib = lib;
      // The kit tooltip (round 9): every [data-af-tip] icon button in the console, bound once
      // (delegated; shared with the kit's own React islands). A bundle without it is a
      // vendoring defect and fails here, loudly.
      if (typeof lib.bindTooltips !== "function") throw new Error("AbstractGateway console: the islands bundle has no bindTooltips (ui-kit 0.8.1+ required).");
      islands.tooltips = lib.bindTooltips(document);
      islands.about = consoleAboutProps(lib, typeof GATEWAY_ABOUT !== "undefined" ? GATEWAY_ABOUT : null);
      const host = $("af-topbar-root");
      const legacy = $("topbar-static");
      islands.topbar = lib.mountTopBar(host, topBarIslandProps());
      islands.appearance = lib.mountAppearance($("af-appearance-root"), appearanceIslandProps());
      renderDocsAssistant();
      renderEntityChatComposer();
      host.classList.remove("hidden");
      legacy.classList.add("hidden");
      applyAppearanceSettings();
      pollWarming();
    }
"""
