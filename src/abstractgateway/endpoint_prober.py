"""The endpoint prober: a run parked because its model endpoint did not answer resumes when it answers again.

AbstractRuntime parks a model call whose endpoint is unreachable (off, asleep, a network gone) on a durable event wait
keyed `endpoint_unreachable:<base_url>` (the provider's name when it has no URL), shared by every run parked on that
endpoint, and leaves it to "the gateway's endpoint prober" to resume them (`effect_handlers._endpoint_unreachable_wait`).
Until this module, nothing did: such a run stayed parked until a person resumed it by hand.

One prober per plane runner (its own daemon thread, started and stopped with the runner):

- Every `SCAN_INTERVAL_S` it lists the plane's runs waiting on an event whose key starts `endpoint_unreachable:`.
- For each endpoint with an address (`http(s)://host[:port]...`) it opens ONE TCP connection to that host and port
  (`CONNECT_TIMEOUT_S`) and closes it: nothing is sent, so no request, header, key or token reaches the endpoint. It is
  the same host and port the parked call itself was connecting to; the prober reaches nothing the run did not.
- Bounded and backing off: at most `MAX_ENDPOINTS` endpoints per pass, one connection at a time; an endpoint that
  still does not answer is tried again after 5 s, 10 s, 20 s ... up to `MAX_BACKOFF_S` (5 minutes).
- When it answers, every run parked on that key is resumed through the plane's command store, the lane every answer
  takes (`resume` with an empty payload: the runtime re-plans the node and re-issues the call); the command id is
  derived from the run, the key and the park's attempt, so a park is resumed once. If the endpoint is still down, the
  call fails again and parks again with the next attempt.
- An endpoint named by a provider only (no address) cannot be probed: it is listed with `probed: false` and stays
  parked until resumed by hand.

`state()` serves what the prober knows per endpoint, for `GatewayPlane.model_services()`.
"""

from __future__ import annotations

import hashlib
import logging
import socket
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

WAIT_PREFIX = "endpoint_unreachable:"
SCAN_INTERVAL_S = 5.0
CONNECT_TIMEOUT_S = 3.0
FIRST_BACKOFF_S = 5.0
MAX_BACKOFF_S = 300.0
MAX_ENDPOINTS = 32
ACTOR = "system:endpoint-prober"


def probe_address(target: str) -> Optional[Tuple[str, int]]:
    """(host, port) of an endpoint key's target when it is an http(s) URL with a host, else None."""
    try:
        parts = urlsplit(str(target or "").strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return parts.hostname, int(port or (443 if parts.scheme == "https" else 80))


def tcp_answers(host: str, port: int, *, timeout_s: float = CONNECT_TIMEOUT_S) -> Tuple[bool, str]:
    """Open one TCP connection and close it; nothing is sent. (answered, why not)."""
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, ""
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


class EndpointProber:
    """Probes the endpoints a plane's runs are parked on and resumes them when they answer (module doc)."""

    def __init__(
        self,
        *,
        run_store: Callable[[], Any],
        command_store: Any,
        nudge: Callable[[Optional[str]], None],
        probe: Callable[[str, int], Tuple[bool, str]] = tcp_answers,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._runs = run_store
        self._commands = command_store
        self._nudge = nudge
        self._probe = probe
        self._clock = clock
        self._lock = threading.Lock()
        self._endpoints: Dict[str, Dict[str, Any]] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # -- the parked runs ----------------------------------------------------------------------------------------

    def parked(self) -> Dict[str, List[Any]]:
        """{wait_key: [runs]} of the runs waiting on an endpoint key."""
        from abstractruntime.core.models import RunStatus, WaitReason

        out: Dict[str, List[Any]] = {}
        for run in self._runs().list_runs(status=RunStatus.WAITING, wait_reason=WaitReason.EVENT, limit=10_000) or []:
            key = str(getattr(getattr(run, "waiting", None), "wait_key", "") or "")
            if key.startswith(WAIT_PREFIX):
                out.setdefault(key, []).append(run)
        return out

    # -- one pass -------------------------------------------------------------------------------------------------

    def scan_once(self) -> Dict[str, Any]:
        """One pass (module doc). Returns {probed: [...keys], answered: [...keys], resumed: n}."""
        now = self._clock()
        parked = self.parked()
        probed: List[str] = []
        answered: List[str] = []
        resumed = 0
        with self._lock:
            for key in list(self._endpoints):
                if key not in parked:
                    del self._endpoints[key]  # nobody waits on it any more
            for key, runs in parked.items():
                details = _details(runs[0])
                ep = self._endpoints.setdefault(key, {
                    "wait_key": key, "target": key[len(WAIT_PREFIX):], "provider": details.get("provider"),
                    "base_url": details.get("base_url"), "failures": 0, "next_probe_at": now, "checked_at": None,
                    "answered": None, "last_error": None,
                })
                ep["probed"] = probe_address(ep["target"]) is not None
        due = sorted((ep["next_probe_at"], key) for key, ep in self._endpoints.items() if ep["probed"] and ep["next_probe_at"] <= now)
        for _at, key in due[:MAX_ENDPOINTS]:
            host, port = probe_address(key[len(WAIT_PREFIX):]) or ("", 0)
            ok, why = self._probe(host, port)
            probed.append(key)
            with self._lock:
                ep = self._endpoints.get(key)
                if ep is None:
                    continue
                ep["checked_at"] = self._clock()
                ep["answered"] = ok
                if ok:
                    ep["failures"] = 0
                    ep["last_error"] = None
                    ep["next_probe_at"] = self._clock() + FIRST_BACKOFF_S
                else:
                    ep["failures"] += 1
                    ep["last_error"] = why
                    ep["next_probe_at"] = self._clock() + min(MAX_BACKOFF_S, FIRST_BACKOFF_S * (2 ** (ep["failures"] - 1)))
            if ok:
                answered.append(key)
                resumed += self._resume(key, parked.get(key) or [])
        return {"probed": probed, "answered": answered, "resumed": resumed}

    def _resume(self, key: str, runs: List[Any]) -> int:
        from abstractruntime.storage.commands import CommandRecord

        count = 0
        for run in runs:
            attempt = _details(run).get("attempt")
            digest = hashlib.sha256(f"{run.run_id}|{key}|{attempt}".encode()).hexdigest()[:24]
            record = CommandRecord(
                command_id=f"endpoint-up:{digest}",
                run_id=str(run.run_id),
                type="resume",
                payload={"wait_key": key, "payload": {}},
                ts=datetime.now(timezone.utc).isoformat(),
                client_id=ACTOR,
                seq=0,
            )
            try:
                res = self._commands.append(record)
            except Exception:  # noqa: BLE001 - the run stays parked; the next pass tries again
                logger.warning("endpoint prober: could not resume run %s on %s", run.run_id, key, exc_info=True)
                continue
            if getattr(res, "accepted", True):
                count += 1
                logger.info("endpoint prober: %s answers again; run %s resumed", key[len(WAIT_PREFIX):], run.run_id)
        if count:
            try:
                self._nudge(None)
            except Exception:  # noqa: BLE001
                pass
        return count

    # -- what it knows -----------------------------------------------------------------------------------------

    def state(self) -> Dict[str, Dict[str, Any]]:
        """{wait_key: {target, provider, base_url, probed, checked_at, answered, last_error, failures, next_probe_at}}
        (times as ISO text) for the endpoints runs are parked on now."""
        with self._lock:
            out = {}
            for key, ep in self._endpoints.items():
                row = dict(ep)
                for t in ("checked_at", "next_probe_at"):
                    row[t] = _iso(row[t]) if isinstance(row.get(t), (int, float)) else None
                if not row.get("probed"):
                    row["next_probe_at"] = None
                out[key] = row
            return out

    # -- the thread ----------------------------------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="abstractgateway-endpoint-prober", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan_once()
            except Exception:  # noqa: BLE001 - a broken pass never ends the prober
                logger.warning("endpoint prober: pass failed", exc_info=True)
            self._stop.wait(SCAN_INTERVAL_S)


def _details(run: Any) -> Dict[str, Any]:
    d = getattr(getattr(run, "waiting", None), "details", None)
    return dict(d) if isinstance(d, dict) else {}


__all__ = ["EndpointProber", "WAIT_PREFIX", "probe_address", "tcp_answers"]
