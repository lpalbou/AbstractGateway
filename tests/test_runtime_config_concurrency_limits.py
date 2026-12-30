"""The concurrency limits are flags and stored settings, never env knobs
(ADR 0056; 2026-12-30 429 incident, §4 of the joint fix design).

Resolution order for `limits.max_concurrency`, `limits.max_concurrency_per_credential`
and `limits.max_streams`: serve flag (via the launch-settings seam, because
uvicorn imports the app by string) > stored setting > deprecated env spelling
(warns) > default. The pools are built at import, so stored changes apply at
the next start.
"""

from __future__ import annotations

import pytest

from abstractgateway.runtime_config import (
    MAX_CONCURRENCY_DEFAULT,
    MAX_CONCURRENCY_KEY,
    MAX_PER_CREDENTIAL_KEY,
    MAX_STREAMS_KEY,
    RuntimeConfigError,
    parse_slot_count,
    read_runtime_config,
    record_launch_settings,
    resolve_concurrency_limit,
    write_runtime_config,
)


def test_parse_slot_count_refuses_garbage_in_words():
    assert parse_slot_count(MAX_CONCURRENCY_KEY, "256", minimum=1) == 256
    assert parse_slot_count(MAX_PER_CREDENTIAL_KEY, 0, minimum=0) == 0
    for bad in ("many", "", None, 2.5, True, -1, 10**9):
        with pytest.raises(RuntimeConfigError):
            parse_slot_count(MAX_CONCURRENCY_KEY, bad, minimum=1)


def test_resolution_order_flag_over_stored_over_env_over_default(tmp_path, monkeypatch):
    data_dir = tmp_path
    monkeypatch.delenv("ABSTRACTGATEWAY_MAX_CONCURRENCY", raising=False)
    monkeypatch.delenv("ABSTRACTFLOW_GATEWAY_MAX_CONCURRENCY", raising=False)

    # Nothing set: the default.
    out = resolve_concurrency_limit(data_dir, MAX_CONCURRENCY_KEY)
    assert out == {"value": MAX_CONCURRENCY_DEFAULT, "source": "default"}

    # Deprecated env spelling: still applies, flagged as env.
    monkeypatch.setenv("ABSTRACTGATEWAY_MAX_CONCURRENCY", "99")
    out = resolve_concurrency_limit(data_dir, MAX_CONCURRENCY_KEY)
    assert out == {"value": 99, "source": "env"}

    # A stored setting wins over the env spelling.
    write_runtime_config(data_dir, {MAX_CONCURRENCY_KEY: 128}, actor="test")
    out = resolve_concurrency_limit(data_dir, MAX_CONCURRENCY_KEY)
    assert out == {"value": 128, "source": "stored"}

    # A serve flag (launch-settings record) wins over everything, and the
    # stored value is reported beside it (it applies once the flag is gone).
    record_launch_settings(data_dir, {"max_concurrency": 512})
    out = resolve_concurrency_limit(data_dir, MAX_CONCURRENCY_KEY)
    assert out == {"value": 512, "source": "flag", "stored_value": 128}


def test_write_door_validates_and_clears(tmp_path):
    data_dir = tmp_path
    # 0 is meaningful only for the per-credential cap (off).
    write_runtime_config(data_dir, {MAX_PER_CREDENTIAL_KEY: 0}, actor="test")
    assert resolve_concurrency_limit(data_dir, MAX_PER_CREDENTIAL_KEY) == {"value": 0, "source": "stored"}
    with pytest.raises(RuntimeConfigError):
        write_runtime_config(data_dir, {MAX_CONCURRENCY_KEY: 0}, actor="test")
    with pytest.raises(RuntimeConfigError):
        write_runtime_config(data_dir, {MAX_STREAMS_KEY: "a few"}, actor="test")
    # Clearing falls back to the default.
    write_runtime_config(data_dir, {MAX_PER_CREDENTIAL_KEY: ""}, actor="test")
    assert resolve_concurrency_limit(data_dir, MAX_PER_CREDENTIAL_KEY)["source"] == "default"


def test_settings_posture_names_the_three_knobs(tmp_path):
    posture = read_runtime_config(tmp_path, is_admin=True)
    for key in (MAX_CONCURRENCY_KEY, MAX_PER_CREDENTIAL_KEY, MAX_STREAMS_KEY):
        row = posture[key]
        assert row["flag"].startswith("--max"), row
        assert "next start" in row["help"], f"{key} must say it applies at the next start"
        assert row["source"] in {"flag", "stored", "env", "default"}


def test_policy_loader_reads_the_seam(tmp_path, monkeypatch):
    """load_gateway_auth_policy_from_env (import-time) sees stored values
    through the data dir, not only env."""
    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ABSTRACTGATEWAY_MAX_CONCURRENCY", raising=False)
    write_runtime_config(tmp_path, {MAX_CONCURRENCY_KEY: 77, MAX_PER_CREDENTIAL_KEY: 11}, actor="test")

    from abstractgateway.security.gateway_security import load_gateway_auth_policy_from_env

    policy = load_gateway_auth_policy_from_env()
    assert policy.max_concurrency == 77
    assert policy.max_concurrency_per_credential == 11
