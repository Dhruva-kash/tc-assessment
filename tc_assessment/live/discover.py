"""Finds the Teamcenter web tier URL without credentials.

Every installation records its web tier address in files the installer writes:

* ``<TC_ROOT>/midtierservers/midtierservers.properties``  (``HTTP_SERVER_n.URI``)
* ``<TC_ROOT>/portal/plugins/configuration/site_specific.properties`` and
  ``client_specific.properties``  (``DEFAULT_SERVER.URI``, ``HTTP_SERVER_n.URI``)
* ``<TC_ROOT>/web/*/deployment/*.war``  (the web application name, usually ``tc``)

Candidates from those files come first, then common defaults. Each candidate is checked with one
unauthenticated ``Session/getTCSessionInfo`` call: a real web tier answers with an
``InvalidUserException`` (code 1000) JSON document, which also tells whether the site uses SSO.
Nothing is logged in and no credentials are sent.
"""

from __future__ import annotations

import json
import os
import re
import socket
import ssl
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

PROBE_OPERATION = "Core-2007-01-Session/getTCSessionInfo"
URI_KEY = re.compile(r"^(?:HTTP_SERVER_\d+\.URI|DEFAULT_SERVER\.URI|preferred4TierServerUrlForMSOfficeClient)$")
COMMON_PORTS = (8080, 7001, 3000, 8000, 80, 9090, 8001)
MAX_CANDIDATES = 40


# ---------------------------------------------------------------------------------------------- urls
def normalize_url(url: str) -> str:
    """Turns what a user is likely to paste into a web tier base URL (``scheme://host:port/<app>``)."""
    url = (url or "").strip().strip('"')
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    u = urlparse(url)
    path = u.path or ""
    # Cut anything after the web application name: /tc/JsonRestServices/..., /tc/webclient, /#/...
    for marker in ("/JsonRestServices", "/RestServices", "/webclient", "/controller", "/aw"):
        i = path.lower().find(marker.lower())
        if i >= 0:
            path = path[:i]
    path = path.rstrip("/")
    if not path:
        path = "/tc"
    return f"{u.scheme.lower()}://{u.netloc}{path}"


def _read_properties(path: Path) -> dict[str, str]:
    out = {}
    try:
        text = path.read_text(encoding="latin-1")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#!" or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().replace("\\:", ":").replace("\\=", "=").replace("\\\\", "\\")
    return out


def tc_roots(model_dir: str | os.PathLike | None) -> list[Path]:
    """Folders that may be TC_ROOT: the TC_ROOT variable and the folders next to ``tc_data``."""
    roots: list[Path] = []
    if os.environ.get("TC_ROOT"):
        roots.append(Path(os.environ["TC_ROOT"]))
    if model_dir:
        base = Path(model_dir).resolve().parent.parent  # <install>/tc_data/model -> <install>
        roots.append(base)
        try:
            roots.extend(p for p in sorted(base.iterdir()) if p.is_dir())
        except OSError:
            pass
    seen, out = set(), []
    for r in roots:
        key = os.path.normcase(str(r))
        if key in seen:
            continue
        seen.add(key)
        if (r / "midtierservers").is_dir() or (r / "portal").is_dir() or (r / "web").is_dir():
            out.append(r)
    return out


def candidates_from_install(model_dir: str | os.PathLike | None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for root in tc_roots(model_dir):
        files = [root / "midtierservers" / "midtierservers.properties",
                 root / "portal" / "plugins" / "configuration" / "site_specific.properties",
                 root / "portal" / "plugins" / "configuration" / "client_specific.properties"]
        for f in files:
            for k, v in _read_properties(f).items():
                if URI_KEY.match(k) and v.lower().startswith(("http://", "https://")):
                    found.append((normalize_url(v), f"{f.name} ({k})"))
        # Web application names from the deployed .war files (the URL path is the war name).
        try:
            wars = sorted((root / "web").glob("*/deployment/*.war"))
        except OSError:
            wars = []
        for war in wars:
            for port in (8080, 7001):
                found.append((f"http://localhost:{port}/{war.stem}", f"web application {war.name}"))
    return found


def default_candidates() -> list[tuple[str, str]]:
    hosts = ["localhost"]
    name = os.environ.get("COMPUTERNAME") or socket.gethostname()
    if name and name.lower() != "localhost":
        hosts.append(name)
    out = []
    for host in hosts:
        for port in COMMON_PORTS:
            out.append((f"http://{host}:{port}/tc", "common default"))
    out.append(("https://localhost:8443/tc", "common default"))
    return out


def all_candidates(model_dir=None, typed_url: str | None = None) -> list[tuple[str, str]]:
    items = []
    if typed_url:
        items.append((normalize_url(typed_url), "entered"))
    items += candidates_from_install(model_dir)
    items += default_candidates()
    seen, out = set(), []
    for url, source in items:
        key = url.lower()
        if url and key not in seen:
            seen.add(key)
            out.append((url, source))
    return out[:MAX_CANDIDATES]


# ---------------------------------------------------------------------------------------------- probe
def is_local_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    names = {"localhost", "127.0.0.1", "::1", socket.gethostname().lower(),
             (os.environ.get("COMPUTERNAME") or "").lower()}
    return host in names or host.startswith("127.")


def build_opener(url: str, verify_tls: bool = True, ca_bundle: str | None = None, *handlers):
    """HTTP(S) opener; requests to this computer never go through a corporate proxy."""
    ctx = ssl.create_default_context(cafile=ca_bundle) if verify_tls else ssl._create_unverified_context()
    extra = [urllib.request.ProxyHandler({})] if is_local_host(url) else []
    return urllib.request.build_opener(*extra, *handlers, urllib.request.HTTPSHandler(context=ctx))


def probe(url: str, timeout: float = 4.0, verify_tls: bool = True) -> dict:
    """One unauthenticated, read-only request. Returns {"url", "ok", "sso", "result"}."""
    base = normalize_url(url)
    res = {"url": base, "ok": False, "sso": False, "result": ""}
    payload = json.dumps({"header": {"state": {}, "policy": {}}, "body": {}}).encode("utf-8")
    req = urllib.request.Request(f"{base}/JsonRestServices/{PROBE_OPERATION}", data=payload, method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    opener = build_opener(base, verify_tls)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(65536)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(65536)
        except Exception:
            raw = b""
        if not _looks_like_teamcenter(raw):
            res["result"] = f"HTTP {exc.code}" + (" (nothing at this address)" if exc.code == 404 else "")
            return res
    except ssl.SSLError as exc:
        res["result"] = f"HTTPS certificate not trusted ({exc.reason})"
        return res
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, ssl.SSLError):
            res["result"] = f"HTTPS certificate not trusted ({getattr(reason, 'reason', reason)})"
        elif isinstance(reason, (TimeoutError, socket.timeout)):
            res["result"] = "no answer (timed out)"
        else:
            res["result"] = "no server answering"
        return res
    data = _looks_like_teamcenter(raw)
    if not data:
        res["result"] = "answers, but is not a Teamcenter web tier"
        return res
    res["ok"] = True
    res["sso"] = bool(str(data.get("ssoServerURL") or "").strip())
    res["result"] = "Teamcenter web tier" + (" (Single Sign-On enabled)" if res["sso"] else "")
    return res


def _looks_like_teamcenter(raw: bytes) -> dict | None:
    try:
        data = json.loads(raw.decode("utf-8", errors="replace").strip() or "null")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    qname = str(data.get(".QName") or "")
    if "teamcenter.com" in qname or data.get("tcresponse") == "Teamcenter" or data.get("code") == 1000:
        return data
    return None


def discover(model_dir=None, typed_url: str | None = None, verify_tls: bool = True,
             timeout: float = 4.0) -> dict:
    """Checks every candidate in parallel. ``found`` keeps candidate order (install files first)."""
    cands = all_candidates(model_dir, typed_url)
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda c: probe(c[0], timeout, verify_tls), cands))
    tried = [dict(r, source=src) for r, (_, src) in zip(results, cands)]
    return {"found": [t for t in tried if t["ok"]], "tried": tried}
