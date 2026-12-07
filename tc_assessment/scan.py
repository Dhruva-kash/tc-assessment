"""Scan orchestration: sources -> index -> scanners -> linking -> live check -> validation -> report."""

from __future__ import annotations

import threading
import xml.etree.ElementTree as ET
from collections import Counter

from .audit import AuditLogger, log, utcnow
from .classification import classify_templates
from .config import ScanConfig
from .live.capability import capability_matrix
from .live.enrich import run_live
from .model_index import HANDLED_TAGS, ModelIndex
from .report.builder import build_report
from .scanners.common import CategoryResult, Findings
from .scanners.deep_copy import scan_deep_copy
from .scanners.item_types import scan_types
from .scanners.lovs import scan_lovs
from .scanners.naming import scan_naming
from .scanners.properties import scan_properties
from .scanners.revision import scan_revision
from .services import drift
from .services.linker import link_inventory, other_custom_definitions
from .services.validation import check_references, check_unique_ids, reconcile, run_checks
from .services.counting import compute_summary
from .sources.bmide import SourceError, TemplateInfo, discover_deployed, discover_project, \
    iter_template_elements, load_localization

CATEGORIES = ["custom_item_types", "custom_properties", "custom_lovs", "naming_rules", "deep_copy_rules",
              "revision_rules"]


def _load_template(t: TemplateInfo, index: ModelIndex | None, audit: AuditLogger, findings: Findings,
                   cfg: ScanConfig, role: str) -> tuple[list, bool]:
    keep = None if t.classification in ("custom", "unknown") else HANDLED_TAGS
    elements, ok = [], True
    for f in t.template_files:
        ref = audit.register_file(f, role, t.name)
        try:
            n = 0
            for el in iter_template_elements(f, t.name, ref, cfg.max_file_bytes, keep):
                n += 1
                if index is not None:
                    index.add(el)
                else:
                    elements.append(el)
            audit.record_operation("bmide.parse_template", "file", "ok", template=t.name, path=str(f), elements=n)
        except (SourceError, ET.ParseError, OSError) as exc:
            ok = False
            audit.record_error("source", str(f), str(exc), template=t.name)
            findings.error("SOURCE_PARSE_FAILED", "general", f"template file could not be read: {exc}", t.name)
    for lf in t.lang_files:
        audit.register_file(lf, role + "_localization", t.name)
        try:
            loc = load_localization(lf, cfg.max_file_bytes)
            if index is not None:
                index.add_localization(loc)
        except (SourceError, ET.ParseError, OSError) as exc:
            audit.record_error("source", str(lf), str(exc), template=t.name)
            findings.warning("RETRIEVAL_ERROR", "general", f"localization not read: {exc}", t.name)
    return elements, ok


def run_scan(cfg: ScanConfig, cancel: threading.Event | None = None, credentials=None) -> dict:
    """``credentials``: optional zero-argument callable for the live login (default: environment)."""
    started = utcnow()
    audit, findings = AuditLogger(), Findings()
    source_warnings: list[dict] = []
    limitations: list[str] = []
    categories = {c: CategoryResult(name=c) for c in CATEGORIES}

    templates: list[TemplateInfo] = []
    fatal = None
    if cfg.model_dir is None:
        fatal = "no deployed model directory configured (--model-dir)"
    else:
        try:
            templates = discover_deployed(cfg.model_dir, cfg.locale, cfg.max_file_bytes, audit, source_warnings)
        except (SourceError, ET.ParseError, OSError) as exc:
            fatal = f"deployed model could not be read: {exc}"
            audit.record_error("source", str(cfg.model_dir), str(exc))
    classify_templates(templates, cfg.custom_templates, cfg.standard_templates, source_warnings)

    index = ModelIndex(templates)
    failed_templates = []
    for t in templates:
        if cancel and cancel.is_set():
            fatal = "scan cancelled"
            break
        log.info("parsing template %s (%s)", t.name, t.classification)
        _, ok = _load_template(t, index, audit, findings, cfg, "deployed_template")
        if not ok:
            failed_templates.append(t)

    inventory: dict = {}
    if fatal:
        for c in categories.values():
            c.set_status("failed")
            c.notes.append(fatal)
        limitations.append(fatal)
        inventory = _empty_inventory()
    else:
        for d in index.duplicate_definitions:
            if any(index.template_class(e["template"]) in ("custom", "unknown") for e in d["evidence"]):
                findings.add("error" if d["problem"] != "identical duplicate" else "warning",
                             "DUPLICATE_TYPE_DEFINITION", "custom_item_types",
                             f"{d['kind']} {d['problem']}", d["name"], d["evidence"])
        inventory = _run_scanners(index, findings, categories)
        if failed_templates:
            custom_failed = [t.name for t in failed_templates if t.classification in ("custom", "unknown")]
            for c in categories.values():
                if c.status == "completed":
                    c.set_status("partial")
                    c.count_verified = False
                    c.resources_failed += len(failed_templates)
            limitations.append(
                f"templates not fully read: {[t.name for t in failed_templates]}"
                + (" (includes custom templates; custom inventory incomplete)" if custom_failed
                   else " (standard templates; inheritance/reference resolution incomplete)"))

    template_class = {t.name: t.classification for t in templates}

    # ---- BMIDE projects (drift / undeployed)
    project_sources = []
    for pdir in cfg.bmide_projects:
        try:
            pt = discover_project(pdir, cfg.locale, cfg.max_file_bytes, audit, source_warnings)
        except (SourceError, ET.ParseError, OSError) as exc:
            audit.record_error("source", str(pdir), str(exc))
            findings.warning("RETRIEVAL_ERROR", "general", f"BMIDE project not readable: {exc}", str(pdir))
            continue
        classify_templates([pt], cfg.custom_templates, cfg.standard_templates, source_warnings)
        p_elements, _ = _load_template(pt, None, audit, findings, cfg, "project_template")
        deployed_t = index.templates.get(pt.name)
        entry = {"project_dir": str(pdir), **pt.summary(),
                 "element_counts": dict(sorted(Counter(e.tag for e in p_elements).items()))}
        if deployed_t is None:
            entry["drift"] = drift.compare(p_elements, None)
            findings.warning("UNDEPLOYED_PROJECT_TEMPLATE", "general",
                             f"BMIDE project {pt.name!r} is not deployed; its definitions are not part of the "
                             "inventory counts", pt.name)
        elif deployed_t.classification in ("custom", "unknown"):
            deployed_elements = [e for els in index.by_tag.values() for e in els if e.template == pt.name] + \
                                [e for e in index.non_add_elements if e.template == pt.name]
            entry["drift"] = drift.compare(p_elements, deployed_elements)
            if not entry["drift"]["in_sync"]:
                findings.warning("PROJECT_DEPLOYED_DRIFT", "general",
                                 f"project differs from deployed template: +{len(entry['drift']['added_in_project'])} "
                                 f"/ -{len(entry['drift']['removed_in_project'])} elements", pt.name)
        else:
            entry["drift"] = {"deployed": True, "note": "deployed template is standard; drift not computed"}
        project_sources.append(entry)

    # ---- live verification (opt-in)
    live = None
    if cfg.live.enabled and not fatal:
        custom_templates = [t.name for t in templates if t.classification == "custom"]
        live = run_live(cfg.live, audit, inventory, custom_templates, credentials=credentials)
        _apply_live(live, inventory, categories, findings, limitations)
    else:
        findings.warning("LIVE_VERIFICATION_NOT_RUN", "general",
                         "inventory is derived from deployed template files; it was not cross-checked against "
                         "the server database (run with --live and credentials)")
        limitations.append("No authenticated Teamcenter session: deployed template files are assumed to match the "
                           "server's data model; revision selection rules and revision schemes were not retrieved.")

    for w in source_warnings:
        findings.warning(w["code"], "general", w["message"], w.get("template"))

    changed = audit.recheck_files()
    if changed:
        findings.error("SOURCE_CHANGED_DURING_SCAN", "general",
                       f"{len(changed)} source file(s) changed during the scan; snapshot not consistent",
                       evidence=[{"ref": c["id"]} for c in changed])
        limitations.append("source files changed during the scan")

    # ---- counting & validation
    status = {c: categories[c].status for c in CATEGORIES}
    summary, extended, basis = compute_summary(inventory, status, live, template_class,
                                               template_scan_complete=not failed_templates and not fatal)
    ids_ok = check_unique_ids(inventory, findings)
    refs_ok = check_references(inventory, findings)
    recon = reconcile(summary, inventory, findings)
    recon_ok = all(r["status"] != "failed" for r in recon)
    not_applicable = {15, 16} | ({17} if not (live and live.get("authenticated")) else set())
    checks = run_checks(findings, not_applicable)
    for cname, cat in categories.items():
        cat.validation_errors = findings.count(cname, "error")
        cat.validation_warnings = findings.count(cname, "warning")
        if live:
            cat.retry_attempts = live.get("retry_attempts", 0)

    return build_report(
        cfg=cfg, started=started, completed=utcnow(), templates=templates, categories=categories,
        inventory=inventory, summary=summary, extended=extended, basis=basis, findings=findings,
        audit=audit, live=live, limitations=limitations, project_sources=project_sources,
        capabilities=capability_matrix(live), checks=checks, reconciliation=recon,
        flags={"ids_ok": ids_ok, "refs_ok": refs_ok, "recon_ok": recon_ok,
               "files_ok": not failed_templates and not fatal},
    )


def _run_scanners(index: ModelIndex, findings: Findings, categories: dict) -> dict:
    inv: dict = {}

    def guarded(name, fn):
        try:
            return fn()
        except Exception as exc:  # a scanner bug must not erase other categories
            log.exception("scanner %s failed", name)
            categories[name].set_status("failed")
            categories[name].notes.append(f"scanner error: {type(exc).__name__}: {exc}")
            findings.error("RETRIEVAL_ERROR", name, f"scanner failed: {type(exc).__name__}: {exc}")
            return None

    r = guarded("custom_item_types", lambda: scan_types(index, findings))
    if r:
        part, categories["custom_item_types"] = r
        inv.update(part)
    else:
        inv.update({"custom_item_types": [], "custom_business_object_types": [], "standard_types_extended": [],
                    "operation_input_types": []})
    catalog = None
    r = guarded("custom_properties", lambda: scan_properties(index, inv, findings))
    if r:
        part, categories["custom_properties"], catalog = r
        inv.update(part)
    else:
        inv.update({"custom_properties": [], "type_property_mappings": [],
                    "property_statistics": {"per_type": {}, "by_data_type": {}, "shared_properties": [],
                                            "same_name_definitions": [],
                                            "custom_definitions_without_type_association": []}})
    for name, fn, empty in (
        ("custom_lovs", lambda: scan_lovs(index, catalog, findings),
         {"custom_lovs": [], "property_lov_mappings": [], "lov_dependencies": []}),
        ("naming_rules", lambda: scan_naming(index, catalog, findings),
         {"naming_rules": [], "sequence_generators": [], "naming_rule_attachments": []}),
        ("deep_copy_rules", lambda: scan_deep_copy(index, catalog, findings),
         {"deep_copy_rules": [], "deep_copy_instructions": []}),
    ):
        r = guarded(name, fn) if catalog is not None else None
        if r:
            part, categories[name] = r
            inv.update(part)
        else:
            if catalog is None:
                categories[name].set_status("failed")
                categories[name].notes.append("property catalog unavailable")
            inv.update(empty)
    r = guarded("revision_rules", lambda: scan_revision(index, inv, findings))
    if r:
        part, categories["revision_rules"] = r
        inv.update(part)
    else:
        inv.update({"revision_generation_rules": [], "revision_schemes": [], "revision_selection_rules": [],
                    "revision_type_mappings": [], "revision_related_constants": []})
    try:
        link_inventory(index, inv)
    except Exception as exc:
        log.exception("linking failed")
        findings.error("RETRIEVAL_ERROR", "general", f"cross-linking failed: {exc}")
    inv["other_custom_definitions"] = other_custom_definitions(index, findings)
    return inv


def _apply_live(live: dict, inv: dict, categories: dict, findings: Findings, limitations: list[str]) -> None:
    for err in live["errors"]:
        findings.error("RETRIEVAL_ERROR", "general", f"live {err.get('operation')}: "
                       f"{err.get('error') or err.get('partial_errors')}")
    for op in live["missing_permissions"]:
        findings.error("PERMISSION_DENIED", "general", f"permission denied for {op}")
    if not live["authenticated"]:
        limitations.append("Live verification attempted but no authenticated session was established.")
        return
    for chk in live["type_checks"]:
        if chk.get("status") == "not_returned_by_server":
            findings.error("LIVE_MISMATCH", "custom_item_types", "custom type in template not returned by server",
                           chk["type"])
        if chk.get("custom_properties_missing_on_server"):
            findings.error("LIVE_MISMATCH", "custom_properties",
                           f"template properties missing on server: {chk['custom_properties_missing_on_server']}",
                           chk["type"])
    for chk in live["naming_pattern_checks"]:
        if chk.get("matches_template") is False:
            findings.warning("LIVE_MISMATCH", "naming_rules", "server naming patterns differ from template",
                             f"{chk.get('type')}.{chk.get('property')}")
    sel = live.get("revision_selection_rules")
    if isinstance(sel, list):
        inv["revision_selection_rules"] = sel
        categories["revision_rules"].sources.append("soa:Cad-2007-01-StructureManagement/getRevisionRules")
        categories["revision_rules"].unsupported_operations = [
            u for u in categories["revision_rules"].unsupported_operations if "selection" not in u]
        categories["revision_rules"].notes.append(f"{len(sel)} revision selection rules retrieved live")
        rr = categories["revision_rules"]
        if rr.status == "partial" and not rr.unsupported_operations and not rr.resources_failed:
            rr.set_status("completed")   # schemes + generation from templates, selection rules from the server
            rr.count_verified = True


def _empty_inventory() -> dict:
    return {
        "custom_item_types": [], "custom_business_object_types": [], "standard_types_extended": [],
        "operation_input_types": [], "custom_properties": [], "type_property_mappings": [],
        "property_statistics": {"per_type": {}, "by_data_type": {}, "shared_properties": [],
                                "same_name_definitions": [], "custom_definitions_without_type_association": []},
        "custom_lovs": [], "property_lov_mappings": [], "lov_dependencies": [],
        "naming_rules": [], "sequence_generators": [], "naming_rule_attachments": [],
        "deep_copy_rules": [], "deep_copy_instructions": [],
        "revision_generation_rules": [], "revision_schemes": [], "revision_selection_rules": [],
        "revision_type_mappings": [], "revision_related_constants": [],
        "other_custom_definitions": {"by_element": {}, "change_or_delete_elements": []},
    }
