"""Dashboard: interactive credentials, request guards and an end-to-end scan through the HTTP API.

All Teamcenter traffic goes to the SYNTHETIC mock server from test_live_client; the model is synthetic too.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from conftest import build_model
from test_live_client import MockTC, client  # noqa: F401  (fixture helpers)
from tc_assessment.dashboard.server import DashboardServer
from tc_assessment.live.client import CredentialsMissing, credentials_from_values


@pytest.fixture
def tc():
    m = MockTC()
    yield m
    m.close()


@pytest.fixture
def dash():
    srv = DashboardServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def req(srv, path, body=None, token=True, host=None):
    r = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}",
                               data=None if body is None else json.dumps(body).encode(),
                               method="GET" if body is None else "POST")
    if token:
        r.add_header("X-Token", srv.token)
    if host:
        r.add_header("Host", host)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_interactive_credentials_used_instead_of_env(tc, monkeypatch):
    monkeypatch.delenv("TC_USERNAME", raising=False)
    monkeypatch.delenv("TC_PASSWORD", raising=False)
    c, audit = client(tc)
    c._credentials = lambda: credentials_from_values("form_user", "form-pw-456")
    c.login()
    assert tc.password_seen == "form-pw-456"
    assert "form-pw-456" not in json.dumps(audit.api_operations + audit.retrieval_errors)


def test_interactive_credentials_require_user_and_password():
    with pytest.raises(CredentialsMissing):
        credentials_from_values("user", "")


def test_requests_without_token_or_with_foreign_host_are_refused(dash):
    assert req(dash, "/api/defaults", token=False)[0] == 403
    assert req(dash, "/api/defaults", host="evil.example:80")[0] == 403
    assert req(dash, "/", token=False)[0] == 403
    status, body = req(dash, f"/?t={dash.token}", token=False)
    assert status == 200 and dash.token.encode() in body


def test_scan_rejects_bad_settings(dash, tmp_path):
    status, body = req(dash, "/api/scan", {"model_dir": str(tmp_path / "missing")})
    assert status == 400 and b"master.xml" in body
    model = build_model(tmp_path)
    status, body = req(dash, "/api/scan", {"model_dir": str(model), "live": True})
    assert status == 400 and b"password" in body


def test_end_to_end_live_scan_through_api(dash, tc, tmp_path, monkeypatch):
    monkeypatch.delenv("TC_USERNAME", raising=False)
    monkeypatch.delenv("TC_PASSWORD", raising=False)
    model = build_model(tmp_path)
    status, _ = req(dash, "/api/scan", {"model_dir": str(model), "live": True, "tc_url": tc.url,
                                        "username": "form_user", "password": "form-pw-789",
                                        "output_root": str(tmp_path / "out")})
    assert status == 200
    deadline = time.time() + 60
    while time.time() < deadline:
        snap = json.loads(req(dash, "/api/status")[1])
        if snap["state"] != "running":
            break
        time.sleep(0.2)
    assert snap["state"] == "done", snap
    report = json.loads(req(dash, "/api/report")[1])
    lv = report["assessment"]["live_verification"]
    assert lv["authenticated"] and lv["server_version"] == "SYNTHETIC-1.0"
    assert tc.password_seen == "form-pw-789"
    # the password never reaches the written reports
    out_files = list((tmp_path / "out").rglob("*.*"))
    assert len(out_files) == 4
    assert all("form-pw-789" not in f.read_text(encoding="utf-8") for f in out_files)
    status, body = req(dash, "/api/file?name=summary")
    assert status == 200 and body.startswith(b"# Teamcenter")
    assert req(dash, "/api/file?name=../../etc")[0] == 404
