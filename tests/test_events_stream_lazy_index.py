"""The event stream reads its inbox's receipts through the inbox, and notices another process's
append, now that AbstractRuntime's JSON-file inbox writes `index.json` only every few dozen
appends (the event files are the durable record of an append)."""

from __future__ import annotations

from pathlib import Path

from abstractgateway.events_stream import UserEventStream


def test_recent_receipts_are_found_without_index_json(tmp_path: Path) -> None:
    stream = UserEventStream(tmp_path, "default", "alice")
    for i in range(5):  # fewer than a flush: index.json does not have them
        stream.append("attention.seen", event_id=f"notification.sent:x:{i}", data={"automation_id": "a", "seq": i})
    ids = stream.index_event_ids()
    assert {f"notification.sent:x:{i}" for i in range(5)} <= set(ids)
    assert [e["id"] for e in stream.events_by_ids(["notification.sent:x:3"])] == ["notification.sent:x:3"]


def test_another_process_append_moves_the_change_token(tmp_path: Path) -> None:
    reader = UserEventStream(tmp_path, "default", "bob")
    reader.append("attention.seen", event_id="first", data={"automation_id": "a", "seq": 1})
    token = reader.change_token()
    other = UserEventStream(tmp_path, "default", "bob")  # another process's object on the same folder
    other.append("attention.seen", event_id="second", data={"automation_id": "a", "seq": 2})
    assert reader.change_token() != token
    assert reader.head() == 2
