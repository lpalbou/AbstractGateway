""""Open in Terminal" for every signed-in person, made safe (security review 2026-11-29).

Before: the launcher reached the gateway at the address the REQUEST'S Host header named, `127.<anything>`
and `*.localhost` counted as this computer, and the sign-in helper started the terminal app with the
variable name, flag and address the server's reply chose: one loopback request with a made-up Host let a
member run code as the gateway's OS account (`DYLD_INSERT_LIBRARIES` / `LD_PRELOAD`). Now:
- the launcher is given the gateway's OWN loopback address (`AppsManager.own_loopback_url`), never the Host;
- "this computer" is ONE rule (`GatewaySecurityMiddleware._direct_from_this_machine`);
- tui_signin.py takes only a token of the minted shape from the reply; the variable, flag and address are its own;
- a terminal-app token is the account AS IT IS NOW (archived / disabled / roles);
- one window opening at a time per person, at most TUI_TOKENS_PER_PERSON live tokens per person;
- entities are not people: never.
The helper runs FOR REAL (a subprocess) against a fake HTTP server on a scratch port, starting a fake
"terminal app" that records its argv and environment. No terminal window is ever opened (the opener is a fake).
"""

from __future__ import annotations

import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from abstractgateway import apps_manager as am
from abstractgateway import tui_signin
from test_gateway_apps_tui import _TOKEN, api, home  # noqa: F401 - the shared fixtures

pytestmark = pytest.mark.basic

GOOD = "agtui_" + "Q" * 43


def _launch(app, host: str, *, headers: Dict[str, str] | None = None, token: str = _TOKEN, peer: str = "127.0.0.1"):
    c = TestClient(app, headers={"Authorization": f"Bearer {token}", "host": host, **(headers or {})}, client=(peer, 50500))
    return c.post("/api/gateway/apps/code/launch-tui", json={})


# ---------------------------------------------------------------------------
# The Host header never names the launcher's address, and only loopback literals are "this computer"
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.attacker.example:18890", "127.0.0.1.evil.test:18890", "evil.localhost:18890", "localhost.:18890",
                                  "192.168.1.20:18890", "127.attacker.example"])
def test_a_made_up_host_is_not_this_computer_and_opens_nothing(api, host: str) -> None:
    m, _net, opened, _local, _remote, app = api
    r = _launch(app, host)
    assert r.status_code == 409 and r.json()["reason"] == "not_on_gateway_machine", r.text
    assert opened == [] and m._tui_handover == {}


@pytest.mark.parametrize(("host", "name"), [("[::1]:18890", "::1"), ("127.0.0.2:18890", "127.0.0.2"), ("localhost:4444", "localhost"),
                                          ("127.0.0.1:9", "127.0.0.1:9")])
def test_a_loopback_literal_host_opens_the_launcher_on_the_gateway_s_own_address(api, host: str, name: str) -> None:
    m, _net, opened, _local, _remote, app = api
    r = _launch(app, host, peer="::1" if host.startswith("[") else "127.0.0.1")
    assert r.status_code == 200, r.text
    text = Path(opened[0][-1]).read_text()
    assert "--gateway http://127.0.0.1:18890 " in text, text
    assert name not in text, "the Host never reaches the launcher"


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Forwarded-Host", "CF-Connecting-IP", "Via", "X-AbstractFramework-App-Proxy"])
def test_a_relay_header_refuses_the_launch(api, header: str) -> None:
    m, _net, opened, _local, _remote, app = api
    assert _launch(app, "127.0.0.1:18890", headers={header: "203.0.113.9"}).json()["reason"] == "not_on_gateway_machine"
    assert opened == []


@pytest.mark.parametrize(("name", "ok"), [
    ("127.0.0.1", True), ("127.0.0.2", True), ("[::1]", True), ("::1", True), ("localhost", True), ("LOCALHOST", True),
    ("127.attacker.example", False), ("127.0.0.1.evil.test", False), ("evil.localhost", False), ("localhost.", False),
    ("192.168.1.20", False), ("", False), ("[fe80::1]", False),
])
def test_is_loopback_name_parses(name: str, ok: bool) -> None:
    from abstractgateway.routes.apps import _is_loopback_name

    assert _is_loopback_name(name) is ok


def test_the_launcher_address_is_only_ever_a_loopback_literal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import tray_supervisor

    m = am.AppsManager(tmp_path / "d")
    monkeypatch.setitem(tray_supervisor._serve_context, "base_url", "http://192.168.1.5:8080")  # a LAN-only bind
    with pytest.raises(am.GatewayAddressUnknown):
        m.own_loopback_url()
    monkeypatch.setitem(tray_supervisor._serve_context, "base_url", "http://127.0.0.1:8091")
    assert m.own_loopback_url() == "http://127.0.0.1:8091"
    m.gateway_url = "http://evil.example:80"
    assert m.own_loopback_url() == "http://127.0.0.1:8091", "a non-loopback configured address is skipped"


def test_the_windows_launcher_quotes_and_doubles_percent() -> None:
    text = am.tui_launch_script_text(python=r"C:\Py%PATH%\python.exe", helper=r"C:\h\tui_signin.py", binary=r"C:\b\abstractcode.exe",
                                     gateway_url="http://127.0.0.1:8080", app_id="code", code="abc", windows=True)
    assert '"C:\\Py%%PATH%%\\python.exe" -I "C:\\h\\tui_signin.py" --gateway "http://127.0.0.1:8080" --app "code" -- "C:\\b\\abstractcode.exe"' in text
    assert "%PATH%" not in text.replace("%%PATH%%", "")


# ---------------------------------------------------------------------------
# Who may open it, and what the token is worth later
# ---------------------------------------------------------------------------


def _person(user_id: str, *, roles=("user",)):
    from abstractgateway.security.principal import GatewayPrincipal
    from abstractgateway.users import GatewayUserRegistry

    GatewayUserRegistry().create_user(user_id=user_id, roles=list(roles))
    return GatewayPrincipal(user_id=user_id, tenant_id="default", roles=tuple(roles), runtime_id=user_id, source="user-registry")


def _principal_of(user_id: str):
    from abstractgateway.security.principal import GatewayPrincipal

    return GatewayPrincipal(user_id=user_id, tenant_id="default", roles=("user",), runtime_id=user_id, source="user-registry")


def _me(app, token: str):
    return TestClient(app, headers={"Authorization": f"Bearer {token}"}, client=("127.0.0.1", 50501)).get("/api/gateway/me")


def test_a_terminal_token_is_the_account_as_it_is_now(api) -> None:
    from abstractgateway.users import GatewayUserRegistry

    m, _net, _opened, _local, _remote, app = api
    token = m.issue_tui_token("code", _person("alice"))
    reg = GatewayUserRegistry()
    assert _me(app, token).json()["principal"]["admin"] is False
    reg.update_user(user_id="alice", roles=["admin", "user"])
    assert _me(app, token).json()["principal"]["admin"] is True, "roles are read at each request"
    reg.update_user(user_id="alice", roles=["user"])
    assert _me(app, token).json()["principal"]["admin"] is False
    reg.update_user(user_id="alice", enabled=False)
    assert _me(app, token).status_code == 401, "a disabled account's window stops (and stays stopped: next test)"
    reg.update_user(user_id="alice", enabled=True)
    second = m.issue_tui_token("code", _principal_of("alice"))
    reg.set_archived(user_id="alice", archived=True)
    assert _me(app, second).status_code == 401, "an archived account's window stops"


def test_one_window_opening_at_a_time_per_person(api) -> None:
    m, _net, opened, local, _remote, app = api
    assert local.post("/api/gateway/apps/code/launch-tui", json={}).status_code == 200
    again = local.post("/api/gateway/apps/code/launch-tui", json={})
    assert again.status_code == 409 and again.json()["reason"] == "terminal_opening" and len(opened) == 1
    (code,) = list(m._tui_handover)
    assert TestClient(app, client=("127.0.0.1", 50502), headers={"host": "127.0.0.1:18890"}).post("/apps/tui-handover", json={"code": code}).status_code == 200
    assert local.post("/api/gateway/apps/code/launch-tui", json={}).status_code == 200 and len(opened) == 2


def test_at_most_three_live_terminal_tokens_per_person(api) -> None:
    m, _net, _opened, _local, _remote, app = api
    bob = _person("bob")
    tokens = [m.issue_tui_token("code", bob) for _ in range(am.TUI_TOKENS_PER_PERSON + 1)]
    assert am.TUI_TOKENS_PER_PERSON == 3
    assert _me(app, tokens[0]).status_code == 401, "the oldest is dropped"
    assert all(_me(app, t).status_code == 200 for t in tokens[1:])


def test_an_entity_and_an_inactive_account_never_open_a_terminal(api) -> None:
    from abstractgateway.routes.apps import _launch_refused_for
    from abstractgateway.security.principal import GatewayPrincipal
    from abstractgateway.users import GatewayUserRegistry

    m, _net, opened, _local, _remote, app = api
    selka = GatewayPrincipal(user_id="selka", tenant_id="default", roles=("entity",), source="user-registry")
    cred = m.issue_tui_token("code", _person("selka", roles=("entity",)))
    r = _launch(app, "127.0.0.1:18890", token=cred)
    assert r.status_code == 403 and r.json()["reason"] == "not_a_person", r.text
    assert _launch_refused_for(selka).status_code == 403
    carol = _person("carol")
    GatewayUserRegistry().update_user(user_id="carol", enabled=False)
    assert _launch_refused_for(carol).status_code == 403
    assert opened == []


# ---------------------------------------------------------------------------
# tui_signin.py for real, against a fake gateway
# ---------------------------------------------------------------------------


class _Fake(http.server.BaseHTTPRequestHandler):
    reply: Dict[str, Any] = {}
    status = 200
    location = ""
    hits: List[str] = []

    def do_POST(self):  # noqa: N802 - http.server's name
        _Fake.hits.append(self.path)
        if _Fake.location:
            self.send_response(303)  # urllib would follow a 303 (as a GET) unless told not to
            self.send_header("Location", _Fake.location)
            self.end_headers()
            return
        body = json.dumps(_Fake.reply).encode()
        self.send_response(_Fake.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - where a followed redirect would land: a sign-in the helper must never take
        _Fake.hits.append("GET " + self.path)
        body = json.dumps({"token": GOOD}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):  # noqa: D401 - silence
        pass


@pytest.fixture()
def fake_gateway():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Fake)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    _Fake.hits, _Fake.location, _Fake.status = [], "", 200
    yield srv.server_address[1]
    srv.shutdown()


def _run_helper(tmp_path: Path, gateway: str, app_id: str = "code", extra_env: Dict[str, str] | None = None) -> Dict[str, Any]:
    record = tmp_path / "app-record.json"
    app = tmp_path / "fake-terminal-app"
    app.write_text("#!" + sys.executable + "\nimport json, os, sys\n"
                   f"json.dump({{'argv': sys.argv, 'env': dict(os.environ)}}, open({str(record)!r}, 'w'))\n")
    app.chmod(0o755)
    helper = Path(tui_signin.__file__)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), tui_signin.HANDOVER_ENV: "one-time-code", **(extra_env or {})}
    p = subprocess.run([sys.executable, "-I", str(helper), "--gateway", gateway, "--app", app_id, "--", str(app)],
                       env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    out = json.loads(record.read_text()) if record.exists() else None
    return {"rc": p.returncode, "stderr": p.stderr, "app": out}


@pytest.mark.skipif(os.name != "posix", reason="the helper execs the app (POSIX); Windows runs it as a child")
def test_the_helper_starts_the_app_with_only_its_own_variable_flag_and_address(tmp_path: Path, fake_gateway: int) -> None:
    gw = f"http://127.0.0.1:{fake_gateway}"
    _Fake.reply = {"token": GOOD, "token_env": "DYLD_INSERT_LIBRARIES", "url_env": "LD_PRELOAD", "gateway_flag": "--load-plugin=/tmp/x.dylib",
                   "gateway_url": "http://evil.example:1", "user": "admin\x1b]0;owned\x07"}
    got = _run_helper(tmp_path, gw)
    assert got["app"] is not None, got["stderr"]
    assert got["app"]["argv"][1:] == ["--gateway", gw]
    env = got["app"]["env"]
    assert env["ABSTRACTCODE_GATEWAY_TOKEN"] == GOOD and env["ABSTRACTCODE_GATEWAY_URL"] == gw
    assert "DYLD_INSERT_LIBRARIES" not in env and "LD_PRELOAD" not in env and tui_signin.HANDOVER_ENV not in env
    assert _Fake.hits == ["/apps/tui-handover"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX exec")
@pytest.mark.parametrize("token", ["agtui_short", "nope_" + "Q" * 44, "agtui_" + "Q" * 42 + "!", 12345, None])
def test_a_token_of_another_shape_starts_nothing(tmp_path: Path, fake_gateway: int, token: Any) -> None:
    _Fake.reply = {"token": token, "token_env": "ABSTRACTCODE_GATEWAY_TOKEN"}
    got = _run_helper(tmp_path, f"http://127.0.0.1:{fake_gateway}")
    assert got["rc"] == 1 and got["app"] is None


@pytest.mark.skipif(os.name != "posix", reason="POSIX exec")
def test_a_redirect_is_never_followed(tmp_path: Path, fake_gateway: int) -> None:
    _Fake.location = f"http://127.0.0.1:{fake_gateway}/elsewhere"
    got = _run_helper(tmp_path, f"http://127.0.0.1:{fake_gateway}")
    assert got["rc"] == 1 and got["app"] is None and _Fake.hits == ["/apps/tui-handover"], _Fake.hits


@pytest.mark.skipif(os.name != "posix", reason="POSIX exec")
@pytest.mark.parametrize("gateway", ["http://localhost:{p}", "http://127.attacker.example:{p}", "https://127.0.0.1:{p}", "http://127.0.0.1:{p}/x"])
def test_the_helper_contacts_only_a_loopback_literal(tmp_path: Path, fake_gateway: int, gateway: str) -> None:
    _Fake.reply = {"token": GOOD}
    got = _run_helper(tmp_path, gateway.format(p=fake_gateway))
    assert got["rc"] == 1 and got["app"] is None and _Fake.hits == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX exec")
def test_an_unknown_app_id_starts_nothing(tmp_path: Path, fake_gateway: int) -> None:
    _Fake.reply = {"token": GOOD}
    got = _run_helper(tmp_path, f"http://127.0.0.1:{fake_gateway}", app_id="evil")
    assert got["rc"] == 1 and got["app"] is None and _Fake.hits == []


# ---------------------------------------------------------------------------
# Follow-ups of the re-review (2026-11-29)
# ---------------------------------------------------------------------------


def test_the_desktop_launch_keeps_the_same_machine_rule_under_a_lan_bind(api, monkeypatch: pytest.MonkeyPatch) -> None:
    """`serve --host <one LAN address>` hands the tray that address: its desktop launch comes from
    this host's own LAN address, which the install rule (`_same_machine`) counts as this computer."""
    import abstractgateway.security.same_machine as sm

    m, _net, _opened, _local, _remote, app = api
    monkeypatch.setattr(sm, "own_addresses", lambda **kw: frozenset({"192.168.1.5"}))
    seen: List[bool] = []
    monkeypatch.setattr(m, "launch_desktop", lambda app_id, *, same_machine, principal=None, gateway_url=None: (seen.append(same_machine), {"ok": True})[1])
    c = TestClient(app, headers={"Authorization": f"Bearer {_TOKEN}", "host": "192.168.1.5:8080"}, client=("192.168.1.5", 50700))
    r = c.post("/api/gateway/apps/assistant/launch", json={})
    assert r.status_code == 200 and seen == [True], (r.text, seen)
    far = TestClient(app, headers={"Authorization": f"Bearer {_TOKEN}", "host": "192.168.1.5:8080"}, client=("192.168.1.77", 50701))
    far.post("/api/gateway/apps/assistant/launch", json={})
    assert seen == [True, False]


def _alice_with_terminal(m, monkeypatch: pytest.MonkeyPatch):
    from abstractgateway.users import GatewayUserRegistry

    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    _rec, own = GatewayUserRegistry().create_user(user_id="alice", roles=["user"])
    from abstractgateway.security.principal import GatewayPrincipal

    alice = GatewayPrincipal(user_id="alice", tenant_id="default", roles=("user",), runtime_id="alice", source="user-registry")
    return GatewayUserRegistry(), own, m.issue_tui_token("code", alice)


@pytest.mark.parametrize("change", ["archive_then_restore", "disable_then_enable", "rotate_token", "set_password"])
def test_a_revoked_terminal_token_never_comes_back(api, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    m, _net, _opened, _local, _remote, app = api
    reg, own, token = _alice_with_terminal(m, monkeypatch)
    assert _me(app, token).status_code == 200
    if change == "archive_then_restore":
        reg.set_archived(user_id="alice", archived=True)
        reg.set_archived(user_id="alice", archived=False)
        reg.update_user(user_id="alice", enabled=True)
    elif change == "disable_then_enable":
        reg.update_user(user_id="alice", enabled=False)
        reg.update_user(user_id="alice", enabled=True)
    elif change == "rotate_token":
        reg.update_user(user_id="alice", token="")
    else:
        reg.set_password(user_id="alice", password_hash="scrypt$placeholder")
    assert _me(app, token).status_code == 401, change
    if change in ("rotate_token", "set_password"):
        assert reg.get_user("alice").enabled is True, "the account itself is untouched"


def test_signing_out_of_one_browser_leaves_the_persons_terminals_signed_in(api, monkeypatch: pytest.MonkeyPatch) -> None:
    """A browser sign-out ends that browser's session only: a terminal the person opened keeps
    working (the terminal's sign-in is not tied to the session that opened it). Archiving,
    disabling, a new token or a new password are what end a person's terminals."""
    m, _net, _opened, _local, _remote, app = api
    _reg, own, token = _alice_with_terminal(m, monkeypatch)
    r = TestClient(app, headers={"Authorization": f"Bearer {own}"}, client=("127.0.0.1", 50702)).post("/api/gateway/session/logout")
    assert r.status_code == 200, r.text
    assert _me(app, token).status_code == 200


def test_an_unknown_own_address_is_a_409_refusal(api, monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway import tray_supervisor

    m, _net, opened, local, _remote, _app = api
    monkeypatch.setitem(tray_supervisor._serve_context, "base_url", "http://127.0.0.1:0")  # before the bound port is known
    r = local.post("/api/gateway/apps/code/launch-tui", json={})
    assert r.status_code == 409 and r.json()["reason"] == "gateway_address_unknown" and opened == [], r.text


@pytest.mark.parametrize("url", ["http://127.0.0.1:0", "http://127.0.0.1"])
def test_port_zero_or_none_is_never_an_address(url: str) -> None:
    assert am._loopback_literal_url(url) is False
    assert tui_signin.loopback_gateway(url) is False


def test_the_tray_opens_a_terminal_whatever_the_admin_account_is_called(api, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tray's credential is the operator's own (like the shared token): never an account lookup,
    so an install whose admin account is `root` (no `admin`) still opens it from the tray."""
    from abstractgateway.security.gateway_security import register_ephemeral_loopback_token, revoke_ephemeral_loopback_token
    from abstractgateway.users import GatewayUserRegistry

    m, _net, opened, _local, _remote, app = api
    monkeypatch.setenv("ABSTRACTGATEWAY_USER_AUTH", "1")
    GatewayUserRegistry().create_user(user_id="root", roles=["admin", "user"])
    assert GatewayUserRegistry().get_user("admin") is None
    tray = "tray-process-token-" + "x" * 24
    register_ephemeral_loopback_token(tray, label="desktop-tray")
    try:
        r = _launch(app, "127.0.0.1:18890", token=tray)
        assert r.status_code == 200 and len(opened) == 1, r.text
        (code,) = list(m._tui_handover)
        h = TestClient(app, client=("127.0.0.1", 50703), headers={"host": "127.0.0.1:18890"}).post("/apps/tui-handover", json={"code": code}).json()
        who = _me(app, h["token"]).json()["principal"]
        assert (who["user_id"], who["admin"]) == ("admin", True), who
    finally:
        revoke_ephemeral_loopback_token(tray)


@pytest.mark.skipif(os.name != "posix", reason="POSIX exec")
def test_the_app_inherits_no_proxy_setting(tmp_path: Path, fake_gateway: int) -> None:
    _Fake.reply = {"token": GOOD}
    got = _run_helper(tmp_path, f"http://127.0.0.1:{fake_gateway}",
                      extra_env={"http_proxy": "http://203.0.113.9:3128", "HTTPS_PROXY": "http://203.0.113.9:3128", "ALL_PROXY": "socks5://x", "no_proxy": "*"})
    assert got["app"] is not None, got["stderr"]
    assert not {k for k in got["app"]["env"] if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")}


@pytest.mark.skipif(os.name != "posix", reason="POSIX exec")
def test_an_oversized_error_body_is_not_read_whole(tmp_path: Path, fake_gateway: int) -> None:
    _Fake.status = 500
    _Fake.reply = {"message": "BIG" + "x" * 100000}
    got = _run_helper(tmp_path, f"http://127.0.0.1:{fake_gateway}")
    assert got["rc"] == 1 and got["app"] is None
    assert "HTTP 500" in got["stderr"] and "BIGxxx" not in got["stderr"]
