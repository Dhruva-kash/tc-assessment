"""Unit tests: counting, null-vs-zero semantics, reconciliation, schema validation, export, drift."""

import copy
import json

from conftest import build_model, findings_by_code, template_xml
from tc_assessment.config import ScanConfig
from tc_assessment.report.exporter import FILES, export
from tc_assessment.report.schema import validate
from tc_assessment.scan import run_scan
from tc_assessment.scanners.common import Findings
from tc_assessment.services.validation import reconcile


def test_report_conforms_to_schema(scan_cfg):
    report = run_scan(scan_cfg)
    assert validate(report) == []


def test_partial_scan_is_never_complete(scan_cfg):
    a = run_scan(scan_cfg)["assessment"]
    assert a["status"]["overall"] == "partial" and a["status"]["complete"] is False
    assert a["status"]["categories_incomplete"] == ["revision_rules"]
    assert set(a["status"]["categories_scanned"]) == {"custom_item_types", "custom_properties", "custom_lovs",
                                                      "naming_rules", "deep_copy_rules"}


def test_zero_only_when_scanned_empty(tmp_path):
    # A custom template with no definitions: categories complete, counts are 0, not null.
    a = run_scan(ScanConfig(model_dir=build_model(tmp_path, custom_body=""), output_dir=tmp_path))["assessment"]
    s = a["summary"]
    assert s["custom_item_type_count"] == 0 and s["custom_lov_definition_count"] == 0
    assert s["naming_rule_count"] == 0 and s["deep_copy_rule_count"] == 0
    assert s["revision_scheme_count"] == 0 and s["revision_selection_rule_count"] is None


def test_unavailable_source_gives_null_counts_and_failed_status(tmp_path):
    a = run_scan(ScanConfig(model_dir=tmp_path / "does_not_exist", output_dir=tmp_path))["assessment"]
    assert a["status"]["overall"] == "failed" and a["status"]["complete"] is False
    assert all(v is None for v in a["summary"].values())
    assert a["evidence"]["retrieval_errors"]
    assert validate({"assessment": a}) == []


def test_corrupt_custom_template_marks_categories_partial(tmp_path):
    model = build_model(tmp_path)
    (model / "x9custom_template.xml").write_text("<TcBusinessData><Add><broken", encoding="utf-8")
    a = run_scan(ScanConfig(model_dir=model, output_dir=tmp_path))["assessment"]
    assert a["status"]["overall"] == "partial"
    assert a["status"]["categories_scanned"] == []
    assert any(c["count_verified"] is False for c in a["status"]["categories"].values())
    assert any(f["code"] == "SOURCE_PARSE_FAILED" for f in a["validation"]["errors"])
    # partial categories -> every count unverified, including the template-based revision count
    assert all(v is None for v in a["summary"].values())


def test_reconciliation_detects_tampered_summary(scan_cfg):
    report = run_scan(scan_cfg)
    a = report["assessment"]
    assert a["validation"]["count_reconciliation_passed"] is True
    assert all(r["status"] in ("passed", "not_applicable_null") for r in a["validation"]["reconciliation"])
    tampered = copy.deepcopy(a["summary"])
    tampered["custom_lov_definition_count"] += 1
    f = Findings()
    results = reconcile(tampered, a["inventory"], f)
    assert any(r["count"] == "custom_lov_definition_count" and r["status"] == "failed" for r in results)
    assert f.errors[0]["code"] == "COUNT_RECONCILIATION_MISMATCH"


def test_schema_rejects_invalid_reports(scan_cfg):
    report = run_scan(scan_cfg)
    bad = copy.deepcopy(report)
    del bad["assessment"]["summary"]["naming_rule_count"]
    assert any("naming_rule_count" in e for e in validate(bad))
    bad = copy.deepcopy(report)
    bad["assessment"]["summary"]["naming_rule_count"] = -1
    assert validate(bad)
    bad = copy.deepcopy(report)
    bad["assessment"]["environment"]["scan_started_at"] = "2026-01-01 10:00"
    assert any("date-time" in e for e in validate(bad))
    bad = copy.deepcopy(report)
    bad["assessment"]["status"]["overall"] = "done"
    assert validate(bad)


def test_export_writes_four_valid_files(scan_cfg):
    report = run_scan(scan_cfg)
    result = export(report, scan_cfg.output_dir)
    assert result["schema_errors"] == []
    for name in FILES.values():
        assert (scan_cfg.output_dir / name).is_file()
    data = json.loads((scan_cfg.output_dir / FILES["assessment"]).read_text(encoding="utf-8"))
    assert data["assessment"]["validation"]["schema_validation"]["passed"] is True
    errors = json.loads((scan_cfg.output_dir / FILES["errors"]).read_text(encoding="utf-8"))
    assert {"retrieval_errors", "validation_errors", "validation_warnings"} <= set(errors)
    schema = json.loads((scan_cfg.output_dir / FILES["schema"]).read_text(encoding="utf-8"))
    assert schema["$schema"].endswith("2020-12/schema")
    md = (scan_cfg.output_dir / FILES["summary"]).read_text(encoding="utf-8")
    assert "X9_Part" in md and "null (unverified)" in md


def test_evidence_and_provenance(scan_cfg):
    a = run_scan(scan_cfg)["assessment"]
    refs = {r["id"]: r for r in a["evidence"]["resource_references"]}
    part = next(t for t in a["inventory"]["custom_item_types"] if t["internal_name"] == "X9_Part")
    ev = part["evidence"][0]
    assert refs[ev["ref"]]["path"].endswith("x9custom_template.xml") and len(refs[ev["ref"]]["sha256"]) == 64
    assert "TcStandardType[@typeName='X9_Part']" in ev["locator"]
    assert any(op["operation"] == "bmide.parse_template" for op in a["evidence"]["api_operations"])


def test_deterministic_output(scan_cfg):
    def strip(r):
        a = r["assessment"]
        return json.dumps({"summary": a["summary"], "inventory": a["inventory"]}, sort_keys=True)
    assert strip(run_scan(scan_cfg)) == strip(run_scan(scan_cfg))


def test_no_credentials_in_report(scan_cfg, monkeypatch):
    monkeypatch.setenv("TC_PASSWORD", "s3cr3t-synthetic")
    text = json.dumps(run_scan(scan_cfg))
    assert "s3cr3t-synthetic" not in text


def _project(tmp_path, body, name="x9custom"):
    ext = tmp_path / "proj" / "extensions"
    ext.mkdir(parents=True)
    (ext / "dependency.xml").write_text(
        f'<TcBusinessDataIncludes name="{name}" prefixes="X9_" teamcenterTemplate="false"/>', encoding="utf-8")
    (ext / "master.xml").write_text('<TcBusinessDataIncludes><include file="default.xml"/></TcBusinessDataIncludes>',
                                    encoding="utf-8")
    (ext / "default.xml").write_text(template_xml(body), encoding="utf-8")
    return tmp_path / "proj"


def test_drift_between_project_and_deployed(tmp_path):
    from conftest import CUSTOM_TEMPLATE
    model = build_model(tmp_path)
    proj = _project(tmp_path, CUSTOM_TEMPLATE + '<TcLOV name="X9_new" lovType="ListOfValuesString" usage="Exhaustive"/>')
    r = run_scan(ScanConfig(model_dir=model, bmide_projects=[proj], output_dir=tmp_path))
    d = r["assessment"]["project_sources"][0]["drift"]
    assert d["deployed"] and not d["in_sync"]
    assert d["added_in_project"] == ["Add/TcLOV[@name='X9_new']#" + d["added_in_project"][0].split("#")[1]]
    assert "PROJECT_DEPLOYED_DRIFT" in findings_by_code(r)
    # undeployed definitions never enter the counts
    assert r["assessment"]["summary"]["custom_lov_definition_count"] == 3


def test_undeployed_project_reported(tmp_path):
    proj = _project(tmp_path, '<TcLOV name="Z1_lov" lovType="ListOfValuesString" usage="Exhaustive"/>', name="z1new")
    r = run_scan(ScanConfig(model_dir=build_model(tmp_path), bmide_projects=[proj], output_dir=tmp_path))
    p = r["assessment"]["project_sources"][0]
    assert p["drift"]["deployed"] is False and p["element_counts"] == {"TcLOV": 1}
    assert "UNDEPLOYED_PROJECT_TEMPLATE" in findings_by_code(r)
