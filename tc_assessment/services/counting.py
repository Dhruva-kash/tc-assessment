"""CountingService: reproducible totals from the detailed inventory.

Rules: a count is an integer only when its category completed (or, for counts whose basis is
explicitly template-verified, when the template scan completed); otherwise ``null``. Only
definitions classified ``custom`` are counted; ``unknown`` ones are counted separately.
"""

from __future__ import annotations


def _custom(items, key="customization_classification"):
    return [i for i in items if i.get(key) == "custom"]


def compute_summary(inv: dict, status: dict[str, str], live: dict | None,
                    template_class: dict[str, str], template_scan_complete: bool = True) -> tuple[dict, dict, dict]:
    done = lambda cat: status.get(cat) == "completed"  # noqa: E731
    types = _custom(inv["custom_item_types"])
    props = _custom(inv["custom_properties"])
    custom_prop_ids = {p["id"] for p in props}
    custom_type_names = {t["internal_name"] for t in _custom(inv["custom_business_object_types"])}
    assoc = [m for m in inv["type_property_mappings"]
             if m["definition_id"] in custom_prop_ids and m["type"] in custom_type_names]
    lovs = _custom(inv["custom_lovs"])
    rules = _custom(inv["naming_rules"])
    rule_names = {r["internal_name"] for r in rules}
    seqs = [s for s in inv["sequence_generators"] if s["naming_rule"] in rule_names]
    dcr = _custom(inv["deep_copy_rules"])
    dci = _custom(inv["deep_copy_instructions"])
    revgen = _custom(inv["revision_generation_rules"])
    sel = live.get("revision_selection_rules") if live else None

    summary = {
        "custom_item_type_count": len(types) if done("custom_item_types") else None,
        "unique_custom_property_count": len(props) if done("custom_properties") else None,
        "type_property_association_count": len(assoc) if done("custom_properties") else None,
        "custom_lov_definition_count": len(lovs) if done("custom_lovs") else None,
        "lov_value_entry_count": sum(l["value_count"] or 0 for l in lovs) if done("custom_lovs") else None,
        "naming_rule_count": len(rules) if done("naming_rules") else None,
        "sequence_generator_count": len(seqs) if done("naming_rules") else None,
        "deep_copy_rule_count": len(dcr) if done("deep_copy_rules") else None,
        "deep_copy_relationship_instruction_count": len(dci) if done("deep_copy_rules") else None,
        # template-verified basis; see count_basis
        "revision_generation_rule_count": len(revgen)
        if template_scan_complete and status.get("revision_rules") in ("completed", "partial") else None,
        "revision_scheme_count": len(_custom(inv["revision_schemes"]))
        if template_scan_complete and status.get("revision_rules") in ("completed", "partial") else None,
        "revision_selection_rule_count": len(sel) if isinstance(sel, list) else None,
    }
    extended = {
        "custom_business_object_type_count": len(custom_type_names) if done("custom_item_types") else None,
        "custom_business_object_types_by_kind": _by(_custom(inv["custom_business_object_types"]), "kind")
        if done("custom_item_types") else None,
        "operation_input_type_count": len([o for o in inv["operation_input_types"]
                                           if template_class.get(o["source_template"]) == "custom"]),
        "standard_types_extended_count": len(inv["standard_types_extended"]),
        "inherited_property_association_count": sum(1 for m in assoc if m["relation"] == "inherited")
        if done("custom_properties") else None,
        "custom_properties_by_data_type": _by(props, "data_type") if done("custom_properties") else None,
        "static_lov_count": sum(1 for l in lovs if l["classification"] == "static") if done("custom_lovs") else None,
        "dynamic_lov_count": sum(1 for l in lovs if l["classification"] == "dynamic") if done("custom_lovs") else None,
        "property_lov_mapping_count": len(inv["property_lov_mappings"]) if done("custom_lovs") else None,
        "naming_rule_item_types_covered": len({a["type"] for a in inv["naming_rule_attachments"]
                                               if a["rule"] in rule_names}) if done("naming_rules") else None,
        "unclassified": {
            "item_types": sum(1 for t in inv["custom_item_types"] if t["customization_classification"] == "unknown"),
            "business_object_types": sum(1 for t in inv["custom_business_object_types"]
                                         if t["customization_classification"] == "unknown"),
            "properties": sum(1 for p in inv["custom_properties"] if p["customization_classification"] == "unknown"),
            "lovs": sum(1 for l in inv["custom_lovs"] if l["customization_classification"] == "unknown"),
            "naming_rules": sum(1 for r in inv["naming_rules"] if r["customization_classification"] == "unknown"),
            "deep_copy_instructions": sum(1 for i in inv["deep_copy_instructions"]
                                          if i["customization_classification"] == "unknown"),
        },
    }
    basis = {
        "custom_item_type_count": "custom types whose hierarchy reaches Item",
        "unique_custom_property_count": "unique (owner, name) definitions in custom templates",
        "type_property_association_count": "(custom type, custom property) pairs, direct + inherited, closest definition wins",
        "custom_lov_definition_count": "TcLOV + LOVDynamic + TcLOVExtent defined in custom templates",
        "lov_value_entry_count": "TcLOVValue entries of custom static LOVs (dynamic LOV values not retrieved)",
        "naming_rule_count": "TcNamingRule in custom templates",
        "sequence_generator_count": "TcCounter elements under custom naming-rule patterns",
        "deep_copy_rule_count": "(source type, operation) groups with >=1 custom instruction",
        "deep_copy_relationship_instruction_count": "TcDeepCopyRule elements in custom templates",
        "revision_generation_rule_count": "template-verified: naming rules attached to item_revision_id by custom "
                                          "templates; server-side default schemes not included",
        "revision_scheme_count": "TcRevNamingRule (revision naming rules) defined in custom templates; "
                                 "Teamcenter's built-in default revision IDs are not counted",
        "revision_selection_rule_count": "RevisionRule objects from live getRevisionRules; null if not run",
    }
    return summary, extended, basis


def _by(items, key):
    out = {}
    for i in items:
        out[i.get(key) or "unknown"] = out.get(i.get(key) or "unknown", 0) + 1
    return dict(sorted(out.items()))
