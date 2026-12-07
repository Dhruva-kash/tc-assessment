"""Web tier discovery: URL clean-up, install-file candidates, credential-free probe, and the dashboard
correcting a wrong address. All servers and install folders here are SYNTHETIC."""

from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import build_model
from test_dashboard import dash, req  # noqa: F401  (fixtures/helpers)
from test_live_client import MockTC
from tc_assessment.live import discover as d


@pytest.fixture
def tc():
    m = MockTC()
    yield m
    m.close()


@pytest.fixture
def not_tc():
    """An HTTP server that is not Teamcenter: 404 for everything (like a wrong web app name)."""
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.send_response(404)
            self.send_header("Content-Length", "9")
            self.end_headers()
            self.wfile.write(b"Not Found")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/tc"
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def no_default_ports(monkeypatch):
    # Keep the tests off real local ports (a real Teamcenter may be running on this machine).
    monkeypatch.setattr(d, "default_candidates", lambda: [])
    monkeypatch.delenv("TC_ROOT", raising=False)


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def fake_install(tmp_path, server_url: str):
    """<inst>/tc_data/model plus <inst>/tc_root with the files a Teamcenter installer writes."""
    model = build_model(tmp_path / "inst" / "tc_data")
    root = tmp_path / "inst" / "tc_root"
    (root / "midtierservers").mkdir(parents=True)
    (root / "midtierservers" / "midtierservers.properties").write_text(
        "httpServerCount=1\nHTTP_SERVER_1.NAME=TcWeb1\nHTTP_SERVER_1.URI=" + server_url.replace(":", "\\:") + "\n",
        encoding="latin-1")
    cfg = root / "portal" / "plugins" / "configuration"
    cfg.mkdir(parents=True)
    (cfg / "site_specific.properties").write_text("# synthetic\nDEFAULT_SERVER.URI=http://synthetic-host:7001/tc\n",
                                                  encoding="latin-1")
    (root / "web" / "Teamcenter1" / "deployment").mkdir(parents=True)
    (root / "web" / "Teamcenter1" / "deployment" / "tc2512.war").write_bytes(b"")
    return model


@pytest.mark.parametrize("raw,expected", [
    ("server:8080", "http://server:8080/tc"),
    ("http://server:8080/tc/", "http://server:8080/tc"),
    ("http://server:8080/tc/JsonRestServices/Core-2011-06-Session/login", "http://server:8080/tc"),
    ("https://aw.example:3000/#/showHome", "https://aw.example:3000/tc"),
    ("http://server:7001/tc2512/webclient", "http://server:7001/tc2512"),
    ("  ", ""),
])
def test_normalize_url(raw, expected):
    assert d.normalize_url(raw) == expected


def test_candidates_from_install_files(tmp_path):
    model = fake_install(tmp_path, "http://synthetic-web:8080/tc")
    cands = d.candidates_from_install(model)
    urls = [u for u, _ in cands]
    assert urls[0] == "http://synthetic-web:8080/tc"                       # midtierservers, unescaped
    assert "http://synthetic-host:7001/tc" in urls                         # rich client site_specific
    assert "http://localhost:8080/tc2512" in urls                          # war name -> web app path
    assert any("midtierservers.properties" in s for _, s in cands)


def test_probe_recognises_teamcenter_without_credentials(tc, not_tc):
    ok = d.probe(tc.url)
    assert ok["ok"] and not ok["sso"]
    assert tc.ops() == ["Core-2007-01-Session/getTCSessionInfo"]
    assert "credentials" not in json.dumps(tc.requests)
    assert d.probe(not_tc) == {"url": not_tc, "ok": False, "sso": False,
                               "result": "HTTP 404 (nothing at this address)"}
    assert d.probe(f"http://127.0.0.1:{_closed_port()}/tc")["result"] == "no server answering"


def test_probe_detects_sso(tc):
    tc.script["Core-2007-01-Session/getTCSessionInfo"] = [(200, {
        ".QName": "http://teamcenter.com/Schemas/Soa/2006-03/Exceptions.InvalidUserException",
        "code": 1000, "ssoServerURL": "https://sso.synthetic/login", "message": "no session"})]
    assert d.probe(tc.url)["sso"] is True


def test_discover_prefers_entered_then_install(tmp_path, tc, not_tc):
    model = fake_install(tmp_path, tc.url)
    r = d.discover(model, typed_url=not_tc, timeout=2)
    assert r["tried"][0]["source"] == "entered" and not r["tried"][0]["ok"]
    assert r["found"][0]["url"] == tc.url


def test_dashboard_corrects_wrong_address(dash, tc, not_tc, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.delenv("TC_USERNAME", raising=False)
    monkeypatch.delenv("TC_PASSWORD", raising=False)
    model = fake_install(tmp_path, tc.url)
    status, body = req(dash, f"/api/discover?model_dir={model}")
    assert status == 200 and json.loads(body)["found"][0]["url"] == tc.url

    status, _ = req(dash, "/api/scan", {"model_dir": str(model), "live": True, "tc_url": not_tc,
                                        "username": "form_user", "password": "form-pw-321",
                                        "output_root": str(tmp_path / "out")})
    assert status == 200
    deadline = time.time() + 60
    while time.time() < deadline:
        snap = json.loads(req(dash, "/api/status")[1])
        if snap["state"] != "running":
            break
        time.sleep(0.2)
    assert snap["state"] == "done", snap
    lv = json.loads(req(dash, "/api/report")[1])["assessment"]["live_verification"]
    assert lv["authenticated"]
    ac = lv["address_check"]
    assert ac["auto_found"] and ac["entered"] == not_tc and ac["used"] == tc.url
    assert "404" in ac["entered_result"]
    out = list((tmp_path / "out").rglob("*.*"))
    assert all("form-pw-321" not in f.read_text(encoding="utf-8") for f in out)


def test_login_404_is_reported_as_wrong_address(dash, not_tc, tmp_path, monkeypatch):  # noqa: F811
    model = build_model(tmp_path / "solo" / "tc_data")   # no install files -> nothing to fall back to
    status, _ = req(dash, "/api/scan", {"model_dir": str(model), "live": True, "tc_url": not_tc,
                                        "username": "u", "password": "p", "output_root": str(tmp_path / "out")})
    assert status == 200
    deadline = time.time() + 60
    while time.time() < deadline:
        snap = json.loads(req(dash, "/api/status")[1])
        if snap["state"] != "running":
            break
        time.sleep(0.2)
    lv = json.loads(req(dash, "/api/report")[1])["assessment"]["live_verification"]
    assert lv["operations"]["Core-2011-06-Session/login"] == "unavailable"
    assert "No Teamcenter web service" in lv["errors"][0]["error"]
