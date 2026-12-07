"""Unit tests: safe XML loading, template discovery, classification, hierarchy handling."""

from pathlib import Path

import pytest

from conftest import build_model, template_xml
from tc_assessment.audit import AuditLogger
from tc_assessment.classification import classify_templates
from tc_assessment.model_index import ModelIndex
from tc_assessment.sources.bmide import (SourceError, discover_deployed, discover_project,
                                         iter_template_elements)


def _discover(model):
    warnings = []
    ts = discover_deployed(model, "en_US", 10**8, AuditLogger(), warnings)
    return ts, warnings


def test_discovers_templates_and_metadata(model_dir):
    ts, warnings = _discover(model_dir)
    assert [t.name for t in ts] == ["base", "x9custom"]
    custom = ts[1]
    assert custom.teamcenter_template is False and custom.prefixes == ["X9_"] and custom.depends_on == ["base"]
    assert custom.lang_files and not warnings


def test_template_on_disk_but_not_in_master_is_reported(model_dir):
    (model_dir / "stray_template.xml").write_text(template_xml(""), encoding="utf-8")
    _, warnings = _discover(model_dir)
    assert any(w["code"] == "TEMPLATE_NOT_IN_MASTER" and w["template"] == "stray" for w in warnings)


def test_refuses_dtd_and_entities(tmp_path):
    f = tmp_path / "evil_template.xml"
    f.write_text('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><TcBusinessData/>', encoding="utf-8")
    with pytest.raises(SourceError, match="DTD"):
        list(iter_template_elements(f, "evil", "R1", 10**6))


def test_enforces_size_limit(model_dir):
    with pytest.raises(SourceError, match="size limit"):
        list(iter_template_elements(model_dir / "base_template.xml", "base", "R1", max_bytes=10))


def test_rejects_unexpected_root(tmp_path):
    f = tmp_path / "x_template.xml"
    f.write_text("<NotBusinessData/>", encoding="utf-8")
    with pytest.raises(SourceError, match="unexpected root"):
        list(iter_template_elements(f, "x", "R1", 10**6))


@pytest.mark.parametrize("flag,prefix,custom,standard,expected", [
    ("true", "Fnd0", set(), set(), "standard"),
    ("false", "X9_", set(), set(), "custom"),
    ("false", "Aut0", set(), set(), "unknown"),  # flag contradicts Siemens-shaped prefix
    (None, "X9_", set(), set(), "unknown"),
    ("false", "Aut0", {"x"}, set(), "custom"),   # configured override wins
    ("false", "X9_", set(), {"x"}, "standard"),
    ("false", "X9_", {"x"}, {"x"}, "unknown"),   # conflicting configuration
])
def test_classification(flag, prefix, custom, standard, expected):
    from tc_assessment.sources.bmide import TemplateInfo
    t = TemplateInfo(name="x", source_kind="deployed", root=Path("."), template_files=[], dependency_file=None,
                     prefixes=[prefix], teamcenter_template=None if flag is None else flag == "true")
    warnings = []
    classify_templates([t], custom, standard, warnings)
    assert t.classification == expected
    assert t.classification_evidence


def _index(model):
    ts, _ = _discover(model)
    classify_templates(ts, set(), set(), [])
    ix = ModelIndex(ts)
    for t in ts:
        for f in t.template_files:
            for el in iter_template_elements(f, t.name, "R", 10**8):
                ix.add(el)
    return ix


def test_hierarchy_null_root_and_kinds(model_dir):
    ix = _index(model_dir)
    chain, problem = ix.ancestors("X9_SubPart")
    assert chain == ["X9_Part", "Item", "WorkspaceObject", "POM_object", "BusinessObject"] and problem is None
    assert ix.type_kind("X9_SubPart") == "item"
    assert ix.type_kind("X9_PartRevision") == "item_revision"
    assert ix.type_kind("X9_FormStorage") == "form_storage"
    assert ix.type_kind("X9_PartCreI") == "operation_input"


def test_cycle_and_missing_parent_detected(tmp_path):
    extra = ('<TcStandardType typeName="X9_A" parentTypeName="X9_B" typeClassName="X9_A"/>'
             '<TcStandardType typeName="X9_B" parentTypeName="X9_A" typeClassName="X9_B"/>'
             '<TcStandardType typeName="X9_C" parentTypeName="Nope" typeClassName="X9_C"/>')
    ix = _index(build_model(tmp_path, extra_custom=extra))
    assert ix.ancestors("X9_A")[1] == "cycle:X9_A"
    assert ix.ancestors("X9_C")[1] == "missing:Nope"


def test_duplicate_type_definition_recorded(tmp_path):
    extra = '<TcStandardType typeName="X9_Part" parentTypeName="WorkspaceObject" typeClassName="X9_Part"/>'
    ix = _index(build_model(tmp_path, extra_custom=extra))
    assert ix.duplicate_definitions and ix.duplicate_definitions[0]["problem"] == "conflicting duplicate"


def test_project_discovery(tmp_path):
    ext = tmp_path / "proj" / "extensions"
    (ext / "lang" / "en_US").mkdir(parents=True)
    (ext / "dependency.xml").write_text(
        '<TcBusinessDataIncludes name="x9custom" prefixes="X9_" teamcenterTemplate="false"/>', encoding="utf-8")
    (ext / "master.xml").write_text('<TcBusinessDataIncludes><include file="default.xml"/></TcBusinessDataIncludes>',
                                    encoding="utf-8")
    (ext / "default.xml").write_text(template_xml(""), encoding="utf-8")
    t = discover_project(tmp_path / "proj", "en_US", 10**6, AuditLogger(), [])
    assert t.name == "x9custom" and t.source_kind == "project" and len(t.template_files) == 1
