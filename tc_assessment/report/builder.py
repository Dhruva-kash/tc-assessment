"""AssessmentReportBuilder: assembles the JSON report (schema in report/schema.py)."""

from __future__ import annotations

import platform

from .. import REPORT_SCHEMA_VERSION, __version__

CATEGORIES = ["custom_item_types", "custom_properties", "custom_lovs", "naming_rules", "deep_copy_rules",
              "revision_rules"]


def build_report(*, cfg, started, completed, templates, categories, inventory, summary, extended, basis,
                 findings, audit, live, limitations, project_sources, capabilities, checks, reconciliation,
                 flags) -> dict:
    statuses = {c: categories[c].status for c in CATEGORIES}
    scanned = [c for c, s in statuses.items() if s == "completed"]
    incomplete = [c for c, s in statuses.items() if s in ("partial", "in_progress", "not_started", "unsupported")]
    failed = [c for c, s in statuses.items() if s == "failed"]
    if len(scanned) == len(CATEGORIES):
        overall = "completed"
    elif len(failed) == len(CATEGORIES):
        overall = "failed"
    else:
        overall = "partial"

    connectors = ["BMIDE deployed template files (TC_DATA/model)"]
    if cfg.bmide_projects:
        connectors.append("BMIDE project sources (drift only)")
    if live and live.get("authenticated"):
        connectors.append(f"Teamcenter JSON SOA ({cfg.live.base_url}/JsonRestServices)")

    custom_templates = [t for t in templates if t.classification == "custom"]
    permissions_ok = flags["files_ok"] and (live is None or (live.get("authenticated") and not live["missing_permissions"]))

    inventory_out = {k: v for k, v in inventory.items()}
    report = {"assessment": {
        "name": "Teamcenter Configuration Assessment",
        "version": "1.0",
        "schema_version": REPORT_SCHEMA_VERSION,
        "tool": {"name": "tc_assessment", "version": __version__, "python": platform.python_version()},
        "environment": {
            "teamcenter_version": (live or {}).get("server_version"),
            "teamcenter_version_basis": "live getTCSessionInfo" if (live or {}).get("server_version")
            else "null: no authenticated session (template release metadata listed under data_model_release)",
            "environment_name": cfg.environment_name,
            "connector_name": " + ".join(connectors),
            "tc_api_mcp_connector": "not available in the assessment session",
            "scan_started_at": started,
            "scan_completed_at": completed,
            "model_dir": str(cfg.model_dir) if cfg.model_dir else None,
            "data_model_release": sorted({f"{t.name}: ActiveRelease={t.active_release} templateVersion={t.template_version}"
                                         for t in custom_templates}),
            "site": (live or {}).get("site"),
            "snapshot_consistency": "source file hashes re-checked at end of scan; server-side consistency "
                                    "not guaranteed (no snapshot API)",
        },
        "scope": {c: True for c in CATEGORIES} | {
            "declared_sources": connectors,
            "custom_templates": [t.name for t in custom_templates],
            "unknown_templates": [t.name for t in templates if t.classification == "unknown"],
            "standard_template_count": sum(1 for t in templates if t.classification == "standard"),
            "read_only": True,
        },
        "status": {
            "overall": overall,
            "complete": overall == "completed",
            "categories_scanned": scanned,
            "categories_incomplete": incomplete,
            "categories_failed": failed,
            "limitations": limitations,
            "categories": {c: categories[c].to_dict() for c in CATEGORIES},
        },
        "summary": summary,
        "summary_extended": extended,
        "count_basis": basis,
        "inventory": inventory_out,
        "templates": [t.summary() for t in templates],
        "project_sources": project_sources,
        "capabilities": capabilities,
        "live_verification": live if live is not None else {"attempted": False},
        "validation": {
            "pagination_completed": flags["files_ok"],
            "pagination_basis": "template files are read completely; the live operations used are not paginated",
            "permissions_verified": bool(permissions_ok),
            "permissions_basis": ("all source files readable" + (
                "; live session had no permission errors" if live and live.get("authenticated")
                else "; Teamcenter object-level permissions not exercised (no live session)")),
            "duplicate_check_completed": flags["ids_ok"] is not None,
            "duplicate_ids_found": not flags["ids_ok"],
            "count_reconciliation_passed": flags["recon_ok"],
            "reference_integrity_passed": flags["refs_ok"],
            "checks": checks,
            "reconciliation": reconciliation,
            "errors": findings.errors,
            "warnings": findings.warnings,
        },
        "evidence": {
            "api_operations": audit.api_operations,
            "resource_references": audit.resource_references,
            "retrieval_errors": audit.retrieval_errors,
        },
    }}
    return report
