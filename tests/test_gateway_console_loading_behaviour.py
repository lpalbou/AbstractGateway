"""What the console shows WHILE it reads, checked by running it (owner report 2026-11-29: "every time there is
something loading, at a tab level or panel level, we should have a proper waiting spinning wheel").

tests/test_gateway_console_loading_visuals.py checks that each function's source names the loading visual; that
was not enough: the Skills and MCP tables named it and never showed it, because their loaders awaited the answer
before the first render. Here each panel's SHIPPED functions run under node with the request left pending:

- the ring and its words are in the panel before anything is awaited;
- the answer replaces them;
- a failed read replaces them with words, and a new try shows the ring again.

How: the functions are sliced from the served page and run inside a scope where every name the test did not
provide is a stand-in returning "" (the page has thousands of helpers; a panel's loading and error states need
three). Each test lists the stand-ins it accepts, so a helper that matters is never replaced unnoticed.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List

import pytest
from node_requirement import require_node

from abstractgateway.console import gateway_console_html

pytestmark = pytest.mark.basic

RING = '<span class="spin-inline"'
LOAD = ("loadingMarkup", "uiLoading", "loadingNote", "tableLoadingRow")


def _source() -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", gateway_console_html(), flags=re.S))


def _slice_const(source: str, name: str) -> str:
    """`const <name> = { ... };` or `[ ... ];` verbatim, bracket-matched (strings skipped)."""
    m = re.search(r"const " + re.escape(name) + r" = ", source)
    assert m, f"const {name} not found in the console JavaScript"
    i = m.end()
    opener = source[i]
    closer = {"{": "}", "[": "]"}[opener]
    depth, quote, j = 0, "", i
    while True:
        ch = source[j]
        if quote:
            if ch == "\\":
                j += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'`":
            quote = ch
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                break
        j += 1
    return source[m.start() : j + 1] + ";"


def _slice_line_const(source: str, name: str) -> str:
    m = re.search(r"^\s*const " + re.escape(name) + r" = [^\n]*;", source, flags=re.M)
    assert m, f"const {name} not found in the console JavaScript"
    return m.group(0)


_RUNNER = r"""
const escHtml = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
class El {
  constructor(tag, id) {
    this.tag = tag; this.id = id || ""; this.children = []; this._html = ""; this.hidden = false; this.disabled = false; this.value = "";
    this.className = ""; this.attrs = {}; this.dataset = {}; this.style = {};
    const set = new Set();
    this.classList = { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c),
      toggle: (c, on) => { const want = on === undefined ? !set.has(c) : !!on; if (want) set.add(c); else set.delete(c); return want; } };
  }
  set textContent(v) { this._html = escHtml(v); this.children = []; }
  get textContent() { return this.html().replace(/<[^>]*>/g, ""); }
  set innerHTML(v) { this._html = String(v); this.children = []; }
  get innerHTML() { return this.html(); }
  append(...nodes) { this.children.push(...nodes); }
  appendChild(n) { this.children.push(n); return n; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  querySelectorAll() { return []; }
  querySelector() { return null; }
  addEventListener() {}
  focus() {}
  html() { return this._html + this.children.map((c) => (typeof c === "string" ? escHtml(c) : c.outer())).join(""); }
  outer() { return `<${this.tag}${this.className ? ` class="${this.className}"` : ""}>${this.html()}</${this.tag}>`; }
}
const els = new Map();
const pending = [];
const requested = [];
const stubbed = new Set();
const take = (match) => {
  const i = pending.findIndex((p) => p.key.includes(match));
  if (i < 0) throw new Error("no pending request for " + match + " among " + JSON.stringify(pending.map((p) => p.path)));
  return pending.splice(i, 1)[0];
};
const known = {
  out: [], pending, requested, els, El, escHtml,
  $: (id) => { if (!els.has(id)) els.set(id, new El("div", id)); return els.get(id); },
  document: { createElement: (t) => new El(t), createTextNode: (t) => String(t), querySelectorAll: () => [], querySelector: () => null, activeElement: null },
  esc: escHtml,
  api: (path, opts) => { const key = ((opts && opts.method) || "GET") + " " + path; requested.push(key); return new Promise((resolve, reject) => pending.push({ path, key, opts, resolve, reject })); },
  tick: () => new Promise((r) => setTimeout(r, 0)),
  ring: (el) => (typeof el === "string" ? known.$(el) : el).html().includes('<span class="spin-inline"'),
  answer: (match, value) => take(match).resolve(value),
  refuse: (match, why) => take(match).reject(new Error(why)),
};
const scope = new Proxy(known, {
  has: (t, k) => typeof k === "string" && (k in t || !(k in globalThis)),
  get: (t, k) => { if (typeof k !== "string") return undefined; if (k in t) return t[k]; stubbed.add(k); return function () { return ""; }; },
  set: (t, k, v) => { t[k] = v; return true; },
});
const run = new Function("scope", "with (scope) { " + __CODE__ + "\nreturn (async () => { " + __SCENARIO__ + " })(); }");
await run(scope);
console.log(JSON.stringify({ out: known.out, stubbed: [...stubbed].sort() }));
"""


def run_console(*, functions: Iterable[str] = (), consts: Iterable[str] = (), line_consts: Iterable[str] = (),
                prelude: str = "", scenario: str, stand_ins: Iterable[str] = ()) -> List[Any]:
    """Run `scenario` over the shipped `functions`/`consts`; returns what it pushed to `out`.

    In the scenario: `$(id)` (an element, made on first use), `api` is pending until `answer(match, value)` or
    `refuse(match, why)` (`match` is part of "METHOD path"), `tick()` lets the page run, `ring(id or element)` is
    "the loading ring is in it", `requested` the calls so far ("METHOD path"). Any other name is a stand-in
    returning "", and must be listed in `stand_ins`.
    """
    from test_gateway_console_offline import _slice_function

    source = _source()
    code = "\n".join([prelude, *(_slice_line_const(source, c) for c in line_consts), *(_slice_const(source, c) for c in consts),
                      *(_slice_function(source, f) for f in functions)])
    script = _RUNNER.replace("__CODE__", json.dumps(code)).replace("__SCENARIO__", json.dumps(scenario))
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", encoding="utf-8", delete=False) as f:
        f.write(script)
        path = Path(f.name)
    try:
        proc = subprocess.run([require_node(), str(path)], capture_output=True, text=True, timeout=60, check=False)
    finally:
        path.unlink(missing_ok=True)
    assert proc.returncode == 0, proc.stderr[-3000:]
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert set(result["stubbed"]) <= set(stand_ins), f"not provided and not accepted as stand-ins: {sorted(set(result['stubbed']) - set(stand_ins))}"
    return result["out"]


# ---------------------------------------------------------------- Skills & MCP


def test_skills_and_mcp_tables_show_the_ring_before_their_lists_answer() -> None:
    during, after, retry = run_console(
        functions=LOAD + ("loadSkillsList", "renderSkillsList", "loadMcpList", "renderMcpList", "skmcpErr"), consts=("skmcp",),
        prelude='function skillsRowsMarkup(rows) { return `<tr data-rows="${rows.length}"></tr>`; }',
        stand_ins=("skmcpAdmin", "emailErrorText", "mcpRowsMarkup"),
        scenario="""
const p = loadSkillsList(); const q = loadMcpList();
out.push({ skills: $("skills-table").html(), mcp: $("mcp-table").html() });   // nothing awaited yet
answer("/skills", { skills: [{}, {}], warnings: [] }); refuse("/mcp/servers", "HTTP 500");
await p; await q;
out.push({ skills: $("skills-table").html(), mcp: $("mcp-table").html() });
const again = loadMcpList();
out.push({ mcp: $("mcp-table").html() });
answer("/mcp/servers", { servers: [] }); await again;
""")
    assert during["skills"] == f'<tr><td colspan="6" class="skmcp-empty" role="status">{RING} aria-hidden="true"></span>Reading the skills…</td></tr>'
    assert during["mcp"] == f'<tr><td colspan="5" class="skmcp-empty" role="status">{RING} aria-hidden="true"></span>Reading the MCP servers…</td></tr>'
    assert after["skills"] == '<tr data-rows="2"></tr>'
    assert RING not in after["mcp"] and "Could not list the MCP servers:" in after["mcp"]
    assert RING in retry["mcp"], "a new try shows the ring, not the old error"


# ---------------------------------------------------------------- the entity roster (its window: test_gateway_console_entity_window.py)


def test_the_entity_roster_shows_the_ring_before_its_first_read() -> None:
    during, failed = run_console(
        functions=LOAD + ("loadEntities",), prelude="const state = { entityTemplates: [], creationDefaults: null, entityMatrixSpec: null };",
        scenario="""
const p = loadEntities();
out.push({ table: $("entities-table").html(), asked: [...requested] });
refuse("/entities/templates", "HTTP 500"); await p;
out.push({ table: $("entities-table").html() });
""")
    assert during == {"table": f'<tr><td class="empty">{RING}></span>Loading the roster…</td></tr>', "asked": ["GET /api/gateway/entities/templates"]}
    assert failed == {"table": '<tr><td class="message error">entity list unavailable: HTTP 500</td></tr>'}


# ---------------------------------------------------------------- tables


def test_the_runtimes_table_shows_the_ring_then_the_rows_or_the_error() -> None:
    during, after, again, failed = run_console(
        functions=LOAD + ("loadRuntimes",), prelude="const state = { principal: { admin: true } };",
        stand_ins=("_clearRuntimeSelection", "renderRuntimeConfig", "renderRuntimesFilter", "runtimesFilterFromHash"),
        scenario="""
const p = loadRuntimes();
out.push($("runtimes-table").html());
answer("/admin/runtimes", { runtimes: [], warnings: [] }); await tick(); answer("/runtime-config", {}); await p;
out.push($("runtimes-table").html());
const p2 = loadRuntimes();
out.push($("runtimes-table").html());
refuse("/admin/runtimes", "HTTP 500"); await p2;
out.push($("runtimes-table").html());
""")
    assert during == again == f'<tr><td class="empty">{RING}></span>Scanning execution planes…</td></tr>'
    assert after == '<tr><td class="empty">No runtimes found.</td></tr>'
    assert failed == '<tr><td class="message error">Runtime inventory unavailable: HTTP 500</td></tr>'


def test_provider_connections_and_capability_defaults_show_the_ring_until_their_own_answer() -> None:
    before, during, connections, failed = run_console(
        functions=LOAD + ("refresh", "loadEndpointProfiles", "renderEndpointProfiles", "renderDefaults", "renderDefaultRows"),
        prelude="const state = { principal: null, activeTab: 'providers' }; function groupDefaultRowsByHierarchy(rows) { return rows; } function visibleCapabilityDefaultRow() { return true; }",
        stand_ins=("cloudCardsRefresh", "engineRender", "initEndpointProfileFormOptions", "loadAccountsPage", "loadProviders", "openCoreTab",
                   "renderAccount", "renderProviderPresets", "renderStoreAuthority", "loadEntities", "loadRuntimes", "loadHostState", "startHostStatePoll"),
        scenario="""
const p = refresh(); await tick();
out.push([ring("endpoint-profiles-table"), ring("defaults-table")]);   // not signed in yet: nothing is being read
answer("/me", { principal: { admin: false } }); await tick();
out.push({ connections: $("endpoint-profiles-table").html(), defaults: $("defaults-table").html() });
answer("/provider-endpoint-profiles", { profiles: [] }); await tick(); await tick();
out.push({ connections: $("endpoint-profiles-table").html(), defaults_still_reading: ring("defaults-table") });
refuse("/capability-defaults", "HTTP 500"); await p;
out.push({ defaults: $("defaults-table").html(), message: $("defaults-message").html() });
""")
    assert before == [False, False]
    assert during == {
        "connections": f'<tr><td colspan="6" class="empty" role="status">{RING} aria-hidden="true"></span>Loading provider connections…</td></tr>',
        "defaults": f'<p class="section-note" role="status">{RING} aria-hidden="true"></span>Loading the capability defaults…</p>',
    }
    assert connections == {"connections": '<tr><td colspan="6" class="empty">No available providers configured yet.</td></tr>', "defaults_still_reading": True}
    assert failed == {"defaults": "", "message": "HTTP 500"}


# ---------------------------------------------------------------- pages drawn from a store

_STORE_PANELS = [
    # (store, its three functions, how the page mounts it, the request, the loading words, the failure words)
    ("netStore", ("netRefresh", "netRender", "netViewMarkup"), "netStore.views.set('k', view); const load = () => netRefresh();", "/network",
     "Looking at this computer&#39;s network…", "Could not read this gateway's network settings."),
    ("engineStore", ("engineRefresh", "engineRender", "engineViewMarkup"), "engineStore.views.set('k', view); const load = () => engineRefresh();", "/engines",
     "Looking at this computer&#39;s engines…", "This gateway cannot list its engines right now."),
    ("oaiStore", ("oaiRefresh", "oaiRender", "oaiViewMarkup"), "oaiStore.views.set('k', view); const load = () => oaiRefresh();", "/openai-api",
     "Reading the OpenAI API settings…", "Could not read the OpenAI API settings."),
    ("appsSetStore", ("appsSettingsRefresh", "appsSettingsRender", "appsSettingsMarkup"), "appsSetStore.views.set('k', view); const load = () => appsSettingsRefresh();",
     "/runtime-config", "Reading the apps settings…", "Could not read the apps settings."),
    ("agentDefStore", ("agentDefaultsRefresh", "agentDefaultsRender", "agentDefaultsMarkup"), "agentDefStore.views.set('k', view); const load = () => agentDefaultsRefresh();",
     "/runtime-config", "Reading the default workflows…", "Could not read the default workflows."),
    ("skillsShelfStore", ("skillsShelfRefresh", "skillsShelfRender", "skillsShelfMarkup"), "skillsShelfStore.views.set('k', view); const load = () => skillsShelfRefresh();",
     "/runtime-config", "Reading the skills shelf setting…", "Could not read the skills shelf setting."),
    ("backlogSetStore", ("backlogSettingsRefresh", "backlogSettingsRender", "backlogSettingsMarkup"), "backlogSetStore.el = view; const load = () => backlogSettingsRefresh();",
     "/runtime-config", "Reading the Continuum settings…", "Could not read the Continuum settings."),
]


@pytest.mark.parametrize("store,functions,mount,request_path,words,failure", _STORE_PANELS, ids=[p[0] for p in _STORE_PANELS])
def test_a_page_drawn_from_a_store_shows_the_ring_from_its_loader(store, functions, mount, request_path, words, failure) -> None:
    """The loader itself draws the loading state (never left to whoever mounts the page), and again on a new try."""
    during, failed, retry = run_console(
        functions=LOAD + functions, consts=(store,) + (("ENGINE_DOWNLOAD_LINKS",) if store == "engineStore" else ()),
        prelude="const state = { principal: { admin: true } };",
        stand_ins=("renderIslands", "netOtherAddressMarkup", "CORE_CONSOLE", "coreConsoleUnavailableText", "enginePoll", "uiBrandMark", "skillsShelfCount"),
        scenario=f"""
const view = new El("div"); view.innerHTML = "what was there";
{mount}
const p = load();
out.push(view.html());
refuse("{request_path}", "HTTP 500"); await p;
out.push(view.html());
load();
out.push(view.html());
""")
    assert during == retry == f'<div class="ui-empty" role="status">{RING} aria-hidden="true"></span>{words}</div>'
    assert RING not in failed and failure in failed and "HTTP 500" in failed


def test_the_network_page_replaces_the_ring_with_its_settings() -> None:
    (after,) = run_console(
        functions=LOAD + ("netRefresh", "netRender", "netViewMarkup"), consts=("netStore",), prelude="const state = { principal: { admin: true } };",
        stand_ins=("renderIslands", "netOtherAddressMarkup"),
        scenario="""
const view = new El("div"); netStore.views.set("k", view);
const p = netRefresh();
answer("/network", { schema: "gateway_network_v1", modes: [], configured: {}, effective: {}, addresses: [] }); await p;
out.push(view.html());
""")
    assert RING not in after and "<h3>Who can reach this gateway</h3>" in after


def test_an_app_s_log_panel_shows_the_ring_then_the_lines_or_the_error() -> None:
    during, after, reload, failed = run_console(
        functions=LOAD + ("appLoadLog", "appLogMarkup"), consts=("appStore",), line_consts=("APP_LOG_TAIL", "APP_LOG_MAX"),
        prelude="const frames = []; function appRender() { frames.push(appLogMarkup({ id: 'code', name: 'Code' })); }",
        scenario="""
const p = appLoadLog("code");
out.push(frames.at(-1));
answer("/apps/code/logs", { lines: ["a", "b"], path: "/x/code.log" }); await p;
out.push(frames.at(-1));
const p2 = appLoadLog("code");
out.push(frames.at(-1));
refuse("/apps/code/logs", "HTTP 500"); await p2;
out.push(frames.at(-1));
""")
    assert f'<strong>{RING} aria-hidden="true"></span>Reading the log…</strong>' in during
    assert RING not in after and "<strong>The whole log · 2 lines</strong>" in after and "<pre" in after
    assert RING not in reload and "The whole log · 2 lines" in reload, "a refresh keeps the lines it replaces"
    assert RING not in failed and "<strong>Could not read the log</strong>" in failed


# ---------------------------------------------------------------- windows and cards


def test_the_run_and_log_windows_show_the_ring_until_their_read() -> None:
    run_during, run_failed, log_during, log_after = run_console(
        functions=LOAD + ("inspectRun", "viewLogFile"), prelude="const state = {};",
        stand_ins=("_fmtBytes", "_openModal", "closeLogModal", "closeRunModal"),
        scenario="""
const p = inspectRun("run-1");
out.push($("run-modal-kv").html());
refuse("/runs/run-1", "HTTP 404"); await p;
out.push($("run-modal-kv").html());
$("log-modal-tail-size").value = "100";
const q = viewLogFile("home", "a.log");
out.push($("log-modal-pre").html());
answer("/admin/logs/read", { content: "line 1", bytes: 6 }); await q;
out.push($("log-modal-pre").html());
""")
    assert run_during == f"{RING}></span>Loading run…" and run_failed == "inspect failed: HTTP 404"
    assert log_during == f"{RING}></span>Reading tail…" and log_after == "line 1"


def test_the_devices_card_and_the_push_forwarder_show_the_ring_until_their_read() -> None:
    devices, listed, forwarder, failed = run_console(
        functions=LOAD + ("loadMyPushDevices", "renderMyPushDevices", "pushDeviceRow", "loadPushForwarder"),
        prelude="const state = { principal: { admin: true } }; function mbxOwnPage() { return true; } function emailErrorText(e) { return String(e && e.message || e); }",
        stand_ins=("closePushForwarderEdit", "openPushForwarderEdit", "pushForwarderModeChanged", "savePushForwarder"),
        scenario="""
const p = loadMyPushDevices();
out.push([$("my-push-devices-state").html(), $("my-push-devices-state").hidden]);
answer("/me/push/devices", []); await p;
out.push($("my-push-devices-state").html());
const q = loadPushForwarder();
out.push($("push-forwarder-value").html());
refuse("/push/settings", "HTTP 500"); await q;
out.push($("push-forwarder-value").html());
""")
    assert devices == [f"{RING}></span>Reading your devices…", False]
    assert listed.startswith("No watch or iPhone yet.")
    assert forwarder == f"{RING}></span>Reading…" and failed == "Could not read it: HTTP 500"
