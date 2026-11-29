"""Whatever the console reads before it can draw shows the console's loading visual (owner report 2026-11-29:
"every time there is something loading, at a tab level or panel level, we should have a proper waiting spinning
wheel or visuals to signal the user that some information is being processed").

The visual is the Accounts table's (tests/test_gateway_console_accounts_loading.py): the spinning ring
(`.spin-inline`) and the words for what is being read. `tableLoadingRow` puts it in a table; `loadingNote` in any
other block; `loadingMarkup` / `uiLoading` are the same thing for the views built as template strings;
`inlineState(id, text, "loading")` for a message line. Data or an error replaces it.

Before, about forty panels showed a line of text and no ring ("Looking for the apps...", "Reading the log..."),
or nothing at all (the Workflows table, the provider connections, the capability defaults, the entity window's
panels showed the previous entity's values).

This file checks the helpers, the Workflows table, and that each function's SOURCE names the visual (`CENSUS`, a
second net). That the visual is really on screen from the first frame until the answer is checked by running the
panels: tests/test_gateway_console_loading_behaviour.py.

The SHIPPED functions run under node (tests/test_gateway_console_offline.py's slicer).
"""

from __future__ import annotations

import re

import pytest

from abstractgateway.console import gateway_console_html

pytestmark = pytest.mark.basic

SPIN = '<span class="spin-inline" aria-hidden="true"></span>'


def _page() -> str:
    return gateway_console_html()


def _source() -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", _page(), flags=re.S))


_DOM = """
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.hidden = false; this._text = ""; this.className = ""; this.attrs = {}; }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => (typeof c === "string" ? c : c.textContent)).join(""); }
  append(...nodes) { this.children.push(...nodes); }
  setAttribute(k, v) { this.attrs[k] = v; }
  html() { return this._text + this.children.map((c) => (typeof c === "string" ? c : (c.tag || "") + (c.className ? "." + c.className.split(" ").join(".") : "") + "[" + (c.html ? c.html() : c.textContent) + "]")).join(""); }
}
const document = { createElement: (t) => new El(t), createTextNode: (t) => ({ textContent: String(t) }) };
const els = new Map();
function $(id) { if (!els.has(id)) els.set(id, new El("div")); return els.get(id); }
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
const tick = () => new Promise((r) => setTimeout(r, 0));
const out = [];
"""


def _run(functions: tuple, scenario: str, *, prelude: str = "") -> list:
    from test_gateway_console_offline import _node, _slice_function

    source = _source()
    fns = "\n".join(_slice_function(source, n) for n in functions)
    return _node(f"{_DOM}\n{prelude}\n{fns}\n{scenario}\nconsole.log(JSON.stringify(out));")


def test_the_one_visual_in_a_block_a_template_and_a_message_line() -> None:
    (r,) = _run(("loadingNote", "loadingMarkup", "uiLoading", "inlineState"), """
const box = $("box"); box.textContent = "the previous entity's values";
loadingNote(box, "Reading its card…");
inlineState("line", "Loading…", "loading", 0);
const during = { line: $("line").html(), cls: $("line").className };
inlineState("line", "3 entries", "");
out.push({ box: box.html(), markup: loadingMarkup("Reading <the> log…"), empty: uiLoading("Looking for the apps…"), during, after: $("line").html(), bare: loadingMarkup() });
""")
    assert r["box"] == "span.spin-inline[]Reading its card…", "what was there before is replaced, never kept under the ring"
    assert r["markup"] == f"{SPIN}Reading &lt;the&gt; log…"
    assert r["empty"] == f'<div class="ui-empty" role="status">{SPIN}Looking for the apps…</div>'
    assert r["during"] == {"line": "span.spin-inline[]Loading…", "cls": "inline-state loading"}
    assert r["after"] == "3 entries", "the answer replaces the ring"
    assert r["bare"] == f"{SPIN}Loading…"


_WORKFLOWS = """
const state = { workflows: [], workflowsLoaded: false, workflowsShowDrafts: false, workflowsShowArchived: false };
function workflowColCount() { return 4; }
const layouts = [];
function workflowsLayout() { layouts.push($("workflows-table").html()); }
const rendered = [];
function renderWorkflows() { rendered.push(state.workflows.length); $("workflows-table").textContent = ""; $("workflows-table").append("rows:" + state.workflows.length); }
const pending = [];
function api(path) { return new Promise((resolve, reject) => pending.push({ path, resolve, reject })); }
"""


def test_the_workflows_table_shows_the_loading_row_until_the_list_or_an_error() -> None:
    (r,) = _run(("tableLoadingRow", "loadWorkflows"), """
const p = loadWorkflows();
await tick();
const during = { table: $("workflows-table").html(), message: $("workflows-message").textContent, layouts: [...layouts] };
pending[0].resolve({ items: [{ bundle_id: "a" }, { bundle_id: "b" }] });
await p;
const after = $("workflows-table").html();
// A reload keeps the rows it replaces.
const p2 = loadWorkflows();
await tick();
const reload = $("workflows-table").html();
pending[1].resolve({ items: [{ bundle_id: "a" }] });
await p2;
out.push({ during, after, reload, rendered });
""", prelude=_WORKFLOWS)
    row = "tr[td.empty[span.spin-inline[][Loading workflows…]]]"
    # The narrow-screen layout is decided with the loading row in place (at 400 px the row sat in a table wider
    # than the screen until the first render switched to cards).
    assert r["during"] == {"table": row, "message": "", "layouts": [row]}
    assert r["after"] == "rows:2" and r["reload"] == "rows:2" and r["rendered"] == [2, 1]

    (f,) = _run(("tableLoadingRow", "loadWorkflows"), """
const p = loadWorkflows();
await tick();
pending[0].reject(new Error("HTTP 503: the gateway service is starting"));
await p;
out.push({ table: $("workflows-table").html(), message: $("workflows-message").textContent, cls: $("workflows-message").className });
""", prelude=_WORKFLOWS)
    assert f == {"table": "", "message": "HTTP 503: the gateway service is starting", "cls": "message error"}


def test_every_panel_of_the_entity_window_shows_it_before_the_first_read() -> None:
    from test_gateway_console_offline import _slice_function

    source = _source()
    block = re.search(r"const ENTITY_MANAGE_LOADING = \[(.*?)\];", source, flags=re.S)
    assert block, "the entity window lists what each of its panels reads"
    ids = re.findall(r'\["([a-z-]+)", "[^"]+…"\]', block.group(1))
    assert ids == [
        "entity-cognition-line", "entity-overview", "entity-state-current", "entity-loop-status", "entity-substrate-current",
        "entity-voice-current", "entity-embedding-status", "entity-workorder-current", "entity-manage-matrix", "entity-prompt-layers",
        "entity-workorder-history", "entity-prompt-preview",
    ]
    typed = re.search(r"const ENTITY_MANAGE_TYPED = \[(.*?)\];", source, flags=re.S)
    assert typed, "the entity window lists what a person can type in it"
    page = _page()
    # Every id the window's reset touches exists in the served page (the behaviour test runs on stand-in elements).
    reset = _slice_function(source, "entityManageReset") + _slice_function(source, "entityWorkOrderLocked")
    for el_id in ids + re.findall(r'"(entity-[a-z-]+)"', typed.group(1)) + re.findall(r'\$\("(entity-[a-z-]+)"\)', reset) + ["entity-state-awake", "entity-owntime-toggle"]:
        assert f'id="{el_id}"' in page, el_id
    assert "for (const [id, text] of ENTITY_MANAGE_LOADING) loadingNote($(id), text);" in reset
    opener = _slice_function(source, "openEntityManage")
    assert opener.index("entityManageReset();") < opener.index("await loadEntityAccess(name, token)"), "before anything is awaited"


# (function, what it shows while it reads): the shipped source of each function says it with the shared visual.
CENSUS = [
    ("loadWorkflows", 'tableLoadingRow($("workflows-table"), workflowColCount(), "Loading workflows…")'),
    ("loadRuntimes", 'tableLoadingRow(body, 6, "Scanning execution planes…")'),
    ("refresh", 'loadingMarkup("Loading provider connections…")'),
    ("refresh", 'loadingMarkup("Loading the capability defaults…")'),
    ("entityVerify", 'inlineState("entity-verify-out", "Checking…", "loading", 0)'),
    ("viewLogFile", 'loadingNote(pre, "Reading tail…")'),
    ("openArtifactModal", 'loadingNote(content, "Loading preview…")'),
    ("inspectRun", 'loadingNote(kv, "Loading run…")'),
    ("openGatewayAbout", 'loadingNote($("gateway-about-status"), "Checking for updates…")'),
    ("accountOpenAIKeys", 'loadingNote(list, "Reading the keys…")'),
    ("openAccountPreferences", 'loadingNote(wait, "Reading the preferences…")'),
    ("loadAccountLogs", 'inlineState("account-logs-message", "Loading…", "loading", 0)'),
    ("backlogSettingsMarkup", 'uiLoading("Reading the Continuum settings…")'),
    ("loadFirstRunModel", 'loadingMarkup("Checking the recommended starter models…")'),
    ("dmSimpleMarkup", 'loadingMarkup("Reading what this computer can run…")'),
    ("renderDmChoice", 'loadingMarkup("Reading the catalog…")'),
    ("renderDmChoice", 'loadingMarkup("Checking the engines on this computer…")'),
    ("dmKeyMarkup", 'loadingMarkup("Loading the cloud providers…")'),
    ("dmKeyCheck", 'dmKeySay("Checking the key…", "loading")'),
    ("engineLocationChoice", "loadingMarkup(`Checking where ${e.name || e.id} can go on this computer…`)"),
    ("engineViewMarkup", 'uiLoading("Looking at this computer\'s engines…")'),
    ("appLogMarkup", "L.loading && !lines.length ? loadingMarkup(head) : esc(head)"),
    ("appViewMarkup", 'uiLoading("Looking for the apps…")'),
    ("appViewMarkup", 'loadingMarkup("Checking for updates…")'),
    ("netViewMarkup", 'uiLoading("Looking at this computer\'s network…")'),
    ("oaiKeysMarkup", 'uiLoading("Reading your API keys…")'),
    ("oaiDetailMarkup", 'uiLoading("Reading the request…")'),
    ("oaiLogsCard", 'uiLoading("Reading the log…")'),
    ("oaiViewMarkup", 'uiLoading("Reading the OpenAI API settings…")'),
    ("appsSettingsMarkup", 'uiLoading("Reading the apps settings…")'),
    ("agentDefaultsMarkup", 'uiLoading("Reading the default workflows…")'),
    ("skillsShelfMarkup", 'uiLoading("Reading the skills shelf setting…")'),
    ("renderSkillsList", 'loadingMarkup("Reading the skills…")'),
    ("renderMcpList", 'loadingMarkup("Reading the MCP servers…")'),
    ("openSkillModal", "loadingMarkup(`Reading ${name}…`)"),
    ("trgCatalogMarkup", 'trgLoadingMarkup("Reading the well-known feeds...")'),
    ("openTriggerModal", 'trgLoadingMarkup("Reading the trigger sources...")'),
    ("renderMyPushDevices", 'loadingNote(note, "Reading your devices…")'),
    ("loadPushForwarder", 'loadingNote($("push-forwarder-value"), "Reading…")'),
]


@pytest.mark.parametrize("function,shows", CENSUS, ids=[f"{f}:{i}" for i, (f, _s) in enumerate(CENSUS)])
def test_what_is_read_before_it_is_drawn_says_so_with_the_ring(function: str, shows: str) -> None:
    from test_gateway_console_offline import _slice_function

    assert shows in _slice_function(_source(), function), f"{function}() no longer shows the loading visual: {shows}"


def test_the_ring_is_one_rule_that_fits_a_phone_and_respects_reduced_motion() -> None:
    page = _page()
    rules = re.findall(r"\.spin-inline \{[^}]*\}", page)
    assert len(rules) == 2, rules  # the ring, and its reduced-motion rule
    ring = rules[0]
    assert "width: 12px" in ring and "display: inline-block" in ring and "animation: afspin" in ring
    assert "@media (prefers-reduced-motion: reduce) { .spin-inline { animation: none; } }" in page
    # It sits in the flow of the text it describes: no fixed width, no nowrap, nothing a 400 px screen cannot wrap.
    assert "white-space" not in ring and "min-width" not in ring and "position" not in ring
    # The gateway card's state pill starts with it too (Resources).
    assert f'<span id="gateway-host-state" class="state-pill">{SPIN}Reading…</span>' in page
