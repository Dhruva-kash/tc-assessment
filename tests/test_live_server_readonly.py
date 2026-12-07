"""Read-only probe of a REAL Teamcenter web tier, without credentials.

Skipped unless the server at TC_URL (default http://localhost:8080/tc) is reachable. It only
sends an unauthenticated request and asserts the documented session-check behaviour; it never
logs in and never modifies anything.
"""

import os
import socket
from urllib.parse import urlparse

import pytest

from tc_assessment.audit import AuditLogger
from tc_assessment.config import LiveConfig
from tc_assessment.live.client import SoaServiceException, TeamcenterClient

URL = os.environ.get("TC_URL", "http://localhost:8080/tc")


def _reachable(url: str) -> bool:
    u = urlparse(url)
    try:
        with socket.create_connection((u.hostname, u.port or 80), timeout=2):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(not _reachable(URL), reason=f"no Teamcenter web tier at {URL}")


def test_real_server_requires_session():
    c = TeamcenterClient(LiveConfig(base_url=URL, timeout_s=30, max_retries=0), AuditLogger())
    with pytest.raises(SoaServiceException) as e:
        c.call("Core-2007-01-Session/getTCSessionInfo", {})
    assert e.value.is_invalid_user and e.value.code == 1000
