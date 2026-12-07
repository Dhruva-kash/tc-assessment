"""TeamcenterClient: minimal, read-only Teamcenter JSON SOA client (``/tc/JsonRestServices``).

Verified against the reference install (Tc2312 web tier on Tomcat):

* ``POST {base}/JsonRestServices/<Library>-<yyyy>-<mm>-<Service>/<operation>`` with body
  ``{"header": {"state": {}, "policy": {}}, "body": {...}}``.
* Unauthenticated calls return ``{".QName": "...InvalidUserException", "code": 1000, ...}``.
* ``Core-2011-06-Session/login`` with empty credentials returns ``InvalidCredentialsException``
  (code 1007). The ``Credentials`` struct fields (user, password, group, role, locale,
  descrimator) come from the model's ``Teamcenter::Soa::Core::_2011_06::Session::Credentials``.

The server checks the session before routing, so whether an operation version exists can only
be confirmed with an authenticated session; every operation records whether it succeeded.

Only operations in ``READ_ONLY_OPERATIONS`` can be invoked; anything else raises before a
request is sent. Credentials are read from the environment at login and never stored on the
instance, logged, or written to reports.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.request

from ..audit import AuditLogger, sanitize
from ..config import LiveConfig

READ_ONLY_OPERATIONS = frozenset({
    "Core-2011-06-Session/login",
    "Core-2006-03-Session/logout",
    "Core-2007-01-Session/getTCSessionInfo",
    "Core-2015-10-Session/getTypeDescriptions2",
    "Core-2008-06-DataManagement/getNRPatternsWithCounters",
    "Cad-2007-01-StructureManagement/getRevisionRules",
    "Internal-BusinessModeler-2010-09-DataModelManagement/getSiteTemplateDeployInfo",
})

INVALID_USER_CODE = 1000
TRANSIENT_HTTP = {429, 502, 503, 504}


class ConnectorUnavailable(Exception):
    """Server not reachable (connection refused, DNS, TLS failure, timeouts after retries)."""


class CredentialsMissing(Exception):
    pass


class SoaServiceException(Exception):
    def __init__(self, qname: str, code: int | None, message: str) -> None:
        super().__init__(f"{qname.rsplit('.', 1)[-1]} ({code}): {message}")
        self.qname = qname
        self.code = code
        self.message = message

    @property
    def is_invalid_user(self) -> bool:
        return self.code == INVALID_USER_CODE or self.qname.endswith("InvalidUserException")

    @property
    def is_permission(self) -> bool:
        return "Access" in self.qname or "Permission" in self.qname or "Privilege" in self.qname


class OperationNotAllowed(Exception):
    pass


class Cancelled(Exception):
    pass


def credentials_from_env() -> dict:
    user = os.environ.get("TC_USERNAME")
    pwd = os.environ.get("TC_PASSWORD")
    pwd_file = os.environ.get("TC_PASSWORD_FILE")
    if pwd is None and pwd_file:
        with open(pwd_file, encoding="utf-8") as f:
            pwd = f.read().rstrip("\r\n")
    if not user or pwd is None:
        raise CredentialsMissing("set TC_USERNAME and TC_PASSWORD (or TC_PASSWORD_FILE)")
    return {"user": user, "password": pwd, "group": os.environ.get("TC_GROUP", ""),
            "role": os.environ.get("TC_ROLE", ""), "locale": os.environ.get("TC_LOCALE", ""),
            "descrimator": "tc_assessment"}


def credentials_from_values(user: str, password: str, group: str = "", role: str = "") -> dict:
    """Credentials supplied interactively (e.g. the dashboard login form) instead of the environment."""
    if not user or not password:
        raise CredentialsMissing("enter a Teamcenter user name and password")
    return {"user": user, "password": password, "group": group or "", "role": role or "",
            "locale": os.environ.get("TC_LOCALE", ""), "descrimator": "tc_assessment"}


class TeamcenterClient:
    def __init__(self, cfg: LiveConfig, audit: AuditLogger, cancel: threading.Event | None = None,
                 opener: urllib.request.OpenerDirector | None = None, sleep=time.sleep,
                 credentials=None) -> None:
        self.cfg = cfg
        self.audit = audit
        self.cancel = cancel or threading.Event()
        self._sleep = sleep
        # Optional zero-argument callable returning a credentials dict; read once, at login only.
        self._credentials = credentials
        self._logged_in = False
        self.retry_attempts = 0
        if opener is None:
            from .discover import build_opener
            opener = build_opener(cfg.base_url, cfg.verify_tls, cfg.ca_bundle,
                                  urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self._opener = opener

    # ------------------------------------------------------------------ session
    def login(self) -> dict:
        creds = self._credentials() if self._credentials else credentials_from_env()
        try:
            resp = self._post("Core-2011-06-Session/login", {"credentials": creds}, policy=None, log_body=False)
        finally:
            creds = None  # drop reference promptly
        self._logged_in = True
        return resp

    def logout(self) -> None:
        if not self._logged_in:
            return
        try:
            self._post("Core-2006-03-Session/logout", {}, policy=None)
        except Exception as exc:  # logout failure must not mask scan results
            self.audit.record_error("live", "logout", str(exc))
        self._logged_in = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.logout()

    # ------------------------------------------------------------------ calls
    def call(self, operation: str, body: dict, policy: dict | None = None) -> dict:
        try:
            return self._post(operation, body, policy)
        except SoaServiceException as exc:
            if exc.is_invalid_user and self._logged_in:
                # Session expired: one re-login, then a single retry.
                self.audit.record_operation(operation, "soa", "session_expired_relogin")
                self._logged_in = False
                self.login()
                return self._post(operation, body, policy)
            raise

    def _post(self, operation: str, body: dict, policy: dict | None, log_body: bool = True) -> dict:
        if operation not in READ_ONLY_OPERATIONS:
            raise OperationNotAllowed(f"{operation} is not in the read-only allowlist")
        url = f"{self.cfg.base_url}/JsonRestServices/{operation}"
        payload = json.dumps({"header": {"state": {}, "policy": policy or {}}, "body": body}).encode("utf-8")
        self.audit.register_endpoint(operation)
        attempt = 0
        while True:
            if self.cancel.is_set():
                raise Cancelled(operation)
            attempt += 1
            started = time.monotonic()
            try:
                req = urllib.request.Request(url, data=payload, method="POST",
                                             headers={"Content-Type": "application/json", "Accept": "application/json"})
                with self._opener.open(req, timeout=self.cfg.timeout_s) as resp:
                    raw = resp.read(self.cfg.max_response_bytes + 1)
                if len(raw) > self.cfg.max_response_bytes:
                    raise SoaServiceException("ResponseTooLarge", None,
                                              f"response exceeds {self.cfg.max_response_bytes} bytes")
                data = _parse(raw)
                _raise_if_exception(data)
                self.audit.record_operation(operation, "soa", "ok", attempt=attempt,
                                            elapsed_s=round(time.monotonic() - started, 3),
                                            request_keys=sorted(body) if log_body else ["<credentials>"])
                return data
            except urllib.error.HTTPError as exc:
                retriable = exc.code in TRANSIENT_HTTP
                detail = f"HTTP {exc.code}"
                if not retriable:
                    # Service exceptions can arrive with a 4xx/500 status; surface them as such.
                    try:
                        data = _parse(exc.read(self.cfg.max_response_bytes))
                        _raise_if_exception(data)
                    except SoaServiceException as soa:
                        self.audit.record_operation(operation, "soa", "service_exception", attempt=attempt,
                                                    error=str(soa))
                        raise
                    except ValueError:
                        pass
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                retriable = True
                detail = f"{type(exc).__name__}: {getattr(exc, 'reason', exc)}"
            except SoaServiceException as exc:
                self.audit.record_operation(operation, "soa", "service_exception", attempt=attempt, error=str(exc))
                raise
            if not retriable or attempt > self.cfg.max_retries:
                self.audit.record_operation(operation, "soa", "failed", attempt=attempt, error=detail)
                if retriable:
                    raise ConnectorUnavailable(f"{operation}: {detail} after {attempt} attempt(s)")
                raise SoaServiceException("HTTPError", None, detail)
            self.retry_attempts += 1
            delay = self.cfg.backoff_base_s * (2 ** (attempt - 1))
            self.audit.record_operation(operation, "soa", "retry", attempt=attempt, error=detail, backoff_s=delay)
            self._sleep(delay)


def _parse(raw: bytes) -> dict:
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return {}
    if text.startswith("<"):
        # e.g. logout returns an empty XML ServiceData document.
        return {"_xml": True}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("unexpected JSON root")
    return data


def _raise_if_exception(data: dict) -> None:
    qname = data.get(".QName", "")
    if "Exception" in qname:
        raise SoaServiceException(qname, data.get("code"), sanitize(data.get("message", "")))


def partial_errors(data: dict) -> list[dict]:
    sd = data.get("ServiceData") or data.get("serviceData") or {}
    out = []
    for pe in sd.get("partialErrors", []) or []:
        for ev in pe.get("errorValues", []) or []:
            out.append({"code": ev.get("code"), "level": ev.get("level"), "message": ev.get("message")})
    return out


def model_objects(data: dict) -> dict:
    sd = data.get("ServiceData") or data.get("serviceData") or {}
    return sd.get("modelObjects", {}) or {}
