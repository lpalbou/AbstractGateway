"""The Swarm tab gates (backlog 1223, landing 2): the console's city view is
the feed's first first-party consumer — it reads ONLY the two public city
doors, renders by the contract's composition law (docs/city-feed.md v1.4),
and is operator-only like the doors it consumes. The behavioural gates run
the SHIPPED functions (sliced from the served page) in node, never a copy."""

from __future__ import annotations

import json
import subprocess

import pytest

from abstractgateway.console import gateway_console_html
from node_requirement import require_node
from test_gateway_console_offline import _slice_function

pytestmark = pytest.mark.basic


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
        "const esc = (v) => String(v ?? '').replace(/[&<>\"']/g, (ch) => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[ch]));\n"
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
