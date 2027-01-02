"""The Swarm tab gates (backlog 1223, landing 2): the console's city view is
the feed's first first-party consumer — it reads ONLY the two public city
doors, renders by the contract's composition law (docs/city-feed.md v1.4),
and is operator-only like the doors it consumes. The behavioural gates run
the SHIPPED functions (sliced from the served page) in node, never a copy."""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from abstractgateway.console import gateway_console_html
from node_requirement import require_node
from test_gateway_console_offline import _slice_function

pytestmark = pytest.mark.basic


def _shipped_esc(html: str) -> str:
    """The SHIPPED esc (an arrow const, so _slice_function can't take it):
    its own line plus the HTML_ESCAPES table it reads — the gate proves the
    real escaper, never a stub that happens to agree."""
    table = re.search(r"const HTML_ESCAPES = \{[^\n]*", html)
    fn = re.search(r"const esc = \(value\)[^\n]*", html)
    assert table and fn, "the shipped esc/HTML_ESCAPES moved — re-pin the gate"
    return table.group(0) + "\n" + fn.group(0) + "\n"


def test_the_page_carries_the_swarm_tab_operator_only() -> None:
    html = gateway_console_html()
    # The tab exists: nav button (born hidden — it shows only for the
    # operator), panel, and the view's landmarks.
    assert 'id="tab-button-swarm"' in html
    assert 'id="tab-swarm"' in html
    assert 'id="swarm-city"' in html and 'id="swarm-runs"' in html
    assert 'id="swarm-root"' in html  # the v1.4 city-wide switch, named
    # The splice consumed its placeholder (a lost placeholder raises at
    # render; a leftover one would ship an empty panel).
    assert "__SWARM_HTML__" not in html
    # Operator-only: the principal block hides the button for non-admins and
    # folds a restored swarm tab away (the Runtimes precedent).
    assert 'tab-button-swarm").classList.toggle("hidden", !p.admin)' in html
    assert 'state.activeTab === "swarm"' in html
    # The tab registry knows it (deep link #swarm lands here).
    assert '"swarm", "network"' in html  # TABS order pin
    assert "swOnTabChange(next)" in html  # the stream follows the tab


def test_the_view_reads_only_the_two_public_city_doors() -> None:
    """First-party consumer means NO second read path: the page consumes
    /city/snapshot + /city/feed and, in this landing, no other city door."""
    html = gateway_console_html()
    assert "/api/gateway/city/snapshot" in html
    assert "/api/gateway/city/feed?from=" in html
    # The write doors are landing 3 — a read-side page that already posts
    # to them would be an unreviewed write surface.
    assert "/api/gateway/city/rungs" not in html
    assert "/api/gateway/city/seats" not in html
    assert "/api/gateway/city/projects" not in html


def test_the_composition_law_is_the_contracts() -> None:
    """swHeldBy composes EFFECTIVE power up the ladder (v1.4): a rung is
    held when it or any ancestor — or the designated root — carries a live
    hold; every parentless rung is an implicit child of the root; a parent
    cycle never hangs the walk."""
    html = gateway_console_html()
    fn = _slice_function(html, "swHeldBy")
    js = (
        "const swarm = { root: null, tree: new Map(), holds: new Map() };\n"
        + fn
        + r"""
const out = [];
// A hold on the building darkens the room two rungs down.
swarm.tree.set("hq", { rung: "building", parent: null });
swarm.tree.set("hq-1", { rung: "floor", parent: "hq" });
swarm.tree.set("ops", { rung: "room", parent: "hq-1" });
swarm.holds.set("hq", { by: "warden", reason: "quiet" });
out.push((swHeldBy("ops") || {}).by || null);
// No hold anywhere: null.
swarm.holds.clear();
out.push(swHeldBy("ops"));
// The designated root's hold reaches a PARENTLESS rung it never parents.
swarm.root = "city";
swarm.tree.set("plaza", { rung: "room", parent: null });
swarm.holds.set("city", { by: "operator", reason: "city dark" });
out.push((swHeldBy("plaza") || {}).by || null);
// ...and reaches rungs under parentless tops too (implicit child rule).
out.push((swHeldBy("ops") || {}).by || null);
// The root itself, unheld: clearing the hold lights everything again.
swarm.holds.clear();
out.push(swHeldBy("city"));
// A parent cycle terminates (seen-set), answering null rather than hanging.
swarm.tree.set("a", { parent: "b" });
swarm.tree.set("b", { parent: "a" });
swarm.root = null;
out.push(swHeldBy("a"));
console.log(JSON.stringify(out));
"""
    )
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    building, none1, plaza, ops, root_unheld, cycle = json.loads(result.stdout)
    assert building == "warden"
    assert none1 is None
    assert plaza == "operator"
    assert ops == "operator"
    assert root_unheld is None
    assert cycle is None


def test_seats_render_on_their_rungs() -> None:
    """swSeatsIn maps the seat rows (agent -> [{room, role}]) onto one rung,
    sorted, with the role carried — the 'seats and presence on the rungs'
    half of the view's claim."""
    html = gateway_console_html()
    fn = _slice_function(html, "swSeatsIn")
    js = (
        "const swarm = { seats: new Map() };\n"
        + fn
        + r"""
swarm.seats.set("zeta", [{ room: "ops", role: "member" }]);
swarm.seats.set("alpha", [{ room: "ops", role: "lead" }, { room: "lab", role: "member" }]);
swarm.seats.set("other", [{ room: "lab", role: "member" }]);
console.log(JSON.stringify(swSeatsIn("ops")));
"""
    )
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    rows = json.loads(result.stdout)
    assert rows == [
        {"agent": "alpha", "role": "lead"},
        {"agent": "zeta", "role": "member"},
    ]


def test_the_feed_reducers_apply_the_contracts_table() -> None:
    """The six reducers, DRIVEN through the shipped swApplyFrame (the one
    envelope lane): a tree tombstone archives IN PLACE so children stay live
    and power keeps composing through the archived ancestor (the no-cascade
    rule); reopen rides the same key; a power tombstone is the resume; seat/
    presence tombstones delete; a run tombstone is terminal; deliveries
    accumulate their coalesced weight; and seq advances monotonically — an
    older replayed frame never regresses it."""
    html = gateway_console_html()
    fns = "\n".join(
        _slice_function(html, name)
        for name in [
            "swApplyFrame", "swApplyTree", "swApplyPower", "swApplySeat",
            "swApplyPresence", "swApplyRun", "swApplyDelivery", "swHeldBy",
        ]
    )
    js = (
        "const swarm = { seq: 10, root: null, tree: new Map(), holds: new Map(),"
        " seats: new Map(), presence: new Map(), runs: new Map(), activity: new Map() };\n"
        + fns
        + r"""
const f = (seq, kind, key, op, payload) => swApplyFrame(kind, { seq, kind, key, op, payload });
f(11, "tree", "hq", "add", { rung: "building", parent: null });
f(12, "tree", "ops", "add", { rung: "room", parent: "hq" });
f(13, "power", "hq", "add", { by: "warden", reason: "quiet" });
f(14, "tree", "hq", "tombstone", { reason: "archived" });
const afterTomb = {
  hqStays: swarm.tree.has("hq"),
  hqArchived: !!(swarm.tree.get("hq") || {}).archived,
  opsLive: !(swarm.tree.get("ops") || {}).archived,
  composesThroughArchived: (swHeldBy("ops") || {}).by || null,
};
f(15, "tree", "hq", "add", { rung: "building", parent: null });  // reopen: same key
const reopened = !(swarm.tree.get("hq") || {}).archived;
f(16, "power", "hq", "tombstone", {});  // the resume
const resumed = !swarm.holds.has("hq") && swHeldBy("ops") === null;
f(17, "seat", "scout", "add", { rooms: [{ room: "ops", role: "member" }] });
f(18, "presence", "scout", "add", { state: "active" });
f(19, "seat", "scout", "tombstone", {});
f(20, "presence", "scout", "tombstone", {});
const gone = !swarm.seats.has("scout") && !swarm.presence.has("scout");
f(21, "run", "run-1", "add", { state: "running", room: "ops" });
f(22, "run", "run-1", "tombstone", {});  // terminal
const runGone = !swarm.runs.has("run-1");
f(23, "delivery", "ops", "update", { id: "x", coalesced: 3 });
f(24, "delivery", "ops", "update", { id: "y" });
const weight = (swarm.activity.get("ops") || {}).count;
const seqBefore = swarm.seq;
f(12, "tree", "late", "add", { rung: "room", parent: null });  // an old frame
const monotonic = swarm.seq === seqBefore;
console.log(JSON.stringify({ afterTomb, reopened, resumed, gone, runGone, weight, monotonic }));
"""
    )
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    out = json.loads(result.stdout)
    assert out["afterTomb"] == {
        "hqStays": True, "hqArchived": True, "opsLive": True,
        "composesThroughArchived": "warden",
    }
    assert out["reopened"] is True
    assert out["resumed"] is True
    assert out["gone"] is True
    assert out["runGone"] is True
    assert out["weight"] == 4  # 3 coalesced + 1 default-weight marker
    assert out["monotonic"] is True


def test_a_dead_stream_never_wears_a_live_label() -> None:
    """The honesty pins: a PERMANENTLY closed EventSource (a reconnect
    answered non-200 — an expired session's 401 — fires onerror once with
    readyState CLOSED and never again) must re-snapshot rather than sit on
    'Reconnecting…' forever; and the feed's first connect starts from the
    snapshot's own seq."""
    html = gateway_console_html()
    # The CLOSED branch re-syncs (string pin: the branch exists and acts).
    assert "readyState === EventSource.CLOSED" in html
    closed = html.index("readyState === EventSource.CLOSED")
    assert "swResync()" in html[closed:closed + 120]
    # Snapshot-then-follow: the feed URL rides the view's applied seq.
    assert "/api/gateway/city/feed?from=${encodeURIComponent(swarm.seq)}" in html


def test_every_rendered_string_rides_esc() -> None:
    """The view renders hall-derived strings (rung keys, agent ids, hold
    reasons, run ids) into innerHTML — a hostile channel name must land as
    text. The gate runs the shipped renderer on a payload that would execute
    if any seam skipped esc()."""
    html = gateway_console_html()
    fns = "\n".join(
        _slice_function(html, name) for name in ["swRungHtml", "swSeatsIn", "swPresenceDot", "swHeldBy"]
    )
    js = (
        _shipped_esc(html)
        + "const swarm = { root: null, tree: new Map(), holds: new Map(), seats: new Map(), presence: new Map(), runs: new Map(), activity: new Map() };\n"
        + fns
        + r"""
const evil = '<img src=x onerror=alert(1)>';
swarm.tree.set(evil, { rung: evil, parent: null });
swarm.holds.set(evil, { by: evil, reason: evil });
swarm.seats.set(evil, [{ room: evil, role: evil }]);
swarm.presence.set(evil, { state: evil });
swarm.activity.set(evil, { count: 3, at: 1 });
const out = swRungHtml(evil, new Map());
console.log(JSON.stringify({ raw: out.includes(evil), escaped: out.includes("&lt;img") }));
"""
    )
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    verdict = json.loads(result.stdout)
    assert verdict == {"raw": False, "escaped": True}
