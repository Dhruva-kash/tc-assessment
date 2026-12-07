"""Integration tests for the live JSON SOA client against a local SYNTHETIC mock server.

The mock reproduces the protocol behaviour observed on a real Tc2312 web tier (session check
before routing -> InvalidUserException code 1000; JSON envelope {header, body}) but all data it
returns is invented.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import build_model
from tc_assessment.audit import AuditLogger
from tc_assessment.config import LiveConfig, ScanConfig
from tc_assessment.live.client import (ConnectorUnavailable, CredentialsMissing, OperationNotAllowed,
                                       SoaServiceException, TeamcenterClient)
from tc_assessment.live.enrich import run_live
from tc_assessment.report.schema import validate
from tc_assessment.scan import run_scan

INVALID_USER = {".QName": "http://teamcenter.com/Schemas/Soa/2006-03/Exceptions.InvalidUserException",
                "code": 1000, "level": 3, "message": "User does not have a valid session."}
ACCESS_DENIED = {".QName": "http://teamcenter.com/Schemas/Soa/2006-03/Exceptions.AccessException",
                 "code": 515001, "level": 3, "message": "no access"}


class MockTC:
    def __init__(self):
        self.requests: list[tuple[str, dict]] = []
        self.script: dict[str, list] = {}   # op -> queue of (status, payload) overriding defaults
        self.expire_once = False
        self.password_seen = None
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                op = self.path.split("/JsonRestServices/", 1)[1]
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                srv.requests.append((op, body))
                status, payload, cookie = srv.respond(op, body, self.headers.get("Cookie", ""))
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if cookie:
                    self.send_header("Set-Cookie", f"JSESSIONID={cookie}; Path=/")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}/tc"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def respond(self, op, body, cookie):
        if self.script.get(op):
            status, payload = self.script[op].pop(0)
            return status, payload, None
        if op == "Core-2011-06-Session/login":
            self.password_seen = body["body"]["credentials"]["password"]
            return 200, {"serverInfo": {"Version": "synthetic"}}, "SESSION1"
        if "JSESSIONID=SESSION1" not in cookie:
            return 200, INVALID_USER, None
        if self.expire_once:
            self.expire_once = False
            return 200, INVALID_USER, None
        if op == "Core-2006-03-Session/logout":
            return 200, {}, None
        if op == "Core-2007-01-Session/getTCSessionInfo":
            return 200, {"serverVersion": "SYNTHETIC-1.0"}, None
        if op == "Core-2015-10-Session/getTypeDescriptions2":
            names = body["body"]["typeNames"]
            return 200, {"types": [{"name": n, "parentTypeName": "X", "propertyDescriptors": {"x9_supplier": {}}}
                                   for n in names if n != "X9_Form"]}, None
        if op == "Core-2008-06-DataManagement/getNRPatternsWithCounters":
            n = len(body["body"]["vAttachInfo"])
            return 200, {"patterns": [{"patternStrings": ['"X9-"nnnnn']}] * n, "preferredPattern": [""] * n,
                         "condition": ["isTrue"] * n}, None
        if op == "Cad-2007-01-StructureManagement/getRevisionRules":
            return 200, {"output": [{"revRule": {"uid": "u1"}}, {"revRule": {"uid": "u2"}}],
                         "ServiceData": {"modelObjects": {
                             "u1": {"props": {"object_name": {"uiValues": ["Latest Working (synthetic)"]}}},
                             "u2": {"props": {"object_name": {"uiValues": ["Precise Only (synthetic)"]}}}}}}, None
        if op == "Internal-BusinessModeler-2010-09-DataModelManagement/getSiteTemplateDeployInfo":
            return 200, {"siteID": "1", "siteName": "synthetic", "templatesDeployInfo": []}, None
        return 200, {"error": "unknown op"}, None

    def ops(self):
        return [op for op, _ in self.requests]

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def tc():
    m = MockTC()
    yield m
    m.close()


@pytest.fixture
def creds(monkeypatch):
    monkeypatch.setenv("TC_USERNAME", "synthetic_user")
    monkeypatch.setenv("TC_PASSWORD", "synthetic-pw-123")


def client(tc, **kw):
    cfg = LiveConfig(base_url=kw.pop("url", tc.url if tc else "http://127.0.0.1:9/tc"), timeout_s=3,
                     max_retries=kw.pop("max_retries", 2), backoff_base_s=0, **kw)
    audit = AuditLogger()
    return TeamcenterClient(cfg, audit, sleep=lambda s: None), audit


def test_login_session_cookie_and_call(tc, creds):
    c, audit = client(tc)
    c.login()
    assert c.call("Core-2007-01-Session/getTCSessionInfo", {})["serverVersion"] == "SYNTHETIC-1.0"
    c.logout()
    assert tc.ops() == ["Core-2011-06-Session/login", "Core-2007-01-Session/getTCSessionInfo",
                        "Core-2006-03-Session/logout"]
    assert tc.password_seen == "synthetic-pw-123"
    assert "synthetic-pw-123" not in json.dumps(audit.api_operations + audit.retrieval_errors)


def test_credentials_missing_sends_nothing(tc, monkeypatch):
    monkeypatch.delenv("TC_USERNAME", raising=False)
    monkeypatch.delenv("TC_PASSWORD", raising=False)
    c, _ = client(tc)
    with pytest.raises(CredentialsMissing):
        c.login()
    assert tc.requests == []


def test_unauthenticated_call_raises_invalid_user(tc):
    c, _ = client(tc)
    with pytest.raises(SoaServiceException) as e:
        c.call("Core-2007-01-Session/getTCSessionInfo", {})
    assert e.value.is_invalid_user and e.value.code == 1000


def test_write_operations_blocked_before_request(tc, creds):
    c, _ = client(tc)
    with pytest.raises(OperationNotAllowed):
        c.call("Core-2006-03-DataManagement/createObjects", {})
    with pytest.raises(OperationNotAllowed):
        c.call("Internal-BusinessModeler-2007-01-DataModelManagement/deployDataModel", {})
    assert tc.requests == []


def test_transient_errors_retried_with_backoff(tc, creds):
    tc.script["Core-2007-01-Session/getTCSessionInfo"] = [(503, {}), (503, {})]
    c, audit = client(tc, max_retries=3)
    c.login()
    assert c.call("Core-2007-01-Session/getTCSessionInfo", {})["serverVersion"] == "SYNTHETIC-1.0"
    assert c.retry_attempts == 2
    assert [o["status"] for o in audit.api_operations if o["operation"].endswith("getTCSessionInfo")] == \
           ["retry", "retry", "ok"]


def test_retries_are_bounded(tc, creds):
    tc.script["Core-2007-01-Session/getTCSessionInfo"] = [(503, {})] * 10
    c, _ = client(tc, max_retries=2)
    c.login()
    with pytest.raises(ConnectorUnavailable):
        c.call("Core-2007-01-Session/getTCSessionInfo", {})
    assert tc.ops().count("Core-2007-01-Session/getTCSessionInfo") == 3


def test_expired_session_relogin_once(tc, creds):
    c, _ = client(tc)
    c.login()
    tc.expire_once = True
    assert c.call("Core-2007-01-Session/getTCSessionInfo", {})["serverVersion"] == "SYNTHETIC-1.0"
    assert tc.ops().count("Core-2011-06-Session/login") == 2


def test_connector_unavailable(creds):
    c, _ = client(None, url="http://127.0.0.1:9/tc", max_retries=1)  # port 9: nothing listening
    with pytest.raises(ConnectorUnavailable):
        c.login()


def test_response_size_limit(tc, creds):
    tc.script["Core-2007-01-Session/getTCSessionInfo"] = [(200, {"big": "x" * 5000})]
    c, _ = client(tc, max_response_bytes=1000)
    c.login()
    with pytest.raises(SoaServiceException, match="exceeds"):
        c.call("Core-2007-01-Session/getTCSessionInfo", {})


# ------------------------------------------------------------------ full live pass
def _scan(tmp_path, tc, **live_kw):
    cfg = ScanConfig(model_dir=build_model(tmp_path), output_dir=tmp_path / "out",
                     live=LiveConfig(enabled=True, base_url=tc.url if tc else "http://127.0.0.1:9/tc",
                                     timeout_s=3, max_retries=0, backoff_base_s=0, **live_kw))
    return run_scan(cfg)


def test_live_pass_enriches_report(tmp_path, tc, creds):
    a = _scan(tmp_path, tc)["assessment"]
    lv = a["live_verification"]
    assert lv["authenticated"] and lv["server_version"] == "SYNTHETIC-1.0"
    assert a["environment"]["teamcenter_version"] == "SYNTHETIC-1.0"
    assert a["summary"]["revision_selection_rule_count"] == 2
    assert [r["name"] for r in a["inventory"]["revision_selection_rules"]] == \
           ["Latest Working (synthetic)", "Precise Only (synthetic)"]
    # X9_Form omitted by the mock -> mismatch surfaced, not hidden
    assert any(f["code"] == "LIVE_MISMATCH" and f["subject"] == "X9_Form" for f in a["validation"]["errors"])
    assert a["validation"]["count_reconciliation_passed"] is True
    assert "Core-2006-03-Session/logout" in tc.ops()
    # schemes come from templates (none in the synthetic model) and selection rules from the server,
    # so the revision category - and with it the whole scan - is complete
    assert a["summary"]["revision_scheme_count"] == 0
    assert a["status"]["categories"]["revision_rules"]["status"] == "completed"
    assert a["status"]["overall"] == "completed"
    assert {c["operation"]: c["status"] for c in a["capabilities"] if c.get("operation")}[
        "Cad-2007-01-StructureManagement/getRevisionRules"] == "ok"
    assert validate({"assessment": a}) == []


def test_live_permission_failure_is_partial_not_hidden(tmp_path, tc, creds):
    tc.script["Cad-2007-01-StructureManagement/getRevisionRules"] = [(200, ACCESS_DENIED)]
    a = _scan(tmp_path, tc)["assessment"]
    assert a["live_verification"]["missing_permissions"] == ["Cad-2007-01-StructureManagement/getRevisionRules"]
    assert any(f["code"] == "PERMISSION_DENIED" for f in a["validation"]["errors"])
    assert a["summary"]["revision_selection_rule_count"] is None
    assert a["validation"]["permissions_verified"] is False
    # template-derived categories are preserved
    assert a["summary"]["custom_item_type_count"] == 2


def test_live_connector_unavailable_keeps_template_results(tmp_path, creds):
    a = _scan(tmp_path, None)["assessment"]
    assert a["live_verification"]["authenticated"] is False
    assert a["live_verification"]["operations"]["Core-2011-06-Session/login"] == "unavailable"
    assert a["summary"]["custom_item_type_count"] == 2
    assert a["summary"]["revision_selection_rule_count"] is None


def test_live_inconsistent_metadata_shape_recorded(tmp_path, tc, creds):
    tc.script["Core-2015-10-Session/getTypeDescriptions2"] = [(200, {"unexpected": True})]
    a = _scan(tmp_path, tc)["assessment"]
    assert a["live_verification"]["type_checks"][0]["status"] == "unrecognized_response_shape"


def test_run_live_without_credentials(tc, monkeypatch):
    monkeypatch.delenv("TC_USERNAME", raising=False)
    monkeypatch.delenv("TC_PASSWORD", raising=False)
    out = run_live(LiveConfig(enabled=True, base_url=tc.url), AuditLogger(), {}, [])
    assert out["operations"]["Core-2011-06-Session/login"] == "credentials_missing" and tc.requests == []
