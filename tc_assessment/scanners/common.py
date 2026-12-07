"""Shared scanner structures: per-category status and validation findings."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

STATUSES = ("not_started", "in_progress", "completed", "partial", "failed", "unsupported")


@dataclass
class CategoryResult:
    name: str
    status: str = "not_started"
    sources: list[str] = field(default_factory=list)
    resources_discovered: int = 0
    resources_retrieved: int = 0
    resources_failed: int = 0
    pages_requested: int = 0
    pages_retrieved: int = 0
    retry_attempts: int = 0
    missing_permissions: list[str] = field(default_factory=list)
    unsupported_operations: list[str] = field(default_factory=list)
    validation_errors: int = 0
    validation_warnings: int = 0
    count_verified: bool = False
    notes: list[str] = field(default_factory=list)

    def set_status(self, status: str) -> None:
        assert status in STATUSES, status
        self.status = status

    def to_dict(self) -> dict:
        return asdict(self)


class Findings:
    """Collects validation errors and warnings; nothing is ever dropped."""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, severity: str, code: str, category: str, message: str,
            subject: str | None = None, evidence: list[dict] | None = None) -> None:
        assert severity in ("error", "warning")
        self.items.append({
            "severity": severity, "code": code, "category": category,
            "subject": subject, "message": message, "evidence": evidence or [],
        })

    def error(self, code, category, message, subject=None, evidence=None):
        self.add("error", code, category, message, subject, evidence)

    def warning(self, code, category, message, subject=None, evidence=None):
        self.add("warning", code, category, message, subject, evidence)

    @property
    def errors(self) -> list[dict]:
        return [f for f in self.items if f["severity"] == "error"]

    @property
    def warnings(self) -> list[dict]:
        return [f for f in self.items if f["severity"] == "warning"]

    def count(self, category: str, severity: str) -> int:
        return sum(1 for f in self.items if f["category"] == category and f["severity"] == severity)


def boolish(value: str | None) -> bool | None:
    if value is None or value == "":
        return None
    v = value.strip().lower()
    if v == "true":
        return True
    if v == "false":
        return False
    return None


def condition_status(condition: str | None) -> str:
    """Interpret a BMIDE condition name attached to a rule or value.

    ``isTrue``/``isFalse`` are the constant conditions shipped in Foundation; anything else is
    evaluated at runtime and is therefore reported as ``conditional``.
    """
    if not condition or condition == "isTrue":
        return "active"
    if condition == "isFalse":
        return "inactive"
    return "conditional"
