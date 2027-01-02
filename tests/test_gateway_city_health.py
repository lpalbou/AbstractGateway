"""The city weather's gates (contract v1.6, design card 153500): thresholded
verdicts from named inputs, hysteresis exactly where the card says
`sustained`, storm never worst-of-children, and a timezone that is null
before it is ever a guess."""

from __future__ import annotations

from abstractgateway.city_health import CityHealthConfig, WeatherEvaluator


def test_an_empty_sky_is_clear_and_carries_its_stamp() -> None:
    out = WeatherEvaluator(CityHealthConfig()).evaluate({}, now=1000.0)
    assert out == {"weather": "clear", "reasons": [], "evaluated_at": 1000.0}


def test_pool_starvation_storms_only_when_sustained() -> None:
    """The card's S: a deep queue is weather only once it has been deep for
    S seconds — and a drained queue resets the clock, so a later blip starts
    its own count."""
    ev = WeatherEvaluator(CityHealthConfig(pool_queue=8, pool_starved_s=60.0))
    deep = {"pools": {"heavy": {"size": 4, "threads": 4, "queued": 9}}}
    assert ev.evaluate(deep, now=1000.0)["weather"] == "clear"  # first sight: not sustained yet
    out = ev.evaluate(deep, now=1060.0)
    assert out["weather"] == "storm"
    (r,) = out["reasons"]
    assert r["code"] == "pools:starved" and r["since"] == 1000.0 and "heavy" in r["detail"]
    drained = {"pools": {"heavy": {"size": 4, "threads": 4, "queued": 0}}}
    assert ev.evaluate(drained, now=1070.0)["weather"] == "clear"
    assert ev.evaluate(deep, now=1080.0)["weather"] == "clear"  # the clock restarted


def test_hard_inputs_storm_alone() -> None:
    ev = WeatherEvaluator(CityHealthConfig())
    out = ev.evaluate({"slots": {"used": 256, "max": 256, "streams_used": 0, "streams_max": 32}}, now=1.0)
    assert out["weather"] == "storm" and out["reasons"][0]["code"] == "slots:exhausted"
    out = ev.evaluate({"model_host": {"state": "failed"}}, now=2.0)
    assert out["weather"] == "storm" and out["reasons"][0]["code"] == "host:model_failed"
    out = ev.evaluate({"watchdog": {"enabled": True, "limit_s": 30.0, "last_tick_age_s": 45.0}}, now=3.0)
    assert out["weather"] == "storm" and out["reasons"][0]["code"] == "host:watchdog_stalled"


def test_run_failures_are_cloudy_until_the_burst() -> None:
    ev = WeatherEvaluator(CityHealthConfig(run_burst=5, run_window_s=600.0))
    out = ev.evaluate({}, run_failures=1, now=1.0)
    assert out["weather"] == "cloudy" and out["reasons"][0]["code"] == "runs:failures"
    assert ev.evaluate({}, run_failures=5, now=2.0)["weather"] == "storm"


def test_cloudy_inputs_storm_only_in_company_of_k() -> None:
    """K distinct cloudy inputs storm; K-1 stay cloudy — the thresholded
    aggregate the operator asked for, never a single child's worst day."""
    ev = WeatherEvaluator(CityHealthConfig(storm_cloudy_count=3))
    facts = {"runner": {"degraded": True}, "rehydration": {"errors": ["boom"]}}
    out = ev.evaluate(facts, census_stale=True, now=1.0)
    assert out["weather"] == "storm"
    assert sorted(r["code"] for r in out["reasons"]) == [
        "feed:census_stale", "host:runner_degraded", "rehydration:errors",
    ]
    assert ev.evaluate(facts, census_stale=False, now=2.0)["weather"] == "cloudy"


def test_model_restart_churn_and_a_quiet_in_process_host_read_right() -> None:
    ev = WeatherEvaluator(CityHealthConfig())
    out = ev.evaluate({"model_host": {"state": "up", "restarts_in_window": 5, "max_restarts": 5}}, now=1.0)
    assert out["weather"] == "cloudy" and out["reasons"][0]["code"] == "host:model_restarting"
    # An in-process host is not a degraded one: state != "up" must not be
    # the detection (only "failed" is).
    assert ev.evaluate({"model_host": {"state": "in-process"}}, now=2.0)["weather"] == "clear"


def test_the_timezone_is_null_before_it_is_ever_a_guess(monkeypatch) -> None:
    import abstractgateway.city_health as ch

    monkeypatch.setenv("TZ", "Europe/Paris")
    assert ch.gateway_timezone() == "Europe/Paris"

    def _no_localtime(_path):
        raise OSError("no /etc/localtime")

    monkeypatch.setenv("TZ", "Not/AZone")
    monkeypatch.setattr(ch.os, "readlink", _no_localtime)
    assert ch.gateway_timezone() is None  # unverifiable everywhere: null, never a guess

    monkeypatch.delenv("TZ")
    monkeypatch.setattr(ch.os, "readlink", lambda _p: "/var/db/timezone/zoneinfo/Europe/Paris")
    assert ch.gateway_timezone() == "Europe/Paris"


def test_gather_reads_the_health_doors_own_sources() -> None:
    """Door parity with TEETH (the review's hedged-seam find): every source
    that answers in-process must be PRESENT — a renamed seam that silently
    severed a weather input forever would turn this red. `slots` is
    legitimately absent without the security middleware."""
    from abstractgateway.city_health import gather_gateway_facts

    facts = gather_gateway_facts()
    assert {"pools", "model_host", "watchdog", "runner", "rehydration"} <= set(facts)
    assert {"light", "heavy"} <= set(facts["pools"])
