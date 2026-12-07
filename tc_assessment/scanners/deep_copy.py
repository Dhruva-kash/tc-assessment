"""DeepCopyScanner: deep-copy rules and their relationship-level instructions.

Each ``TcDeepCopyRule`` element is one *relationship-level instruction*. A *deep-copy rule* is
the set of instructions for one ``(source type, operation)`` pair - that is the unit Teamcenter
evaluates for an operation such as ``ITEM_copy_rev`` (Revise) or ``SaveAs``.

Property-level copy behaviour is not part of ``TcDeepCopyRule``; it is configured with the
``CopyFromOriginal`` property constant, reported here per source type.
"""

from __future__ import annotations

from collections import defaultdict

from ..model_index import ModelIndex
from .common import CategoryResult, Findings, boolish, condition_status
from .properties import PropertyCatalog

CATEGORY = "deep_copy_rules"

COPY_BEHAVIOUR = {
    "CopyAsObject": "copy",
    "CopyAsReference": "reference",
    "NoCopy": "exclude",
    "Select": "user_selected",
    "SystemCopy": "system_copy",
    "RelateToLatest": "relate_to_latest",
    "ReviseAndRelateToLatest": "revise_and_relate_to_latest",
    "CopyAsObjectOrReferenceNewCopy": "copy_or_reference_new_copy",
    "CopyAsReferenceOrReferenceNewCopy": "reference_or_reference_new_copy",
    "NoCopyOrReferenceNewCopy": "exclude_or_reference_new_copy",
}


def scan_deep_copy(index: ModelIndex, catalog: PropertyCatalog, findings: Findings) -> tuple[dict, CategoryResult]:
    result = CategoryResult(name=CATEGORY, sources=["bmide_templates"])
    result.set_status("in_progress")

    instructions = []
    seen: dict[tuple, dict] = {}
    for el in index.by_tag.get("TcDeepCopyRule", []):
        src_type = el.get("typeName")
        relevant = index.in_custom_scope(el) or (src_type in index.types and index.in_custom_scope(index.types[src_type]))
        if not relevant:
            continue
        result.resources_discovered += 1
        copy_type = el.get("copyType")
        key = (src_type, el.get("operationName"), el.get("relRefPropName"), el.get("propertyType"),
               el.get("objectTypeName"), el.get("isTargetPrimary"), el.get("conditionName"))
        ins = {
            "id": "dci:" + "|".join(str(k) for k in key),
            "source_type": src_type,
            "operation": el.get("operationName"),
            "relationship": el.get("relRefPropName"),
            "relationship_kind": el.get("propertyType"),
            "other_side_type": el.get("objectTypeName") or None,
            "copy_type": copy_type,
            "behaviour": COPY_BEHAVIOUR.get(copy_type, "uninterpreted"),
            "condition": el.get("conditionName"),
            "condition_status": condition_status(el.get("conditionName")),
            "is_target_primary": boolish(el.get("isTargetPrimary")),
            "copy_relation_attributes": boolish(el.get("copyRelationAttributes")),
            "is_required": boolish(el.get("isRequired")),
            "secured": boolish(el.get("secured")),
            "description": el.get("description") or None,
            "source_template": el.template,
            "customization_classification": index.template_class(el.template),
            "evidence": [el.evidence()],
        }
        if key in seen:
            prev = seen[key]
            if prev["copy_type"] != copy_type:
                findings.error("CONFLICTING_DEEP_COPY_INSTRUCTIONS", CATEGORY,
                               f"same relationship target with copyType {prev['copy_type']!r} vs {copy_type!r}",
                               ins["id"], prev["evidence"] + ins["evidence"])
            else:
                findings.warning("DUPLICATE_DEEP_COPY_INSTRUCTION", CATEGORY, "identical instruction repeated",
                                 ins["id"], prev["evidence"] + ins["evidence"])
            continue
        seen[key] = ins
        if ins["behaviour"] == "uninterpreted":
            findings.warning("INCOMPLETE_COPY_BEHAVIOUR", CATEGORY, f"copyType {copy_type!r} not interpreted",
                             ins["id"], ins["evidence"])
        if src_type not in index.types:
            findings.error("DEEP_COPY_UNKNOWN_SOURCE_TYPE", CATEGORY, f"source type {src_type!r} not defined",
                           ins["id"], ins["evidence"])
        if ins["other_side_type"] and ins["other_side_type"] not in index.types:
            findings.error("DEEP_COPY_UNKNOWN_TARGET_TYPE", CATEGORY,
                           f"other-side type {ins['other_side_type']!r} not defined", ins["id"], ins["evidence"])
        rel = ins["relationship"]
        if ins["relationship_kind"] == "Relation":
            if rel not in index.types:
                findings.error("DEEP_COPY_UNRESOLVED_RELATION", CATEGORY, f"relation type {rel!r} not defined",
                               ins["id"], ins["evidence"])
        elif ins["relationship_kind"] == "ReferenceProperty" and src_type in index.types:
            if rel not in catalog.type_table(src_type):
                findings.warning("DEEP_COPY_UNRESOLVED_REFERENCE_PROPERTY", CATEGORY,
                                 f"reference property {rel!r} not found on {src_type}", ins["id"], ins["evidence"])
        instructions.append(ins)
        result.resources_retrieved += 1

    groups = defaultdict(list)
    for ins in instructions:
        groups[(ins["source_type"], ins["operation"])].append(ins)
    rules = []
    for (src, op), lst in sorted(groups.items()):
        copy_from_original = {p: consts["CopyFromOriginal"] for (t, p), consts in sorted(catalog.constants.items())
                              if t == src and "CopyFromOriginal" in consts}
        rules.append({
            "id": f"deepcopy:{src}|{op}",
            "source_type": src,
            "operation": op,
            # The new object's type is decided by the operation, not stated in rule metadata.
            "target_type": None,
            "related_object_types": sorted({i["other_side_type"] for i in lst if i["other_side_type"]}),
            "instruction_ids": [i["id"] for i in lst],
            "instruction_count": len(lst),
            "relationships": sorted({i["relationship"] for i in lst}),
            "behaviour_summary": dict(sorted(_count(i["behaviour"] for i in lst).items())),
            "conditional": any(i["condition_status"] == "conditional" for i in lst),
            "property_copy_settings": {
                "explicit_CopyFromOriginal": copy_from_original,
                "default_CopyFromOriginal": catalog.constant_defaults.get("CopyFromOriginal"),
                "basis": "TcPropertyConstantAttach CopyFromOriginal on the source type (direct only); "
                         "properties without an attachment use the constant default",
            },
            "templates": sorted({i["source_template"] for i in lst}),
            "customization_classification": "custom" if any(i["customization_classification"] == "custom" for i in lst)
            else lst[0]["customization_classification"],
            "precedence": "not expressed in template metadata",
            "retrieval_status": "retrieved",
        })

    result.set_status("completed")
    result.count_verified = True
    result.notes.append("rule = (source type, operation) group; instruction = one TcDeepCopyRule element")
    return {"deep_copy_rules": rules, "deep_copy_instructions": instructions}, result


def _count(items):
    out = defaultdict(int)
    for i in items:
        out[i] += 1
    return out
