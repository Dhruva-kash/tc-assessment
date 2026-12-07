"""Unit tests for each category scanner, run through the full pipeline on synthetic fixtures."""

import pytest

from conftest import build_model, findings_by_code
from tc_assessment.config import ScanConfig
from tc_assessment.scan import run_scan
from tc_assessment.scanners.naming import parse_pattern


def scan(tmp_path, **kw):
    return run_scan(ScanConfig(model_dir=build_model(tmp_path, **kw), output_dir=tmp_path / "out"))


@pytest.fixture
def report(tmp_path):
    return scan(tmp_path)


def inv(report):
    return report["assessment"]["inventory"]


# ---------------------------------------------------------------- item types
def test_item_types_classified_and_counted(report):
    a = report["assessment"]
    names = {t["internal_name"]: t for t in inv(report)["custom_business_object_types"]}
    assert set(names) == {"X9_Part", "X9_SubPart", "X9_PartRevision", "X9_Form", "X9_FormStorage"}
    assert {t["internal_name"] for t in inv(report)["custom_item_types"]} == {"X9_Part", "X9_SubPart"}
    assert a["summary"]["custom_item_type_count"] == 2
    assert names["X9_Part"]["display_name"] == "Synthetic Part"
    assert names["X9_Part"]["related_types"] == {"ItemRevision": "X9_PartRevision"}
    assert names["X9_SubPart"]["inheritance_hierarchy"][0] == "X9_Part"


def test_operation_input_types_not_counted_as_business_objects(report):
    assert [o["internal_name"] for o in inv(report)["operation_input_types"]] == ["X9_PartCreI"]
    assert report["assessment"]["summary_extended"]["operation_input_type_count"] == 1


def test_unknown_template_listed_but_not_counted(tmp_path):
    extra = {"aut0x": ('<TcStandardType typeName="Aut0Thing" parentTypeName="Item" typeClassName="Item"/>',
                       "false", "Aut0", ("base",))}
    r = scan(tmp_path, extra_templates=extra)
    items = {t["internal_name"]: t for t in inv(r)["custom_item_types"]}
    assert items["Aut0Thing"]["customization_classification"] == "unknown"
    assert r["assessment"]["summary"]["custom_item_type_count"] == 2
    assert r["assessment"]["summary_extended"]["unclassified"]["item_types"] == 1
    assert "TEMPLATE_CLASSIFICATION_CONFLICT" in findings_by_code(r)


# ---------------------------------------------------------------- properties
def test_property_definitions_and_associations(report):
    a = report["assessment"]
    ids = {p["id"] for p in inv(report)["custom_properties"]}
    assert ids == {"prop:X9_Part.x9_supplier", "prop:X9_Part.x9_grade", "prop:X9_PartRevision.x9_weight",
                   "prop:X9_FormStorage.x9_cost", "prop:X9_PartRevision.x9_supplier_cp"}
    assert a["summary"]["unique_custom_property_count"] == 5
    # X9_Part 2 + X9_SubPart 2 (inherited) + Revision 2 + Form 1 + FormStorage 1
    assert a["summary"]["type_property_association_count"] == 8
    assert a["summary_extended"]["inherited_property_association_count"] == 2


def test_inherited_definitions_not_double_counted(report):
    stats = inv(report)["property_statistics"]["per_type"]
    sub, part = stats["X9_SubPart"], stats["X9_Part"]
    assert sub["direct_custom_property_count"] == 0 and sub["inherited_custom_property_count"] == 2
    assert part["direct_custom_property_count"] == 2
    # item_id (Item class), revision_list (Item type), object_name, owning_site: each counted once
    assert part["inherited_property_count"] == 4
    # SubPart shares X9_Part's class, so x9_supplier/x9_grade are inherited, not direct
    assert sub["inherited_property_count"] == 6 and sub["total_property_count"] == part["total_property_count"]
    shared = inv(report)["property_statistics"]["shared_properties"]
    assert {"definition_id": "prop:X9_Part.x9_supplier", "types": ["X9_Part", "X9_SubPart"]} in shared


def test_form_gets_storage_class_attributes(report):
    cost = next(p for p in inv(report)["custom_properties"] if p["internal_name"] == "x9_cost")
    assert cost["mapped_types"] == ["X9_Form", "X9_FormStorage"]
    m = [x for x in inv(report)["type_property_mappings"] if x["type"] == "X9_Form"]
    assert m == [{"type": "X9_Form", "property": "x9_cost", "definition_id": "prop:X9_FormStorage.x9_cost",
                  "relation": "direct", "defined_on": "X9_FormStorage", "via": "form_storage"}]


def test_property_attributes_and_bases(report):
    p = {x["internal_name"]: x for x in inv(report)["custom_properties"]}
    assert (p["x9_supplier"]["required"], p["x9_supplier"]["required_basis"]) == (True, "attached Required constant")
    assert p["x9_supplier"]["read_only"] is False
    assert p["x9_weight"]["required"] is True and "NOT NULL" in p["x9_weight"]["required_basis"]
    assert p["x9_grade"]["required"] is False and "default" in p["x9_grade"]["required_basis"]
    assert p["x9_grade"]["read_only"] is True  # Modifiable default = Read
    cp = p["x9_supplier_cp"]
    assert cp["storage"] == "compound" and cp["calculated"] is True and cp["persistent"] is False
    assert cp["data_type"] is None and cp["data_type_derived_from_source"] == "POM_string"
    assert p["x9_grade"]["lov_references"] == ["X9_grades"]
    assert p["x9_supplier"]["lov_references"] == ["Std_units"]


def test_duplicate_property_definition_flagged(tmp_path):
    extra = ('<TcAttributeAttach className="X9_Part"><TcAttribute attributeName="x9_grade" attributeType="POM_string"'
             ' maxStringLength="5" isArray="false" isNullsAllowed="true" description=""/></TcAttributeAttach>')
    codes = findings_by_code(scan(tmp_path, extra_custom=extra))
    assert codes["DUPLICATE_PROPERTY_DEFINITION"][0]["severity"] == "error"


def test_unresolved_compound_source(tmp_path):
    extra = ('<TcCompoundPropertyRule destTypeName="X9_Part" destPropertyName="x9_bad" sourceTypeName="X9_Part"'
             ' sourcePropertyName="does_not_exist" isReadOnly="true" pathToSource="" description=""/>')
    assert "UNRESOLVED_COMPOUND_SOURCE" in findings_by_code(scan(tmp_path, extra_custom=extra))


# ---------------------------------------------------------------- LOVs
def test_lov_counts_and_classification(report):
    a = report["assessment"]
    lovs = {l["internal_name"]: l for l in inv(report)["custom_lovs"]}
    assert set(lovs) == {"X9_grades", "X9_orphan", "X9_dyn"}
    assert a["summary"]["custom_lov_definition_count"] == 3
    assert a["summary"]["lov_value_entry_count"] == 4
    assert (a["summary_extended"]["static_lov_count"], a["summary_extended"]["dynamic_lov_count"]) == (2, 1)
    g = lovs["X9_grades"]
    assert [v["status"] for v in g["values"]] == ["active", "active", "inactive"]
    assert g["values"][0]["display_label"] == "Low"
    assert g["referenced_properties"] == ["X9_Part.x9_grade"]
    dyn = lovs["X9_dyn"]
    assert dyn["value_count"] is None and dyn["dynamic_source"]["executed"] is False
    assert dyn["dynamic_source"]["query_clause"].startswith("SELECT")


def test_lov_findings(report):
    codes = findings_by_code(report)
    assert [f["subject"] for f in codes["ORPHANED_LOV"]] == ["X9_orphan"]
    assert [f["subject"] for f in codes["DYNAMIC_LOV_NOT_EXECUTED"]] == ["X9_dyn"]
    assert "UNRESOLVED_LOV_REFERENCE" not in codes


def test_custom_attachment_of_standard_lov_mapped(report):
    m = [x for x in inv(report)["property_lov_mappings"] if x["lov"] == "Std_units"]
    assert m and m[0]["lov_classification"] == "standard" and m[0]["attachment_classification"] == "custom"


@pytest.mark.parametrize("extra,code", [
    ('<TcLOVAttach lovName="Missing" typeName="X9_Part"><TcLOVAttachPropertyInfo valuePropertyName="x9_grade" '
     'conditionName="isTrue" override="false" level="0"/></TcLOVAttach>', "UNRESOLVED_LOV_REFERENCE"),
    ('<TcLOVAttach lovName="X9_orphan" typeName="X9_Part"><TcLOVAttachPropertyInfo valuePropertyName="nope" '
     'conditionName="isTrue" override="false" level="0"/></TcLOVAttach>', "LOV_ATTACH_UNKNOWN_PROPERTY"),
    ('<TcLOVAttach lovName="X9_orphan" typeName="X9_Part"><TcLOVAttachPropertyInfo valuePropertyName="x9_grade" '
     'conditionName="isFalse" override="false" level="0"/></TcLOVAttach>', "LOV_ATTACH_INACTIVE"),
    ('<TcLOVAttach lovName="X9_orphan" typeName="X9_Part"><TcLOVAttachPropertyInfo valuePropertyName="x9_grade" '
     'conditionName="isTrue" override="false" level="0"/></TcLOVAttach>', "MULTIPLE_LOVS_ON_PROPERTY"),
    ('<TcLOV name="X9_dupes" lovType="ListOfValuesString" usage="Exhaustive" description="">'
     '<TcLOVValue value="a" conditionName="isTrue"/><TcLOVValue value="a" conditionName="isTrue"/></TcLOV>',
     "DUPLICATE_LOV_VALUE"),
    ('<TcLOVValueSubLOVAttach conditionName="isTrue" subLOVName="Ghost" targetLOVName="X9_grades" targetValue="1"/>',
     "UNRESOLVED_SUB_LOV"),
])
def test_lov_defects(tmp_path, extra, code):
    assert code in findings_by_code(scan(tmp_path, extra_custom=extra))


def test_sub_lov_dependency_recorded(tmp_path):
    extra = '<TcLOVValueSubLOVAttach conditionName="isTrue" subLOVName="X9_orphan" targetLOVName="X9_grades" targetValue="1"/>'
    r = scan(tmp_path, extra_custom=extra)
    lovs = {l["internal_name"]: l for l in inv(r)["custom_lovs"]}
    assert lovs["X9_grades"]["dependent_lovs"] == [{"value": "1", "sub_lov": "X9_orphan", "condition": "isTrue"}]
    assert lovs["X9_orphan"]["parent_lovs"] == [{"parent_lov": "X9_grades", "value": "1"}]
    assert "ORPHANED_LOV" not in findings_by_code(r)  # it is a sub-LOV now


# ---------------------------------------------------------------- naming
def test_parse_pattern():
    p = parse_pattern('"Part-"AA"-"nnnn')
    assert p["prefix"] == "Part-" and p["suffix"] is None and p["rendered_width"] == 12
    assert [s["kind"] for s in p["segments"]] == ["literal", "placeholder", "literal", "placeholder"]
    assert p["segments"][3] == {"kind": "placeholder", "char": "n", "width": 4, "interpretation": "numeric digit"}
    bad = parse_pattern('"open')
    assert bad["well_formed"] is False
    assert parse_pattern("##")["uninterpreted_placeholders"] == ["#"]


def test_naming_rules_and_sequence_generators(report):
    a = report["assessment"]
    assert a["summary"]["naming_rule_count"] == 2 and a["summary"]["sequence_generator_count"] == 2
    rule = next(r for r in inv(report)["naming_rules"] if r["internal_name"] == "X9_PartNR")
    assert rule["applicable_types"] == ["X9_Part"]
    seq = next(s for s in inv(report)["sequence_generators"] if s["naming_rule"] == "X9_PartNR")
    assert seq["initial_value"] == "X9-00001" and seq["next_value"] is None and seq["width_consistent_with_pattern"]


@pytest.mark.parametrize("extra,code", [
    ('<TcNamingRule name="X9_Lonely"><TcPattern generateCounters="false" patternString="nn"/></TcNamingRule>',
     "NAMING_RULE_WITHOUT_TYPE_MAPPING"),
    ('<TcNamingRule name="X9_NoCounter"><TcPattern generateCounters="true" patternString="nn"/></TcNamingRule>'
     '<TcNamingRuleAttach ruleName="X9_NoCounter" typeName="X9_Part" propertyName="x9_supplier" conditionName="isTrue"'
     ' override="false" ruleType="NamingRule" case="Mix"/>', "UNRESOLVED_SEQUENCE"),
    ('<TcNamingRule name="X9_Wide"><TcPattern generateCounters="true" patternString="nnn">'
     '<TcCounter initialValue="1" maximumValue="999"/></TcPattern></TcNamingRule>'
     '<TcNamingRuleAttach ruleName="X9_Wide" typeName="X9_Part" propertyName="x9_supplier" conditionName="isTrue"'
     ' override="false" ruleType="NamingRule" case="Mix"/>', "COUNTER_PATTERN_WIDTH_MISMATCH"),
    ('<TcNamingRuleAttach ruleName="Ghost" typeName="X9_Part" propertyName="item_id" conditionName="isTrue"'
     ' override="false" ruleType="NamingRule" case="Mix"/>', "UNRESOLVED_NAMING_RULE"),
    ('<TcNamingRuleAttach ruleName="X9_RevNR" typeName="X9_Part" propertyName="item_id" conditionName="isTrue"'
     ' override="false" ruleType="NamingRule" case="Mix"/>', "CONFLICTING_NAMING_RULES"),
    ('<TcNamingRuleAttach ruleName="X9_PartNR" typeName="X9_Part" propertyName="x9_grade" conditionName="isTrue"'
     ' override="false" ruleType="NamingRule" case="Mix"/>', "NAMING_RULE_WITH_EXHAUSTIVE_LOV"),
])
def test_naming_defects(tmp_path, extra, code):
    assert code in findings_by_code(scan(tmp_path, extra_custom=extra))


# ---------------------------------------------------------------- deep copy
def test_deep_copy_rules_vs_instructions(report):
    a = report["assessment"]
    assert a["summary"]["deep_copy_rule_count"] == 2
    assert a["summary"]["deep_copy_relationship_instruction_count"] == 3
    rule = next(r for r in inv(report)["deep_copy_rules"] if r["operation"] == "ITEM_copy_rev")
    assert rule["behaviour_summary"] == {"copy": 1, "exclude": 1}
    assert rule["property_copy_settings"]["explicit_CopyFromOriginal"] == {"x9_weight": "false"}
    assert rule["property_copy_settings"]["default_CopyFromOriginal"] == "true"
    part_rev = next(t for t in inv(report)["custom_business_object_types"] if t["internal_name"] == "X9_PartRevision")
    inherited = part_rev["applicable_deep_copy_rules"]["inherited_candidates"]
    assert inherited == [{"source_type": "ItemRevision", "operation": "SaveAs", "instruction_count": 1,
                          "basis": "candidate: defined on ancestor; override resolution needs live check"}]


@pytest.mark.parametrize("extra,code", [
    ('<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="IMAN_specification" propertyType="Relation" '
     'objectTypeName="PDF" conditionName="isTrue" operationName="ITEM_copy_rev" copyType="CopyAsObject" '
     'isTargetPrimary="true"/>', "CONFLICTING_DEEP_COPY_INSTRUCTIONS"),
    ('<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="Ghost_rel" propertyType="Relation" '
     'objectTypeName="PDF" conditionName="isTrue" operationName="SaveAs" copyType="NoCopy" isTargetPrimary="true"/>',
     "DEEP_COPY_UNRESOLVED_RELATION"),
    ('<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="IMAN_specification" propertyType="Relation" '
     'objectTypeName="GhostType" conditionName="isTrue" operationName="SaveAs" copyType="NoCopy" '
     'isTargetPrimary="true"/>', "DEEP_COPY_UNKNOWN_TARGET_TYPE"),
    ('<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="IMAN_specification" propertyType="Relation" '
     'objectTypeName="PDF" conditionName="isTrue" operationName="Other" copyType="Teleport" isTargetPrimary="true"/>',
     "INCOMPLETE_COPY_BEHAVIOUR"),
])
def test_deep_copy_defects(tmp_path, extra, code):
    assert code in findings_by_code(scan(tmp_path, extra_custom=extra))


# ---------------------------------------------------------------- revision
def test_revision_generation_vs_selection(report):
    a = report["assessment"]
    gen = inv(report)["revision_generation_rules"]
    assert [g["naming_rule"] for g in gen] == ["X9_RevNR"] and gen[0]["patterns"] == ["nn"]
    assert a["summary"]["revision_generation_rule_count"] == 1
    assert a["summary"]["revision_scheme_count"] == 0
    assert a["summary"]["revision_selection_rule_count"] is None
    assert a["status"]["categories"]["revision_rules"]["status"] == "partial"
    part = next(t for t in inv(report)["custom_item_types"] if t["internal_name"] == "X9_Part")
    assert part["applicable_revision_rules"] == [gen[0]["id"]]


REV_SCHEME = """
<TcRevNamingRule name="X9_RevScheme" excludeSkipLetters="true">
  <TcInitRevDetails revisionType="Alphabetic" revisionStart="A" revisionDescription="released"/>
  <TcSecondaryRevDetails revisionType="Numeric" revisionStart="01"/>
  <TcSupplementalRevDetails supplementalRevFormat="CurrentRevLetterNumericNoZeroFill"/>
</TcRevNamingRule>
<TcNamingRuleAttach ruleName="X9_RevScheme" typeName="X9_Part" propertyName="item_revision_id" case="Upper"
                    conditionName="isTrue" ruleType="RevisionNamingRule"/>
<TcRevNamingRule name="X9_Unused" excludeSkipLetters="false">
  <TcInitRevDetails revisionType="Numeric" revisionStart="1"/>
</TcRevNamingRule>
"""


def test_revision_schemes_read_from_templates(tmp_path):
    report = scan(tmp_path, extra_custom=REV_SCHEME)
    a = report["assessment"]
    schemes = {s["name"]: s for s in inv(report)["revision_schemes"]}
    assert a["summary"]["revision_scheme_count"] == 2
    s = schemes["X9_RevScheme"]
    assert s["exclude_skip_letters"] is True
    assert s["initial"] == {"format": "Alphabetic", "start": "A", "description": "released"}
    assert s["secondary"] == {"format": "Numeric", "start": "01", "description": None}
    assert s["supplemental"]["format"] == "CurrentRevLetterNumericNoZeroFill"
    assert [x["type"] for x in s["attachments"]] == ["X9_Part"]
    mapping = next(m for m in inv(report)["revision_type_mappings"] if m.get("item_type") == "X9_Part")
    assert mapping["revision_scheme"] == "X9_RevScheme"
    codes = findings_by_code(report)
    assert "UNATTACHED_REVISION_NAMING_RULE" in codes
    # a revision scheme attachment is not an ordinary naming rule and not a revision-ID naming rule
    assert "UNRESOLVED_NAMING_RULE" not in codes and "UNRESOLVED_REVISION_NAMING_RULE" not in codes
    assert all(g["naming_rule"] != "X9_RevScheme" for g in inv(report)["revision_generation_rules"])


def test_item_type_without_revision_type_warned(tmp_path):
    extra = '<TcStandardType typeName="X9_Lone" parentTypeName="Item" typeClassName="Item"/>'
    assert "ITEM_TYPE_WITHOUT_REVISION_TYPE" in findings_by_code(scan(tmp_path, extra_custom=extra))


# ---------------------------------------------------------------- other content
def test_unhandled_custom_elements_are_listed(report):
    other = inv(report)["other_custom_definitions"]["by_element"]
    assert other["TcGRMRule"]["count"] == 1
