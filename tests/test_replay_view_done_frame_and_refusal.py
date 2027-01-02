"""The replay view's `done` frame carries the final cursor (`id:`), and the
view door's 404 is identifier-free (D2 and GW-RUNVIEW-404).

Both through the real app + auth middleware. The stream test opens the SSE
AFTER the run is terminal, so the stream is bounded: view frame, then `done`,
then the generator returns and the iteration ends on its own.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List

import pytest
from timing import patient  # noqa: E402 - tests/timing.py (a wait bound only a hang reaches)

from test_gateway_principal_isolation_matrix import _client, _create_user, _write_min_bundle


def _wait(pred, timeout: float = 30.0) -> None:
    end = time.time() + patient(timeout)
    while time.time() < end:
        if pred():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def _frames(lines: List[str]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    cur: Dict[str, str] = {}
    for line in lines:
        if not line:
            if cur:
                out.append(cur)
                cur = {}
            continue
        for field in ("id", "event", "data"):
            if line.startswith(f"{field}: "):
                cur[field] = line[len(field) + 2 :]
    if cur:
        out.append(cur)
    return out


def test_done_carries_the_final_cursor_and_the_404_names_no_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(tmp_path, monkeypatch)
    with client:
        alice = _create_user(client, "alice")
        _write_min_bundle(bundles_dir=tmp_path / "runtime" / "users" / "default" / "alice" / "flows")

        # The refusal first: no run, no echo of the wire id (byte-pinned).
        wire_id = "nonexistent-run-abc123"
        r = client.get(f"/api/gateway/runs/{wire_id}/view", headers=alice)
        assert r.status_code == 404
        assert r.json()["detail"] == "No such run is reachable from this account."
        assert wire_id not in r.text

        start = client.post(
            "/api/gateway/runs/start", headers=alice,
            json={"bundle_id": "iso-bundle", "flow_id": "root", "input_data": {}},
        )
        assert start.status_code == 200, start.text
        run_id = start.json()["run_id"]
        _wait(
            lambda: client.get(f"/api/gateway/runs/{run_id}", headers=alice).json().get("status")
            in {"completed", "failed"}
        )

        # The stream on a terminal, drained run: `view` then `done`, both
        # carrying the SAME cursor token, then the stream ends on its own.
        with client.stream(
            "GET", f"/api/gateway/runs/{run_id}/view/stream", headers=alice
        ) as resp:
            assert resp.status_code == 200
            lines = [ln for ln in resp.iter_lines()]
        frames = _frames(lines)
        events = [f for f in frames if "event" in f]
        assert [f["event"] for f in events] == ["view", "done"], events
        view, done = events
        assert "id" in done, "the done frame must carry the final cursor as id:"
        assert done["id"] == view["id"]
        assert '"status": "terminal"' in done["data"] or '"status":"terminal"' in done["data"]
