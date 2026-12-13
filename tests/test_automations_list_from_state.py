"""`GET /automations` reads each card from the controller's own state (2026-12-12: after a
restart, 120 cards opened 120 controller ledgers and 120 occurrence runs, 3.9 to 4.7 s).

Real automations on the live runner (echo target, notifications): the list answered from each
controller's `pending_occurrence` / `last_outcome` and `occurrence_excerpt` equals, card for card,
the list answered from the ledgers and runs (the path an automation last changed by an older
runtime takes), except `last_occurrence.notify`, which is `{title}` (never the body) on both, and
the state path reads no ledger and loads no occurrence run."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from automations_fixtures import ECHO_FLOW_ID, HEADERS, gateway_env, wait_until, write_echo_bundle


@pytest.fixture()
def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gateway_env(monkeypatch, tmp_path, runner=True)
    ref = write_echo_bundle(tmp_path / "bundles")
    from abstractgateway.app import app
    from abstractgateway.routes import automations as R

    R._LIST_MEMO.clear()
    with TestClient(app) as c:
        c.bundle_ref = ref  # type: ignore[attr-defined]
        yield c
    R._LIST_MEMO.clear()


def _run(c: TestClient, aid: str, cid: str, index: int) -> None:
    r = c.post(f"/api/gateway/automations/{aid}/commands", headers=HEADERS, json={"command_id": cid, "type": "automation.run_now", "payload": {}})
    assert r.status_code == 200, r.text
    assert r.json().get("accepted") is True, r.json()

    def done():
        rows = c.get(f"/api/gateway/automations/{aid}/occurrences", headers=HEADERS).json()["items"]
        return any(o["index"] == index and o["status"] in ("completed", "failed") for o in rows)

    wait_until(done, timeout_s=30)


def _list(c: TestClient) -> dict:
    from abstractgateway.routes import automations as R

    R._LIST_MEMO.clear()
    with R._UNSEEN_LOCK:
        R._UNSEEN_ITEMS.clear()
    body = c.get("/api/gateway/automations?limit=200", headers=HEADERS).json()
    for it in body["items"]:
        for k in ("schedule_text", "next_run_local"):
            it.pop(k, None)
    return body


def test_the_list_from_the_state_equals_the_list_from_the_ledgers(live: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.routes import automations as R
    from abstractgateway.service import get_gateway_service
    from abstractruntime.storage.json_files import JsonFileRunStore

    ids = []
    for k in range(2):
        body = {"request_id": f"r{k}", "title": f"Echo {k}", "context": {"mode": "independent"},
                "target": {"bundle_ref": live.bundle_ref, "flow_id": ECHO_FLOW_ID, "input_data": {"prompt": f"p{k}", "notify": True}},
                "trigger": {"source_id": "manual", "source_version": 1, "config": {}}}
        r = live.post("/api/gateway/automations", headers=HEADERS, json=body)
        assert r.status_code == 200, r.text
        ids.append(r.json()["automation_id"])
    for i in range(1, 4):
        for aid in ids:
            _run(live, aid, f"c{i}-{aid}", i)  # command ids are global
    rs = get_gateway_service().host.run_store
    state0 = rs.load(ids[0]).vars["_runtime"]["automation"]
    assert state0["last_outcome"]["index"] == 3 and "fired_at" in state0["last_outcome"]
    assert state0["occurrence_excerpt"]["run_id"] == state0["last_outcome"]["run_id"]

    # The state path: no ledger tail, no occurrence run loaded.
    import abstractruntime.automations.service as S

    calls = {"latest": 0, "loads": []}
    real_latest, real_load = S.latest_occurrence, JsonFileRunStore.load
    monkeypatch.setattr(S, "latest_occurrence", lambda *a, **kw: (calls.__setitem__("latest", calls["latest"] + 1), real_latest(*a, **kw))[1])
    monkeypatch.setattr(JsonFileRunStore, "load", lambda self, rid: (calls["loads"].append(rid), real_load(self, rid))[1])
    from_state = _list(live)
    occurrence_runs = {it["last_occurrence"]["run_id"] for it in from_state["items"]}
    assert calls["latest"] == 0 and not (occurrence_runs & set(calls["loads"]))
    assert all(it["last_occurrence"]["excerpt"] for it in from_state["items"])
    # `notify: true`: the card says it notified, with the title; the body (the whole answer) is
    # the occurrence page's and the attention items', never the card's.
    for it in from_state["items"]:
        assert set(it["last_occurrence"]["notify"]) == {"title"} and it["last_occurrence"]["notify"]["title"]

    # An excerpt kept for another run (the previous occurrence's, a crash before the save) is never
    # served for this card: the card reads its own run.
    victim = rs.load(ids[1])
    want = {it["automation_id"]: it for it in from_state["items"]}[ids[1]]["last_occurrence"]["excerpt"]
    victim.vars["_runtime"]["automation"]["occurrence_excerpt"] = {"run_id": "another-run", "excerpt": "stale words", "context_used_tokens": 7}
    rs.save(victim)
    other = {it["automation_id"]: it for it in _list(live)["items"]}[ids[1]]
    assert other["last_occurrence"]["excerpt"] == want != "stale words" and other["context_used_tokens"] != 7

    # A deleted occurrence run: its words are not served any more (the excerpt is kept for that run
    # id only while the run exists), as the ledger path never served them.
    # Another automation than the one above (`ids[1]`), so each guard is tested on its own.
    first = {it["automation_id"]: it for it in from_state["items"]}[ids[0]]
    assert first["last_occurrence"]["excerpt"]
    rs.delete(first["last_occurrence"]["run_id"])
    from_state = _list(live)
    assert {it["automation_id"]: it for it in from_state["items"]}[first["automation_id"]]["last_occurrence"]["excerpt"] == ""

    # The same automations as a 0.25.0 runtime leaves them (last_outcome without the card's facts,
    # no excerpt): the one fallback reads the ledger and the runs, and answers the same.
    for aid in ids:
        run = rs.load(aid)
        st = run.vars["_runtime"]["automation"]
        st["last_outcome"] = {k: st["last_outcome"][k] for k in ("run_id", "index", "status", "attempts", "finished_at")}
        st.pop("occurrence_excerpt", None)
        rs.save(run)
    from_ledgers = _list(live)
    assert calls["latest"] == len(ids)
    assert from_ledgers == from_state

