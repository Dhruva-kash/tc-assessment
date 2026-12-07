"""Local dashboard server.

Serves a single page on 127.0.0.1 that collects the scan settings and the Teamcenter login, runs the
scan in a background thread and renders the report. Security model:

* binds to the loopback interface only, on a random free port;
* every request must carry the per-launch random token (query ``t`` for the page, ``X-Token`` header for
  the API) and a loopback ``Host`` header, so other local pages cannot drive it (CSRF / DNS rebinding);
* credentials live only in the request handler's memory for the duration of one scan. They are never
  written to the environment, disk, logs or the report.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import secrets
import string
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..config import LiveConfig, ScanConfig
from ..live.client import credentials_from_values
from ..live.discover import discover, normalize_url, probe
from ..report.exporter import FILES, export
from ..scan import run_scan

log = logging.getLogger(__name__)

DEFAULT_STANDARD_TEMPLATES = ["aut0authorizationaws"]
MAX_BODY = 64 * 1024


def _resource(name: str) -> Path:
    # PyInstaller unpacks data files under sys._MEIPASS; from source they sit next to this module.
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "tc_assessment" / "dashboard" / name
    return Path(__file__).parent / name


# ---------------------------------------------------------------------------------------------- defaults
def _drives() -> list[str]:
    if os.name != "nt":
        return ["/"]
    return [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]


def find_model_dirs() -> list[str]:
    found: list[str] = []
    tc_data = os.environ.get("TC_DATA")
    if tc_data:
        found.append(os.path.join(tc_data, "model"))
    for drive in _drives():
        for pattern in ("SIEMENS*/*/tc_data/model", "Siemens/*/tc_data/model", "SIEMENS*/tc_data/model",
                        "Program Files/Siemens/*/tc_data/model", "PLM/*/tc_data/model"):
            found.extend(glob.glob(os.path.join(drive, pattern)))
    seen, out = set(), []
    for p in found:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen and os.path.isfile(os.path.join(p, "master.xml")):
            seen.add(key)
            out.append(os.path.abspath(p))
    return out


def find_bmide_projects(model_dirs: list[str]) -> list[str]:
    roots = set()
    for m in model_dirs:
        # <install>/tc_data/model -> <install>/BMIDE/*
        roots.add(str(Path(m).parent.parent / "BMIDE"))
    out = []
    for r in sorted(roots):
        for p in sorted(glob.glob(os.path.join(r, "*"))):
            if os.path.isfile(os.path.join(p, "extensions", "dependency.xml")):
                out.append(os.path.abspath(p))
    return out


def _documents_folder() -> Path:
    """The user's real Documents folder (often redirected to OneDrive on company laptops)."""
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_PERSONAL = 5 (Documents); SHGFP_TYPE_CURRENT = 0 follows folder redirection.
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def default_output_root() -> Path:
    docs = _documents_folder()
    return (docs if docs.is_dir() else Path.home()) / "TC Assessment"


def defaults() -> dict:
    models = find_model_dirs()
    return {
        "model_dir_candidates": models,
        "model_dir": models[0] if models else "",
        "bmide_project_candidates": find_bmide_projects(models),
        "tc_url": os.environ.get("TC_URL", ""),
        "standard_templates": DEFAULT_STANDARD_TEMPLATES,
        "output_root": str(default_output_root()),
        "environment_name": os.environ.get("COMPUTERNAME", ""),
    }


# ---------------------------------------------------------------------------------------------- scan job
class _ProgressHandler(logging.Handler):
    def __init__(self, job: "ScanJob") -> None:
        super().__init__(logging.INFO)
        self.job = job

    def emit(self, record: logging.LogRecord) -> None:
        self.job.progress(record.getMessage())


class ScanJob:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state = "idle"          # idle | running | done | error
        self.messages: list[str] = []
        self.error: str | None = None
        self.report: dict | None = None
        self.output_dir: Path | None = None
        self.started: float | None = None

    def progress(self, msg: str) -> None:
        with self.lock:
            self.messages.append(msg)
            del self.messages[:-200]

    def snapshot(self) -> dict:
        with self.lock:
            return {"state": self.state, "messages": self.messages[-12:], "error": self.error,
                    "output_dir": str(self.output_dir) if self.output_dir else None,
                    "elapsed_s": round(time.time() - self.started, 1) if self.started else None,
                    "has_report": self.report is not None}

    def start(self, settings: dict) -> str | None:
        """Validates settings and starts the scan; returns an error message instead when invalid."""
        model_dir = Path(str(settings.get("model_dir", "")).strip().strip('"'))
        if not str(model_dir) or not (model_dir / "master.xml").is_file():
            return f"Model folder not found or has no master.xml: {model_dir}"
        projects = []
        for p in settings.get("bmide_projects") or []:
            p = str(p).strip().strip('"')
            if p:
                if not (Path(p) / "extensions" / "dependency.xml").is_file():
                    return f"Not a BMIDE project folder (no extensions\\dependency.xml): {p}"
                projects.append(Path(p))
        live = bool(settings.get("live"))
        user, password = settings.get("username", ""), settings.get("password", "")
        if live and (not user or not password):
            return "Enter your Teamcenter user name and password, or switch off the live check."
        tc_url = normalize_url(str(settings.get("tc_url") or ""))
        if tc_url and not tc_url.lower().startswith(("http://", "https://")):
            return "The Teamcenter URL must start with http:// or https://"
        verify_tls = not bool(settings.get("insecure_tls"))

        with self.lock:
            if self.state == "running":
                return "A scan is already running."
            self.state, self.messages, self.error, self.report = "running", [], None, None
            self.started = time.time()
            self.output_dir = Path(settings.get("output_root") or default_output_root()) / \
                datetime.now().strftime("scan_%Y%m%d_%H%M%S")

        live_cfg = LiveConfig.from_env(base_url=tc_url or None)
        live_cfg.enabled = live
        if not verify_tls:
            live_cfg.verify_tls = False
        cfg = ScanConfig(
            model_dir=model_dir, bmide_projects=projects, output_dir=self.output_dir,
            environment_name=(settings.get("environment_name") or None),
            custom_templates={t.strip() for t in settings.get("custom_templates") or [] if t.strip()},
            standard_templates={t.strip() for t in settings.get("standard_templates") or [] if t.strip()},
            live=live_cfg,
        )
        group, role = settings.get("group", ""), settings.get("role", "")
        creds = (lambda: credentials_from_values(user, password, group, role)) if live else None
        threading.Thread(target=self._run, args=(cfg, creds, bool(tc_url)), daemon=True).start()
        return None

    def _check_address(self, cfg: ScanConfig, typed: bool) -> dict:
        """Confirms the web tier URL before logging in; finds the right one when it does not answer."""
        url, verify = cfg.live.base_url, cfg.live.verify_tls
        check = {"entered": url if typed else None, "used": url, "entered_result": None,
                 "auto_found": False, "sso": False, "tried": []}
        if typed:
            self.progress(f"Checking the Teamcenter address {url}…")
            first = probe(url, verify_tls=verify)
            check["entered_result"] = first["result"]
            if first["ok"]:
                check["sso"] = first["sso"]
                return check
            self.progress(f"No Teamcenter web tier at {url}: {first['result']}. Searching this computer's "
                          "Teamcenter settings for the right address…")
        else:
            self.progress("Looking for the Teamcenter web tier…")
        found = discover(cfg.model_dir, url if typed else None, verify_tls=verify)
        check["tried"] = [{"url": t["url"], "source": t["source"], "result": t["result"]} for t in found["tried"]]
        if found["found"]:
            best = found["found"][0]
            cfg.live.base_url = check["used"] = best["url"]
            check["auto_found"], check["sso"] = True, best["sso"]
            self.progress(f"Found Teamcenter at {best['url']} (from {best['source']})")
        else:
            self.progress("Could not find a Teamcenter web tier automatically.")
        return check

    def _run(self, cfg: ScanConfig, creds, typed_url: bool = True) -> None:
        handler = _ProgressHandler(self)
        root = logging.getLogger("tc_assessment")
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        try:
            address = self._check_address(cfg, typed_url) if cfg.live.enabled else None
            self.progress("Reading deployed templates…")
            report = run_scan(cfg, threading.Event(), credentials=creds)
            if address is not None:
                report["assessment"]["live_verification"]["address_check"] = address
            if cfg.live.enabled:
                self.progress("Live checks finished")
            result = export(report, cfg.output_dir)
            report["_dashboard"] = {"output_dir": str(cfg.output_dir), "files": result["paths"],
                                    "schema_errors": len(result["schema_errors"])}
            with self.lock:
                self.report, self.state = report, "done"
        except Exception as exc:  # surface any failure in the UI instead of a dead console
            log.debug("scan failed", exc_info=True)
            with self.lock:
                self.state, self.error = "error", f"{type(exc).__name__}: {exc}"
                self.messages.append(traceback.format_exc(limit=3))
        finally:
            creds = None
            root.removeHandler(handler)


# ---------------------------------------------------------------------------------------------- http
class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.token = secrets.token_urlsafe(24)
        self.job = ScanJob()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/?t={self.token}"


class Handler(BaseHTTPRequestHandler):
    server: DashboardServer

    def log_message(self, fmt, *args):  # keep the console quiet; never log request bodies
        pass

    # -- guards
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        port = self.server.server_port
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _token_ok(self, query: dict) -> bool:
        supplied = self.headers.get("X-Token") or (query.get("t") or [""])[0]
        return secrets.compare_digest(supplied, self.server.token)

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _guard(self) -> dict | None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        if not self._host_ok() or not self._token_ok(query):
            self._send(HTTPStatus.FORBIDDEN, b"Forbidden. Open the link printed in the TC Assessment window.",
                       "text/plain; charset=utf-8")
            return None
        return {"path": parsed.path, "query": query}

    # -- routes
    def do_GET(self):
        req = self._guard()
        if req is None:
            return
        path, job = req["path"], self.server.job
        if path == "/":
            html = _resource("index.html").read_text(encoding="utf-8").replace("__TOKEN__", self.server.token)
            self._send(200, html.encode("utf-8"), "text/html; charset=utf-8",
                       {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                   "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                                                   "frame-ancestors 'none'"})
        elif path == "/api/defaults":
            self._json(defaults())
        elif path == "/api/discover":
            q = req["query"]
            model_dir = (q.get("model_dir") or [""])[0] or None
            url = (q.get("url") or [""])[0] or None
            verify = (q.get("insecure_tls") or ["0"])[0] != "1"
            self._json(discover(model_dir, url, verify_tls=verify))
        elif path == "/api/status":
            self._json(job.snapshot())
        elif path == "/api/report":
            with job.lock:
                report = job.report
            self._json(report if report else {"error": "no report yet"}, 200 if report else 404)
        elif path == "/api/file":
            name = (req["query"].get("name") or [""])[0]
            with job.lock:
                out = job.output_dir if job.report else None
            if name not in FILES or out is None:
                self._json({"error": "unknown file"}, 404)
                return
            p = out / FILES[name]
            ctype = "text/markdown; charset=utf-8" if p.suffix == ".md" else "application/json; charset=utf-8"
            self._send(200, p.read_bytes(), ctype, {"Content-Disposition": f'attachment; filename="{p.name}"'})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        req = self._guard()
        if req is None:
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._json({"error": "request too large"}, 413)
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._json({"error": "invalid JSON"}, 400)
            return
        path, job = req["path"], self.server.job
        if path == "/api/scan":
            err = job.start(body)
            body = None  # drop the password reference held by this handler
            self._json({"ok": err is None, "error": err}, 200 if err is None else 400)
        elif path == "/api/open-folder":
            with job.lock:
                out = job.output_dir
            if out and out.is_dir() and os.name == "nt":
                os.startfile(str(out))  # noqa: S606 - opens Explorer on our own output folder
                self._json({"ok": True})
            else:
                self._json({"ok": False, "error": "no results folder yet"}, 404)
        elif path == "/api/shutdown":
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._json({"error": "not found"}, 404)


def main(argv: list[str] | None = None) -> int:
    import argparse
    p = argparse.ArgumentParser(prog="TC-Assessment", description="Teamcenter assessment dashboard")
    p.add_argument("--port", type=int, default=0, help="local port (default: random free port)")
    p.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    server = DashboardServer(args.port)
    print("Teamcenter Assessment dashboard")
    print("================================")
    print(f"Open this link if the browser did not open by itself:\n\n  {server.url}\n")
    print("Keep this window open while you use the dashboard. Close it (or click Quit) to exit.", flush=True)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(server.url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
