"""ReportExporter: writes the four output files and validates the report against its schema."""

from __future__ import annotations

import json
from pathlib import Path

from .schema import SCHEMA, validate
from .summary_md import render_summary

FILES = {
    "assessment": "teamcenter_assessment.json",
    "summary": "teamcenter_assessment_summary.md",
    "errors": "teamcenter_scan_errors.json",
    "schema": "teamcenter_inventory_schema.json",
}


def export(report: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    schema_errors = validate(report)
    a = report["assessment"]
    a["validation"]["schema_validation"] = {"passed": not schema_errors, "errors": schema_errors[:200]}
    # Re-validate after adding the result (it must not change conformance).
    if validate(report) != schema_errors:
        raise RuntimeError("schema validation result changed after annotation")

    paths = {k: out_dir / v for k, v in FILES.items()}
    text = json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False)
    json.loads(text)  # syntactic self-check
    paths["assessment"].write_text(text, encoding="utf-8")
    paths["schema"].write_text(json.dumps(SCHEMA, indent=2), encoding="utf-8")
    errors = {
        "generated_at": a["environment"]["scan_completed_at"],
        "overall_status": a["status"]["overall"],
        "categories_incomplete": a["status"]["categories_incomplete"],
        "categories_failed": a["status"]["categories_failed"],
        "retrieval_errors": a["evidence"]["retrieval_errors"],
        "validation_errors": a["validation"]["errors"],
        "validation_warnings": a["validation"]["warnings"],
        "schema_validation": a["validation"]["schema_validation"],
        "live_errors": a["live_verification"].get("errors", []),
    }
    paths["errors"].write_text(json.dumps(errors, indent=2, ensure_ascii=False), encoding="utf-8")
    paths["summary"].write_text(render_summary(report), encoding="utf-8")
    return {"paths": {k: str(p) for k, p in paths.items()}, "schema_errors": schema_errors}
