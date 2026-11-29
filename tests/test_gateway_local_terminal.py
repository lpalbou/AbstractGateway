"""The local terminal credential (local_terminal.py, `<data dir>/auth/local-terminal.json`).

A terminal on the gateway's computer runs `abstractcode` with nothing to set up: `serve` keeps one
token per data folder, accepted as `default/admin` ONLY on a request that comes straight from this
computer (gateway_security `_direct_from_this_machine`). Every start here is the real
`abstractgateway serve` (`cli.main`) with uvicorn's Server replaced by a double that runs the
probes while "bound" (tests/test_gateway_cli_serve_host_controls.py's harness); each test has its
own scratch HOME and data folder (conftest). The probes go through the real app.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware  # the real one, before the harness fakes uvicorn

from abstractgateway import local_terminal
from abstractgateway.security import gateway_security as gs

pytestmark = pytest.mark.basic

POSIX = os.name == "posix"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from abstractgateway import host_control, tray_supervisor
    from test_gateway_cli_serve_host_controls import _FakeServer

    host_control._reset_for_tests()
    _FakeServer.instances.clear()
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    # A fresh install: no token, no accounts. `serve` on loopback turns accounts on itself (it
    # writes os.environ): set-then-delete so the teardown removes what it wrote.
    for name in ("ABSTRACTGATEWAY_USER_AUTH", "ABSTRACTGATEWAY_AUTH_MODE_SOURCE", "ABSTRACTGATEWAY_AUTH_TOKEN", "ABSTRACTGATEWAY_RUNNER"):
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    yield
    host_control._reset_for_tests()
    tray_supervisor._serve_context.clear()
    assert local_terminal._registered is None, "serve's exit takes the token out of memory"


def _data_dir() -> Path:
    from abstractgateway.users import gateway_data_dir_from_env

    return gateway_data_dir_from_env()


def _creds() -> Path:
    return _data_dir() / "auth" / "local-terminal.json"


def _client(peer: str = "127.0.0.1", host: str = "127.0.0.1:9999", app: Any = None) -> TestClient:
    from abstractgateway.app import app as gateway_app

    return TestClient(app or gateway_app, base_url="http://127.0.0.1:9999", headers={"host": host}, client=(peer, 50123))


def _me(token: str, *, peer: str = "127.0.0.1", host: str = "127.0.0.1:9999", headers: Optional[Dict[str, str]] = None, app: Any = None):
    return _client(peer, host, app).get("/api/gateway/me", headers={"Authorization": f"Bearer {token}", **(headers or {})})


def _serve(monkeypatch: pytest.MonkeyPatch, probe: Optional[Callable[[], Any]] = None, *, port: int = 9999) -> Any:
    """One `serve` start; `probe()` runs while the double is "bound", after the post-bind writes."""
    from test_gateway_cli_serve_host_controls import _FakeServer, _serve as harness

    out: Dict[str, Any] = {}

    def run(self) -> None:
        self.started = True
        for t in threading.enumerate():
            if t.name == "gateway-pointer":
                t.join(timeout=5.0)
        out["probe"] = probe() if probe else None

    monkeypatch.setattr(_FakeServer, "run", run)
    harness(monkeypatch, decision_start=False, extra_args=[
        "--port", str(port), "--tailscale-https", "off", "--keep-awake", "off", "--model-host", "in-process", "--watchdog-seconds", "0"])
    return out.get("probe")


def _token() -> str:
    return json.loads(_creds().read_text())["token"]


# ---------------------------------------------------------------------------
# A fresh data folder
# ---------------------------------------------------------------------------


def test_a_fresh_start_writes_a_private_credential_that_is_the_admin_from_this_computer_only(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    def probe() -> Dict[str, Any]:
        token = _token()
        tailscale_serve = {"x-forwarded-for": "100.101.102.103", "x-forwarded-host": "mymac.tail1234.ts.net", "x-forwarded-proto": "https"}
        return {
            "token": token,
            "here": _me(token),
            "here_localhost": _me(token, host="localhost:9999"),
            "here_v6": _me(token, peer="::1", host="[::1]:9999"),
            # Each refused probe from its own address: ten refusals from one address lock it out
            # (429), which would hide WHY a probe is refused.
            "lan_peer": _me(token, peer="192.168.1.30"),
            "lan_peer_loopback_host": _me(token, peer="192.168.1.31", host="127.0.0.1:9999"),
            # A proxy on this computer connects from 127.0.0.1: each marker alone is refused.
            "xff": _me(token, peer="127.0.0.2", headers={"X-Forwarded-For": "100.101.102.1"}),
            "xff_loopback": _me(token, peer="127.0.0.3", headers={"X-Forwarded-For": "127.0.0.3"}),
            "xfh": _me(token, peer="127.0.0.4", headers={"X-Forwarded-Host": "mymac.tail1234.ts.net"}),
            "xfp": _me(token, peer="127.0.0.5", headers={"X-Forwarded-Proto": "https"}),
            "forwarded": _me(token, peer="127.0.0.6", headers={"Forwarded": "for=100.101.102.2"}),
            "real_ip": _me(token, peer="127.0.0.7", headers={"X-Real-IP": "100.101.102.3"}),
            "via": _me(token, peer="127.0.0.8", headers={"Via": "1.1 caddy"}),
            "tailscale_user": _me(token, peer="127.0.0.9", headers={"Tailscale-User-Login": "someone@example.com"}),
            "app_proxy": _me(token, peer="127.0.0.10", headers={"X-AbstractFramework-App-Proxy": "code"}),
            "remote_host": _me(token, peer="127.0.0.11", host="mymac.tail1234.ts.net"),
            "lan_host": _me(token, peer="127.0.0.12", host="192.168.1.20:9999"),
            "lookalike_host": _me(token, peer="127.0.0.13", host="127.0.0.1.evil.example:9999"),
            # `tailscale serve` as it reaches the gateway: uvicorn's proxy-headers middleware as
            # `serve` configures it (trusted = loopback), in front of the app.
            "tailscale_serve": _me(token, host="mymac.tail1234.ts.net", headers=tailscale_serve,
                                   app=ProxyHeadersMiddleware(_client().app, trusted_hosts=["127.0.0.1", "::1"])),
        }

    got = _serve(monkeypatch, probe)
    p = _creds()
    doc = json.loads(p.read_text())
    assert doc == {"schema": 1, "token": got["token"], "url": "http://127.0.0.1:9999", "acts_as": {"tenant_id": "default", "user_id": "admin"}}
    assert got["token"].startswith("aglocal_") and len(got["token"]) >= 40
    if POSIX:
        assert stat.S_IMODE(p.stat().st_mode) == 0o600 and stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    for key in ("here", "here_localhost", "here_v6"):
        r = got[key]
        assert r.status_code == 200, (key, r.text)
        who = r.json()["principal"]
        assert (who["tenant_id"], who["user_id"], who["admin"]) == ("default", "admin", True), key
        assert who["source"] == "loopback-ephemeral:local-terminal"
    for key, r in got.items():
        if key in ("token", "here", "here_localhost", "here_v6"):
            continue
        assert r.status_code == 401, (key, r.status_code, r.text)
    err = capsys.readouterr().err
    assert "Local terminal sign-in: on" in err and got["token"] not in err, "the token is never printed"


# ---------------------------------------------------------------------------
# Restarts
# ---------------------------------------------------------------------------


def test_a_restart_keeps_the_token_a_new_port_moves_the_url_and_a_deleted_file_makes_a_new_token(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _serve(monkeypatch, lambda: (_token(), _me(_token()).status_code))
    assert first[1] == 200
    stamp = _creds().stat().st_mtime_ns

    again = _serve(monkeypatch, lambda: (_token(), _me(first[0]).status_code))
    assert again == (first[0], 200), "same data folder: the same token, accepted"
    assert _creds().stat().st_mtime_ns == stamp, "nothing changed: the file is not rewritten"

    moved = _serve(monkeypatch, lambda: (json.loads(_creds().read_text()), _me(first[0], host="127.0.0.1:9123").status_code), port=9123)
    assert moved[0]["url"] == "http://127.0.0.1:9123" and moved[0]["token"] == first[0] and moved[1] == 200

    os.replace(_creds(), _creds().with_name("deleted-by-test.json"))  # "deleted" (the test keeps nothing it removes)
    fresh = _serve(monkeypatch, lambda: (_token(), _me(_token()).status_code, _me(first[0]).status_code))
    assert fresh[0] != first[0] and fresh[1] == 200 and fresh[2] == 401, "a new token; the old one is refused"


# ---------------------------------------------------------------------------
# The admin account
# ---------------------------------------------------------------------------


def _no_bootstrap(monkeypatch: pytest.MonkeyPatch) -> None:
    # `serve` (re)creates and re-enables default/admin at every start unless told not to.
    monkeypatch.setenv("ABSTRACTGATEWAY_BOOTSTRAP_ADMIN", "0")


def test_no_admin_account_no_file_and_nothing_registered(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    _no_bootstrap(monkeypatch)
    seen = _serve(monkeypatch, lambda: (local_terminal._registered, local_terminal.active(), dict(gs._EPHEMERAL_TOKENS)))
    assert seen[0] is None and seen[1] is False and gs.LOCAL_TERMINAL_LABEL not in seen[2].values()
    assert not _creds().exists()
    assert "Local terminal sign-in: off (the gateway's admin account default/admin does not exist or is disabled)" in capsys.readouterr().err


def test_a_disabled_admin_account_no_file_and_nothing_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.users import GatewayUserRegistry

    _no_bootstrap(monkeypatch)
    reg = GatewayUserRegistry()
    reg.create_user(user_id="admin", tenant_id="default", roles=["admin", "user"])
    reg.update_user(user_id="admin", tenant_id="default", enabled=False)
    seen = _serve(monkeypatch, lambda: (local_terminal._registered, dict(gs._EPHEMERAL_TOKENS)))
    assert seen[0] is None and gs.LOCAL_TERMINAL_LABEL not in seen[1].values()
    assert not _creds().exists()


def test_an_admin_disabled_while_the_gateway_runs_stops_the_token_at_the_next_request(monkeypatch: pytest.MonkeyPatch) -> None:
    from abstractgateway.users import GatewayUserRegistry

    def probe() -> List[int]:
        token = _token()
        codes = [_me(token).status_code]
        GatewayUserRegistry().update_user(user_id="admin", tenant_id="default", enabled=False)
        codes.append(_me(token).status_code)
        GatewayUserRegistry().update_user(user_id="admin", tenant_id="default", enabled=True)
        codes.append(_me(token).status_code)
        return codes

    assert _serve(monkeypatch, probe) == [200, 401, 200]


# ---------------------------------------------------------------------------
# Permissions: a file anyone else could have read gets a NEW token
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not POSIX, reason="POSIX file modes")
def test_a_file_readable_by_others_is_replaced_with_a_new_token(monkeypatch: pytest.MonkeyPatch) -> None:
    first = _serve(monkeypatch, _token)
    os.chmod(_creds(), 0o644)
    os.chmod(_creds().parent, 0o755)
    second = _serve(monkeypatch, lambda: (_token(), _me(first).status_code))
    assert second[0] != first and second[1] == 401, "the token another account could read is never accepted again"
    assert stat.S_IMODE(_creds().stat().st_mode) == 0o600
    assert stat.S_IMODE(_creds().parent.stat().st_mode) == 0o700, "the auth folder is tightened at start too"


@pytest.mark.skipif(not POSIX, reason="POSIX symlinks")
def test_a_symlink_at_the_file_is_replaced_never_followed_or_trusted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    planted = tmp_path / "planted.json"
    planted.write_text(json.dumps({"schema": 1, "token": "aglocal_" + "p" * 43, "url": "http://127.0.0.1:1", "acts_as": local_terminal.ACTS_AS}))
    os.chmod(planted, 0o600)
    _creds().parent.mkdir(parents=True, exist_ok=True)
    os.symlink(planted, _creds())
    token = _serve(monkeypatch, _token)
    assert token != "aglocal_" + "p" * 43
    assert not _creds().is_symlink() and json.loads(planted.read_text())["url"] == "http://127.0.0.1:1"


# ---------------------------------------------------------------------------
# The acceptance rule, unit level
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("host", "ok"), [
    ("127.0.0.1:8080", True), ("127.0.0.1", True), ("127.4.5.6:1", True), ("localhost:8080", True), ("LOCALHOST", True),
    ("[::1]:8080", True), ("[::1]", True),
    ("127.0.0.1.evil.example", False), ("localhost.evil.example:80", False), ("127.0.0.1:80:90", False),
    ("127.0.0.1:http", False), ("mymac.tail1234.ts.net", False), ("192.168.1.20:8080", False), ("[::1", False),
    ("::1", False), ("", False), ("[fe80::1]:80", False),
])
def test_loopback_host_header(host: str, ok: bool) -> None:
    assert gs._is_loopback_authority(host) is ok


def _scope(peer: str, headers: List[tuple]) -> Dict[str, Any]:
    return {"client": (peer, 1), "headers": [(k.encode(), v.encode()) for k, v in headers]}


def test_direct_from_this_machine() -> None:
    direct = gs.GatewaySecurityMiddleware._direct_from_this_machine
    assert direct(_scope("127.0.0.1", [("host", "127.0.0.1:8080")])) is True
    assert direct(_scope("::ffff:127.0.0.1", [("host", "localhost:8080")])) is True
    assert direct(_scope("testclient", [("host", "127.0.0.1:8080")])) is False, "a name is never a loopback peer"
    assert direct(_scope("127.0.0.1", [])) is False, "no Host: refused"
    assert direct(_scope("127.0.0.1", [("host", "127.0.0.1:8080"), ("host", "evil.example")])) is False
    assert direct(_scope("127.0.0.1", [("host", "127.0.0.1:8080"), ("X-Forwarded-Proto", "https")])) is False


@pytest.mark.parametrize("header", [
    "CF-Connecting-IP", "Cf-Ray", "Cf-Visitor", "CDN-Loop", "X-Client-IP", "True-Client-IP", "X-Original-Forwarded-For",
    "X-Forwarded-Scheme", "X-Scheme", "X-Forwarded-Port", "X-Forwarded-Server", "Tailscale-User-Name",
    "Tailscale-Headers-Info", "Tailscale-App-Capabilities",
])
def test_every_relay_header_refuses(header: str) -> None:
    direct = gs.GatewaySecurityMiddleware._direct_from_this_machine
    assert direct(_scope("127.0.0.1", [("host", "127.0.0.1:8080"), (header, "203.0.113.9")])) is False
    assert direct(_scope("127.0.0.1", [("host", "127.0.0.1:8080"), ("user-agent", "abstractcode"), ("x-request-id", "r1")])) is True


# ---------------------------------------------------------------------------
# The proof: the gateway shows it holds the sign-in before the client sends it
# ---------------------------------------------------------------------------

PROOF = "/api/gateway/local-terminal/proof"


def _nonce() -> str:
    import base64
    import secrets

    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()


def _expected(token: str, url: str, nonce: str) -> str:
    import hashlib
    import hmac

    return hmac.new(token.encode(), f"abstractgateway.local-terminal.v1\n{url}\n{nonce}".encode(), hashlib.sha256).hexdigest()


def _prove(body: Any, *, peer: str = "127.0.0.1", host: str = "127.0.0.1:9999", headers: Optional[Dict[str, str]] = None):
    c = _client(peer, host)
    if isinstance(body, (bytes, str)):
        return c.post(PROOF, content=body, headers={"content-type": "application/json", **(headers or {})})
    return c.post(PROOF, json=body, headers=headers or {})


def test_the_proof_route_answers_this_computer_only_and_reveals_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def probe() -> Dict[str, Any]:
        doc = json.loads(_creds().read_text())
        n = _nonce()
        good = _nonce()
        return {
            "doc": doc, "nonce": n,
            "right": _prove({"nonce": n}),
            "v6": _prove({"nonce": n}, peer="::1", host="[::1]:9999"),
            # not this computer, or relayed: 404, exactly the unknown-route answer
            "lan": _prove({"nonce": n}, peer="192.168.1.30"),
            "proxied": _prove({"nonce": n}, headers={"X-Forwarded-For": "100.101.102.103"}),
            "cloudflare": _prove({"nonce": n}, headers={"CF-Connecting-IP": "198.51.100.4"}),
            "remote_host": _prove({"nonce": n}, host="mymac.tail1234.ts.net"),
            "lan_bad_body": _prove(b"nope", peer="192.168.1.30"),
            # malformed nonces: 400 (only for a caller straight from this computer)
            "short": _prove({"nonce": n[:-1]}),
            "long": _prove({"nonce": n + "A"}),
            "alphabet": _prove({"nonce": n[:-1] + "+"}),
            "padded": _prove({"nonce": n[:-1] + "="}),
            "non_canonical": _prove({"nonce": good[:-1] + ("B" if good[-1] != "B" else "C")}),
            "extra_key": _prove({"nonce": n, "url": "x"}),
            "not_string": _prove({"nonce": 43}),
            "not_json": _prove(b"{nonce"),
            "list": _prove([n]),
            "huge": _prove(('{"nonce": "' + n + '"' + " " * 2000 + "}").encode()),
            # a credentialed write through the local sign-in: its audit line names the source
            "audited": _client().post("/api/gateway/no-such-route-xyz", json={}, headers={"Authorization": f"Bearer {doc['token']}"}),
        }

    got = _serve(monkeypatch, probe)
    token, url, n = got["doc"]["token"], got["doc"]["url"], got["nonce"]
    assert got["right"].status_code == 200 and got["right"].json() == {"proof": _expected(token, url, n)}
    assert got["v6"].status_code == 200 and got["v6"].json()["proof"] == _expected(token, url, n)
    assert _expected(token, "http://127.0.0.1:9998", n) != got["right"].json()["proof"], "another url: another proof"
    assert _expected("aglocal_" + "x" * 43, url, n) != got["right"].json()["proof"], "another token: another proof"
    # the refusal is exactly what an unknown route answers (here: one reached signed in)
    assert (got["audited"].status_code, got["audited"].json()) == (404, {"detail": "Not Found"})
    for key in ("lan", "proxied", "cloudflare", "remote_host", "lan_bad_body"):
        assert (got[key].status_code, got[key].json()) == (404, {"detail": "Not Found"}), key
    for key in ("short", "long", "alphabet", "padded", "non_canonical", "extra_key", "not_string", "not_json", "list", "huge"):
        assert got[key].status_code == 400, (key, got[key].status_code, got[key].text)
    assert token not in json.dumps({k: v.text for k, v in got.items() if hasattr(v, "text")})

    audit = [json.loads(x) for x in (_data_dir() / "audit_log.jsonl").read_text().splitlines() if x.strip()]
    assert not [e for e in audit if e.get("path") == PROOF], "no audit line per proof call"
    mine = [e for e in audit if e.get("path") == "/api/gateway/no-such-route-xyz" and e.get("principal_user_id") == "admin"]
    assert mine and mine[-1]["principal_source"] == "loopback-ephemeral:local-terminal"


def test_no_local_credential_the_proof_route_is_a_404(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_bootstrap(monkeypatch)
    during = _serve(monkeypatch, lambda: (_prove({"nonce": _nonce()}), _prove(b"nope")))
    for r in during:  # a malformed body too: nothing tells that the route exists
        assert (r.status_code, r.json()) == (404, {"detail": "Not Found"})
    after = _prove({"nonce": _nonce()})  # the gateway that held one stopped: nothing in memory
    assert after.status_code == 404


def test_the_proof_is_reachable_without_sign_in_and_needs_no_role() -> None:
    from abstractgateway.security.authorization import gateway_route_authorization_requirement

    assert gateway_route_authorization_requirement(PROOF, "POST") is None
    mw = gs.GatewaySecurityMiddleware(lambda *a: None, policy=gs.GatewayAuthPolicy(enabled=True, tokens=("t",)))
    assert mw._public_auth_path(PROOF, "POST") is True and mw._public_auth_path(PROOF, "GET") is False
