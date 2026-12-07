"""Test fixtures.

ALL XML PRODUCED HERE IS SYNTHETIC TEST DATA. It mimics the structure of BMIDE template files
(element and attribute names verified against a Tc2312 deployed model) but the types, properties,
LOVs and rules are invented for testing and do not describe any real Teamcenter environment.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tc_assessment.config import ScanConfig  # noqa: E402

NS = "http://teamcenter.com/BusinessModel/TcBusinessData"
SYNTHETIC = "<!-- SYNTHETIC TEST FIXTURE - not real Teamcenter configuration -->"

BASE_TEMPLATE = """
<TcStandardType typeName="BusinessObject" parentTypeName="NULL" typeClassName="BusinessObject" isAbstract="true"/>
<TcStandardType typeName="POM_object" parentTypeName="BusinessObject" typeClassName="POM_object" isAbstract="true"/>
<TcStandardType typeName="WorkspaceObject" parentTypeName="POM_object" typeClassName="WorkspaceObject"/>
<TcStandardType typeName="Item" parentTypeName="WorkspaceObject" typeClassName="Item">
  <TcProperty propName="revision_list" propTypeName="Runtime" propValueType="PROP_typed_reference" isArray="true" arrayLength="-1" propMaxStringLength="0" referencedType="ItemRevision" referencedTypeConstant="" description=""/>
</TcStandardType>
<TcStandardType typeName="ItemRevision" parentTypeName="WorkspaceObject" typeClassName="ItemRevision"/>
<OperationInputType typeName="ItemCreI" parentTypeName="NULL" typeClassName="ItemCreI" isAbstract="false"/>
<TcForm typeName="Form" parentTypeName="WorkspaceObject" typeClassName="Form" formStorageClassName="POM_object"/>
<TcStandardType typeName="Dataset" parentTypeName="WorkspaceObject" typeClassName="Dataset"/>
<TcDataset typeName="PDF" parentTypeName="Dataset" typeClassName="Dataset"/>
<TcStandardType typeName="ImanRelation" parentTypeName="POM_object" typeClassName="ImanRelation"/>
<TcStandardType typeName="IMAN_specification" parentTypeName="ImanRelation" typeClassName="ImanRelation"/>
<TcClass className="POM_object" parentClassName="NULL">
  <TcAttribute attributeName="owning_site" attributeType="POM_typed_reference" typedRefClassName="POM_object" isArray="false" isNullsAllowed="true" maxStringLength="0" description=""/>
</TcClass>
<TcClass className="WorkspaceObject" parentClassName="POM_object">
  <TcAttribute attributeName="object_name" attributeType="POM_string" maxStringLength="128" isArray="false" isNullsAllowed="false" description=""/>
</TcClass>
<TcClass className="Item" parentClassName="WorkspaceObject">
  <TcAttribute attributeName="item_id" attributeType="POM_string" maxStringLength="128" isArray="false" isNullsAllowed="false" description=""/>
</TcClass>
<TcClass className="ItemRevision" parentClassName="WorkspaceObject">
  <TcAttribute attributeName="item_revision_id" attributeType="POM_string" maxStringLength="32" isArray="false" isNullsAllowed="false" description=""/>
</TcClass>
<TcClass className="Form" parentClassName="WorkspaceObject"/>
<TcClass className="Dataset" parentClassName="WorkspaceObject"/>
<TcClass className="ImanRelation" parentClassName="POM_object"/>
<TcPropertyConstant name="Required" dataType="Boolean" defaultValue="false"/>
<TcPropertyConstant name="Modifiable" dataType="List" defaultValue="Read"/>
<TcPropertyConstant name="CopyFromOriginal" dataType="Boolean" defaultValue="true"/>
<TcDeepCopyRule typeName="ItemRevision" relRefPropName="IMAN_specification" propertyType="Relation" objectTypeName="Dataset" conditionName="isTrue" operationName="SaveAs" copyType="CopyAsReference" isTargetPrimary="true" secured="false" copyRelationAttributes="true" isRequired="false" description=""/>
<TcLOV name="Std_units" lovType="ListOfValuesString" usage="Exhaustive" description="">
  <TcLOVValue value="mm" description="" conditionName="isTrue"/>
</TcLOV>
"""

CUSTOM_TEMPLATE = """
<TcClass className="X9_Part" parentClassName="Item">
  <TcAttribute attributeName="x9_supplier" attributeType="POM_string" maxStringLength="64" isArray="false" isNullsAllowed="true" description=""/>
  <TcAttribute attributeName="x9_grade" attributeType="POM_int" maxStringLength="0" isArray="false" isNullsAllowed="true" description=""/>
</TcClass>
<TcClass className="X9_PartRevision" parentClassName="ItemRevision">
  <TcAttribute attributeName="x9_weight" attributeType="POM_double" maxStringLength="0" isArray="false" isNullsAllowed="false" description=""/>
</TcClass>
<TcClass className="X9_FormStorage" parentClassName="POM_object">
  <TcAttribute attributeName="x9_cost" attributeType="POM_double" maxStringLength="0" isArray="false" isNullsAllowed="true" description=""/>
</TcClass>
<TcStandardType typeName="X9_Part" parentTypeName="Item" typeClassName="X9_Part" isAbstract="false" functionality="X9"/>
<TcStandardType typeName="X9_SubPart" parentTypeName="X9_Part" typeClassName="X9_Part" isAbstract="false" functionality="X9"/>
<TcStandardType typeName="X9_PartRevision" parentTypeName="ItemRevision" typeClassName="X9_PartRevision" isAbstract="false"/>
<TcForm typeName="X9_Form" parentTypeName="Form" typeClassName="Form" formStorageClassName="X9_FormStorage"/>
<TcStandardType typeName="X9_FormStorage" parentTypeName="POM_object" typeClassName="X9_FormStorage"/>
<OperationInputType typeName="X9_PartCreI" parentTypeName="ItemCreI" typeClassName="X9_PartCreI" isAbstract="false"/>
<TcTypeConstantAttach constantName="ItemRevision" typeName="X9_Part" value="X9_PartRevision"/>
<TcPropertyConstantAttach constantName="Required" typeName="X9_Part" propertyName="x9_supplier" value="true"/>
<TcPropertyConstantAttach constantName="Modifiable" typeName="X9_Part" propertyName="x9_supplier" value="Write"/>
<TcPropertyConstantAttach constantName="CopyFromOriginal" typeName="X9_PartRevision" propertyName="x9_weight" value="false"/>
<TcCompoundPropertyRule destTypeName="X9_PartRevision" destPropertyName="x9_supplier_cp" sourceTypeName="X9_Part" sourcePropertyName="x9_supplier" isReadOnly="true" pathToSource="REF(items_tag,X9_Part).x9_supplier" description=""/>
<TcLOV name="X9_grades" lovType="ListOfValuesInteger" usage="Exhaustive" description="">
  <TcLOVValue value="1" description="low" conditionName="isTrue"/>
  <TcLOVValue value="2" description="high" conditionName="isTrue"/>
  <TcLOVValue value="3" description="retired" conditionName="isFalse"/>
</TcLOV>
<TcLOV name="X9_orphan" lovType="ListOfValuesString" usage="Suggestive" description="">
  <TcLOVValue value="a" description="" conditionName="isTrue"/>
</TcLOV>
<LOVDynamic name="X9_dyn" dataType="PROP_string" lovValueAttribute="object_name" queryType="WorkspaceObject" queryClause="SELECT qid FROM WorkspaceObject" usage="Exhaustive" description=""/>
<TcLOVAttach lovName="X9_grades" typeName="X9_Part">
  <TcLOVAttachPropertyInfo valuePropertyName="x9_grade" conditionName="isTrue" override="false" level="0"/>
</TcLOVAttach>
<TcLOVAttach lovName="X9_dyn" typeName="X9_PartRevision">
  <TcLOVAttachPropertyInfo valuePropertyName="x9_weight" conditionName="isTrue" override="false" level="0"/>
</TcLOVAttach>
<TcLOVAttach lovName="Std_units" typeName="X9_Part">
  <TcLOVAttachPropertyInfo valuePropertyName="x9_supplier" conditionName="isTrue" override="false" level="0"/>
</TcLOVAttach>
<TcNamingRule name="X9_PartNR">
  <TcPattern generateCounters="true" patternString="&quot;X9-&quot;nnnnn">
    <TcCounter initialValue="X9-00001" maximumValue="X9-99999"/>
  </TcPattern>
</TcNamingRule>
<TcNamingRuleAttach ruleName="X9_PartNR" typeName="X9_Part" propertyName="item_id" case="Mix" conditionName="isTrue" override="false" ruleType="NamingRule" description=""/>
<TcNamingRule name="X9_RevNR">
  <TcPattern generateCounters="true" patternString="nn">
    <TcCounter initialValue="01" maximumValue="99"/>
  </TcPattern>
</TcNamingRule>
<TcNamingRuleAttach ruleName="X9_RevNR" typeName="X9_PartRevision" propertyName="item_revision_id" case="Mix" conditionName="isTrue" override="false" ruleType="NamingRule" description=""/>
<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="IMAN_specification" propertyType="Relation" objectTypeName="X9_Form" conditionName="isTrue" operationName="ITEM_copy_rev" copyType="CopyAsObject" isTargetPrimary="true" secured="true" copyRelationAttributes="true" isRequired="false" description=""/>
<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="IMAN_specification" propertyType="Relation" objectTypeName="PDF" conditionName="isTrue" operationName="ITEM_copy_rev" copyType="NoCopy" isTargetPrimary="true" secured="true" copyRelationAttributes="true" isRequired="false" description=""/>
<TcDeepCopyRule typeName="X9_PartRevision" relRefPropName="IMAN_specification" propertyType="Relation" objectTypeName="PDF" conditionName="isTrue" operationName="SaveAs" copyType="CopyAsObject" isTargetPrimary="true" secured="true" copyRelationAttributes="true" isRequired="false" description=""/>
<TcGRMRule primaryTypeName="X9_PartRevision" secondaryTypeName="X9_Form" relationTypeName="IMAN_specification" conditionName="isTrue"/>
"""

LANG = """<?xml version="1.0" encoding="UTF-8"?>
<TcBusinessDataLocalization xmlns="http://teamcenter.com/BusinessModel/TcBusinessDataLocalization">
<Add>
  <key locale="en_US" id="BusinessObject{::}X9_Part" status="Approved">Synthetic Part</key>
  <key locale="en_US" id="Property{::}X9_Part{::}x9_supplier" status="Approved">Supplier</key>
  <key locale="en_US" id="LOVValue{::}X9_grades{::}1" status="Approved">Low</key>
</Add>
</TcBusinessDataLocalization>
"""


def template_xml(body: str) -> str:
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n{SYNTHETIC}\n'
            f'<TcBusinessData xmlns="{NS}" Date=""><Add>{body}</Add></TcBusinessData>\n')


def dependency_xml(name: str, tc_flag: str | None, prefixes: str, includes=("base",)) -> str:
    flag = f' teamcenterTemplate="{tc_flag}"' if tc_flag is not None else ""
    inc = "".join(f'<include file="{i}_template.xml"/>' for i in includes)
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n{SYNTHETIC}\n'
            f'<TcBusinessDataIncludes name="{name}" prefixes="{prefixes}"{flag} optional="true" '
            f'currentTemplateVersion="1.0" ActiveRelease="synthetic">{inc}</TcBusinessDataIncludes>\n')


def build_model(root: Path, custom_body: str = CUSTOM_TEMPLATE, extra_custom: str = "",
                extra_templates: dict | None = None, custom_flag: str | None = "false",
                custom_prefix: str = "X9_") -> Path:
    """Write a synthetic deployed-model directory and return it."""
    model = root / "model"
    (model / "lang").mkdir(parents=True, exist_ok=True)
    templates = {"base": (BASE_TEMPLATE, "true", "Fnd0", ()), "x9custom": (custom_body + extra_custom, custom_flag,
                                                                           custom_prefix, ("base",))}
    for name, spec in (extra_templates or {}).items():
        templates[name] = spec
    for name, (body, flag, prefix, inc) in templates.items():
        (model / f"{name}_template.xml").write_text(template_xml(body), encoding="utf-8")
        (model / f"{name}_dependency.xml").write_text(dependency_xml(name, flag, prefix, inc), encoding="utf-8")
    (model / "lang" / "x9custom_template_en_US.xml").write_text(LANG, encoding="utf-8")
    master = "".join(f'<include file="{n}_template.xml"/>' for n in templates)
    (model / "master.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n{SYNTHETIC}\n'
                                      f"<TcBusinessDataIncludes>{master}</TcBusinessDataIncludes>\n", encoding="utf-8")
    (model / "installed_templates_tem.txt").write_text("\n".join(templates) + "\n", encoding="utf-8")
    return model


@pytest.fixture
def model_dir(tmp_path) -> Path:
    return build_model(tmp_path)


@pytest.fixture
def scan_cfg(model_dir, tmp_path) -> ScanConfig:
    return ScanConfig(model_dir=model_dir, output_dir=tmp_path / "out")


def findings_by_code(report: dict) -> dict[str, list]:
    v = report["assessment"]["validation"]
    out: dict[str, list] = {}
    for f in v["errors"] + v["warnings"]:
        out.setdefault(f["code"], []).append(f)
    return out
