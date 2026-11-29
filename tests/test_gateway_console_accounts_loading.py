"""The console's Accounts table while it loads (operator report 2026-11-29: "the tab accounts is very slow to
load ... make sure there is a proper loading spinning wheel"): the console's own loading row until the rows
arrive, an error row when the load fails, the tint legend only with rows; the list loads right after /me,
never behind the provider loads; an admin's two lists are requested at once. The SHIPPED functions run under
node with a minimal DOM (tests/test_gateway_console_offline.py's slicer)."""

from __future__ import annotations

import re

import pytest

from abstractgateway.console import gateway_console_html

pytestmark = pytest.mark.basic


def _source() -> str:
    return "\n".join(re.findall(r"<script>(.*?)</script>", gateway_console_html(), flags=re.S))


def _harness(scenario: str) -> list:
    from test_gateway_console_offline import _node, _slice_function

    source = _source()
    fns = "\n".join(_slice_function(source, n) for n in ("tableLoadingRow", "loadAccounts", "accountsLoadFailed", "loadAccountsPage"))
    return _node(f"""
class El {{
  constructor(tag) {{ this.tag = tag; this.children = []; this.hidden = false; this._text = ""; this.className = ""; this.attrs = {{}}; }}
  set textContent(v) {{ this._text = String(v); this.children = []; }}
  get textContent() {{ return this._text + this.children.map((c) => c.textContent).join(""); }}
  append(...nodes) {{ this.children.push(...nodes); }}
  setAttribute(k, v) {{ this.attrs[k] = v; }}
  html() {{ return this.children.map((c) => (c.tag || "") + (c.className ? "." + c.className.split(" ").join(".") : "") + "[" + (c.html ? c.html() : c.textContent) + "]").join(""); }}
}}
const document = {{ createElement: (t) => new El(t), createTextNode: (t) => ({{ textContent: String(t) }}) }};
const els = new Map();
function $(id) {{ if (!els.has(id)) els.set(id, new El("div")); return els.get(id); }}
const state = {{ principal: {{ admin: false }}, users: [] }};
const accountsUi = {{ rows: [], loaded: false, showArchived: false }};
function accountsAdmin() {{ return Boolean(state.principal && state.principal.admin); }}
function renderAccountsArchivedSwitch() {{}}
function loadCommandSandboxState() {{}}
const messages = [];
function usersMessage(t, tone) {{ messages.push([t, tone]); }}
function emailErrorText(e) {{ return String(e && e.message || e); }}
let emailCaps = 0;
function loadEmailCaps() {{ emailCaps += 1; }}
const rendered = [];
function renderAccounts(rows) {{ rendered.push(rows.length); $("users-table").textContent = ""; $("accounts-legend").hidden = !rows.length; }}
const pending = [];
const requested = [];
function api(path) {{ requested.push(path); return new Promise((resolve, reject) => pending.push({{ path, resolve, reject }})); }}
const tick = () => new Promise((r) => setTimeout(r, 0));
{fns}
const out = [];
{scenario}
console.log(JSON.stringify(out));
""")


def test_the_table_shows_the_loading_row_then_the_rows_and_the_legend() -> None:
    (r,) = _harness("""
$("accounts-legend").hidden = false;
const p = loadAccountsPage({ principal: { admin: false } });
await tick();
out.push({ during: $("users-table").html(), legendDuring: $("accounts-legend").hidden, requested: [...requested] });
pending[0].resolve({ accounts: [{ id: "laurent" }, { id: "e1" }] });
await p;
out[0].after = { rendered, legend: $("accounts-legend").hidden, messages };
""")
    assert r["during"] == "tr[td.empty[span.spin-inline[][Loading accounts…]]]", r["during"]
    assert r["legendDuring"] is True, "the legend never shows alone over an empty table"
    assert r["requested"] == ["/api/gateway/me/accounts"]
    assert r["after"] == {"rendered": [2], "legend": False, "messages": []}


def test_a_failed_load_says_so_in_the_table() -> None:
    (r,) = _harness("""
const p = loadAccountsPage({ principal: { admin: false } });
await tick();
pending[0].reject(new Error("HTTP 502: the gateway is restarting"));
await p;
out.push({ table: $("users-table").textContent, legend: $("accounts-legend").hidden, messages, rendered });
""")
    assert r["table"] == "The accounts could not be loaded: HTTP 502: the gateway is restarting"
    assert r["legend"] is True and r["rendered"] == []
    assert r["messages"] == [["HTTP 502: the gateway is restarting", "error"]]


def test_an_admin_s_two_lists_are_requested_at_once() -> None:
    (r,) = _harness("""
state.principal.admin = true;
const p = loadAccountsPage({ principal: { admin: true } });
await tick();
out.push({ inFlight: [...requested] });
pending.find((x) => x.path === "/api/gateway/admin/accounts").resolve({ accounts: [{ id: "admin" }] });
pending.find((x) => x.path === "/api/gateway/admin/users").resolve({ users: [{ user_id: "admin" }] });
await p;
out[0].users = state.users; out[0].rendered = rendered; out[0].emailCaps = emailCaps;
""")
    assert sorted(r["inFlight"]) == ["/api/gateway/admin/accounts", "/api/gateway/admin/users"], "both before either answers"
    assert r["users"] == [{"user_id": "admin"}] and r["rendered"] == [1] and r["emailCaps"] == 1


def test_the_accounts_load_starts_right_after_me_not_behind_the_provider_loads() -> None:
    source = _source()
    refresh = source[source.index("async function refresh() {"):]
    refresh = refresh[: refresh.index("\n    }\n")]
    assert refresh.index("loadAccountsPage(me);") < refresh.index("await loadEndpointProfiles();")
    assert "await loadAccounts(" not in refresh, "the table is never loaded a second time behind the chain"
    html = gateway_console_html()
    assert '<p id="accounts-legend" class="af-row-legend accounts-legend" aria-label="Row tint by account kind" hidden>' in html
    render = source[source.index("function renderAccounts(rows) {"):][:400]
    assert '$("accounts-legend").hidden = !rows.length;' in render


def test_a_failed_admin_list_leaves_no_request_unawaited() -> None:
    """The admin's /admin/accounts fails BEFORE /admin/users answers, then /admin/users fails too: both
    are settled (node exits non-zero on an unhandled rejection), and the table says why."""
    (r,) = _harness("""
state.principal.admin = true;
const p = loadAccountsPage({ principal: { admin: true } });
await tick();
pending.find((x) => x.path === "/api/gateway/admin/accounts").reject(new Error("HTTP 500: accounts"));
await tick();
pending.find((x) => x.path === "/api/gateway/admin/users").reject(new Error("HTTP 500: users"));
await p;
await tick();
out.push({ table: $("users-table").textContent, messages });
""")
    assert r["table"] == "The accounts could not be loaded: HTTP 500: accounts"
    assert r["messages"] == [["HTTP 500: accounts", "error"]]
