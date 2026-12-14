"""A run's command receives an ALLOW-LIST of the gateway's environment (`command_sandbox.run_command_environment`):
the names a program needs to run (`COMMAND_ENV_BASE`), plus what an administrator added on purpose through the
`command_env_allow` runtime setting, never one of the gateway's own secrets. Up to 0.30.0 a command received the whole
environment minus a few name patterns: the agora bridge's `AGORA_API_KEY__<ALIAS>` keys, `GITHUB_PAT`, a
`DATABASE_URL` with its password, `*_CREDENTIALS` and `SSH_AUTH_SOCK` all reached it."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

#: Each name the 0.30.0 probe saw reach a confined command (backlog 1407 review, the seat command table).
REACHED_ON_0_30_0 = {
    "AGORA_API_KEY__ALICE": "agora-probe", "GITHUB_PAT": "ghp-probe", "DATABASE_URL": "postgres://u:pw-probe@h/db",
    "MY_SERVICE_CREDENTIALS": "cred-probe", "SSH_AUTH_SOCK": "/tmp/agent.sock", "OPENAI_BASE_URL": "http://127.0.0.1:9/v1",
    "AIRELAYS_URL": "http://127.0.0.1:8317", "AWS_ACCESS_KEY_ID": "AKIA-probe", "ABSTRACTRUNTIME_HOST_PAUSE_FILE": "/x/pause",
    "HTTPS_PROXY": "http://u:pw@proxy:3128",
}


@pytest.fixture()
def host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from abstractgateway import command_sandbox

    monkeypatch.setenv("ABSTRACTGATEWAY_DATA_DIR", str(tmp_path / "runtime"))
    (tmp_path / "runtime").mkdir()
    for k, v in REACHED_ON_0_30_0.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PROBE_GRANTED", "granted-value")
    monkeypatch.setenv("PROBE_PREFIX_ONE", "p1")
    command_sandbox._reset_for_tests()
    yield tmp_path / "runtime"
    command_sandbox._reset_for_tests()


def _command_env(workspace: Path) -> dict:
    """The environment a real command sees, through the runtime's stamp and AbstractCore's command tool."""
    from abstractruntime.integrations.abstractcore.workspace_scoped_tools import WorkspaceScope, sandbox_stamp
    from abstractcore.tools.common_tools import execute_command

    workspace.mkdir(parents=True, exist_ok=True)
    stamp = sandbox_stamp(WorkspaceScope.from_input_data({
        "workspace_root": str(workspace), "workspace_access_mode": "workspace_or_allowed", "workspace_allowed_paths": []}))
    out = execute_command(command="env", working_directory=str(workspace), _sandbox=stamp)
    if not out.get("success"):
        pytest.skip(f"no command sandbox on this host: {out.get('error')}")
    pairs = [ln.split("=", 1) for ln in str(out["stdout"]).splitlines() if "=" in ln]
    return {k: v for k, v in pairs}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX env output")
def test_no_name_that_reached_a_command_on_0_30_0_reaches_it_now(host: Path, tmp_path: Path) -> None:
    from abstractgateway import command_sandbox

    command_sandbox.configure_at_boot()
    env = _command_env(tmp_path / "ws")
    leaked = sorted(k for k in REACHED_ON_0_30_0 if k in env)
    assert leaked == [], leaked
    assert "PROBE_GRANTED" not in env
    assert env.get("PATH") and env.get("HOME")
    assert set(env) <= set(command_sandbox.run_command_environment()) | {"TMPDIR", "TMP", "TEMP", "PWD", "SHLVL", "_", "OLDPWD", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"}


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX env output")
def test_a_name_the_administrator_added_reaches_the_command(host: Path, tmp_path: Path) -> None:
    from abstractgateway import command_sandbox
    from abstractgateway.runtime_config import write_runtime_config

    write_runtime_config(host, {"command_env_allow": ["PROBE_GRANTED", "PROBE_PREFIX_*"]}, actor="admin")
    command_sandbox.configure_at_boot()
    env = _command_env(tmp_path / "ws")
    assert env.get("PROBE_GRANTED") == "granted-value" and env.get("PROBE_PREFIX_ONE") == "p1"
    assert "GITHUB_PAT" not in env and "AGORA_API_KEY__ALICE" not in env


@pytest.mark.parametrize("entry", ["AGORA_API_KEY__ALICE", "AGORA_*", "A*", "ABSTRACTGATEWAY_AUTH_TOKEN", "ABSTRACT*",
                                   "OPENAI_API_KEY", "HF_TOKEN", "not a name", "*", ""])
def test_the_setting_refuses_the_gateways_own_secrets_and_malformed_names(host: Path, entry: str) -> None:
    from abstractgateway.runtime_config import RuntimeConfigError, write_runtime_config

    with pytest.raises(RuntimeConfigError):
        write_runtime_config(host, {"command_env_allow": ["OK_NAME", entry] if entry else ["OK_NAME", entry, "*"]}, actor="admin")


def test_a_prefix_never_admits_a_secret_even_when_listed(host: Path) -> None:
    from abstractgateway.command_sandbox import run_command_environment

    env = run_command_environment({"PATH": "/usr/bin", "OPENAI_API_KEY": "sk", "OPENAI_ORG": "o", "HF_TOKEN": "h"},
                                  extra=["OPENAI_*", "HF_TOKEN"])
    assert env == {"PATH": "/usr/bin", "OPENAI_ORG": "o"}


def test_path_names_no_folder_a_confined_command_cannot_read_unless_the_administrator_keeps_it(host: Path) -> None:
    from abstractgateway.command_sandbox import run_command_environment

    home = os.path.realpath(os.path.expanduser("~"))
    path = os.pathsep.join([os.path.join(home, ".nvm", "bin"), "/usr/local/bin", "/usr/bin", "/bin"])
    env = run_command_environment({"PATH": path, "HOME": home})
    assert env["PATH"] == os.pathsep.join(["/usr/local/bin", "/usr/bin", "/bin"])
    assert run_command_environment({"PATH": path, "HOME": home}, extra=["PATH"])["PATH"] == path


def test_the_setting_is_listed_with_its_base_and_when_it_applies(host: Path) -> None:
    from abstractgateway.runtime_config import read_runtime_config, write_runtime_config

    write_runtime_config(host, {"command_env_allow": "PROBE_GRANTED, PROBE_PREFIX_*"}, actor="admin")
    row = read_runtime_config(host)["command_env"]
    assert row["value"] == ["PROBE_GRANTED", "PROBE_PREFIX_*"] and "PATH" in row["base"] and row["applies"]
    write_runtime_config(host, {"command_env_allow": []}, actor="admin")
    assert read_runtime_config(host)["command_env"]["value"] == []


@pytest.mark.parametrize("name, value", [
    ("AWS_SECRET_ACCESS_KEY", "x"), ("GITHUB_TOKEN", "x"), ("GIT_PAT", "x"), ("NPM_CONFIG_KEY", "x"),
    ("SVC_PASSWORD", "x"), ("SVC_CREDENTIALS", "x"), ("SVC_PASSPHRASE", "x"), ("APP_SECRET_THING", "x"),
    ("DB_URL", "postgres://user:pw@host/db"),
    ("PGPASSWORD", "x"), ("PGPASSWD", "x"), ("APPTOKEN", "x"), ("APP_CREDENTIAL_FILE", "x"), ("SSHPRIVATE", "x"),
    ("APPKEY", "x"), ("GHPAT", "x"), ("pgpassword", "x"),
])
def test_a_prefix_never_admits_a_name_or_value_that_looks_like_a_secret_but_an_exact_entry_does(name: str, value: str) -> None:
    from abstractgateway.command_sandbox import run_command_environment

    stem = name.split("_")[0][:2]
    prefix = stem + "*"
    plain = stem + "_PLAIN_NAME"
    env = run_command_environment({"PATH": "/usr/bin", name: value, plain: "ok"}, extra=[prefix])
    assert name not in env and env.get(plain) == "ok"
    assert run_command_environment({"PATH": "/usr/bin", name: value}, extra=[name])[name] == value
