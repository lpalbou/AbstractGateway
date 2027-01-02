"""THE CITY'S WEATHER: the gateway-local half of the health model (v1.6).

Contract: docs/city-feed.md §health/§situation (design card 153500, both
countersigns in). This module owns what is NOT the projection's own state:

- the gateway facts the weather reads (`gather_gateway_facts`) — the SAME
  sources `/api/health` serves, never a parallel computation;
- the thresholded evaluation (`WeatherEvaluator`) — storm is any single
  HARD input or >= K distinct cloudy inputs, NEVER worst-of-children;
- the host's IANA timezone (`gateway_timezone`) — null when the platform
  hides it, never a guessed zone.

Per-RUNG health rows live on the projection (city_feed.CityProjection):
the orphan law and the activity clocks are its state, not this module's.

Every threshold arrives through `CityHealthConfig` — the `--city-health-*`
flag family with documented defaults. There is no environment variable.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

__all__ = [
    "CityHealthConfig",
    "WeatherEvaluator",
    "gather_gateway_facts",
    "gateway_timezone",
]


@dataclass(frozen=True)
class CityHealthConfig:
    """The `--city-health-*` flag family (defaults documented on the
    contract page; every one a flag, never an env var)."""

    pool_queue: int = 8          # Q: a pool queue deeper than this is starving…
    pool_starved_s: float = 60.0  # S: …when held for this long (storm, hard)
    run_window_s: float = 600.0  # W: the trailing window for run failures
    run_burst: int = 5           # B: failures >= B within W escalate to storm
    storm_cloudy_count: int = 3  # K: >= K distinct cloudy inputs = storm
    activity_fresh_s: float = 600.0  # A: a rung whose mail moved within A is `working`
    census_stale_fails: int = 3  # F: consecutive census failures before stale


def gather_gateway_facts() -> Dict[str, Any]:
    """The weather's gateway-local inputs, read from the SAME sources the
    `/api/health` door reads (verified shapes, 2027-01-02 rig).

    The IMPORTS are the seams and sit outside the try blocks: a renamed
    source raises out of the first worker pass — a boot refusal, never a
    weather input silently severed forever (the review's hedged-seam find).
    Only the CALLS carry door parity's runtime tolerance: a source that
    fails this pass contributes nothing, and the feed never goes down for a
    diagnostics read."""
    from . import model_host
    from .loop_watchdog import health_snapshot as watchdog_snapshot
    from .security.gateway_security import concurrency_snapshot
    from .service import gateway_runner_health_snapshot, rehydration_status
    from .work_pools import pool_stats

    facts: Dict[str, Any] = {}
    try:
        facts["pools"] = pool_stats()
    except Exception:  # noqa: BLE001 - door parity: diagnostics never break the pass
        pass
    try:
        slots = concurrency_snapshot()
        if slots is not None:
            facts["slots"] = slots
    except Exception:  # noqa: BLE001
        pass
    try:
        facts["model_host"] = model_host.health_snapshot()
    except Exception:  # noqa: BLE001
        pass
    try:
        facts["watchdog"] = watchdog_snapshot()
    except Exception:  # noqa: BLE001
        pass
    try:
        facts["runner"] = gateway_runner_health_snapshot()
    except Exception:  # noqa: BLE001
        pass
    try:
        facts["rehydration"] = rehydration_status()
    except Exception:  # noqa: BLE001
        pass
    return facts


class WeatherEvaluator:
    """Thresholded weather from named inputs. Stateful ONLY for hysteresis
    (when each pool's starvation began); every verdict is re-derivable from
    the inputs it names — the reasons lane IS the explanation.

    Severity model (the card's §3): a HARD input storms alone
    (`pools:starved`, `slots:exhausted`, `host:model_failed`,
    `host:watchdog_stalled`, `runs:failures` at burst); a cloudy input
    (`runs:failures`, `feed:census_stale`, `host:runner_degraded`,
    `host:model_restarting`, `rehydration:errors`) storms only in company
    (>= K distinct). One red room never storms the city — rung states are
    not inputs here at all."""

    def __init__(self, config: CityHealthConfig) -> None:
        self.config = config
        self._pool_starved_since: Dict[str, float] = {}

    def evaluate(
        self,
        facts: Dict[str, Any],
        *,
        run_failures: int = 0,
        census_stale: bool = False,
        census_detail: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        now = time.time() if now is None else float(now)
        cfg = self.config
        hard: List[Dict[str, Any]] = []
        cloudy: List[Dict[str, Any]] = []

        # pools:starved — sustained queue depth. pool_stats serves
        # {size, threads, queued}: a queue above Q means every worker is busy
        # (the executor only queues what no thread can take), and one held
        # above Q for S seconds means the pool cannot drain. A pass whose
        # pools fact is MISSING (the source raised) leaves the clocks
        # untouched on purpose: a sustained condition survives a blind pass
        # rather than resetting its own evidence.
        pools = facts.get("pools")
        if isinstance(pools, dict):
            for kind in sorted(pools):
                stat = pools.get(kind) or {}
                queued = int(stat.get("queued") or 0)
                if queued > cfg.pool_queue:
                    since = self._pool_starved_since.setdefault(kind, now)
                    if now - since >= cfg.pool_starved_s:
                        hard.append({
                            "code": "pools:starved",
                            "since": since,
                            "detail": f"{kind} pool queue {queued} > {cfg.pool_queue} for {int(now - since)}s",
                        })
                else:
                    self._pool_starved_since.pop(kind, None)

        # slots:exhausted — the 429/occupancy lane at cap.
        slots = facts.get("slots")
        if isinstance(slots, dict):
            used, cap = int(slots.get("used") or 0), int(slots.get("max") or 0)
            s_used, s_cap = int(slots.get("streams_used") or 0), int(slots.get("streams_max") or 0)
            if (cap > 0 and used >= cap) or (s_cap > 0 and s_used >= s_cap):
                hard.append({
                    "code": "slots:exhausted",
                    "detail": f"slots {used}/{cap}, streams {s_used}/{s_cap}",
                })

        # runs:failures — >=1 in the window is cloudy; a burst storms.
        failures = int(run_failures)
        if failures >= max(1, cfg.run_burst):
            hard.append({
                "code": "runs:failures",
                "detail": f"{failures} failed runs in {int(cfg.run_window_s)}s (burst >= {cfg.run_burst})",
            })
        elif failures >= 1:
            cloudy.append({
                "code": "runs:failures",
                "detail": f"{failures} failed run(s) in {int(cfg.run_window_s)}s",
            })

        # feed:census_stale — the hall read is failing; hall-derived rungs
        # are dropping to unknown in the same pass (the projection's half).
        if census_stale:
            cloudy.append({
                "code": "feed:census_stale",
                "detail": census_detail or "the hall census read is failing",
            })

        # host:* — one code per condition, severity per the card.
        host = facts.get("model_host")
        if isinstance(host, dict):
            if host.get("state") == "failed":
                hard.append({
                    "code": "host:model_failed",
                    "detail": "the model host stopped restarting",
                })
            restarts = int(host.get("restarts_in_window") or 0)
            cap = int(host.get("max_restarts") or 0)
            if cap > 0 and restarts >= cap:
                cloudy.append({
                    "code": "host:model_restarting",
                    "detail": f"{restarts} model-host restarts in the window (cap {cap})",
                })
        watchdog = facts.get("watchdog")
        if isinstance(watchdog, dict) and watchdog.get("enabled"):
            age = float(watchdog.get("last_tick_age_s") or 0.0)
            limit = float(watchdog.get("limit_s") or 0.0)
            if limit > 0 and age > limit:
                hard.append({
                    "code": "host:watchdog_stalled",
                    "detail": f"event loop tick {age:.0f}s old (limit {limit:.0f}s)",
                })
        runner = facts.get("runner")
        if isinstance(runner, dict) and runner.get("degraded"):
            cloudy.append({
                "code": "host:runner_degraded",
                "detail": "a runner is enabled but not ticking",
            })

        # rehydration:errors — failed warms are otherwise invisible.
        rehydration = facts.get("rehydration")
        if isinstance(rehydration, dict) and rehydration.get("errors"):
            errors = rehydration.get("errors") or []
            cloudy.append({
                "code": "rehydration:errors",
                "detail": f"{len(errors)} rehydration error(s)",
            })

        if hard:
            weather = "storm"
        elif len(cloudy) >= max(1, self.config.storm_cloudy_count):
            weather = "storm"
        elif cloudy:
            weather = "cloudy"
        else:
            weather = "clear"
        return {"weather": weather, "reasons": hard + cloudy, "evaluated_at": now}


def gateway_timezone() -> Optional[str]:
    """The gateway host's IANA zone — `null, never a guessed zone` (the
    card's §2 law; office renders null as the neutral day rig). Reads the
    platform's own setting: a TZ value that names a real zone, else the
    /etc/localtime symlink's zoneinfo path. Anything unverifiable is None."""
    candidates: List[str] = []
    tz = os.environ.get("TZ", "").strip().lstrip(":")
    if tz:
        candidates.append(tz)
    try:
        link = os.readlink("/etc/localtime")
        marker = "/zoneinfo/"
        if marker in link:
            candidates.append(link.split(marker, 1)[1])
    except OSError:
        pass
    for name in candidates:
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(name)
            return name
        except Exception:  # noqa: BLE001 - not a real zone: keep looking, never guess
            continue
    return None
