"""The entity window belongs to ONE entity at a time (reviews of 2026-11-29).

The window is one set of DOM nodes shared by every entity. Opening entity beta after entity alpha used to keep
alpha's values on screen, let alpha's work order be saved to beta, and let an answer that arrived late for alpha
repaint beta's window: alpha's tools painted over beta's and then saved to beta, alpha's state deciding what
"Personal time" sent to beta, "Intact: nothing was altered." under beta's name.

The rule (console.py `manageStale`): every function of the window that awaits and then paints, enables a control or
sends takes the window's generation first, passes it to every reload it triggers, and checks it before each such
act, on success and on failure. `entityManageReset` empties and locks the window before anything is awaited.

The SHIPPED functions run under node with every request left pending until the test answers or refuses it
(tests/test_gateway_console_loading_behaviour.py `run_console`): alpha's answer is held, beta is opened, alpha's
answer arrives. A late answer of alpha must never paint in, enable a control of, or cause a request to beta.
"""

from __future__ import annotations

import re
from typing import Any, List

import pytest

from abstractgateway.console import gateway_console_html
from test_gateway_console_loading_behaviour import LOAD, RING, _source, run_console

pytestmark = pytest.mark.basic

# Every function of the entity window that awaits and then paints, enables or sends, plus what they call.
WINDOW = LOAD + (
    "openEntityManage", "closeEntityManage", "entityManageReset", "entityWorkOrderLocked", "manageStale", "_entOut", "inlineState",
    "entityScheduleSummary", "_resetChatUi", "afSwitchSet", "afSwitchReasonEl", "afSwitchChecked",
    "loadEntityAccess", "entityCanConfigure", "loadEntityOverview", "loadEntitySubstrate", "entityMindChanged", "loadEntityVoice",
    "entityVoiceChanged", "entityVoiceAudition", "loadEntityWorkOrder", "entityWorkOrderSave", "entityWorkOrderClear",
    "loadEntityToolPolicy", "loadEntityPrompt", "loadEntityEmbedding", "loadEntityCandidates", "_paintOwntimeButton", "_paintDrives",
    "refreshEntityLive", "setEntityState", "entityAwakeSwitch", "entityOwntimeToggle", "entityLoopFreeze", "entityToolsCapture",
    "entityToolsSave", "entityToolsChanged", "entityToolsFlush", "entityPromptSave", "entityReembed", "entityVerify", "entityChatOpen",
    "entityChatClose",
)
CONSTS = ("ENTITY_MANAGE_LOADING", "ENTITY_MANAGE_TYPED", "ENTITY_MANAGE_ACTION_BUTTONS")
STAND_INS = (
    "_scheduleLivePoll", "applyEntityAdminGating", "bindAccountModal", "entityConfirmsHide", "entityConfirmShow", "renderEntityMindPicker",
    "renderEntityVoicePicker", "setEntitySubtab", "entityMindLine", "entityMomentWords", "chatUiState", "chatLine", "loadEntities",
    "renderSandboxArtifact", "release",
)
PRELUDE = r"""
const state = { principal: { admin: true }, manageToken: 0, manageName: "", chatId: "", chatEntity: "" };
let _entityToolsTimer = null;
let _entityToolsPending = null;
async function entityVoiceModelFor() { return "m"; }
// The tools grid: what it shows is its baseline; `tickBox` is a person ticking one box.
function renderMatrix(box, phaseIds, phaseLabels, tools, grantByPhase) {
  box.textContent = ""; box._ticked = null;
  box._shown = Object.fromEntries(phaseIds.map((p) => [p, [...grantByPhase[p]].sort()]));
  box.append("tools " + JSON.stringify(box._shown));
}
function readMatrix(box) { return box._ticked || {}; }
function tickBox(tool) { const box = $("entity-manage-matrix"); box._ticked = { day: [...new Set([...(box._shown.day || []), tool])].sort() }; }
const FAKE = (name) => { const N = name.toUpperCase(); return {
  access: { can_configure: true, admin_only_tools: { tools: [], reason: null } },
  card: { handle: `${name}@gw`, entity_id: `${name}-id`, born: "2026-01-01T00:00:00", age_days: 3, moments: [] },
  substrate: { source: "entity", provider: "p", model: `${N}-MODEL` },
  voice: { provider: "v", model: "m", voice: `${N}-VOICE` },
  "tool-policy": { phases: { day: { tools: [`t_${name}`] } }, all_tools: ["t_alpha", "t_beta", "t_x"] },
  "work-order": { active: true, order: `${N} TASK`, done_history: `${name} finished` },
  candidates: { candidates: [] },
  prompt: { editable: [], layers: {}, preview: `${N} PREVIEW` },
  embedding: { pin: { model_id: `${N}-EMB` }, resolved_embedder: "e", match: "ok" },
  cognition: { state: { state: name === "alpha" ? "asleep" : "awake" }, loop: { running: name === "alpha" }, personal: { armed: name === "alpha" },
    liveness: "alive", phase: name === "alpha" ? "sleep" : "day", spend: { lifetime: {} }, warnings: [] },
}; };
// Answer the reads of one entity that are pending now (not the ones listed in `except`).
function answerReads(name, except = []) {
  for (const p of [...pending]) {
    const m = p.key.match(/^GET \/api\/gateway\/entities\/(\w+)\/([a-z-]+)$/);
    if (m && m[1] === name && !except.includes(m[2])) { pending.splice(pending.indexOf(p), 1); p.resolve(FAKE(name)[m[2]]); }
  }
}
async function open(name, except = []) {
  openEntityManage(name); await tick();
  answerReads(name, except); await tick(); answerReads(name, except); await tick(); await tick();
}
const everything = () => [...els.values()].map((e) => e.html() + " " + e.value).join(" | ");
const alphaLeft = () => /alpha/i.test(everything());
const sw = (id) => [$(id).getAttribute("aria-checked"), $(id).getAttribute("aria-disabled"), $(id).getAttribute("aria-busy"), $(id + "-reason").textContent];
const asked = (name, from = 0) => requested.slice(from).filter((r) => r.includes("/entities/" + name + "/")).map((r) => r.replace("/api/gateway/entities/", ""));
const view = () => ({ name: $("entity-manage-name").textContent, tools: $("entity-manage-matrix").html(), overview: $("entity-overview").textContent,
  live: $("entity-live-line").textContent, awake: sw("entity-state-awake"), owntime: sw("entity-owntime-toggle"), cog: state._cog && state._cog.phase });
"""


def window(scenario: str) -> List[Any]:
    return run_console(functions=WINDOW, consts=CONSTS, prelude=PRELUDE, stand_ins=STAND_INS, scenario=scenario)


# ---------------------------------------------------------------- opening: empty and locked


def test_opening_another_entity_shows_nothing_of_the_previous_one_and_locks_what_writes() -> None:
    alpha, beta, unlocked, failed = window("""
await open("alpha");
// What the person leaves in alpha's window.
for (const id of ENTITY_MANAGE_TYPED) if (id !== "entity-workorder-text") $(id).value = "typed for alpha";
$("entity-state-dream").checked = true;
afSwitchSet($("entity-tools-denyall"), { checked: true });
for (const id of ENTITY_MANAGE_ACTION_BUTTONS) $(id).disabled = true;   // an action of alpha still running
out.push({ order: $("entity-workorder-text").value, save: [$("entity-workorder-save").disabled, $("entity-workorder-save").textContent],
  history: $("entity-workorder-history").html(), preview: $("entity-prompt-preview").html(), mind_hidden: $("entity-mind-picker").hidden,
  audition_disabled: $("entity-voice-audition").disabled, awake: sw("entity-state-awake"), owntime: sw("entity-owntime-toggle") });
// Entity beta, none of its reads answered yet.
openEntityManage("beta");
const panels = ENTITY_MANAGE_LOADING.map(([id]) => id);
out.push({ alpha_left: alphaLeft(), rings: panels.filter((id) => ring(id)).length, panels: panels.length,
  typed: ENTITY_MANAGE_TYPED.map((id) => $(id).value).join(""), dream: $("entity-state-dream").checked, denyall: $("entity-tools-denyall").getAttribute("aria-checked"),
  action_buttons_disabled: ENTITY_MANAGE_ACTION_BUTTONS.filter((id) => $(id).disabled),
  order_locked: [$("entity-workorder-text").disabled, $("entity-workorder-save").disabled, $("entity-workorder-clear").disabled, $("entity-workorder-clear").classList.contains("hidden")],
  save_label: $("entity-workorder-save").textContent, schedule: $("entity-schedule-summary").textContent,
  hidden: [$("entity-mind-picker").hidden, $("entity-voice-picker").hidden, $("entity-voice-audition").disabled, $("entity-drives").classList.contains("hidden"), $("entity-candidates-box").classList.contains("hidden")],
  awake: sw("entity-state-awake"), owntime: sw("entity-owntime-toggle"), kept: [state._cog, state._entityMind, state._entityMindValue, state._entityVoice, state._entityVoiceValue] });
await tick(); answerReads("beta"); await tick();                                  // who may change its settings
answerReads("beta", ["prompt", "substrate", "work-order"]); await tick();
answer("GET /api/gateway/entities/beta/work-order", { active: false, order: "", done_history: "" }); await tick();
out.push({ order: [$("entity-workorder-text").value, $("entity-workorder-text").disabled, $("entity-workorder-save").disabled], history: $("entity-workorder-history").html(),
  current: $("entity-workorder-current").html(), still_reading: ["entity-substrate-current", "entity-prompt-layers"].map((id) => ring(id)),
  audition_disabled: $("entity-voice-audition").disabled, voice_hidden: $("entity-voice-picker").hidden });
// Reads that fail leave words, no ring, and nothing to save over.
refuse("beta/prompt", "HTTP 500"); refuse("beta/substrate", "HTTP 500"); await tick();
out.push({ layers: $("entity-prompt-layers").html(), preview: $("entity-prompt-preview").html(), mind: $("entity-substrate-current").html(), mind_hidden: $("entity-mind-picker").hidden });
""")
    assert alpha == {"order": "ALPHA TASK", "save": [False, "Give this task instead"], "history": "alpha finished", "preview": "ALPHA PREVIEW", "mind_hidden": False,
                     "audition_disabled": False, "awake": ["false", None, None, ""], "owntime": ["true", None, None, ""]}
    assert beta["alpha_left"] is False, "nothing of the entity opened before is in the window"
    assert beta["rings"] == beta["panels"] == 12, "every panel shows the ring before anything is awaited"
    assert (beta["typed"], beta["dream"], beta["denyall"], beta["action_buttons_disabled"]) == ("", False, "false", [])
    assert beta["order_locked"] == [True, True, True, True] and beta["save_label"] == "Give this task"
    assert beta["schedule"] == "Schedule: a step every 20 s, 8 steps a day, 30 min rest, until you switch it off"
    assert beta["hidden"] == [True, True, True, True, True]
    assert beta["awake"] == beta["owntime"] == ["false", "true", None, "Reading its state…"]
    assert beta["kept"] == [None, None, None, None, None]
    assert unlocked == {"order": ["", False, False], "history": "No finished tasks yet.", "current": "No work order: it spends its days on its personal time.",
                        "still_reading": [True, True], "audition_disabled": False, "voice_hidden": False}, "a read voice gives the sample button back"
    assert failed == {"layers": "Instructions unavailable: HTTP 500", "preview": "", "mind": "Mind unavailable: HTTP 500", "mind_hidden": True}


def test_no_control_of_the_window_is_carried_from_one_entity_to_the_next() -> None:
    """Every input, checkbox, textarea, select and switch in the window's markup is one the reset names."""
    from test_gateway_console_offline import _slice_function

    page = gateway_console_html()
    start = page.index('<div id="entity-manage-backdrop"')
    markup = page[start : page.index('id="confirm-backdrop"', start)]
    controls = re.findall(r'<(?:input|textarea|select)\b[^>]*\bid="([^"]+)"', markup) + re.findall(r'<button\b[^>]*\bid="([^"]+)"[^>]*role="switch"', markup) \
        + re.findall(r'<button\b[^>]*role="switch"[^>]*\bid="([^"]+)"', markup)
    assert sorted(set(controls)) == sorted([
        "entity-state-dream", "entity-state-reason", "entity-grant-hours", "entity-loop-tick", "entity-loop-ticks", "entity-loop-rest",
        "entity-reembed-model", "entity-reembed-reason", "entity-workorder-text", "entity-state-awake", "entity-owntime-toggle", "entity-tools-denyall",
    ]), "a control was added to the entity window: reset it in entityManageReset, then list it here"
    source = _source()
    reset = _slice_function(source, "entityManageReset") + re.search(r"const ENTITY_MANAGE_TYPED = \[.*?\];", source, flags=re.S).group(0)
    for control in set(controls):
        assert f'"{control}"' in reset, f"{control} is not reset when another entity is opened"
    # The controls the loaders build (tool boxes, instruction layers, candidates) live in panels the reset empties.
    for panel in ("entity-manage-matrix", "entity-prompt-layers"):
        assert f'["{panel}"' in re.search(r"const ENTITY_MANAGE_LOADING = \[.*?\];", source, flags=re.S).group(0)
    assert '$("entity-candidates-list").textContent = ""' in reset


# ---------------------------------------------------------------- work order


def test_a_work_order_saved_or_ended_for_one_entity_never_lands_in_the_next_one_s_window() -> None:
    saving, late, ending, late_clear = window("""
await open("alpha");
$("entity-workorder-text").value = "NEW ALPHA TASK";
const save = entityWorkOrderSave(); await tick();
out.push({ put: requested.at(-1), body: JSON.parse(pending.at(-1).opts.body) });
await open("beta", ["work-order"]);
const mark = requested.length;
answer("PUT /api/gateway/entities/alpha/work-order", {}); await save; await tick();
out.push({ asked_alpha: asked("alpha", mark), alpha_left: alphaLeft(), order: $("entity-workorder-text").value, save_disabled: $("entity-workorder-save").disabled, out: $("entity-workorder-out").html() });
// The same for "End this task".
await open("alpha");
const clear = entityWorkOrderClear(); await tick();
out.push({ put: requested.at(-1), body: JSON.parse(pending.at(-1).opts.body) });
await open("beta", ["work-order"]);
const mark2 = requested.length;
answer("PUT /api/gateway/entities/alpha/work-order", {}); await clear; await tick();
out.push({ asked_alpha: asked("alpha", mark2), alpha_left: alphaLeft(), clear_disabled: $("entity-workorder-clear").disabled, out: $("entity-workorder-out").html(), order_ring: ring("entity-workorder-current") });
""")
    assert saving == {"put": "PUT /api/gateway/entities/alpha/work-order", "body": {"order": "NEW ALPHA TASK"}}
    assert late == {"asked_alpha": [], "alpha_left": False, "order": "", "save_disabled": True, "out": ""}, "alpha's answer paints nothing in beta's window and gives no button back"
    assert ending == {"put": "PUT /api/gateway/entities/alpha/work-order", "body": {"clear": True}}
    assert late_clear == {"asked_alpha": [], "alpha_left": False, "clear_disabled": True, "out": "", "order_ring": True}


def test_a_work_order_that_could_not_be_read_can_be_read_again() -> None:
    failed, retrying, read, after_save = window("""
await open("beta", ["work-order"]);
refuse("GET /api/gateway/entities/beta/work-order", "HTTP 500"); await tick();
const line = $("entity-workorder-current");
const again = () => line.children.find((c) => c.tag === "button");
out.push({ line: line.textContent, button: again().textContent, locked: [$("entity-workorder-text").disabled, $("entity-workorder-save").disabled], history: $("entity-workorder-history").html() });
again().onclick();
out.push({ ring: ring("entity-workorder-current"), asked: requested.at(-1) });
answer("GET /api/gateway/entities/beta/work-order", FAKE("beta")["work-order"]); await tick();
out.push({ line: line.textContent, order: $("entity-workorder-text").value, locked: [$("entity-workorder-text").disabled, $("entity-workorder-save").disabled] });
// A save that succeeded but whose re-read failed: the same way back.
$("entity-workorder-text").value = "NEXT TASK";
const save = entityWorkOrderSave(); await tick();
answer("PUT /api/gateway/entities/beta/work-order", {}); await tick();
refuse("GET /api/gateway/entities/beta/work-order", "HTTP 502"); await save;
out.push({ out: $("entity-workorder-out").textContent, line: line.textContent, locked: $("entity-workorder-save").disabled, button: again().textContent });
""")
    assert failed == {"line": "Work order unavailable: HTTP 500 Try again", "button": "Try again", "locked": [True, True], "history": ""}
    assert retrying == {"ring": True, "asked": "GET /api/gateway/entities/beta/work-order"}
    assert read == {"line": "It has a work order: it works on this task from its next day on.", "order": "BETA TASK", "locked": [False, False]}
    assert after_save == {"out": "Given: it starts on this task at its next day.", "line": "Work order unavailable: HTTP 502 Try again", "locked": True, "button": "Try again"}


# ---------------------------------------------------------------- tools


def test_a_tools_save_that_fails_late_never_paints_or_saves_into_the_next_entity() -> None:
    before, late, ticked = window("""
await open("alpha");
tickBox("t_x");
const save = entityToolsSave(); await tick();
out.push({ put: requested.at(-1), body: JSON.parse(pending.at(-1).opts.body) });
await open("beta");
const mark = requested.length, shown = view();
refuse("PUT /api/gateway/entities/alpha/tool-policy", "HTTP 500"); await save; await tick();
out.push({ asked_alpha: asked("alpha", mark), same: JSON.stringify(view()) === JSON.stringify(shown), tools: $("entity-manage-matrix").html(), out: $("entity-tools-out").html() });
// One box ticked in beta's window saves beta's own grid, to beta.
tickBox("t_x");
entityToolsSave(); await tick();
out.push({ put: requested.at(-1), body: JSON.parse(pending.at(-1).opts.body) });
""")
    assert before == {"put": "PUT /api/gateway/entities/alpha/tool-policy", "body": {"policy": {"day": ["t_alpha", "t_x"]}}}
    assert late == {"asked_alpha": [], "same": True, "tools": 'tools {&quot;day&quot;:[&quot;t_beta&quot;]}', "out": ""}, "alpha's grants and its Not saved line stay out of beta's window"
    assert ticked == {"put": "PUT /api/gateway/entities/beta/tool-policy", "body": {"policy": {"day": ["t_beta", "t_x"]}}}


def test_a_box_ticked_just_before_leaving_is_saved_for_the_entity_it_was_ticked_for() -> None:
    switched, answered, closed = window("""
await open("alpha");
tickBox("t_x"); entityToolsChanged();              // the save waits half a second
const mark = requested.length;
await open("beta");                                // ... and the person opens beta at once
const put = requested.slice(mark).filter((r) => r.startsWith("PUT"));
const sent = pending.find((p) => p.key.startsWith("PUT"));
out.push({ put, body: JSON.parse(sent.opts.body), shown: $("entity-manage-matrix").html(), out: $("entity-tools-out").html() });
const mark2 = requested.length;
answer("PUT /api/gateway/entities/alpha/tool-policy", {}); await tick(); await tick();
out.push({ asked_alpha: asked("alpha", mark2), shown: $("entity-manage-matrix").html(), out: $("entity-tools-out").html() });
// Closing the window sends a waiting tick too.
tickBox("t_alpha"); entityToolsChanged();
const mark3 = requested.length;
closeEntityManage();
out.push(requested.slice(mark3));
""")
    assert switched == {"put": ["PUT /api/gateway/entities/alpha/tool-policy"], "body": {"policy": {"day": ["t_alpha", "t_x"]}},
                        "shown": 'tools {&quot;day&quot;:[&quot;t_beta&quot;]}', "out": ""}
    assert answered == {"asked_alpha": [], "shown": 'tools {&quot;day&quot;:[&quot;t_beta&quot;]}', "out": ""}
    assert closed == ["PUT /api/gateway/entities/beta/tool-policy"]


# ---------------------------------------------------------------- awake, personal time, freeze


def test_a_state_change_answered_late_repaints_nothing_and_decides_nothing_in_the_next_entity() -> None:
    late, personal = window("""
await open("alpha");
const waking = entityAwakeSwitch(); await tick();           // alpha is asleep: the switch wakes it
await open("beta");
const mark = requested.length, shown = view();
answer("POST /api/gateway/entities/alpha/state", {}); await waking; await tick();
out.push({ asked_alpha: asked("alpha", mark), same: JSON.stringify(view()) === JSON.stringify(shown), shown, state_out: $("entity-state-out").html() });
// Personal time clicked in beta's window is decided from beta's own state: beta is not running, so it starts.
const mark2 = requested.length;
entityOwntimeToggle(); await tick();
out.push(requested.slice(mark2));
""")
    assert late["asked_alpha"] == [], "no card and no live state of alpha are read for beta's window"
    assert late["same"] is True and late["state_out"] == ""
    assert late["shown"]["name"] == "beta" and "beta@gw" in late["shown"]["overview"] and late["shown"]["cog"] == "day"
    assert late["shown"]["awake"] == ["true", None, None, ""] and late["shown"]["owntime"] == ["false", None, None, ""]
    assert personal == ["POST /api/gateway/entities/beta/loop/start"]


def test_personal_time_and_freeze_answered_late_touch_nothing_in_the_next_entity() -> None:
    stopping, late, frozen = window("""
await open("alpha");
const off = entityOwntimeToggle(); await tick();             // alpha is running and allowed: stop, then revoke
out.push([requested.at(-1), sw("entity-owntime-toggle")[2]]);
await open("beta", ["cognition"]);                          // beta's own state is still being read
afSwitchSet($("entity-owntime-toggle"), { busy: true });     // and an action of beta's own is on its way
const mark = requested.length;
answer("POST /api/gateway/entities/alpha/loop/stop", {}); await tick();
answer("PUT /api/gateway/entities/alpha/personal-grant", {}); await off; await tick();
out.push({ after: asked("alpha", mark), owntime: sw("entity-owntime-toggle"), loop_out: $("entity-loop-out").html(), cog: state._cog });
afSwitchSet($("entity-owntime-toggle"), { busy: false });
// Freeze.
await open("alpha");
const freeze = entityLoopFreeze(); await tick();
await open("beta");
const mark2 = requested.length, shown = view();
refuse("POST /api/gateway/entities/alpha/loop/stop", "HTTP 500"); await freeze; await tick();
out.push({ asked_alpha: asked("alpha", mark2), same: JSON.stringify(view()) === JSON.stringify(shown), state_out: $("entity-state-out").html(), button_disabled: $("entity-freeze-now").disabled });
""")
    assert stopping == ["POST /api/gateway/entities/alpha/loop/stop", "true"]
    # The second half of alpha's own action still goes to alpha; nothing is read for or painted in beta's window.
    assert late == {"after": ["PUT alpha/personal-grant"], "owntime": ["false", "true", "true", "Reading its state…"], "loop_out": "", "cog": None}
    assert frozen == {"asked_alpha": [], "same": True, "state_out": "", "button_disabled": False}


def test_a_live_read_never_frees_a_switch_it_does_not_own() -> None:
    late_ok, late_failed, own_failed, busy_kept = window("""
await open("alpha");
const tokenA = state.manageToken;
const poll = refreshEntityLive("alpha", tokenA); await tick();      // alpha's 5 s live read, on its way
await open("beta", ["cognition"]);
answer("GET /api/gateway/entities/alpha/cognition", FAKE("alpha").cognition); await poll;
out.push({ awake: sw("entity-state-awake"), owntime: sw("entity-owntime-toggle"), cog: state._cog, live: $("entity-live-line").textContent });
const poll2 = refreshEntityLive("alpha", tokenA); await tick();
refuse("GET /api/gateway/entities/alpha/cognition", "HTTP 500"); await poll2;
out.push({ awake: sw("entity-state-awake"), line: ring("entity-cognition-line") });
// Beta's own live read fails: the switches stay unavailable, and say why.
refuse("GET /api/gateway/entities/beta/cognition", "HTTP 500"); await tick();
out.push({ awake: sw("entity-state-awake"), owntime: sw("entity-owntime-toggle"), line: $("entity-cognition-line").textContent });
// A switch whose own action is on its way keeps its busy mark through a failed and a successful live read.
afSwitchSet($("entity-state-awake"), { busy: true }); afSwitchSet($("entity-owntime-toggle"), { busy: true });
const r1 = refreshEntityLive("beta", state.manageToken); await tick(); refuse("beta/cognition", "HTTP 500"); await r1;
const r2 = refreshEntityLive("beta", state.manageToken); await tick(); answer("beta/cognition", FAKE("beta").cognition); await r2;
out.push([sw("entity-state-awake")[2], sw("entity-owntime-toggle")[2]]);
""")
    reading = ["false", "true", None, "Reading its state…"]
    assert late_ok == {"awake": reading, "owntime": reading, "cog": None, "live": ""}, "alpha's late live read does not re-enable beta's switches"
    assert late_failed == {"awake": reading, "line": True}
    unread = ["false", "true", None, "Its state could not be read."]
    assert own_failed == {"awake": unread, "owntime": unread, "line": "live state unavailable: HTTP 500"}
    assert busy_kept == ["true", "true"]


def test_a_reload_called_without_the_window_s_generation_paints_nothing() -> None:
    (r,) = window("""
await open("beta");
const shown = view();
const reads = [loadEntityOverview("alpha"), refreshEntityLive("alpha"), loadEntityToolPolicy("alpha"), loadEntityWorkOrder("alpha"), loadEntityPrompt("alpha"),
  loadEntityEmbedding("alpha"), loadEntitySubstrate("alpha"), loadEntityVoice("alpha"), loadEntityCandidates("alpha")];
await tick(); answerReads("alpha"); await Promise.all(reads);
out.push({ same: JSON.stringify(view()) === JSON.stringify(shown), alpha_left: alphaLeft() });
""")
    assert r == {"same": True, "alpha_left": False}


# ---------------------------------------------------------------- verify, rebuild, mind, voice, instructions, visit

_LATE = [
    # (what the person starts in alpha's window, the request it is waiting for, the line it writes)
    ("entityVerify()", "GET /api/gateway/entities/alpha/verify", "entity-verify-out"),
    ("entityReembed()", "POST /api/gateway/entities/alpha/reembed", "entity-reembed-out"),
    ("entityMindChanged('alpha', { provider: 'p', model: 'NEW-MODEL' })", "PUT /api/gateway/entities/alpha/substrate", "entity-substrate-out"),
    ("entityVoiceChanged('alpha', { provider: 'v', model: 'm', voice: 'NEW-VOICE' })", "PUT /api/gateway/entities/alpha/voice", "entity-voice-out"),
    ("entityPromptSave()", "PUT /api/gateway/entities/alpha/prompt", "entity-prompt-out"),
    ("entityVoiceAudition()", "POST /api/gateway/entities/alpha/voice/tts", "entity-voice-out"),
    ("entityChatOpen()", "POST /api/gateway/entities/alpha/chat/open", "entity-chat-status"),
]


@pytest.mark.parametrize("answered", ["answered", "refused"])
@pytest.mark.parametrize("start,request_key,line", _LATE, ids=[c[0].split("(")[0] for c in _LATE])
def test_an_answer_that_arrives_after_another_entity_was_opened_changes_nothing_there(start: str, request_key: str, line: str, answered: str) -> None:
    how = f'answer("{request_key}", {{ ok: true, chat_id: "visit-of-alpha", run_id: "r", audio_artifact: "a" }})' if answered == "answered" \
        else f'refuse("{request_key}", "HTTP 500 for alpha")'
    in_alpha, in_beta = window(f"""
await open("alpha");
const act = {start}; await tick();
out.push({{ sent: requested.at(-1), line: $("{line}").textContent }});
await open("beta");
const mark = requested.length, shown = view(), buttons = ENTITY_MANAGE_ACTION_BUTTONS.concat(["entity-voice-audition"]).map((id) => $(id).disabled);
{how}; await act; await tick(); await tick();
out.push({{ asked_alpha: asked("alpha", mark), same: JSON.stringify(view()) === JSON.stringify(shown), line: $("{line}").textContent, alpha_left: alphaLeft(),
  buttons_same: JSON.stringify(ENTITY_MANAGE_ACTION_BUTTONS.concat(["entity-voice-audition"]).map((id) => $(id).disabled)) === JSON.stringify(buttons),
  chat: [state.chatId, state.chatEntity] }});
""")
    assert in_alpha["sent"] == request_key
    assert in_beta == {"asked_alpha": [], "same": True, "line": "", "alpha_left": False, "buttons_same": True, "chat": ["", ""]}, \
        "nothing painted, no control given back, no request caused in beta's window"


def test_the_same_actions_answered_in_their_own_window_still_say_what_happened() -> None:
    """The bindings drop only what arrives for ANOTHER window."""
    verify, not_saved, sample = window("""
await open("alpha");
const v = entityVerify(); await tick(); answer("alpha/verify", { ok: true }); await v;
out.push([$("entity-verify-out").textContent, $("entity-verify").disabled]);
const m = entityMindChanged("alpha", { provider: "p", model: "NEW" }); await tick(); refuse("PUT /api/gateway/entities/alpha/substrate", "HTTP 500"); await m;
const p = entityPromptSave(); await tick(); refuse("PUT /api/gateway/entities/alpha/prompt", "HTTP 500"); await p;
const vc = entityVoiceChanged("alpha", { provider: "v", model: "m", voice: "NEW" }); await tick(); refuse("PUT /api/gateway/entities/alpha/voice", "HTTP 500"); await vc;
out.push([$("entity-substrate-out").textContent, $("entity-prompt-out").textContent, $("entity-voice-out").textContent]);
const a = entityVoiceAudition(); await tick(); refuse("alpha/voice/tts", "HTTP 500"); await a;
out.push([$("entity-voice-out").textContent, $("entity-voice-audition").disabled]);
""")
    assert verify == ["Intact: nothing was altered.", False]
    assert not_saved == ["Not saved: HTTP 500", "Not saved: HTTP 500", "Not saved: HTTP 500"]
    assert sample == ["No sample: HTTP 500", False]


def test_every_function_of_the_window_that_awaits_is_tied_to_its_window() -> None:
    """A second net under the behaviour tests: a function added to the window that awaits must take the window's
    generation (as a parameter, or `const token = state.manageToken`), and every reload it triggers must be given
    it. The four that need neither are named, with why."""
    from test_gateway_console_offline import _slice_function

    source = _source()
    region = source[source.index("function entityCanConfigure") : source.index("const _RUN_TERMINAL")]
    names = re.findall(r"async\s+function\s+([A-Za-z_]+)\s*\(", region)
    assert len(names) == 28, names
    without = {
        "entityVoiceModelFor": "reads a provider's speech models and returns one: paints nothing, names no entity",
        "entityAwakeSwitch": "only calls setEntityState, which is tied",
        "entityToolsSave": "tied through what entityToolsCapture took when the box was ticked",
        "entityChatSend": "its own check: the visit it was sent in and the window's generation",
    }
    for name in names:
        body = _slice_function(source, name)
        tied = bool(re.search(r"function\s+" + name + r"\s*\([^)]*\btoken\b", body)) or "const token = state.manageToken;" in body
        assert tied or name in without, f"{name}() awaits and is not tied to its window"
        if tied:
            assert "manageStale(token)" in body, f"{name}() never asks whether its window is still the open one"
        for args in re.findall(r"(?:loadEntity[A-Za-z]+|refreshEntityLive)\(([^)]*)\)", body):
            assert re.search(r"\btoken\b", args), f"{name}() reloads without the window's generation: ({args})"
    capture = _slice_function(source, "entityToolsCapture")
    assert "token: state.manageToken" in capture and "const { name, token, policy, cleared, denyAll } = save;" in _slice_function(source, "entityToolsSave")


def test_ring_is_what_the_window_starts_with() -> None:
    (r,) = window("""
openEntityManage("alpha");
out.push($("entity-overview").html());
""")
    assert r == f"{RING}></span>Reading its card…"
