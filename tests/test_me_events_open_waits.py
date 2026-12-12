"""`GET /me/waits`: the waits on a person open at `head`, in one read (2026-12-12: the web app
replayed the whole retained history, ten pages of 1,000 events, on every load, only to learn
which questions and approvals were still open).

The answer is the runner's own record (`open_waits` in the stream state, saved after each wait
event under its lock, stamped with `open_waits_head`) plus the events after that stamp: the same
as folding the history to `head`, which these tests check against a full fold. The runner saves
the stamp again once more than `OPEN_WAITS_RESTAMP_AFTER` events are past it, so the fold is
bounded; a wait stored by an older gateway gets its `since` from its raise event at the next start."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest

from abstractgateway.events_stream import UserEventStream, _fold_wait_event, record_wait_raised, record_wait_raised_event, record_wait_seen, waits_at_head


def _item(run: str, step: str = "s1", kind: str = "question") -> Dict[str, Any]:
    return {"run_id": run, "wait_key": f"ask:{run}", "step_id": step, "kind": kind, "wait_kind": "ask_user", "record_key": f"k:{run}:{step}"}


def _full_fold(stream: UserEventStream) -> List[str]:
    open_waits: Dict[str, Any] = {}
    for ev in stream.read(after=0, limit=100_000):
        _fold_wait_event(open_waits, ev)
    return sorted(open_waits)


def _save_state(stream: UserEventStream, open_runs: Dict[str, Dict[str, Any]], *, stamp: bool = True) -> None:
    state = stream.state()
    state["open_waits"] = {r: {**i, "session_id": f"sess-{r}", "since": "2026-12-12T00:00:00Z"} for r, i in open_runs.items()}
    if stamp:
        state["open_waits_head"] = stream.head()
    stream.set_state(state)


def test_the_state_plus_the_events_after_it_equals_the_whole_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stream = UserEventStream(tmp_path, "default", "alice")
    a, b, c = _item("a"), _item("b"), _item("c")
    record_wait_raised(stream, a, session_id="sa")
    record_wait_raised(stream, b, session_id="sb")
    stream.append("run.started", event_id="run.started:x", data={"run_id": "x"})
    record_wait_seen(stream, a, outcome="answered")
    _save_state(stream, {"b": b})  # the runner's record, after its last wait event
    # After the stamp (another runner pass not saved yet): c raised, b answered and asked again.
    record_wait_raised(stream, c, session_id="sc")
    record_wait_seen(stream, b, outcome="answered")
    b2 = _item("b", step="s2")
    record_wait_raised(stream, b2, session_id="sb")
    reads: List[int] = []
    real = stream.read
    monkeypatch.setattr(stream, "read", lambda **kw: (reads.append(kw.get("after")), real(**kw))[1])
    snap = waits_at_head(stream)
    assert reads == [4]  # only the events after the stamp (4), never the history
    assert snap["head"] == stream.head()
    assert sorted(w["run_id"] for w in snap["waits"]) == _full_fold(stream) == ["b", "c"]
    assert {w["run_id"]: w["step_id"] for w in snap["waits"]} == {"b": "s2", "c": "s1"}
    assert all(w["prompt_ref"] == f"/api/gateway/runs/{w['run_id']}" and w["since"] for w in snap["waits"])


def test_an_unstamped_state_is_folded_from_the_start_once(tmp_path: Path) -> None:
    stream = UserEventStream(tmp_path, "default", "bob")
    a = _item("a")
    record_wait_raised(stream, a, session_id="sa")
    _save_state(stream, {}, stamp=False)  # a runner of the previous release: no stamp (and a stale set)
    assert [w["run_id"] for w in waits_at_head(stream)["waits"]] == ["a"]
    assert waits_at_head(UserEventStream(tmp_path / "empty", "default", "carol")) == {"head": 0, "waits": []}


def test_the_route(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from automations_fixtures import HEADERS, gateway_env

    gateway_env(monkeypatch, tmp_path)
    from abstractgateway.app import app
    from abstractgateway.events_stream import stream_for
    from abstractgateway.service import get_gateway_service

    with TestClient(app) as client:
        stream = stream_for(get_gateway_service().config.data_dir, "default", "admin")
        event, _created = record_wait_raised_event(stream, _item("r1"), session_id="s1")
        r = client.get("/api/gateway/me/waits", headers=HEADERS)
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"head", "waits"} and body["head"] == stream.head()
        (w,) = body["waits"]
        assert w["run_id"] == "r1" and w["session_id"] == "s1" and w["since"] == event["time"]
        # `me/events` has no `state` mode any more: the parameter is ignored, the head-only answer stays.
        assert "open_waits" not in client.get("/api/gateway/me/events", headers=HEADERS, params={"limit": 0, "state": "open_waits"}).json()


def test_the_runner_stamps_its_record_and_the_state_follows_a_real_wait(tmp_path: Path) -> None:
    """Through the runner that raises and closes waits: after each step the state answer equals
    the full fold, the runner's record is stamped with the head it includes, and the stamped
    state is read without reading the history."""
    from test_events_stream_waits import _make

    runtime, wf, runner, stream, _rs, _l = _make(tmp_path)
    rid = runtime.start(workflow=wf, actor_id="gateway", session_id="s1")
    runner._tick_run(rid)
    runner._drain_user_stream()
    state = stream.state()
    assert 0 < state["open_waits_head"] <= stream.head() and rid in state["open_waits"] and state["open_waits"][rid]["since"]
    snap = waits_at_head(stream)
    assert [w["run_id"] for w in snap["waits"]] == _full_fold(stream) == [rid]
    assert snap["waits"][0]["session_id"] == "s1" and snap["waits"][0]["kind"] == "question"
    raised = snap["waits"][0]
    runtime.resume(workflow=wf, run_id=rid, wait_key=raised["wait_key"], payload={"response": "yes"}, max_steps=0)
    runner._tick_run(rid)
    assert waits_at_head(stream)["waits"] == [] and _full_fold(stream) == []
    assert 0 < stream.state()["open_waits_head"] <= stream.head()


def test_a_wait_saved_between_the_two_reads_on_a_pruned_stream(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reviewer finding 6: the state is read before the head. A wait the runner raises and saves
    just before the state read is in the state; the older waits stay, even though their events
    were pruned (reading the head first sent this case to a fold of the pruned history: empty)."""
    stream = UserEventStream(tmp_path, "default", "dora")
    a = _item("a")
    record_wait_raised(stream, a, session_id="sa")
    _save_state(stream, {"a": a})
    for i in range(6):
        stream.append("run.started", event_id=f"run.started:{i}", data={"run_id": f"x{i}"})
    stream.inbox.prune(retention={"keep_events": 2})  # a's raised event is gone
    real_state = stream.state
    c = _item("c")

    def state_after_a_concurrent_raise():
        monkeypatch.setattr(stream, "state", real_state)
        record_wait_raised(stream, c, session_id="sc")
        _save_state(stream, {"a": a, "c": c})
        return real_state()

    monkeypatch.setattr(stream, "state", state_after_a_concurrent_raise)
    assert sorted(w["run_id"] for w in waits_at_head(stream)["waits"]) == ["a", "c"]


def test_the_runner_restamps_past_the_bound_so_the_fold_stays_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Thousands of events and no wait change (a day of occurrences without a question): the
    runner's pass saves the stamp again once more than OPEN_WAITS_RESTAMP_AFTER events are past
    it, and `me/waits` then reads only the events after it (was: every event since the last wait
    change, 607 ms for 10,000)."""
    from test_events_stream_waits import _make

    from abstractgateway.runner import OPEN_WAITS_RESTAMP_AFTER

    runtime, wf, runner, stream, _rs, _l = _make(tmp_path)
    runner._user_stream_rebuilt = False  # a real start: the boot repair loads the stored waits
    rid = runtime.start(workflow=wf, actor_id="gateway", session_id="s1")
    runner._tick_run(rid)
    runner._drain_user_stream()
    stamp = stream.state()["open_waits_head"]
    for i in range(OPEN_WAITS_RESTAMP_AFTER):
        stream.append("run.started", event_id=f"run.started:a{i}", data={"run_id": f"a{i}"})
    runner._drain_user_stream()
    assert stream.state()["open_waits_head"] == stamp  # within the bound: nothing written
    stream.append("run.started", event_id="run.started:over", data={"run_id": "over"})
    runner._drain_user_stream()
    assert stream.state()["open_waits_head"] == stream.head()
    reads: List[int] = []
    real = stream.read
    monkeypatch.setattr(stream, "read", lambda **kw: (reads.append(kw.get("after")), real(**kw))[1])
    snap = waits_at_head(stream)
    assert reads == [] and [w["run_id"] for w in snap["waits"]] == _full_fold(stream) == [rid]


def test_a_wait_stored_by_an_older_gateway_gets_its_since_at_the_next_start(tmp_path: Path) -> None:
    """0.29.0 stored the open waits without `since`. A start fills it from the wait's raise event
    while the stream still holds it; past retention it stays null (documented)."""
    from test_events_stream_waits import _make

    from abstractgateway.runner import GatewayRunner

    runtime, wf, runner, stream, _rs, _l = _make(tmp_path)
    rid = runtime.start(workflow=wf, actor_id="gateway", session_id="s1")
    runner._tick_run(rid)
    runner._drain_user_stream()
    raised = [e for e in stream.read(after=0, limit=100) if e["type"] == "attention.raised"]
    assert len(raised) == 1
    state = stream.state()
    state["open_waits"][rid].pop("since")  # as 0.29.0 wrote it
    state.pop("open_waits_head")
    stream.set_state(state)
    runner2 = GatewayRunner(base_dir=tmp_path, host=runner._host, enable=False)
    runner2.attach_user_stream(stream)
    runner2._drain_user_stream()  # the start's repair
    assert stream.state()["open_waits"][rid]["since"] == raised[0]["time"]
    (w,) = waits_at_head(stream)["waits"]
    assert w["run_id"] == rid and w["since"] == raised[0]["time"]


def test_a_new_stream_is_stamped_and_the_stamp_follows_without_any_wait(tmp_path: Path) -> None:
    """A new installation or account: the stream is empty at the runner's first start and no
    question is ever raised. The start stamps it, and the stamp follows the head within the bound
    (was: never stamped, `me/waits` folded from sequence 0 for the process's lifetime)."""
    from test_events_stream_waits import _make

    from abstractgateway.runner import OPEN_WAITS_RESTAMP_AFTER

    _runtime, _wf, runner, stream, _rs, _l = _make(tmp_path)
    runner._user_stream_rebuilt = False  # a real start
    assert stream.head() == 0
    runner._drain_user_stream()
    assert stream.state()["open_waits_head"] == 0
    for n in range(3):
        for i in range(400):
            stream.append("run.started", event_id=f"run.started:{n}:{i}", data={"run_id": f"r{n}-{i}"})
        runner._drain_user_stream()
        assert stream.head() - stream.state()["open_waits_head"] <= OPEN_WAITS_RESTAMP_AFTER


def test_no_restamp_before_the_stored_waits_are_loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A runner whose boot repair failed has not loaded the stored waits: however far the head
    moves, it never saves its (empty) set over them."""
    from test_events_stream_waits import _make

    from abstractgateway import events_stream as E
    from abstractgateway.runner import OPEN_WAITS_RESTAMP_AFTER

    _runtime, _wf, runner, stream, _rs, _l = _make(tmp_path)
    a = _item("a")
    record_wait_raised(stream, a, session_id="sa")
    _save_state(stream, {"a": a})
    stored = stream.state()
    for i in range(OPEN_WAITS_RESTAMP_AFTER + 10):
        stream.append("run.started", event_id=f"run.started:{i}", data={"run_id": f"x{i}"})
    monkeypatch.setattr(E, "rebuild_run_pointers", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boot repair failed")))
    runner._user_stream_rebuilt = False
    runner._drain_user_stream()
    runner._drain_user_stream()
    assert stream.state() == stored
