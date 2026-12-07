"""ItemTypeScanner: business-object type definitions, inheritance and customization classification.

``custom_item_types`` = custom types whose hierarchy reaches ``Item`` (Teamcenter item types).
All other custom business-object types (revisions, forms, form storage, datasets, ...) are
listed in ``custom_business_object_types`` so nothing is dropped. BMIDE-generated
``OperationInputType`` helpers (``*CreI``, ``*SvAI``, ``*RevI``) are counted separately and
never counted as business-object types.
"""

from __future__ import annotations

from ..model_index import ModelIndex
from .common import CategoryResult, Findings, boolish

CATEGORY = "custom_item_types"


def scan_types(index: ModelIndex, findings: Findings) -> tuple[dict, CategoryResult]:
    result = CategoryResult(name=CATEGORY, sources=["bmide_templates"])
    result.set_status("in_progress")

    # Type -> constants (ItemRevision / MasterForm / CreateInput ... pairings).
    type_constants: dict[str, dict[str, str]] = {}
    for c in index.by_tag.get("TcTypeConstantAttach", []):
        type_constants.setdefault(c.get("typeName"), {})[c.get("constantName")] = c.get("value")

    # Standard types touched by custom-scope templates (attachments onto COTS types).
    extended: dict[str, list[str]] = {}
    for tag, key in (("TcPropertyAttach", "typeName"), ("TcLOVAttach", "typeName"),
                     ("TcNamingRuleAttach", "typeName"), ("TcDeepCopyRule", "typeName"),
                     ("TcPropertyConstantAttach", "typeName"), ("TcTypeConstantAttach", "typeName"),
                     ("TcCompoundPropertyRule", "destTypeName")):
        for el in index.by_tag.get(tag, []):
            tname = el.get(key)
            tdef = index.types.get(tname)
            if index.in_custom_scope(el) and tdef is not None and not index.in_custom_scope(tdef):
                extended.setdefault(tname, []).append((tag, el.template))

    custom_types, item_types, op_inputs, standard_extended = [], [], [], []
    for name, el in sorted(index.types.items()):
        scope = index.template_class(el.template)
        if scope not in ("custom", "unknown"):
            continue
        result.resources_discovered += 1
        chain, problem = index.ancestors(name)
        kind = index.type_kind(name)
        if problem and problem.startswith("cycle:"):
            findings.error("CIRCULAR_INHERITANCE", CATEGORY, f"circular parent chain at {problem[6:]}",
                           name, [el.evidence()])
        elif problem and problem.startswith("missing:"):
            findings.error("MISSING_PARENT_TYPE", CATEGORY,
                           f"parent type {problem[8:]!r} is not defined in any scanned template",
                           name, [el.evidence()])
        consts = type_constants.get(name, {})
        entry = {
            "id": f"type:{name}",
            "internal_name": name,
            "display_name": index.display(f"BusinessObject{{::}}{name}"),
            "uid": None,  # database UID is only available from a live session
            "kind": kind,
            "definition_element": el.tag,
            "parent_type": el.get("parentTypeName"),
            "inheritance_hierarchy": chain,
            "hierarchy_resolved": problem is None,
            "description": el.get("description") or None,
            "type_class_name": el.get("typeClassName"),
            "is_abstract": boolish(el.get("isAbstract")),
            "source_template": el.template,
            "functionality": el.get("functionality"),
            "customization_classification": scope,
            "related_types": {k: v for k, v in consts.items() if k in ("ItemRevision", "MasterForm")} or None,
            # cross-links filled in by linker.link_inventory
            "direct_properties": [],
            "inherited_property_count": None,
            "applicable_naming_rules": [],
            "applicable_deep_copy_rules": [],
            "applicable_revision_rules": [],
            "applicable_lovs": [],
            "evidence": [el.evidence()],
            "retrieval_status": "retrieved",
        }
        if kind == "operation_input":
            op_inputs.append({"internal_name": name, "parent_type": entry["parent_type"],
                              "source_template": el.template, "evidence": entry["evidence"]})
        else:
            custom_types.append(entry)
            if kind == "item":
                item_types.append(entry)
        result.resources_retrieved += 1

    for tname, tags in sorted(extended.items()):
        el = index.types[tname]
        standard_extended.append({
            "internal_name": tname,
            "display_name": index.display(f"BusinessObject{{::}}{tname}"),
            "kind": index.type_kind(tname),
            "source_template": el.template,
            "customization_classification": "standard_extended",
            "extended_by": sorted({t for t, _ in tags}),
            "extended_by_templates": {tpl: index.template_class(tpl) for tpl in sorted({tp for _, tp in tags})},
        })

    result.set_status("completed")
    result.count_verified = True
    result.notes.append("custom = defined in a template classified custom (see template classification); "
                        "item types = custom types whose inheritance reaches Item")
    inventory = {
        "custom_item_types": item_types,
        "custom_business_object_types": custom_types,
        "standard_types_extended": standard_extended,
        "operation_input_types": op_inputs,
    }
    return inventory, result
