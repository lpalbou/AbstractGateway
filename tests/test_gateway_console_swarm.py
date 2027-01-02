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


def test_the_city_state_reads_only_the_two_public_doors() -> None:
    """First-party consumer means NO second read path for city STATE: the
    page consumes /city/snapshot + /city/feed (plus the effort VOCABULARY
    door for the project form). The writes go through the swarm-lead doors
    and nothing else — no hub endpoint ever appears on the page."""
    html = gateway_console_html()
    assert "/api/gateway/city/snapshot" in html
    assert "/api/gateway/city/feed?from=" in html
    assert "/api/gateway/city/effort-classes" in html
    # The acts ride the doors (landing 3)...
    assert "/api/gateway/city/rungs" in html
    assert "/api/gateway/city/seats" in html
    assert "/api/gateway/city/projects" in html
    # ...and the swarm script holds NO hub logic: the hub's own endpoints
    # never appear (mint/invite/store live behind the gateway's doors — H8).
    # Scanning SWARM_JS itself scopes the pin to exactly this module — a
    # page-offset scan skipped the read side and swept unrelated neighbors.
    from abstractgateway.console_swarm import SWARM_JS

    assert "/agents" not in SWARM_JS
    assert "/invites" not in SWARM_JS
    assert "/store/" not in SWARM_JS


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
    """Every reducer, DRIVEN through the shipped swApplyFrame (the one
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
            "swApplyHealth", "swApplySituation",
        ]
    )
    js = (
        "const swarm = { seq: 10, root: null, tree: new Map(), holds: new Map(),"
        " seats: new Map(), presence: new Map(), runs: new Map(), activity: new Map(),"
        " health: new Map(), situation: null, timezone: null };\n"
        "let resyncs = 0; const swResync = () => { resyncs += 1; };\n"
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
// v1.5: a marker carrying the head RECONCILES the total (never
// baseline+increment arithmetic) and keeps counting the connect weight.
f(25, "delivery", "ops", "update", { id: "z", coalesced: 2, head: 9, at: 42.5 });
const act = swarm.activity.get("ops") || {};
const reconciled = { head: act.head, count: act.count, at: act.at };
// v1.5: the architect rides the tree row — seated and unseated are both
// ordinary updates on the same key, null === absent.
f(26, "tree", "ops", "update", { rung: "room", parent: "hq", architect: "architect-seat" });
const seated = (swarm.tree.get("ops") || {}).architect;
f(27, "tree", "ops", "update", { rung: "room", parent: "hq" });
const unseated = (swarm.tree.get("ops") || {}).architect;
// v1.5: a LOWER head means the epoch broke — re-read, never render a
// total going backwards (the row stays untouched).
f(28, "delivery", "ops", "update", { id: "w", coalesced: 1, head: 5 });
const after28 = swarm.activity.get("ops") || {};
const backwards = { resyncs, head: after28.head, count: after28.count };
// v1.6: health rows land keyed; a tombstone means the key LEFT the lane
// (unknown from then on, never ok); the situation replaces whole.
f(29, "health", "ops", "add", { scope: "rung", state: "attention_required",
  reasons: [{ code: "feed:orphaned", detail: "parent 'hq' is not in the served tree" }] });
const redRow = swarm.health.get("ops") || {};
const red = { state: redRow.state, code: ((redRow.reasons || [])[0] || {}).code };
f(30, "health", "ops", "tombstone", {});
const unknownNotOk = !swarm.health.has("ops");
f(31, "situation", "", "update", { weather: "cloudy",
  reasons: [{ code: "feed:census_stale", detail: "3 consecutive hall census failures" }],
  evaluated_at: 99.0 });
const sky = { weather: (swarm.situation || {}).weather,
  code: (((swarm.situation || {}).reasons || [])[0] || {}).code };
const seqBefore = swarm.seq;
f(12, "tree", "late", "add", { rung: "room", parent: null });  // an old frame
const monotonic = swarm.seq === seqBefore;
const lateSkipped = !swarm.tree.has("late");  // the guard GUARDS: old frames never mutate
console.log(JSON.stringify({ afterTomb, reopened, resumed, gone, runGone, weight, reconciled, seated, unseated, backwards, red, unknownNotOk, sky, monotonic, lateSkipped }));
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
    assert out["reconciled"] == {"head": 9, "count": 6, "at": 42.5}
    assert out["seated"] == "architect-seat"
    assert out["unseated"] is None
    assert out["backwards"] == {"resyncs": 1, "head": 9, "count": 6}
    # v1.6: the red row lands with its registry code; its tombstone leaves
    # UNKNOWN (no row), never ok; the situation carries the weather + codes.
    assert out["red"] == {"state": "attention_required", "code": "feed:orphaned"}
    assert out["unknownNotOk"] is True
    assert out["sky"] == {"weather": "cloudy", "code": "feed:census_stale"}
    assert out["monotonic"] is True
    assert out["lateSkipped"] is True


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
    # One run/give at a time: the in-flight guards exist (a double-click
    # would interleave runs or post a duplicate project ask).
    assert "swarm.suBusy" in html and "swarm.prBusy" in html
    # v1.5: the snapshot loop seeds the activity baselines — without this
    # the heads only exist after the first live marker.
    assert "snap.activity" in html
    # v1.6: the snapshot seeds the health lane, the situation and the zone,
    # and the stream subscribes to both new kinds — without the
    # subscription every window would silently freeze on the snapshot.
    assert "snap.health" in html and "snap.situation" in html and "snap.timezone" in html
    assert 'on("health"); on("situation");' in html
    # …and the census-freshness rule: a snapshot whose process never read
    # its hall (census.at null) seeds NO health rows and NO sky — replayed
    # journal rows are history, never dressed as the present.
    assert "snap.census && snap.census.at != null" in html
    assert "censusFresh ? (snap.situation || null) : null" in html


def test_the_standup_plan_is_exactly_the_hand_procedures_sequence() -> None:
    """swStandupPlan (pure, sliced from the served page): rungs in ladder
    order with parents CHAINED, charter/asks/seats on the deepest rung,
    seats parsed as `agent [role]` with admission class as data, and no
    rung at all refused before any door is touched."""
    html = gateway_console_html()
    fn = _slice_function(html, "swStandupPlan")
    js = fn + r"""
const full = swStandupPlan({ building: "hq", floor: "hq-1", room: "ops",
  purpose: "run ops", charter: "The charter.", asks: "First ask.\n\nSecond ask.",
  seats: "scout\nlead-2 lead" });
const skip = swStandupPlan({ building: "hq", room: "ops" });
const none = swStandupPlan({ asks: "orphan ask" });
const threeWords = swStandupPlan({ room: "ops", seats: "scout lead reviewer" });
console.log(JSON.stringify({ full, skipParent: skip.steps[1].body.parent, none, threeWords }));
"""
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    out = json.loads(result.stdout)
    steps = out["full"]["steps"]
    assert [(s["path"], s["body"].get("key") or s["body"].get("agent") or "") for s in steps] == [
        ("/api/gateway/city/rungs", "hq"),
        ("/api/gateway/city/rungs", "hq-1"),
        ("/api/gateway/city/rungs", "ops"),
        ("/api/gateway/city/rungs/ops/charter", ""),
        ("/api/gateway/city/rungs/ops/asks", ""),
        ("/api/gateway/city/seats", "scout"),
        ("/api/gateway/city/seats", "lead-2"),
    ]
    assert steps[1]["body"]["parent"] == "hq" and steps[2]["body"]["parent"] == "hq-1"
    assert steps[4]["body"]["posts"] == [{"body": "First ask."}, {"body": "Second ask."}]
    assert steps[5]["body"] == {"agent": "scout", "room": "ops", "role": "member", "class": "role"}
    assert steps[6]["body"]["role"] == "lead"
    # A skipped floor chains the room straight to the building.
    assert out["skipParent"] == "hq"
    # No rung named: refused before any door call exists to make.
    assert out["none"] == {"error": "Name at least one rung (building, floor or room)."}
    # A third word on a seat line would be dropped silently — refused loudly.
    assert "one seat per line" in out["threeWords"]["error"]


def test_the_project_body_is_typed_and_uncapped_by_default() -> None:
    html = gateway_console_html()
    fn = _slice_function(html, "swProjectBody")
    js = fn + r"""
const bare = swProjectBody({ name: "city-view", room: "ops", effort: "prototype" });
const capped = swProjectBody({ name: "ship", room: "ops", effort: "fully-featured",
  deadline_hours: "48", token_cap: "500000" });
const noRoom = swProjectBody({ name: "x", effort: "standard" });
// A non-empty INVALID limit must refuse, never silently mean "uncapped" —
// the one field whose absence means unlimited spend.
const badCap = swProjectBody({ name: "x", room: "ops", effort: "standard", token_cap: "-5" });
const fracCap = swProjectBody({ name: "x", room: "ops", effort: "standard", token_cap: "0.5" });
const badDeadline = swProjectBody({ name: "x", room: "ops", effort: "standard", deadline_hours: "0" });
const blanks = swProjectBody({ name: "x", room: "ops", effort: "standard",
  deadline_hours: "  ", token_cap: "" });
console.log(JSON.stringify({ bare, capped, noRoom, badCap, fracCap, badDeadline, blanks }));
"""
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    out = json.loads(result.stdout)
    # Uncapped by DEFAULT: no cap/deadline key at all — absence is the
    # contract's word for it, never 0 or null.
    assert out["bare"]["body"] == {"name": "city-view", "room": "ops", "effort": "prototype"}
    assert out["capped"]["body"]["deadline_hours"] == 48 and out["capped"]["body"]["token_cap"] == 500000
    assert "error" in out["noRoom"]
    # Invalid non-empty limits refuse; blank stays absence-is-uncapped.
    assert "whole number" in out["badCap"]["error"]
    assert "whole number" in out["fracCap"]["error"]
    assert "positive" in out["badDeadline"]["error"]
    assert out["blanks"]["body"] == {"name": "x", "room": "ops", "effort": "standard"}


def test_the_acts_ride_the_doors_and_a_refusal_stops_the_run() -> None:
    """The 1223 red gate, functional: swStandupRun (the SHIPPED executor,
    driven in node with a recording api stub) posts each planned step to its
    swarm-lead door in order — delete a door call and this goes red — and a
    refused step STOPS the run (later steps never fire) while a seat's
    answer surfaces the key file PATH, never a key."""
    html = gateway_console_html()
    fns = _slice_function(html, "swStandupPlan") + "\n" + _slice_function(html, "swStandupRun") \
        + "\n" + _slice_function(html, "swFormMsg")
    js = (
        r"""
const node = () => ({ textContent: "", innerHTML: "", dataset: {}, children: [],
  appendChild(c) { this.children.push(c); } });
const els = { "swarm-su-progress": node(), "swarm-su-keys": node(), "swarm-su-msg": node() };
const $ = (id) => els[id] || null;
const document = { createElement: () => node() };
const calls = [];
let refuseAt = -1;
const api = async (path, options) => {
  calls.push({ path, body: JSON.parse(options.body) });
  if (calls.length - 1 === refuseAt) throw new Error("No such rung is reachable from this account.");
  return { key_path: "/data/city/seats/scout.json" };
};
"""
        + fns
        + r"""
(async () => {
  const plan = swStandupPlan({ room: "ops", charter: "c", seats: "scout" });
  const ok = await swStandupRun(plan.steps);
  const first = { ok, paths: calls.map((c) => c.path), keys: els["swarm-su-keys"].children.map((c) => c.textContent) };
  calls.length = 0;
  refuseAt = 0;  // the first door refuses: nothing after it may fire
  const stopped = await swStandupRun(plan.steps);
  console.log(JSON.stringify({ first, stopped, after: calls.length, said: els["swarm-su-msg"].textContent }));
})();
"""
    )
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    out = json.loads(result.stdout)
    assert out["first"]["ok"] is True
    assert out["first"]["paths"] == [
        "/api/gateway/city/rungs",
        "/api/gateway/city/rungs/ops/charter",
        "/api/gateway/city/seats",
    ]
    # The key file PATH is shown; no credential ever rides the answer.
    assert out["first"]["keys"] == ["scout: /data/city/seats/scout.json"]
    # A refusal stops the run at its step and says the door's own sentence.
    assert out["stopped"] is False and out["after"] == 1
    assert "No such rung is reachable" in out["said"]
    assert "0 of 3 steps landed" in out["said"]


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
        + "const swarm = { root: null, tree: new Map(), holds: new Map(), seats: new Map(), presence: new Map(), runs: new Map(), activity: new Map(), health: new Map() };\n"
        + fns
        + r"""
const evil = '<img src=x onerror=alert(1)>';
swarm.tree.set(evil, { rung: evil, parent: null, architect: evil });
swarm.holds.set(evil, { by: evil, reason: evil });
swarm.seats.set(evil, [{ room: evil, role: evil }]);
swarm.presence.set(evil, { state: evil });
swarm.activity.set(evil, { head: 7, count: 3, at: 1 });
// v1.6: health reason codes and details are hall/gateway-derived strings too.
swarm.health.set(evil, { scope: "rung", state: evil, reasons: [{ code: evil, detail: evil }] });
const out = swRungHtml(evil, new Map());
console.log(JSON.stringify({ raw: out.includes(evil), escaped: out.includes("&lt;img") }));
"""
    )
    result = subprocess.run([require_node(), "-e", js], capture_output=True, text=True, check=True)
    verdict = json.loads(result.stdout)
    assert verdict == {"raw": False, "escaped": True}
