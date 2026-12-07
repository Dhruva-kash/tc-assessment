"""Scan audit trail: API operations, resource references (with hashes) and retrieval errors.

Everything recorded here ends up in the report, so values are sanitized at entry.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("tc_assessment")

_SECRET_KEYS = re.compile(r"(password|passwd|pwd|token|secret|cookie|jsessionid|authorization)", re.I)


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sanitize(value):
    """Recursively redact anything that looks like a credential."""
    if isinstance(value, dict):
        return {k: ("<redacted>" if _SECRET_KEYS.search(str(k)) else sanitize(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, str):
        return _SECRET_KEYS.sub("<redacted-key>", value) if "=" in value and _SECRET_KEYS.search(value) else value
    return value


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class AuditLogger:
    def __init__(self) -> None:
        self.api_operations: list[dict] = []
        self.resource_references: list[dict] = []
        self.retrieval_errors: list[dict] = []
        self._ref_by_path: dict[str, str] = {}

    # -- resources ---------------------------------------------------------------------------
    def register_file(self, path: Path, role: str, template: str | None = None) -> str:
        key = str(path.resolve())
        if key in self._ref_by_path:
            return self._ref_by_path[key]
        ref_id = f"R{len(self.resource_references) + 1}"
        st = path.stat()
        self.resource_references.append({
            "id": ref_id,
            "kind": "file",
            "role": role,
            "template": template,
            "path": key,
            "size_bytes": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "sha256": file_sha256(path),
        })
        self._ref_by_path[key] = ref_id
        return ref_id

    def register_endpoint(self, operation: str) -> str:
        key = f"soa:{operation}"
        if key in self._ref_by_path:
            return self._ref_by_path[key]
        ref_id = f"R{len(self.resource_references) + 1}"
        self.resource_references.append({"id": ref_id, "kind": "soa_operation", "role": "live", "operation": operation})
        self._ref_by_path[key] = ref_id
        return ref_id

    def recheck_files(self) -> list[dict]:
        """Detect files that changed during the scan (snapshot-consistency check)."""
        changed = []
        for ref in self.resource_references:
            if ref["kind"] != "file":
                continue
            p = Path(ref["path"])
            if not p.exists() or file_sha256(p) != ref["sha256"]:
                changed.append({"id": ref["id"], "path": ref["path"]})
        return changed

    # -- operations / errors -------------------------------------------------------------------
    def record_operation(self, name: str, kind: str, status: str, **details) -> None:
        entry = {"operation": name, "kind": kind, "status": status, "at": utcnow()}
        entry.update(sanitize(details))
        self.api_operations.append(entry)
        log.debug("op %s %s %s", kind, name, status)

    def record_error(self, category: str, resource: str, message: str, **details) -> None:
        entry = {"category": category, "resource": resource, "message": sanitize(message), "at": utcnow()}
        entry.update(sanitize(details))
        self.retrieval_errors.append(entry)
        log.warning("retrieval error [%s] %s: %s", category, resource, entry["message"])
