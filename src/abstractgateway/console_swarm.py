"""The Swarm tab's city view (backlog 1223, landing 2): the READ side.

One live view of the city, drawn from the city feed's own doors —
``GET /api/gateway/city/snapshot`` then ``GET /api/gateway/city/feed`` (SSE,
``withCredentials`` like the downloads stream) — which makes this page the
feed's first first-party consumer: it adds NO second read path, and every
rule it renders by is the contract's (docs/city-feed.md v1.4): snapshot
first then follow from its seq; keys are identity-stable; a tombstone tombs
exactly its rung (children stay live, rendered degraded); effective power is
the consumer's composition up the ladder with every parentless rung an
implicit child of the designated ``snapshot.root``; both resync shapes mean
re-snapshot; deliveries are activity weights, never content.

Spliced into the console page like the catalog (same sheet, same script
scope): ``SWARM_HTML`` on the ``tab-swarm`` panel's placeholder,
``SWARM_CSS``/``SWARM_JS`` on the UI layer. The tab is operator-only (the
feed's doors are admin-gated in v1) — the principal block hides the button
for everyone else, the Runtimes precedent. The stream follows the tab:
leaving Swarm closes it (a paused view says "Paused", never pretends to be
live), returning re-reads the snapshot.

The write side (stand-up, seats, projects) is landing 3 — this module
renders, it never mutates.
"""

from __future__ import annotations

SWARM_HTML = r"""
<section id="swarm-section" class="session-only swarm-page" aria-label="The city, live">
  <div class="swarm-head">
    <span id="swarm-conn" class="swarm-pill" data-state="off">Connecting…</span>
    <span class="swarm-rootlabel" id="swarm-root-label" data-held="0"
          data-af-tip="The designated root: the city-wide switch. When it is held, every rung goes dark.">
      City switch: <strong id="swarm-root">—</strong><span id="swarm-root-held" class="swarm-root-held hidden">held</span>
    </span>
    <span id="swarm-seq" class="swarm-seq" data-af-tip="The feed sequence this view has applied">seq —</span>
  </div>
  <p id="swarm-note" class="section-note hidden"></p>
  <div class="swarm-grid">
    <section class="swarm-card" aria-label="The ladder">
      <h3 class="swarm-card-title">The city</h3>
      <div id="swarm-city" class="swarm-city" aria-live="polite">
        <p class="swarm-empty">Loading the city…</p>
      </div>
    </section>
    <section class="swarm-card" aria-label="Live runs">
      <h3 class="swarm-card-title">Live runs</h3>
      <div id="swarm-runs" class="swarm-runs">
        <p class="swarm-empty">No live runs.</p>
      </div>
    </section>
  </div>
</section>
"""

SWARM_CSS = r"""
    /* ---- Swarm: the city, live (console_swarm.py) ---- */
    .swarm-page { display: flex; flex-direction: column; gap: 12px; }
    .swarm-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
    .swarm-pill { display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px;
      border: 1px solid var(--ui-border-2); border-radius: 999px; font-size: var(--font-size-sm);
      color: var(--text-secondary); }
    .swarm-pill::before { content: ""; width: 8px; height: 8px; border-radius: 50%;
      background: var(--text-muted); }
    .swarm-pill[data-state="live"]::before { background: var(--success); }
    .swarm-pill[data-state="sync"]::before { background: var(--warning); }
    .swarm-pill[data-state="err"]::before { background: var(--error); }
    .swarm-rootlabel { font-size: var(--font-size-sm); color: var(--text-secondary); }
    .swarm-rootlabel strong { color: var(--text-primary); font-family: var(--font-mono); }
    .swarm-root-held { margin-left: 6px; padding: 1px 6px; border-radius: 999px;
      font-size: var(--font-size-xs); background: var(--warning); color: #1a1a1a; }
    .swarm-seq { margin-left: auto; font-size: var(--font-size-xs); color: var(--text-muted);
      font-family: var(--font-mono); }
    .swarm-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 12px;
      align-items: start; }
    @media (max-width: 900px) { .swarm-grid { grid-template-columns: 1fr; } }
    .swarm-card { border: 1px solid var(--ui-border-1); border-radius: var(--radius-lg);
      background: var(--ui-surface-1); padding: 12px 14px; min-width: 0; }
    .swarm-card-title { margin: 0 0 8px; font-size: var(--font-size-md); color: var(--text-primary); }
    .swarm-empty { color: var(--text-muted); font-size: var(--font-size-sm); margin: 4px 0; }
    .swarm-rung { border-left: 2px solid var(--ui-border-2); padding: 4px 0 4px 10px; margin: 2px 0; }
    .swarm-rung--dark { border-left-color: var(--warning); }
    .swarm-rung--archived > .swarm-rung-row { opacity: .55; }
    .swarm-rung-row { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
    .swarm-rung-name { font-family: var(--font-mono); color: var(--text-primary); }
    .swarm-badge { padding: 0 6px; border: 1px solid var(--ui-border-2); border-radius: 999px;
      font-size: var(--font-size-xs); color: var(--text-secondary); }
    .swarm-badge--held { border-color: var(--warning); color: var(--warning); }
    .swarm-badge--archived { text-decoration: line-through; }
    .swarm-badge--activity { color: var(--info); border-color: var(--info); }
    .swarm-seatline { display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
      margin: 2px 0 0; font-size: var(--font-size-sm); }
    .swarm-seat { display: inline-flex; align-items: center; gap: 5px; color: var(--text-secondary); }
    .swarm-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--text-muted);
      flex: 0 0 auto; }
    .swarm-dot[data-presence="active"] { background: var(--success); }
    .swarm-dot[data-presence="working"] { background: var(--accent); }
    .swarm-dot[data-presence="idle"] { background: var(--warning); }
    .swarm-dot[data-presence="offline"] { background: var(--text-muted); }
    .swarm-seat-role { color: var(--text-muted); font-size: var(--font-size-xs); }
    .swarm-run { display: flex; align-items: baseline; gap: 8px; padding: 3px 0;
      font-size: var(--font-size-sm); }
    .swarm-run-id { font-family: var(--font-mono); color: var(--text-primary);
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 14em; }
    .swarm-run-room { color: var(--text-muted); font-size: var(--font-size-xs); }
"""

SWARM_JS = r"""
    // ---- Swarm: the city, live (console_swarm.py; contract docs/city-feed.md v1.4) ----
    const swarm = {
      seq: 0, root: null,
      tree: new Map(),      // rung key -> {rung, parent, baseline, archived}
      holds: new Map(),     // rung key -> the hold row {by, since, reason?, strength?}
      seats: new Map(),     // agent id -> [{room, role}]
      presence: new Map(),  // agent id -> {state, updated_at}
      runs: new Map(),      // run id -> {state, room}
      activity: new Map(),  // room key -> {count, at} (delivery weights since this view connected)
      es: null, open: false, loading: false, raf: 0, failures: 0, retry: 0,
    };
    function swConnPill(state, text) {
      const el = $("swarm-conn");
      if (el) { el.dataset.state = state; el.textContent = text; }
    }
    function swNote(text) {
      const el = $("swarm-note");
      if (el) { el.textContent = text || ""; el.classList.toggle("hidden", !text); }
    }
    function swCloseFeed() {
      if (swarm.es) { try { swarm.es.close(); } catch { /* closed */ } }
      swarm.es = null;
    }
    // The contract's reaction to BOTH resync shapes (per-client no-id frame,
    // journaled root_changed/epoch frame): re-read the snapshot, follow from
    // its seq — never recompose incrementally across a resync.
    function swResync() {
      swCloseFeed();
      swConnPill("sync", "Resyncing…");
      swSnapshot();
    }
    async function swSnapshot() {
      if (swarm.loading || !swarm.open) return;
      swarm.loading = true;
      clearTimeout(swarm.retry);
      try {
        const snap = await api("/api/gateway/city/snapshot");
        swarm.tree.clear(); swarm.holds.clear(); swarm.seats.clear();
        swarm.presence.clear(); swarm.runs.clear();
        // Activity resets with everything else: a resync is a known gap, and
        // weights that straddled it would quietly lie about what they count.
        swarm.activity.clear();
        swarm.seq = Number(snap.seq || 0);
        swarm.root = snap.root == null ? null : String(snap.root);
        for (const r of (snap.tree || [])) swarm.tree.set(String(r.key), { rung: r.rung, parent: r.parent, baseline: r.baseline, archived: false });
        for (const h of (snap.holds || [])) swarm.holds.set(String(h.key), h);
        for (const s of (snap.seats || [])) swarm.seats.set(String(s.key), Array.isArray(s.rooms) ? s.rooms : []);
        for (const p of (snap.presence || [])) swarm.presence.set(String(p.key), p);
        for (const r of (snap.runs || [])) swarm.runs.set(String(r.key), { state: r.state, room: r.room });
        swNote("");
        swRender();
        swFeed();
      } catch (err) {
        swConnPill("err", "Unavailable");
        swNote(`The city is unavailable: ${String((err && err.message) || err)}`);
        if (swarm.open) swarm.retry = setTimeout(() => { if (swarm.open) swSnapshot(); }, 15000);
      } finally {
        swarm.loading = false;
      }
    }
    function swFeed() {
      swCloseFeed();
      if (!swarm.open) return;
      if (typeof EventSource !== "function") {
        swConnPill("err", "No live feed");
        swNote("This browser has no EventSource; the view is a one-time snapshot.");
        return;
      }
      let es = null;
      try { es = new EventSource(`/api/gateway/city/feed?from=${encodeURIComponent(swarm.seq)}`, { withCredentials: true }); }
      catch (err) { swConnPill("err", "No live feed"); swNote(String((err && err.message) || err)); return; }
      swarm.es = es;
      es.onopen = () => { swarm.failures = 0; swConnPill("live", "Live"); };
      const on = (kind) => es.addEventListener(kind, (ev) => {
        let env = null;
        try { env = JSON.parse(ev.data); } catch { return; }
        swApplyFrame(kind, env);
        swScheduleRender();
      });
      on("tree"); on("power"); on("seat"); on("presence"); on("run"); on("delivery");
      es.addEventListener("resync", () => swResync());
      es.onerror = () => {
        // A non-200 on reconnect (an expired session's 401) closes the
        // source PERMANENTLY: onerror fires once with readyState CLOSED and
        // never again. Re-snapshot — a failing snapshot lands on the honest
        // "Unavailable" + retry loop, never a frozen city saying live-ish.
        if (swarm.es && swarm.es.readyState === EventSource.CLOSED) { swResync(); return; }
        // A dropped connection: the browser reconnects itself, sending
        // Last-Event-ID (journaled frames carry id:). After three drops in
        // a row without one event, stop trusting the staling view and
        // re-snapshot instead.
        swarm.failures += 1;
        if (swarm.failures >= 3) { swarm.failures = 0; swResync(); return; }
        swConnPill("sync", "Reconnecting…");
      };
    }
    // The feed reducers — one named function per kind (the contract's table,
    // v1.4), pure map mutations so the gates slice and DRIVE them, never a
    // copy. swApplyFrame is the one envelope lane: monotonic seq, dispatch.
    function swApplyFrame(kind, env) {
      if (env && Number(env.seq) > swarm.seq) swarm.seq = Number(env.seq);
      const key = String((env && env.key) || "");
      const op = String((env && env.op) || "update");
      const p = (env && env.payload) || {};
      if (kind === "tree") swApplyTree(key, op, p);
      else if (kind === "power") swApplyPower(key, op, p);
      else if (kind === "seat") swApplySeat(key, op, p);
      else if (kind === "presence") swApplyPresence(key, op, p);
      else if (kind === "run") swApplyRun(key, op, p);
      else if (kind === "delivery") swApplyDelivery(key, op, p);
    }
    function swApplyTree(key, op, p) {
      if (op === "tombstone") {
        // A tombstone tombs exactly its rung: it stays in the tree (its
        // children stay live, the parent chain keeps composing) and renders
        // degraded.
        const row = swarm.tree.get(key);
        if (row) row.archived = true;
      } else {
        swarm.tree.set(key, { rung: p.rung, parent: p.parent, baseline: p.baseline, archived: false });
      }
    }
    function swApplyPower(key, op, p) {
      if (op === "tombstone") swarm.holds.delete(key);  // a hold's only tombstone is its resume
      else swarm.holds.set(key, Object.assign({ key }, p));
    }
    function swApplySeat(key, op, p) {
      if (op === "tombstone") swarm.seats.delete(key);
      else swarm.seats.set(key, Array.isArray(p.rooms) ? p.rooms : []);
    }
    function swApplyPresence(key, op, p) {
      if (op === "tombstone") swarm.presence.delete(key);
      else swarm.presence.set(key, p);
    }
    function swApplyRun(key, op, p) {
      if (op === "tombstone") swarm.runs.delete(key);  // terminal state
      else swarm.runs.set(key, { state: p.state, room: p.room });
    }
    function swApplyDelivery(key, _op, p) {
      const row = swarm.activity.get(key) || { count: 0, at: 0 };
      row.count += Math.max(1, Number(p.coalesced || 1));
      row.at = Date.now();
      swarm.activity.set(key, row);
    }
    function swScheduleRender() {
      if (swarm.raf) return;
      swarm.raf = requestAnimationFrame(() => { swarm.raf = 0; swRender(); });
    }
    // The composition law (v1.4): a rung is held when it or any ancestor —
    // or the designated root — carries a live hold; every PARENTLESS rung is
    // an implicit child of the root. Returns the nearest governing hold.
    function swHeldBy(key) {
      const seen = new Set();
      let k = String(key);
      while (k && !seen.has(k)) {
        seen.add(k);
        const hold = swarm.holds.get(k);
        if (hold) return hold;
        const row = swarm.tree.get(k);
        k = row && row.parent ? String(row.parent) : "";
      }
      if (swarm.root && !seen.has(swarm.root)) return swarm.holds.get(swarm.root) || null;
      return null;
    }
    function swPresenceDot(agent) {
      const p = swarm.presence.get(agent);
      const state = p && p.state ? String(p.state) : "offline";
      return `<span class="swarm-dot" data-presence="${esc(state)}" data-af-tip="${esc(agent)}: ${esc(state)}"></span>`;
    }
    function swSeatsIn(room) {
      const out = [];
      for (const [agent, rooms] of swarm.seats) {
        for (const r of rooms) {
          if (String(r && r.room) === room) out.push({ agent, role: String((r && r.role) || "member") });
        }
      }
      out.sort((a, b) => a.agent.localeCompare(b.agent));
      return out;
    }
    function swRungHtml(key, childrenOf) {
      const row = swarm.tree.get(key) || {};
      const hold = swarm.holds.get(key) || null;
      const governing = swHeldBy(key);
      const dark = !!governing;
      const badges = [`<span class="swarm-badge">${esc(String(row.rung || "rung"))}</span>`];
      if (row.archived) badges.push('<span class="swarm-badge swarm-badge--archived">archived</span>');
      if (dark) {
        const own = hold ? "held" : "dark (held above)";
        const why = governing ? `${governing.by || "?"}${governing.reason ? ": " + governing.reason : ""}` : "";
        badges.push(`<span class="swarm-badge swarm-badge--held" data-af-tip="${esc(why)}">${esc(own)}</span>`);
      }
      const act = swarm.activity.get(key);
      if (act && act.count) badges.push(`<span class="swarm-badge swarm-badge--activity" data-af-tip="Mail activity since this view connected (a coalesced weight, not an exact count)">~${esc(String(act.count))} msgs</span>`);
      const runsHere = [...swarm.runs].filter(([, r]) => String((r && r.room) || "") === key).length;
      if (runsHere) badges.push(`<span class="swarm-badge">${esc(String(runsHere))} run${runsHere > 1 ? "s" : ""}</span>`);
      const seats = swSeatsIn(key);
      const seatLine = seats.length
        ? `<div class="swarm-seatline">${seats.map((s) =>
            `<span class="swarm-seat">${swPresenceDot(s.agent)}${esc(s.agent)}<span class="swarm-seat-role">${esc(s.role)}</span></span>`).join("")}</div>`
        : "";
      const kids = (childrenOf.get(key) || []).map((k) => swRungHtml(k, childrenOf)).join("");
      return `<div class="swarm-rung${dark ? " swarm-rung--dark" : ""}${row.archived ? " swarm-rung--archived" : ""}">`
        + `<div class="swarm-rung-row"><span class="swarm-rung-name">${esc(key)}</span>${badges.join("")}</div>`
        + seatLine + kids + "</div>";
    }
    function swRender() {
      if (!$("swarm-city")) return;
      const seqEl = $("swarm-seq");
      if (seqEl) seqEl.textContent = `seq ${swarm.seq}`;
      const rootEl = $("swarm-root");
      if (rootEl) rootEl.textContent = swarm.root || "none designated";
      const rootHeld = !!(swarm.root && swarm.holds.get(swarm.root));
      const heldBadge = $("swarm-root-held");
      if (heldBadge) heldBadge.classList.toggle("hidden", !rootHeld);
      // The ladder: children keyed by parent; tops are rungs whose parent is
      // absent from the tree (parentless, or the parent never projected).
      const childrenOf = new Map();
      const tops = [];
      for (const [key, row] of swarm.tree) {
        const parent = row.parent ? String(row.parent) : "";
        if (parent && swarm.tree.has(parent)) {
          if (!childrenOf.has(parent)) childrenOf.set(parent, []);
          childrenOf.get(parent).push(key);
        } else {
          tops.push(key);
        }
      }
      const rungOrder = { building: 0, floor: 1, room: 2 };
      const byLadder = (a, b) => {
        const ra = rungOrder[String((swarm.tree.get(a) || {}).rung)] ?? 9;
        const rb = rungOrder[String((swarm.tree.get(b) || {}).rung)] ?? 9;
        return ra - rb || a.localeCompare(b);
      };
      for (const list of childrenOf.values()) list.sort(byLadder);
      tops.sort(byLadder);
      $("swarm-city").innerHTML = tops.length
        ? tops.map((k) => swRungHtml(k, childrenOf)).join("")
        : '<p class="swarm-empty">The city is empty: no rungs are projected yet.</p>';
      const runsEl = $("swarm-runs");
      if (runsEl) {
        const rows = [...swarm.runs].sort((a, b) => a[0].localeCompare(b[0]));
        runsEl.innerHTML = rows.length
          ? rows.map(([id, r]) =>
              `<div class="swarm-run"><span class="swarm-run-id" data-af-tip="${esc(id)}">${esc(id)}</span>`
              + `<span class="swarm-badge">${esc(String((r && r.state) || "?"))}</span>`
              + `<span class="swarm-run-room">${esc(r && r.room ? String(r.room) : "no room")}</span></div>`).join("")
          : '<p class="swarm-empty">No live runs.</p>';
      }
    }
    // The stream follows the tab (setActiveTab calls this): leaving Swarm
    // closes it — a paused view says so, never pretends to be live —
    // returning re-reads the snapshot (the contract's start, always).
    function swOnTabChange(next) {
      const entering = next === "swarm";
      if (entering && !swarm.open) {
        swarm.open = true;
        swSnapshot();
      } else if (!entering && swarm.open) {
        swarm.open = false;
        swCloseFeed();
        clearTimeout(swarm.retry);
        swConnPill("off", "Paused");
      }
    }
"""
