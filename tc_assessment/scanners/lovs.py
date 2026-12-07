"""LovScanner: LOV definitions, values, attachments and cascading (sub-LOV) dependencies.

Definition elements: ``TcLOV`` (values in ``TcLOVValue`` children), ``LOVDynamic`` (query-based;
the query clause is recorded verbatim and **never executed**) and ``TcLOVExtent`` (values are
instances of a class, resolved at runtime).
"""

from __future__ import annotations

from collections import defaultdict

from ..model_index import ModelIndex
from .common import CategoryResult, Findings, condition_status
from .properties import PropertyCatalog

CATEGORY = "custom_lovs"
LOV_TAGS = ("TcLOV", "LOVDynamic", "TcLOVExtent")


def _implementation(el) -> str:
    if el.tag == "LOVDynamic":
        return "dynamic_query"
    if el.tag == "TcLOVExtent" or "Extent" in (el.get("lovType") or ""):
        return "dynamic_extent"
    if (el.get("lovType") or "").startswith("ListOfValues"):
        return "static"
    # lovType names a business-object class implementing the LOV in code.
    return "custom_implementation"


def scan_lovs(index: ModelIndex, catalog: PropertyCatalog, findings: Findings) -> tuple[dict, CategoryResult]:
    result = CategoryResult(name=CATEGORY, sources=["bmide_templates"])
    result.set_status("in_progress")

    all_lovs = {}
    for tag in LOV_TAGS:
        for el in index.by_tag.get(tag, []):
            name = el.get("name")
            if name in all_lovs:
                prev = all_lovs[name]
                if index.in_custom_scope(el) or index.in_custom_scope(prev):
                    findings.error("DUPLICATE_LOV_DEFINITION", CATEGORY, "LOV defined more than once", name,
                                   [prev.evidence(), el.evidence()])
                continue
            all_lovs[name] = el

    # ---- attachments (all; filtered to custom relevance below)
    attachments = []
    for att in index.by_tag.get("TcLOVAttach", []):
        for info in att.children:
            if info.tag != "TcLOVAttachPropertyInfo":
                continue
            attachments.append({
                "lov": att.get("lovName"), "type": att.get("typeName"),
                "property": info.get("valuePropertyName"),
                "condition": info.get("conditionName"), "status": condition_status(info.get("conditionName")),
                "override": info.get("override"), "level": info.get("level"),
                "template": att.template, "evidence": [att.evidence()], "_el": att,
            })
    sub_lovs = [{
        "target_lov": s.get("targetLOVName"), "target_value": s.get("targetValue"),
        "sub_lov": s.get("subLOVName"), "condition": s.get("conditionName"),
        "template": s.template, "evidence": [s.evidence()], "_el": s,
    } for s in index.by_tag.get("TcLOVValueSubLOVAttach", [])]

    custom_names = {n for n, el in all_lovs.items() if index.in_custom_scope(el)}
    relevant_attach = [a for a in attachments
                       if a["lov"] in custom_names or index.in_custom_scope(a["_el"])
                       or (a["type"] in index.types and index.in_custom_scope(index.types[a["type"]]))]

    # ---- reference integrity of relevant attachments
    for a in relevant_attach:
        subj = f"{a['type']}.{a['property']}->{a['lov']}"
        if a["lov"] not in all_lovs:
            findings.error("UNRESOLVED_LOV_REFERENCE", CATEGORY, f"LOV {a['lov']!r} not defined", subj, a["evidence"])
        if a["type"] not in index.types:
            findings.error("LOV_ATTACH_UNKNOWN_TYPE", CATEGORY, f"type {a['type']!r} not defined", subj, a["evidence"])
        elif a["property"] not in catalog.type_table(a["type"]):
            findings.error("LOV_ATTACH_UNKNOWN_PROPERTY", CATEGORY,
                           f"property {a['property']!r} not found on {a['type']}", subj, a["evidence"])
        if a["status"] == "inactive":
            findings.warning("LOV_ATTACH_INACTIVE", CATEGORY,
                             "attachment condition is isFalse; it never applies", subj, a["evidence"])
    by_slot = defaultdict(list)
    for a in relevant_attach:
        if a["status"] != "inactive":
            by_slot[(a["type"], a["property"])].append(a)
    for (t, p), lst in sorted(by_slot.items()):
        if len({a["lov"] for a in lst}) > 1:
            findings.warning("MULTIPLE_LOVS_ON_PROPERTY", CATEGORY,
                             f"{len(lst)} non-inactive LOV attachments: {sorted(a['lov'] for a in lst)}",
                             f"{t}.{p}", [e for a in lst for e in a["evidence"]])

    for s in sub_lovs:
        if s["target_lov"] in custom_names or s["sub_lov"] in custom_names or index.in_custom_scope(s["_el"]):
            for role in ("target_lov", "sub_lov"):
                if s[role] not in all_lovs:
                    findings.error("UNRESOLVED_SUB_LOV", CATEGORY, f"{role} {s[role]!r} not defined",
                                   s["sub_lov"], s["evidence"])

    # ---- custom LOV inventory
    inventory_lovs = []
    for name in sorted(custom_names):
        el = all_lovs[name]
        result.resources_discovered += 1
        impl = _implementation(el)
        values, seen = [], defaultdict(int)
        for i, v in enumerate(c for c in el.children if c.tag == "TcLOVValue"):
            val = v.get("value")
            seen[val] += 1
            values.append({
                "id": f"lovvalue:{name}::{val}",
                "value": val,
                "display_label": index.display(f"LOVValue{{::}}{name}{{::}}{val}") or val,
                "description": index.display(f"LOVValueDescription{{::}}{name}{{::}}{val}") or v.get("description") or None,
                "condition": v.get("conditionName"),
                "status": condition_status(v.get("conditionName")),
                "order": i + 1,
            })
        for val, n in seen.items():
            if n > 1:
                findings.warning("DUPLICATE_LOV_VALUE", CATEGORY, f"value {val!r} appears {n} times", name, [el.evidence()])
        lov_attach = [a for a in attachments if a["lov"] == name]
        deps_out = [{"value": s["target_value"], "sub_lov": s["sub_lov"], "condition": s["condition"]}
                    for s in sub_lovs if s["target_lov"] == name]
        deps_in = [{"parent_lov": s["target_lov"], "value": s["target_value"]} for s in sub_lovs if s["sub_lov"] == name]
        entry = {
            "id": f"lov:{name}",
            "internal_name": name,
            "display_name": index.display(f"LOV{{::}}{name}"),
            "description": el.get("description") or None,
            "lov_type": el.get("lovType") or el.get("dataType"),
            "implementation": impl,
            "classification": "static" if impl == "static" else "dynamic",
            "usage": el.get("usage"),
            "source_template": el.template,
            "customization_classification": index.template_class(el.template),
            "values": values if impl == "static" else [],
            "value_count": len(values) if impl == "static" else None,
            "values_retrieved": impl == "static",
            "ordering": "definition order (as listed in template)" if values else None,
            "dynamic_source": ({
                "query_type": el.get("queryType"), "query_clause": el.get("queryClause"),
                "value_attribute": el.get("lovValueAttribute"),
                "description_attribute": el.get("lovValueDescriptionAttribute"),
                "filter_attributes": [c.get("value") for c in el.children if c.tag == "LOVFilterAttribute"],
                "reference_class": el.get("referenceClass"), "reference_attribute": el.get("referenceAttribute"),
                "executed": False,
            } if impl != "static" else None),
            "referenced_properties": sorted({f"{a['type']}.{a['property']}" for a in lov_attach}),
            "applicable_types": sorted({a["type"] for a in lov_attach}),
            "dependent_lovs": deps_out,
            "parent_lovs": deps_in,
            "evidence": [el.evidence()],
            "retrieval_status": "retrieved" if impl == "static" else "definition_only",
        }
        if impl != "static":
            findings.warning("DYNAMIC_LOV_NOT_EXECUTED", CATEGORY,
                             "dynamic LOV recorded as definition only; runtime values not retrieved "
                             "(execution requires explicit authorization)", name, [el.evidence()])
        if not lov_attach and not deps_in:
            findings.warning("ORPHANED_LOV", CATEGORY, "custom LOV is not attached to any property "
                             "and is not a sub-LOV", name, [el.evidence()])
        elif lov_attach and all(a["status"] == "inactive" for a in lov_attach) and not deps_in:
            findings.warning("LOV_ONLY_INACTIVE_ATTACHMENTS", CATEGORY,
                             "all attachments use condition isFalse", name, [el.evidence()])
        if impl == "static" and not values:
            findings.warning("EMPTY_STATIC_LOV", CATEGORY, "static LOV defines no values", name, [el.evidence()])
        inventory_lovs.append(entry)
        result.resources_retrieved += 1

    mappings = [{k: v for k, v in a.items() if not k.startswith("_")} | {
        "lov_classification": index.template_class(all_lovs[a["lov"]].template) if a["lov"] in all_lovs else "unresolved",
        "attachment_classification": index.template_class(a["template"]),
    } for a in sorted(relevant_attach, key=lambda a: (a["type"], a["property"], a["lov"]))]

    result.set_status("completed")
    result.count_verified = True
    return {
        "custom_lovs": inventory_lovs,
        "property_lov_mappings": mappings,
        "lov_dependencies": [{k: v for k, v in s.items() if not k.startswith("_")} for s in sub_lovs
                             if s["target_lov"] in custom_names or s["sub_lov"] in custom_names],
    }, result
