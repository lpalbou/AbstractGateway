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

The write side (landing 3) is the two acts above the city: **Stand up** (a
ladder of rungs, its charter and first asks, role seats) and **Give a
project** (the 1226 effort vocabulary: class + derived-knobs sentence from
``GET /city/effort-classes``, optional finish-in-X-hours deadline, tokens
uncapped by default). Every write is ONE swarm-lead door call — the page
holds no hub logic at all, so deleting a door call turns the act red (the
1223 gate). The stand-up runs its steps in order and a refused step STOPS
the run with the door's own sentence; what already landed stays, visible
live in the city above. A seat's answer shows the key file PATH, never the
key.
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
    <span id="swarm-weather" class="swarm-weather" data-weather="unknown"
          data-af-tip="The city's weather (contract v1.6): thresholded from named gateway inputs, never worst-of-children. Unknown until the first evaluation is served.">weather: —</span>
    <span id="swarm-tz" class="swarm-tz"
          data-af-tip="The gateway host's IANA timezone. A dash means the platform hides it — the feed serves null, never a guessed zone.">tz —</span>
    <span id="swarm-seq" class="swarm-seq" data-af-tip="The feed sequence this view has applied">seq —</span>
  </div>
  <p id="swarm-weather-reasons" class="swarm-weather-reasons hidden"></p>
  <p id="swarm-note" class="section-note hidden"></p>
  <div class="swarm-acts">
    <button id="swarm-act-standup" class="swarm-act-btn" type="button"
            data-af-tip="Create a ladder of rungs, post its charter and first asks, seat role seats">Stand up…</button>
    <button id="swarm-act-project" class="swarm-act-btn" type="button"
            data-af-tip="Give a room a project with an effort class; tokens stay uncapped unless you cap them">Give a project…</button>
  </div>
  <form id="swarm-standup" class="swarm-form hidden" novalidate>
    <h3 class="swarm-card-title">Stand up a swarm</h3>
    <p class="swarm-form-note">Name the rungs to create (blank = skip). The charter, asks and
      seats land on the deepest rung named. Each step is one door call; a refused step stops
      the run and says why — what already landed stays, live in the city above.</p>
    <div class="swarm-form-row">
      <label>Building <input id="swarm-su-building" autocomplete="off" placeholder="hq"></label>
      <label>Floor <input id="swarm-su-floor" autocomplete="off" placeholder="hq-floor-1"></label>
      <label>Room <input id="swarm-su-room" autocomplete="off" placeholder="ops"></label>
    </div>
    <label class="swarm-form-wide">Purpose (one line, rides the rung's meta)
      <input id="swarm-su-purpose" autocomplete="off"></label>
    <label class="swarm-form-wide">Charter (posted as the rung's first pinned message)
      <textarea id="swarm-su-charter" rows="3"></textarea></label>
    <label class="swarm-form-wide">First asks — one per line
      <textarea id="swarm-su-asks" rows="3"></textarea></label>
    <label class="swarm-form-wide">Seats to mint — one per line: <code>agent-id [role]</code>
      <textarea id="swarm-su-seats" rows="2"></textarea></label>
    <div class="swarm-form-foot">
      <button type="submit" class="swarm-act-btn">Stand up</button>
      <span id="swarm-su-progress" class="swarm-progress"></span>
    </div>
    <p id="swarm-su-msg" class="swarm-form-msg"></p>
    <ul id="swarm-su-keys" class="swarm-keylist"></ul>
  </form>
  <form id="swarm-project" class="swarm-form hidden" novalidate>
    <h3 class="swarm-card-title">Give a project</h3>
    <div class="swarm-form-row">
      <label>Room <select id="swarm-pr-room"></select></label>
      <label>Name <input id="swarm-pr-name" autocomplete="off" placeholder="city-view"></label>
    </div>
    <fieldset id="swarm-pr-effort" class="swarm-effort">
      <legend>Effort class</legend>
      <p class="swarm-form-note">Loading the vocabulary…</p>
    </fieldset>
    <div class="swarm-form-row">
      <label>Deadline, hours (optional) <input id="swarm-pr-deadline" type="number" min="1" step="1"></label>
      <label>Token cap (optional — uncapped by default)
        <input id="swarm-pr-cap" type="number" min="1" step="1"></label>
    </div>
    <div class="swarm-form-foot">
      <button type="submit" class="swarm-act-btn">Give the project</button>
    </div>
    <p id="swarm-pr-msg" class="swarm-form-msg"></p>
  </form>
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
    @media (max-width: 1023.98px) { .swarm-grid { grid-template-columns: 1fr; } }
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
    .swarm-badge--architect { color: var(--accent); border-color: var(--accent); }
    .swarm-badge--root { color: var(--accent); border-color: var(--accent); }
    /* The health window (v1.6): blue ok, green working, orange optional,
       red required — and UNKNOWN as its own visual (dashed, muted), because
       a missing health row must never dress as ok. */
    .swarm-badge--health[data-health="ok"] { color: var(--info); border-color: var(--info); }
    .swarm-badge--health[data-health="working"] { color: var(--success); border-color: var(--success); }
    .swarm-badge--health[data-health="attention_optional"] { color: var(--warning); border-color: var(--warning); }
    .swarm-badge--health[data-health="attention_required"] { color: var(--error); border-color: var(--error); }
    .swarm-badge--health[data-health="unknown"] { color: var(--text-muted); border-style: dashed; }
    .swarm-weather { display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px;
      border: 1px solid var(--ui-border-2); border-radius: 999px; font-size: var(--font-size-sm);
      color: var(--text-secondary); }
    .swarm-weather::before { content: ""; width: 8px; height: 8px; border-radius: 50%;
      background: var(--text-muted); }
    .swarm-weather[data-weather="clear"]::before { background: var(--info); }
    .swarm-weather[data-weather="cloudy"]::before { background: var(--warning); }
    .swarm-weather[data-weather="storm"]::before { background: var(--error); }
    .swarm-weather-reasons { margin: 0; font-size: var(--font-size-xs); color: var(--text-secondary); }
    .swarm-tz { font-size: var(--font-size-xs); color: var(--text-muted); font-family: var(--font-mono); }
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
    .swarm-acts { display: flex; gap: 8px; }
    .swarm-act-btn { padding: 4px 12px; border: 1px solid var(--ui-border-2);
      border-radius: var(--radius-md); background: var(--ui-surface-2); color: var(--text-primary);
      font-size: var(--font-size-sm); cursor: pointer; }
    .swarm-act-btn:hover { border-color: var(--accent); }
    .swarm-form { border: 1px solid var(--ui-border-1); border-radius: var(--radius-lg);
      background: var(--ui-surface-1); padding: 12px 14px; display: flex;
      flex-direction: column; gap: 8px; }
    .swarm-form label { display: flex; flex-direction: column; gap: 3px;
      font-size: var(--font-size-sm); color: var(--text-secondary); min-width: 0; }
    .swarm-form input, .swarm-form textarea, .swarm-form select {
      font: inherit; color: var(--text-primary); background: var(--ui-surface-2);
      border: 1px solid var(--ui-border-2); border-radius: var(--radius-md); padding: 4px 8px; }
    .swarm-form-row { display: flex; gap: 10px; flex-wrap: wrap; }
    .swarm-form-row > label { flex: 1 1 140px; }
    .swarm-form-note { margin: 0; font-size: var(--font-size-xs); color: var(--text-muted); }
    .swarm-form-foot { display: flex; align-items: center; gap: 10px; }
    .swarm-progress { font-size: var(--font-size-xs); color: var(--text-muted); }
    .swarm-form-msg { margin: 0; font-size: var(--font-size-sm); }
    .swarm-form-msg[data-kind="ok"] { color: var(--success); }
    .swarm-form-msg[data-kind="err"] { color: var(--error); }
    .swarm-effort { border: 1px solid var(--ui-border-2); border-radius: var(--radius-md);
      padding: 8px 10px; display: flex; flex-direction: column; gap: 6px; }
    .swarm-effort legend { font-size: var(--font-size-sm); color: var(--text-secondary); padding: 0 4px; }
    .swarm-effort .swarm-effort-row { display: flex; align-items: baseline; gap: 8px;
      font-size: var(--font-size-sm); flex-direction: row; }
    .swarm-effort .swarm-effort-means { color: var(--text-muted); font-size: var(--font-size-xs); }
    .swarm-keylist { margin: 0; padding-left: 18px; font-size: var(--font-size-xs);
      color: var(--text-secondary); font-family: var(--font-mono); }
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
      health: new Map(),    // v1.6: key -> {scope, state, reasons}; ABSENCE IS UNKNOWN, never ok
      situation: null,      // v1.6: {weather, reasons, evaluated_at}; null = unknown sky
      timezone: null,       // v1.6: the gateway host's IANA zone; null is rendered as a dash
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
        for (const r of (snap.tree || [])) swarm.tree.set(String(r.key), { rung: r.rung, parent: r.parent, baseline: r.baseline, architect: r.architect || null, archived: false });
        for (const h of (snap.holds || [])) swarm.holds.set(String(h.key), h);
        for (const s of (snap.seats || [])) swarm.seats.set(String(s.key), Array.isArray(s.rooms) ? s.rooms : []);
        for (const p of (snap.presence || [])) swarm.presence.set(String(p.key), p);
        for (const r of (snap.runs || [])) swarm.runs.set(String(r.key), { state: r.state, room: r.room });
        // v1.5 activity baselines: the head is the room's true total
        // (positions ever minted); `count` stays the since-connect weight.
        for (const a of (snap.activity || [])) {
          const head = Number(a.head);
          swarm.activity.set(String(a.key), { head: Number.isFinite(head) ? head : null, count: 0, at: a.at });
        }
        // v1.6: the health lane (a key the snapshot does not name is
        // unknown), the weather (null until the first evaluation), the zone.
        // snap.census.at null means THIS gateway process never read its hall
        // (it is replaying an old journal): its health rows and sky are
        // unknown-age history, rendered as unknown — never as the present.
        const censusFresh = !!(snap.census && snap.census.at != null);
        swarm.health.clear();
        if (censusFresh) {
          for (const h of (snap.health || [])) {
            swarm.health.set(String(h.key), { scope: h.scope, state: h.state, reasons: Array.isArray(h.reasons) ? h.reasons : [] });
          }
        }
        swarm.situation = censusFresh ? (snap.situation || null) : null;
        swarm.timezone = snap.timezone == null ? null : String(snap.timezone);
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
      on("health"); on("situation");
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
      // The monotonic guard GUARDS: an old frame (a replay at or below the
      // applied seq) must not mutate newer state, not just leave the
      // counter alone.
      if (!env || Number(env.seq) <= swarm.seq) return;
      swarm.seq = Number(env.seq);
      const key = String((env && env.key) || "");
      const op = String((env && env.op) || "update");
      const p = (env && env.payload) || {};
      if (kind === "tree") swApplyTree(key, op, p);
      else if (kind === "power") swApplyPower(key, op, p);
      else if (kind === "seat") swApplySeat(key, op, p);
      else if (kind === "presence") swApplyPresence(key, op, p);
      else if (kind === "run") swApplyRun(key, op, p);
      else if (kind === "delivery") swApplyDelivery(key, op, p);
      else if (kind === "health") swApplyHealth(key, op, p);
      else if (kind === "situation") swApplySituation(p);
    }
    function swApplyTree(key, op, p) {
      if (op === "tombstone") {
        // A tombstone tombs exactly its rung: it stays in the tree (its
        // children stay live, the parent chain keeps composing) and renders
        // degraded.
        const row = swarm.tree.get(key);
        if (row) row.archived = true;
      } else {
        swarm.tree.set(key, { rung: p.rung, parent: p.parent, baseline: p.baseline, architect: p.architect || null, archived: false });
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
    function swApplyHealth(key, op, p) {
      // A health tombstone means the key LEFT the lane — the rung renders
      // UNKNOWN from that moment, never ok (contract v1.6 §0).
      if (op === "tombstone") swarm.health.delete(key);
      else swarm.health.set(key, { scope: p.scope, state: p.state, reasons: Array.isArray(p.reasons) ? p.reasons : [] });
    }
    function swApplySituation(p) {
      swarm.situation = {
        weather: String((p && p.weather) || "unknown"),
        reasons: Array.isArray(p && p.reasons) ? p.reasons : [],
        evaluated_at: p && p.evaluated_at,
      };
    }
    function swApplyDelivery(key, _op, p) {
      const row = swarm.activity.get(key) || { head: null, count: 0, at: 0 };
      // v1.5: the marker carries the room's head and clock — the total
      // RECONCILES to the served head (self-healing), never
      // baseline+increment arithmetic. Heads are per-room monotonic, so a
      // LOWER head means the source's epoch broke: re-read the snapshot
      // instead of rendering a total that goes backwards.
      const head = Number(p && p.head);
      if (Number.isFinite(head)) {
        if (row.head != null && head < row.head) { swResync(); return; }
        row.head = head;
      }
      row.count += Math.max(1, Number(p.coalesced || 1));
      row.at = (p && p.at != null) ? p.at : Date.now() / 1000;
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
      // A channel without a rung word is a plain hall channel, not a ladder
      // rung — no badge beats a made-up word.
      const badges = row.rung ? [`<span class="swarm-badge">${esc(String(row.rung))}</span>`] : [];
      if (swarm.root && key === swarm.root) {
        badges.push('<span class="swarm-badge swarm-badge--root" data-af-tip="The designated root: the city-wide switch">root</span>');
      }
      if (row.archived) badges.push('<span class="swarm-badge swarm-badge--archived">archived</span>');
      // The architect (v1.5): render the row's value, nothing else — an
      // absent architect renders as absence, never derived from members.
      if (row.architect) {
        badges.push(`<span class="swarm-badge swarm-badge--architect" data-af-tip="The rung's architect seat (the channel's meta row)">architect: ${esc(String(row.architect))}</span>`);
      }
      if (dark) {
        const own = hold ? "held" : "dark (held above)";
        const why = governing ? `${governing.by || "?"}${governing.reason ? ": " + governing.reason : ""}` : "";
        badges.push(`<span class="swarm-badge swarm-badge--held" data-af-tip="${esc(why)}">${esc(own)}</span>`);
      }
      // The health window (v1.6): render the lane's row, or UNKNOWN when the
      // lane has none — a missing row never dresses as ok (§0's law).
      const hrow = swarm.health.get(key) || null;
      const hstate = hrow && hrow.state ? String(hrow.state) : "unknown";
      const hwhy = hrow
        ? ((hrow.reasons || []).length
            ? hrow.reasons.map((r) => `${String((r && r.code) || "?")}${r && r.detail ? ": " + String(r.detail) : ""}`).join("; ")
            : "ok: every wired source read clean this pass")
        : "no health row served for this rung: unknown, never ok";
      const hword = hstate === "attention_required" ? "attention" : hstate === "attention_optional" ? "issues" : hstate;
      badges.push(`<span class="swarm-badge swarm-badge--health" data-health="${esc(hstate)}" data-af-tip="${esc(hwhy)}">${esc(hword)}</span>`);
      const act = swarm.activity.get(key);
      if (act && act.head != null) {
        // v1.5: the served head — positions ever minted in the room
        // (monotonic, tombstones included), never "readable messages".
        badges.push(`<span class="swarm-badge swarm-badge--activity" data-af-tip="Positions ever minted in this room (tombstones included); +${esc(String(act.count))} since this view connected">${esc(String(act.head))} msgs</span>`);
      } else if (act && act.count) {
        badges.push(`<span class="swarm-badge swarm-badge--activity" data-af-tip="Mail activity since this view connected (a coalesced weight, not an exact count)">~${esc(String(act.count))} msgs</span>`);
      }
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
      // The weather (v1.6): a null situation is an UNKNOWN sky (the feed has
      // not evaluated yet), never rendered as clear. A non-clear sky whose
      // reasons list is empty is a contract violation said out loud —
      // office's countersign rule, adopted here too.
      const sit = swarm.situation;
      const weather = sit && sit.weather ? String(sit.weather) : "unknown";
      const wEl = $("swarm-weather");
      if (wEl) {
        wEl.dataset.weather = weather;
        wEl.textContent = `weather: ${weather === "unknown" ? "—" : weather}`;
      }
      const wrEl = $("swarm-weather-reasons");
      if (wrEl) {
        let why = "";
        if (sit && weather !== "clear" && weather !== "unknown") {
          const rs = Array.isArray(sit.reasons) ? sit.reasons : [];
          why = rs.length
            ? rs.map((r) => `${String((r && r.code) || "?")}${r && r.detail ? " — " + String(r.detail) : ""}`).join(" · ")
            : `the sky is ${weather} but the feed served an empty reasons list — a contract violation worth reporting`;
        }
        wrEl.textContent = why;
        wrEl.classList.toggle("hidden", !why);
      }
      const tzEl = $("swarm-tz");
      if (tzEl) tzEl.textContent = `tz ${swarm.timezone || "—"}`;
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
      swRoomOptions();  // rooms arrive live; the picker follows (selection kept)
    }
    // ---- The two acts (landing 3): every write is ONE door call — the page
    // holds no hub logic at all (delete a door call and the act goes red).
    // A refused step STOPS the run and says the door's own sentence; what
    // already landed stays, visible live in the city above.
    function swStandupPlan(f) {
      const building = String(f.building || "").trim();
      const floor = String(f.floor || "").trim();
      const room = String(f.room || "").trim();
      const deepest = room || floor || building;
      if (!deepest) return { error: "Name at least one rung (building, floor or room)." };
      const steps = [];
      if (building) steps.push({ label: `building ${building}`, path: "/api/gateway/city/rungs",
        body: { key: building, rung: "building", parent: null } });
      if (floor) steps.push({ label: `floor ${floor}`, path: "/api/gateway/city/rungs",
        body: { key: floor, rung: "floor", parent: building || null } });
      if (room) steps.push({ label: `room ${room}`, path: "/api/gateway/city/rungs",
        body: { key: room, rung: "room", parent: floor || building || null } });
      const purpose = String(f.purpose || "").trim();
      const charter = String(f.charter || "").trim();
      if (purpose || charter) steps.push({ label: `charter of ${deepest}`,
        path: `/api/gateway/city/rungs/${encodeURIComponent(deepest)}/charter`,
        body: { purpose, charter } });
      const asks = String(f.asks || "").split("\n").map((s) => s.trim()).filter(Boolean);
      if (asks.length) steps.push({ label: `first asks in ${deepest}`,
        path: `/api/gateway/city/rungs/${encodeURIComponent(deepest)}/asks`,
        body: { posts: asks.map((body) => ({ body })) } });
      for (const line of String(f.seats || "").split("\n")) {
        const parts = line.trim().split(/\s+/).filter(Boolean);
        if (!parts.length) continue;
        // A third word would be dropped silently — refuse it loudly instead.
        if (parts.length > 2) return { error: "A seat line is: agent-id [role] — one seat per line." };
        steps.push({ label: `seat ${parts[0]}`, seat: true, path: "/api/gateway/city/seats",
          body: { agent: parts[0], room: deepest, role: parts[1] || "member", class: "role" } });
      }
      return { steps };
    }
    function swProjectBody(f) {
      const name = String(f.name || "").trim();
      const room = String(f.room || "").trim();
      const effort = String(f.effort || "").trim();
      if (!name) return { error: "Name the project." };
      if (!room) return { error: "Pick the room the project lands in." };
      if (!effort) return { error: "Pick an effort class." };
      const body = { name, room, effort };
      // EMPTY means absence (the contract's word for uncapped / no deadline);
      // a non-empty value that is not a valid number is REFUSED, never
      // silently reinterpreted as unlimited spend.
      const deadlineRaw = String(f.deadline_hours == null ? "" : f.deadline_hours).trim();
      if (deadlineRaw) {
        const deadline = Number(deadlineRaw);
        if (!Number.isFinite(deadline) || deadline <= 0) {
          return { error: "The deadline is hours, a positive number — or blank for none." };
        }
        body.deadline_hours = deadline;
      }
      const capRaw = String(f.token_cap == null ? "" : f.token_cap).trim();
      if (capRaw) {
        const cap = Number(capRaw);
        if (!Number.isInteger(cap) || cap <= 0) {
          return { error: "The token cap is a positive whole number — or blank for uncapped." };
        }
        body.token_cap = cap;
      }
      // No cap key at all = the door's default: tokens UNCAPPED.
      return { body };
    }
    function swFormMsg(id, kind, text) {
      const el = $(id);
      if (el) { el.dataset.kind = kind; el.textContent = text; }
    }
    async function swStandupRun(steps) {
      const progress = $("swarm-su-progress");
      const keys = $("swarm-su-keys");
      if (keys) keys.innerHTML = "";
      for (let i = 0; i < steps.length; i += 1) {
        const step = steps[i];
        if (progress) progress.textContent = `${i + 1}/${steps.length}: ${step.label}…`;
        let out = null;
        try {
          out = await api(step.path, { method: "POST", body: JSON.stringify(step.body) });
        } catch (err) {
          if (progress) progress.textContent = "";
          swFormMsg("swarm-su-msg", "err",
            `The step "${step.label}" was refused: ${String((err && err.message) || err)} `
            + `(${i} of ${steps.length} steps landed and stay — the city above shows them).`);
          return false;
        }
        // A seat's answer carries the key file PATH — never the key itself.
        if (step.seat && out && out.key_path && keys) {
          const li = document.createElement("li");
          li.textContent = `${step.body.agent}: ${out.key_path}`;
          keys.appendChild(li);
        }
      }
      if (progress) progress.textContent = "";
      const seatWords = steps.some((s) => s.seat)
        ? " Seats join their room themselves with the invite token in their key file."
        : "";
      swFormMsg("swarm-su-msg", "ok",
        `Done — ${steps.length} step${steps.length > 1 ? "s" : ""} landed.${seatWords}`);
      return true;
    }
    async function swEffortLoad() {
      if (swarm.effort) return;
      const box = $("swarm-pr-effort");
      if (!box) return;
      try {
        const out = await api("/api/gateway/city/effort-classes");
        swarm.effort = out;
        const rows = (out.classes || []).map((c) =>
          `<label class="swarm-effort-row"><input type="radio" name="swarm-effort" value="${esc(c.effort)}"${c.effort === "standard" ? " checked" : ""}>`
          + `<span>${esc(c.effort)}</span><span class="swarm-effort-means">${esc(c.means)}</span></label>`).join("");
        box.innerHTML = `<legend>Effort class</legend>${rows}`
          + `<p class="swarm-form-note">Tokens are ${esc(String(out.tokens_default || "uncapped"))} by default; a limit that ever triggers is loud, never a silent truncation.</p>`;
      } catch (err) {
        box.innerHTML = `<legend>Effort class</legend><p class="swarm-form-note">The vocabulary is unavailable: ${esc(String((err && err.message) || err))}</p>`;
      }
    }
    function swRoomOptions() {
      const sel = $("swarm-pr-room");
      if (!sel) return;
      // Live feed under a live form: never close an OPEN picker mid-choice,
      // and leave the DOM alone when the room list did not change.
      if (sel === document.activeElement) return;
      const rooms = [...swarm.tree].filter(([, r]) => r && r.rung === "room" && !r.archived)
        .map(([k]) => k).sort();
      const want = rooms.join("\n");
      if (sel.dataset.rooms === want) return;
      sel.dataset.rooms = want;
      const current = sel.value;
      sel.innerHTML = rooms.length
        ? rooms.map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join("")
        : '<option value="">(no rooms yet)</option>';
      if (current && rooms.includes(current)) sel.value = current;
    }
    function swWireActs() {
      if (swarm.wired) return;
      swarm.wired = true;
      const standup = $("swarm-standup");
      const project = $("swarm-project");
      $("swarm-act-standup").onclick = () => { standup.classList.toggle("hidden"); project.classList.add("hidden"); };
      $("swarm-act-project").onclick = () => {
        project.classList.toggle("hidden"); standup.classList.add("hidden");
        swEffortLoad(); swRoomOptions();
      };
      standup.onsubmit = async (ev) => {
        ev.preventDefault();
        // One run at a time: a second click mid-run would interleave two
        // runs on one progress line and paint the duplicate's 409 over the
        // first run's honest progress.
        if (swarm.suBusy) return;
        swarm.suBusy = true;
        const btn = standup.querySelector('button[type="submit"]');
        if (btn) btn.disabled = true;
        try {
          swFormMsg("swarm-su-msg", "ok", "");
          const plan = swStandupPlan({
            building: $("swarm-su-building").value, floor: $("swarm-su-floor").value,
            room: $("swarm-su-room").value, purpose: $("swarm-su-purpose").value,
            charter: $("swarm-su-charter").value, asks: $("swarm-su-asks").value,
            seats: $("swarm-su-seats").value,
          });
          if (plan.error) { swFormMsg("swarm-su-msg", "err", plan.error); return; }
          await swStandupRun(plan.steps);
        } finally {
          swarm.suBusy = false;
          if (btn) btn.disabled = false;
        }
      };
      project.onsubmit = async (ev) => {
        ev.preventDefault();
        // One give at a time: the store row overwrites idempotently but the
        // ask post does not — a double-click would post the ask twice.
        if (swarm.prBusy) return;
        swarm.prBusy = true;
        const btn = project.querySelector('button[type="submit"]');
        if (btn) btn.disabled = true;
        try {
          swFormMsg("swarm-pr-msg", "ok", "");
          const effort = (document.querySelector('input[name="swarm-effort"]:checked') || {}).value || "";
          const built = swProjectBody({
            name: $("swarm-pr-name").value, room: $("swarm-pr-room").value, effort,
            deadline_hours: $("swarm-pr-deadline").value, token_cap: $("swarm-pr-cap").value,
          });
          if (built.error) { swFormMsg("swarm-pr-msg", "err", built.error); return; }
          const row = await api("/api/gateway/city/projects", { method: "POST", body: JSON.stringify(built.body) });
          const capWords = row.token_cap ? `token cap ${row.token_cap}` : "tokens uncapped";
          const deadlineWords = row.deadline_hours ? `; finish in ${row.deadline_hours} hours` : "";
          swFormMsg("swarm-pr-msg", "ok",
            `Project ${row.name} given to ${built.body.room} — effort ${row.effort}, ${capWords}${deadlineWords}.`);
        } catch (err) {
          swFormMsg("swarm-pr-msg", "err", String((err && err.message) || err));
        } finally {
          swarm.prBusy = false;
          if (btn) btn.disabled = false;
        }
      };
    }
    // The stream follows the tab (setActiveTab calls this): leaving Swarm
    // closes it — a paused view says so, never pretends to be live —
    // returning re-reads the snapshot (the contract's start, always).
    function swOnTabChange(next) {
      const entering = next === "swarm";
      if (entering && !swarm.open) {
        swarm.open = true;
        swWireActs();
        swSnapshot();
      } else if (!entering && swarm.open) {
        swarm.open = false;
        swCloseFeed();
        clearTimeout(swarm.retry);
        swConnPill("off", "Paused");
      }
    }
"""
