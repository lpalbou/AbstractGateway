"""The Apps page draws at once (owner report 2026-11-29: "the 'apps' page of abstractgateway was very slow to load").

The page's one request was `GET /api/gateway/apps?latest=true`, which asks the registries (npm, GitHub, PyPI) for
the newest versions before it answers: 0.6 s on a good network, 4 s and more on a slow or absent one, and the page
showed a line of text meanwhile. It now draws from `latest=false` (what is installed and running: read on this
computer, milliseconds), then asks for the newest versions and says "Checking for updates…" with the console's
loading visual, in the toolbar, until they arrive.

(After a restart the request still waits for the caller's runtime, like every route that reads it: the Entity
card counts the caller's entities. That wait is the subject of tests/test_gateway_runtime_build_after_restart.py.)

The SHIPPED functions run under node (tests/test_gateway_console_offline.py's slicer).
"""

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
    fns = "\n".join(_slice_function(source, n) for n in ("loadingMarkup", "uiLoading", "appOverviewApply", "appRefresh", "appRefreshRun", "appViewMarkup"))
    return _node(f"""
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => ({{ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }})[ch]);
const ICONS = {{ refresh: "<svg/>", gear: "<svg/>" }};
const state = {{ principal: {{ admin: false }} }};
const appStore = {{ data: null, error: "", loading: false, checking: false, checkError: null, refreshing: null, refreshNext: null, views: new Map(), jobs: new Map(), message: "" }};
function gatewayBaseUrl() {{ return "http://gw"; }}
function appTuiOf() {{ return null; }}
function appRuntimeMarkup() {{ return ""; }}
function appCardMarkup(c) {{ return `<article data-card="${{c.id}}">${{c.latest || "-"}}</article>`; }}
const frames = [];
function appRender() {{ frames.push(appViewMarkup()); }}
let polls = 0;
function appPoll() {{ polls += 1; }}
const pending = [];
const requested = [];
function api(path) {{ requested.push(path); return new Promise((resolve, reject) => pending.push({{ path, resolve, reject }})); }}
const tick = () => new Promise((r) => setTimeout(r, 0));
const SPIN = '<span class="spin-inline" aria-hidden="true"></span>';
{fns}
const out = [];
{scenario}
console.log(JSON.stringify(out));
""")


def test_the_page_draws_from_this_computer_first_then_checks_for_updates() -> None:
    (r,) = _harness("""
const p = appRefresh();
await tick();
const first = { requested: [...requested], loading: frames.at(-1) };
pending[0].resolve({ apps: [], cards: [{ id: "code" }] });
await tick();
const drawn = { requested: [...requested], frame: frames.at(-1), checking: appStore.checking };
pending[1].resolve({ apps: [], cards: [{ id: "code", latest: "1.2.3" }], registry: { reachable: true } });
await p;
out.push({ first, drawn, done: { frame: frames.at(-1), checking: appStore.checking, loading: appStore.loading, polls }, SPIN });
""")
    spin = r["SPIN"]
    # First frame: the console's loading visual, and only the local read is on its way.
    assert r["first"]["requested"] == ["/api/gateway/apps?latest=false"]
    assert r["first"]["loading"] == f'<div class="ui-empty" role="status">{spin}Looking for the apps…</div>'
    # The cards are drawn from the local answer while the registries are asked, and the page says so in the toolbar.
    assert r["drawn"]["requested"] == ["/api/gateway/apps?latest=false", "/api/gateway/apps?latest=true"]
    assert '<article data-card="code">-</article>' in r["drawn"]["frame"]
    assert f'<span class="ui-apps-note" role="status" data-apps-checking>{spin}Checking for updates…</span>' in r["drawn"]["frame"]
    assert r["drawn"]["checking"] is True
    # The registries answered: the cards carry the newest versions and the line is gone.
    assert '<article data-card="code">1.2.3</article>' in r["done"]["frame"]
    assert "data-apps-checking" not in r["done"]["frame"]
    assert r["done"] == {"frame": r["done"]["frame"], "checking": False, "loading": False, "polls": 1}


def test_a_later_refresh_keeps_the_cards_and_asks_once() -> None:
    (r,) = _harness("""
appStore.data = { apps: [], cards: [{ id: "code", latest: "1.2.3" }] };
const p = appRefresh();
await tick();
out.push({ requested: [...requested], frame: frames.at(-1) });
pending[0].resolve({ apps: [], cards: [{ id: "code", latest: "1.2.4" }] });
await p;
out[0].after = frames.at(-1);
""")
    assert r["requested"] == ["/api/gateway/apps?latest=true"]
    assert '<article data-card="code">1.2.3</article>' in r["frame"] and 'aria-busy="true"' in r["frame"]
    assert '<article data-card="code">1.2.4</article>' in r["after"]


def test_a_gateway_that_cannot_list_the_apps_says_so() -> None:
    (r,) = _harness("""
const p = appRefresh();
await tick();
pending[0].reject(new Error("HTTP 503"));
await tick();
pending[1].reject(new Error("HTTP 503"));
await p;
out.push({ frame: frames.at(-1), checking: appStore.checking, loading: appStore.loading });
""")
    assert "This gateway cannot manage apps right now." in r["frame"] and "HTTP 503" in r["frame"]
    assert "spin-inline" not in r["frame"], "an error replaces the loading visual"
    assert (r["checking"], r["loading"]) == (False, False)


def test_a_failed_update_check_is_said_in_the_toolbar_over_the_cards() -> None:
    """The cards came from this computer; then the check for updates failed: it used to be silent."""
    (r,) = _harness("""
const p = appRefresh();
await tick();
pending[0].resolve({ apps: [], cards: [{ id: "code" }] });
await tick();
pending[1].reject(new Error("HTTP 504: <b>the gateway</b> did not answer in time"));
await p;
const failed = frames.at(-1);
// The next refresh that succeeds takes the line away.
const p2 = appRefresh();
await tick();
pending[2].resolve({ apps: [], cards: [{ id: "code", latest: "1.2.3" }] });
await p2;
out.push({ failed, checkError: appStore.checkError, after: frames.at(-1) });
""")
    assert '<article data-card="code">-</article>' in r["failed"], "the cards stay"
    # The list was read a moment ago: only the update check is missing. The reason is text, never markup.
    assert ('<span class="ui-apps-note" role="status" data-apps-check-failed>Could not check for updates. '
            "HTTP 504: &lt;b&gt;the gateway&lt;/b&gt; did not answer in time</span>") in r["failed"]
    assert "<b>" not in r["failed"] and "spin-inline" not in r["failed"] and "data-apps-checking" not in r["failed"]
    assert r["checkError"] is None and "data-apps-check-failed" not in r["after"] and '<article data-card="code">1.2.3</article>' in r["after"]


def test_a_refresh_that_fails_says_the_list_may_be_out_of_date() -> None:
    """Cards read earlier, then the gateway does not answer: "could not check for updates" would not be true."""
    (r,) = _harness("""
appStore.data = { apps: [], cards: [{ id: "code", latest: "read earlier" }] };
const p = appRefresh();
await tick();
pending[0].reject(new Error("Failed to fetch"));
await p;
out.push({ frame: frames.at(-1), checkError: appStore.checkError });
""")
    assert ('<span class="ui-apps-note" role="status" data-apps-check-failed>This list could not be refreshed: what is shown may be out of date. '
            "Failed to fetch</span>") in r["frame"]
    assert "Could not check for updates" not in r["frame"] and '<article data-card="code">read earlier</article>' in r["frame"]
    assert r["checkError"] == {"stale": True, "reason": "Failed to fetch"}


def test_the_toolbar_s_line_wraps_inside_a_phone_screen() -> None:
    """One long unbroken word in the reason made the line 477 px wide at 400 px and cut off the cards."""
    rule = re.search(r"\.ui-apps-note \{([^}]*)\}", gateway_console_html())
    assert rule, "the toolbar's line has its wrapping rule"
    assert "overflow-wrap: anywhere" in rule.group(1) and "min-width: 0" in rule.group(1)


def test_the_page_s_second_mount_joins_the_refresh_already_on_its_way() -> None:
    """A direct load of `#apps` mounts the tab twice: it ran two interleaved chains, four requests."""
    (r,) = _harness("""
const first = appRefresh({ join: true });
const second = appRefresh({ join: true });
await tick();
const asked_first = [...requested];
pending[0].resolve({ apps: [], cards: [{ id: "code" }] });
await tick();
pending[1].resolve({ apps: [], cards: [{ id: "code", latest: "1.2.3" }] });
await Promise.all([first, second]);
out.push({ asked_first, requested: [...requested], refreshing: appStore.refreshing, polls });
""")
    assert r["asked_first"] == ["/api/gateway/apps?latest=false"]
    assert r["requested"] == ["/api/gateway/apps?latest=false", "/api/gateway/apps?latest=true"], "two requests, not four"
    assert r["refreshing"] is None and r["polls"] == 1


def test_a_refresh_asked_after_an_action_reads_again_once_the_one_on_its_way_is_done() -> None:
    """It never shows what was read before the action, and the two never run at the same time."""
    (r,) = _harness("""
appStore.data = { apps: [], cards: [{ id: "code", latest: "read before the action" }] };
const on_its_way = appRefresh();
await tick();
const after_action = appRefresh();   // e.g. an app was just started
await tick();
const while_first = [...requested];
pending[0].resolve({ apps: [], cards: [{ id: "code", latest: "read before the action" }] });
await on_its_way; await tick();
const then = [...requested];
pending[1].resolve({ apps: [], cards: [{ id: "code", latest: "read after the action" }] });
await after_action;
out.push({ while_first, then, frame: frames.at(-1), refreshing: appStore.refreshing });
""")
    assert r["while_first"] == ["/api/gateway/apps?latest=true"], "one at a time"
    assert r["then"] == ["/api/gateway/apps?latest=true", "/api/gateway/apps?latest=true"]
    assert '<article data-card="code">read after the action</article>' in r["frame"] and r["refreshing"] is None


def test_refreshes_asked_while_one_is_on_its_way_share_one_read_after_it() -> None:
    """Five asked at once used to read five times in a row."""
    (r,) = _harness("""
appStore.data = { apps: [], cards: [{ id: "code", latest: "before" }] };
const all = [appRefresh(), appRefresh(), appRefresh(), appRefresh(), appRefresh()];
await tick();
const first = [...requested];
pending[0].resolve({ apps: [], cards: [{ id: "code", latest: "first" }] });
await tick(); await tick();
const second = [...requested];
pending[1].resolve({ apps: [], cards: [{ id: "code", latest: "second" }] });
await Promise.all(all); await tick();
out.push({ first, second, total: requested.length, frame: frames.at(-1), left: [appStore.refreshing, appStore.refreshNext] });
""")
    assert r["first"] == ["/api/gateway/apps?latest=true"] and r["second"] == ["/api/gateway/apps?latest=true"] * 2
    assert r["total"] == 2, "one on its way, one after it for everyone who asked meanwhile"
    assert '<article data-card="code">second</article>' in r["frame"] and r["left"] == [None, None]
