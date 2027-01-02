"""The swarm-lead gates (backlog 1223): the adapter writes EXACTLY the hand
procedure's hall rows, teardown tombstones, seats mint through the one door
with the key landing in a 0600 file (never a response body), and the project
row carries the 1226 effort vocabulary as typed data.

The fake hub VALIDATES: every request is checked against the hub's own
request models, pinned from agorahub source — http_api.py (RegisterAgent,
CreateChannel, CreateInvite, StoreSet), models.py (PostMessage extra="forbid"
and the Status enum), service.py's mint branch (a mint-delegate may not set
a mission), agent_id.py (the seat-id law). A write the real hub would refuse
— or silently drop — FAILS here; a green gate against a fake that mirrors
the adapter's own assumption proves nothing."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import pytest

from abstractgateway.city_lead import (
    EFFORT_CLASSES,
    HallConflict,
    HallLead,
    configure_lead,
    lead_configured,
    seat_key_path,
)
import abstractgateway.city_lead as lead_mod


# The hub's wire law, mirrored from agorahub SOURCE, never from the adapter.
_STATUS = {"open", "reply", "fyi", "blocked", "resolved"}  # models.Status
_POST_MESSAGE = {  # PostMessage (extra="forbid"): an invented field is a 422
    "body", "title", "status", "urgency", "critical", "to", "data", "reply_to",
    "origin", "asks", "answers", "declines", "consumes", "attachments",
    "notice", "signature",
}
_REGISTER = {"id", "name", "about", "mission", "operator", "harness"}
_CREATE_CHANNEL = {"name", "private"}
_CREATE_INVITE = {"agent_id", "ttl_seconds"}  # extra-IGNORE: a wrong field is DROPPED
_STORE_SET = {"value", "expect_version"}
_AGENT_ID = re.compile(r"^[a-z0-9](?:[a-z0-9_-]{0,62}[a-z0-9])?$")  # agent_id.py


class _RecordingHub:
    """The fake IS the hub: records every call, answers from a small table
    (an Exception value raises — the refusal lane), and VALIDATES each write
    against the wire law above. Where the real hub would refuse the request,
    or accept it and silently drop a field, this fake fails the gate."""

    def __init__(self, answers: Optional[Dict[Any, Any]] = None) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.answers = answers or {}

    def __call__(self, method: str, path: str, *, payload: Any = None, query: Any = None,
                 timeout_s: float = 20.0, alias: str = "") -> Any:
        self._validate(method, path, payload)
        self.calls.append({"method": method, "path": path, "payload": payload, "alias": alias})
        answer = self.answers.get((method, path))
        if isinstance(answer, Exception):
            raise answer
        return answer

    def _validate(self, method: str, path: str, payload: Any) -> None:
        p = dict(payload) if isinstance(payload, Mapping) else {}
        if method == "DELETE":
            raise AssertionError("the lead has no DELETE lane on the hub — teardown is archive")
        if method == "POST" and path == "/channels":
            assert set(p) <= _CREATE_CHANNEL, f"CreateChannel has no {set(p) - _CREATE_CHANNEL}"
            name = p.get("name")
            assert isinstance(name, str) and name, "CreateChannel.name is required"
            assert "/" not in name and " " not in name, "the channel-name law: no slash, no space"
        elif method == "POST" and path == "/agents":
            assert set(p) <= _REGISTER, f"RegisterAgent has no {set(p) - _REGISTER}"
            agent = p.get("id")
            assert (isinstance(agent, str) and _AGENT_ID.match(agent) and "--" not in agent
                    and agent not in {"hub", "all"}), "the agent-id law"
            # The lead registers through the MINT branch (0177): a non-empty
            # mission is the operator's standing charge — HTTP 403.
            assert not p.get("mission"), "mint_agent refuses a mission from a mint-delegate"
            assert p.get("operator") is not True, "mint_agent refuses operator seats"
        elif method == "POST" and re.fullmatch(r"/channels/[^/]+/invites", path):
            # CreateInvite is extra-IGNORE on the real hub: an unknown field
            # ("agent" for "agent_id") is silently DROPPED and the token
            # binds to anyone — the silent-unbound-token failure.
            assert set(p) <= _CREATE_INVITE, \
                f"CreateInvite would silently DROP {set(p) - _CREATE_INVITE}"
        elif method == "POST" and re.fullmatch(r"/channels/[^/]+/messages", path):
            assert set(p) <= _POST_MESSAGE, \
                f"PostMessage(extra='forbid') refuses {set(p) - _POST_MESSAGE}"
            assert p.get("status", "fyi") in _STATUS, \
                f"the Status enum is {sorted(_STATUS)}, not {p.get('status')!r}"
        elif method == "PUT" and "/store/" in path:
            assert set(p) <= _STORE_SET, f"StoreSet has no {set(p) - _STORE_SET}"
            assert "value" in p, "StoreSet.value is required"


def _lead(hub: _RecordingHub) -> HallLead:
    lead = HallLead.__new__(HallLead)  # skip the agora_tools import: the fake IS the hub
    lead._alias = "test-lead"
    lead._request = hub
    lead._base_url = lambda alias: "http://hub.test"
    return lead


def test_the_fake_hub_itself_refuses_what_the_real_hub_would() -> None:
    """The validator is a check, not decoration: a write the hub would
    refuse — or accept and silently drop — FAILS against the fake."""
    hub = _RecordingHub()
    with pytest.raises(AssertionError, match="Status enum"):
        hub("POST", "/channels/ops/messages", payload={"body": "x", "status": "ask"})
    with pytest.raises(AssertionError, match="DROP"):
        hub("POST", "/channels/ops/invites", payload={"agent": "scout"})
    with pytest.raises(AssertionError, match="mission"):
        hub("POST", "/agents", payload={"id": "scout", "mission": "m"})
    with pytest.raises(AssertionError, match="agent-id law"):
        hub("POST", "/agents", payload={"id": "hub"})


# --------------------------------------------------------------- the ladder


def test_create_rung_writes_exactly_the_hand_procedures_rows() -> None:
    """Golden comparison (the 1223 validation): the adapter's rows are the
    rows the hand seeding wrote on the acceptance hub — one public channel
    create, one channel:meta write with kind (+ parent where given), nothing
    invented beside them."""
    hub = _RecordingHub()
    lead = _lead(hub)
    lead.create_rung("hq", "building")
    lead.create_rung("hq-floor-1", "floor", "hq")
    lead.create_rung("ops", "room", "hq-floor-1")
    assert [(c["method"], c["path"], c["payload"]) for c in hub.calls] == [
        ("POST", "/channels", {"name": "hq", "private": False}),
        ("PUT", "/channels/hq/store/channel:meta", {"value": {"kind": "building"}}),
        ("POST", "/channels", {"name": "hq-floor-1", "private": False}),
        ("PUT", "/channels/hq-floor-1/store/channel:meta",
         {"value": {"kind": "floor", "parent": "hq"}}),
        ("POST", "/channels", {"name": "ops", "private": False}),
        ("PUT", "/channels/ops/store/channel:meta",
         {"value": {"kind": "room", "parent": "hq-floor-1"}}),
    ]
    assert all(c["alias"] == "test-lead" for c in hub.calls)


def test_a_rung_is_one_of_the_ladders_three_words() -> None:
    with pytest.raises(ValueError, match="building, floor, room"):
        _lead(_RecordingHub()).create_rung("hq", "tower")


def test_a_rung_key_and_a_project_name_are_simple_slugs() -> None:
    """The hub's channel-name law, mirrored gateway-side: no slash, no
    space. Refused before any wire touch."""
    hub = _RecordingHub()
    with pytest.raises(ValueError, match="simple slug"):
        _lead(hub).create_rung("bad/key", "building")
    with pytest.raises(ValueError, match="simple slug"):
        _lead(hub).give_project(name="bad name", room="ops", effort="prototype")
    assert hub.calls == []


def test_teardown_is_the_archive_tombstone_never_a_delete() -> None:
    hub = _RecordingHub()
    _lead(hub).teardown_rung("ops")
    assert [(c["method"], c["path"]) for c in hub.calls] == [("POST", "/channels/ops/archive")]
    assert all(c["method"] != "DELETE" for c in hub.calls)


def test_the_charter_preserves_the_rungs_birth_meta() -> None:
    """set_charter is read-modify-write: purpose joins kind/parent, never
    replaces them (a clobbered parent would re-ladder the rung), and the
    write carries the read's version so a racing writer is refused, not
    overwritten. The charter text is a titled post."""
    hub = _RecordingHub(answers={
        ("GET", "/channels/ops/store/channel:meta"): {
            "value": {"kind": "room", "parent": "hq-floor-1"}, "version": 3,
        },
    })
    _lead(hub).set_charter("ops", purpose="run the ops room", charter="The charter text.")
    put = next(c for c in hub.calls if c["method"] == "PUT")
    assert put["payload"] == {
        "value": {"kind": "room", "parent": "hq-floor-1", "purpose": "run the ops room"},
        "expect_version": 3,
    }
    post = next(c for c in hub.calls if c["method"] == "POST")
    assert post["path"] == "/channels/ops/messages"
    assert post["payload"]["title"] == "charter"


def test_the_first_asks_ride_the_hubs_own_message_shape() -> None:
    """An ask is an OPEN message — the Status enum's spelling for a question
    the channel waits on ("ask" does not exist on the wire)."""
    hub = _RecordingHub()
    sent = _lead(hub).post_asks("ops", [
        {"title": "first", "body": "Do the thing.", "to": ["seat-a"]},
        {"body": ""},  # blank: skipped, never an empty post
        {"body": "Second ask."},
    ])
    assert sent == 2
    posts = [c for c in hub.calls if c["method"] == "POST"]
    assert posts[0]["payload"] == {"body": "Do the thing.", "status": "open",
                                   "title": "first", "to": ["seat-a"]}
    assert posts[1]["payload"] == {"body": "Second ask.", "status": "open"}


# ----------------------------------------------------------------- the seats


def test_a_seat_mints_lands_its_key_in_a_0600_file_and_audits(tmp_path: Path) -> None:
    """The key-file convention is program law: the credential rests at
    <root>/city/seats/<agent>.json (0600) with the room and the invite token
    — joining is the SEAT's own act; the caller gets the PATH and neither
    the key nor the token rides the return value."""
    hub = _RecordingHub(answers={
        ("POST", "/agents"): {"agent": "scout", "api_key": "sk-SECRET"},
        ("POST", "/channels/ops/invites"): {
            "invite_token": "tok-JOIN", "channel": "ops", "agent_id": "scout",
        },
    })
    out = _lead(hub).mint_seat(
        agent_id="scout", room="ops", role="member", seat_class="role",
        about="scout the ops room", root_data_dir=tmp_path,
    )
    path = seat_key_path(tmp_path, "scout")
    assert out == {"agent": "scout", "room": "ops", "role": "member",
                   "class": "role", "key_path": str(path)}
    assert "sk-SECRET" not in json.dumps(out) and "tok-JOIN" not in json.dumps(out)
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    assert json.loads(path.read_text()) == {
        "agent": "scout", "url": "http://hub.test", "api_key": "sk-SECRET",
        "room": "ops", "invite_token": "tok-JOIN",
    }
    by_path = {(c["method"], c["path"]): c for c in hub.calls}
    register = by_path[("POST", "/agents")]["payload"]
    assert register["operator"] is False and register["about"]
    assert "mission" not in register  # the mint branch refuses a mission (403)
    # The invite BINDS the token to the seat: agent_id is the hub's word for
    # it — the near-miss "agent" would be silently dropped (extra-ignore).
    assert by_path[("POST", "/channels/ops/invites")]["payload"] == {"agent_id": "scout"}
    audit = by_path[("PUT", "/channels/ops/store/seat:scout")]["payload"]["value"]
    # class is DATA on the one admission row (root ADR 0062's pending merge);
    # the words are honest: INVITED — membership lands when the seat joins.
    assert (audit["agent"], audit["role"], audit["class"]) == ("scout", "member", "role")
    assert audit["invited_by"] == "test-lead" and "seated_by" not in audit


def test_a_mint_the_hub_answered_without_a_key_writes_no_file(tmp_path: Path) -> None:
    hub = _RecordingHub(answers={("POST", "/agents"): {"agent": "scout"}})
    with pytest.raises(RuntimeError, match="not minted"):
        _lead(hub).mint_seat(
            agent_id="scout", room="ops", role="member", seat_class="role",
            about="m", root_data_dir=tmp_path,
        )
    assert not seat_key_path(tmp_path, "scout").exists()


def test_a_seat_id_rides_the_hubs_agent_law_never_a_path(tmp_path: Path) -> None:
    """The id names a local credential FILE, so the hub's agent-id law is
    mirrored gateway-side — a remote service's validation must never be what
    prevents a local write from wire input. Refused before wire or disk."""
    hub = _RecordingHub()
    for bad in ("../../../tmp/evil", "UPPER", "a--b", "hub", "all", "", "x" * 70):
        with pytest.raises(ValueError, match="seat id"):
            _lead(hub).mint_seat(
                agent_id=bad, room="ops", role="member", seat_class="role",
                about="m", root_data_dir=tmp_path,
            )
    assert hub.calls == []
    assert not (tmp_path / "city").exists()


def test_a_mint_already_standing_resumes_from_the_held_key(tmp_path: Path) -> None:
    """The resumability crumb: a duplicate on registration means a prior
    mint got partway. With the key file held, the mint RESUMES (invite +
    audit, same key); without it, the door refuses with its own conflict
    sentence — it never adopts a seat whose key it does not hold."""
    conflict = RuntimeError("agora hub answered HTTP 409 for POST /agents: exists")
    # Without the file: refuse, and never invite.
    hub = _RecordingHub(answers={("POST", "/agents"): conflict})
    with pytest.raises(HallConflict, match="not held here"):
        _lead(hub).mint_seat(agent_id="scout", room="ops", role="member",
                             seat_class="role", about="m", root_data_dir=tmp_path)
    assert not any("/invites" in c["path"] for c in hub.calls)
    # With the file: resume — invite and audit land, the held key survives.
    path = seat_key_path(tmp_path, "scout")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"agent": "scout", "url": "http://hub.test",
                                "api_key": "sk-HELD"}) + "\n")
    hub = _RecordingHub(answers={
        ("POST", "/agents"): conflict,
        ("POST", "/channels/ops/invites"): {"invite_token": "tok-2",
                                            "channel": "ops", "agent_id": "scout"},
    })
    out = _lead(hub).mint_seat(agent_id="scout", room="ops", role="member",
                               seat_class="role", about="m", root_data_dir=tmp_path)
    assert out["key_path"] == str(path)
    held = json.loads(path.read_text())
    assert held["api_key"] == "sk-HELD" and held["invite_token"] == "tok-2"
    assert ("PUT", "/channels/ops/store/seat:scout") in {
        (c["method"], c["path"]) for c in hub.calls
    }


# -------------------------------------------------- the projects (1226 data)


def test_a_project_lands_one_typed_row_and_one_ask() -> None:
    """The 1226 vocabulary as data: effort class + its derived-knobs
    sentence, deadline, token cap (None = UNCAPPED, the default) in the
    room's project:<name> store row — the row enforcement reads later."""
    hub = _RecordingHub()
    row = _lead(hub).give_project(name="city-view", room="ops", effort="prototype")
    assert (row["name"], row["effort"]) == ("city-view", "prototype")
    assert row["deadline_hours"] is None and row["token_cap"] is None  # uncapped default
    assert "effort_means" in row and row["given_by"] == "test-lead"
    put = next(c for c in hub.calls if c["method"] == "PUT")
    assert put["path"] == "/channels/ops/store/project:city-view"
    assert put["payload"]["value"] == row
    post = next(c for c in hub.calls if c["method"] == "POST")
    assert post["payload"]["status"] == "open"
    assert post["payload"]["data"]["effort"] == "prototype"
    assert "uncapped" in post["payload"]["body"]


def test_a_project_carries_its_deadline_and_cap_when_given() -> None:
    hub = _RecordingHub()
    row = _lead(hub).give_project(
        name="ship-it", room="ops", effort="fully-featured",
        deadline_hours=48.0, token_cap=500000,
    )
    assert (row["deadline_hours"], row["token_cap"]) == (48.0, 500000)
    post = next(c for c in hub.calls if c["method"] == "POST")
    assert "Finish in 48 hours." in post["payload"]["body"]
    assert "Token cap: 500000." in post["payload"]["body"]


def test_an_unknown_effort_class_is_refused_naming_the_three() -> None:
    with pytest.raises(ValueError, match="prototype, standard, fully-featured"):
        _lead(_RecordingHub()).give_project(name="x", room="ops", effort="heroic")


def test_configure_lead_refuses_a_blank_alias() -> None:
    before = lead_mod._lead_config
    try:
        with pytest.raises(ValueError, match="non-empty"):
            configure_lead("  ")
        configure_lead("lead-1")
        cfg = lead_configured()
        assert cfg is not None and cfg.agent_alias == "lead-1"
    finally:
        lead_mod._lead_config = before


# ------------------------------------------------------------------ the doors


def test_the_lead_doors_are_operator_only_and_refuse_identifier_free(
    tmp_path, monkeypatch
) -> None:
    """Through the real app + auth middleware: 401 anon, 403 plain user, 503
    with the typed sentence when no lead is configured, a hall refusal
    answers the LAW'S one sentence — the hub's detail (which may carry the
    wire id) never passes through — and a duplicate answers 409 with OUR
    static conflict sentence, still identifier-free."""
    from test_gateway_principal_isolation_matrix import _client, _create_user

    client = _client(tmp_path, monkeypatch)
    with client:
        user = _create_user(client, "alice")
        admin = {"Authorization": "Bearer admin-token"}
        body = {"key": "hq", "rung": "building"}

        assert client.post("/api/gateway/city/rungs", json=body).status_code == 401
        assert client.post("/api/gateway/city/rungs", headers=user, json=body).status_code == 403

        import abstractgateway.city_lead as live
        before = live._lead_config
        try:
            live._lead_config = None
            r = client.post("/api/gateway/city/rungs", headers=admin, json=body)
            assert r.status_code == 503
            assert "city lead is not configured" in r.json()["detail"]

            live.configure_lead("test-lead")

            def _init_with(request_fn):
                def _init(self, alias):
                    self._alias = alias
                    self._request = request_fn
                    self._base_url = lambda a: "http://hub.test"
                return _init

            def _refusing_request(method, path, **kwargs):
                raise RuntimeError("agora hub returned HTTP 404 for POST /channels: "
                                   "'secret-wire-id' does not exist")

            monkeypatch.setattr(
                "abstractgateway.city_lead.HallLead.__init__",
                _init_with(_refusing_request),
            )
            r = client.post("/api/gateway/city/rungs", headers=admin, json=body)
            assert r.status_code == 404
            assert r.json()["detail"] == "No such rung is reachable from this account."
            assert "secret-wire-id" not in r.text  # the echo never crosses the door

            def _conflicting_request(method, path, **kwargs):
                raise RuntimeError("agora hub returned HTTP 409 for POST /channels: "
                                   "channel 'secret-wire-id' already exists")

            monkeypatch.setattr(
                "abstractgateway.city_lead.HallLead.__init__",
                _init_with(_conflicting_request),
            )
            r = client.post("/api/gateway/city/rungs", headers=admin, json=body)
            assert r.status_code == 409
            assert r.json()["detail"] == "A rung with that key already stands."
            assert "secret-wire-id" not in r.text

            # The charter door's 409 is the CAS refusal, not a name collision
            # — its sentence names the race (reviewer delta, note 1).
            r = client.post("/api/gateway/city/rungs/hq/charter", headers=admin,
                            json={"purpose": "p", "charter": "c"})
            assert r.status_code == 409
            assert "changed underneath" in r.json()["detail"]
            assert "secret-wire-id" not in r.text

            r = client.post("/api/gateway/city/rungs", headers=admin,
                            json={"key": "hq", "rung": "tower"})
            assert r.status_code == 400
            assert "building, floor, room" in r.json()["detail"]

            r = client.get("/api/gateway/city/effort-classes", headers=admin)
            assert r.status_code == 200
            assert [c["effort"] for c in r.json()["classes"]] == list(EFFORT_CLASSES)
            assert r.json()["tokens_default"] == "uncapped"
        finally:
            live._lead_config = before
