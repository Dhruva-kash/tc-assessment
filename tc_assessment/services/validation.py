"""ValidationService: the required quality checks and independent count reconciliation.

Every check reports ``passed`` / ``warnings`` / ``failed`` / ``not_applicable`` and lists the
finding codes it covers, so a failure can never disappear from the report.
"""

from __future__ import annotations

from collections import Counter

from ..scanners.common import Findings

CHECKS = [
    (1, "Duplicate type definitions", ["DUPLICATE_TYPE_DEFINITION"]),
    (2, "Missing parent types", ["MISSING_PARENT_TYPE"]),
    (3, "Circular inheritance references", ["CIRCULAR_INHERITANCE"]),
    (4, "Duplicate property definitions", ["DUPLICATE_PROPERTY_DEFINITION", "SAME_NAME_PROPERTY_DEFINITIONS"]),
    (5, "Broken type-property mappings", ["BROKEN_TYPE_PROPERTY_MAPPING", "PROPERTY_OWNER_NOT_MAPPED",
                                         "UNRESOLVED_COMPOUND_SOURCE", "UNRESOLVED_REFERENCE_TARGET"]),
    (6, "Unresolved LOV references", ["UNRESOLVED_LOV_REFERENCE", "LOV_ATTACH_UNKNOWN_TYPE",
                                     "LOV_ATTACH_UNKNOWN_PROPERTY", "UNRESOLVED_SUB_LOV"]),
    (7, "LOVs with inaccessible dynamic sources", ["DYNAMIC_LOV_NOT_EXECUTED"]),
    (8, "Unused or orphaned LOV definitions", ["ORPHANED_LOV", "LOV_ONLY_INACTIVE_ATTACHMENTS",
                                             "LOV_ATTACH_INACTIVE", "EMPTY_STATIC_LOV", "MULTIPLE_LOVS_ON_PROPERTY",
                                             "DUPLICATE_LOV_VALUE", "DUPLICATE_LOV_DEFINITION"]),
    (9, "Naming rules without valid type mappings", ["NAMING_RULE_WITHOUT_TYPE_MAPPING", "NAMING_ATTACH_UNKNOWN_TYPE",
                                                    "NAMING_ATTACH_UNKNOWN_PROPERTY", "UNRESOLVED_NAMING_RULE",
                                                    "NAMING_ATTACH_INACTIVE"]),
    (10, "Naming rules with unresolved sequence references", ["UNRESOLVED_SEQUENCE", "COUNTER_PATTERN_WIDTH_MISMATCH",
                                                             "INCOMPLETE_NAMING_PATTERN"]),
    (11, "Conflicting naming rules", ["CONFLICTING_NAMING_RULES", "NAMING_RULE_WITH_EXHAUSTIVE_LOV",
                                      "DUPLICATE_NAMING_RULE"]),
    (12, "Deep-copy rules with unresolved relationship types", ["DEEP_COPY_UNRESOLVED_RELATION",
                                                               "DEEP_COPY_UNRESOLVED_REFERENCE_PROPERTY"]),
    (13, "Missing source or target type references", ["DEEP_COPY_UNKNOWN_SOURCE_TYPE", "DEEP_COPY_UNKNOWN_TARGET_TYPE",
                                                      "CONFLICTING_DEEP_COPY_INSTRUCTIONS",
                                                      "DUPLICATE_DEEP_COPY_INSTRUCTION", "INCOMPLETE_COPY_BEHAVIOUR"]),
    (14, "Revision rules without applicable type mappings", ["ITEM_TYPE_WITHOUT_REVISION_TYPE",
                                                             "UNRESOLVED_REVISION_NAMING_RULE"]),
    (15, "Inconsistent revision scheme definitions", ["REVISION_SCHEME_INCONSISTENT"]),
    (16, "Incomplete pagination", ["INCOMPLETE_PAGINATION"]),
    (17, "Permission-related omissions", ["PERMISSION_DENIED"]),
    (18, "API failures and partially collected resources", ["RETRIEVAL_ERROR", "SOURCE_PARSE_FAILED",
                                                            "LIVE_VERIFICATION_NOT_RUN", "LIVE_MISMATCH"]),
    (19, "Duplicate entities from overlapping responses", ["DUPLICATE_ENTITY_ID", "TEMPLATE_NOT_IN_MASTER"]),
    (20, "Summary totals vs detailed records", ["COUNT_RECONCILIATION_MISMATCH"]),
]

ID_LISTS = ["custom_item_types", "custom_business_object_types", "custom_properties", "custom_lovs",
            "naming_rules", "sequence_generators", "deep_copy_rules", "deep_copy_instructions",
            "revision_generation_rules", "revision_selection_rules"]


def check_unique_ids(inv: dict, findings: Findings) -> bool:
    ok = True
    for key in ID_LISTS:
        ids = Counter(i.get("id") for i in inv.get(key, []))
        for i, n in ids.items():
            if n > 1:
                ok = False
                findings.error("DUPLICATE_ENTITY_ID", "general", f"id appears {n} times in {key}", i)
    return ok


def check_references(inv: dict, findings: Findings) -> bool:
    ok = True
    types = {t["internal_name"] for t in inv["custom_business_object_types"]} | \
            {t["internal_name"] for t in inv["standard_types_extended"]}
    props = {p["id"] for p in inv["custom_properties"]}
    for m in inv["type_property_mappings"]:
        if m["type"] not in types or m["definition_id"] not in props:
            ok = False
            findings.error("BROKEN_TYPE_PROPERTY_MAPPING", "custom_properties",
                           "mapping references unknown type or property", f"{m['type']}.{m['property']}")
    instr = {i["id"] for i in inv["deep_copy_instructions"]}
    for r in inv["deep_copy_rules"]:
        missing = [i for i in r["instruction_ids"] if i not in instr]
        if missing:
            ok = False
            findings.error("BROKEN_TYPE_PROPERTY_MAPPING", "deep_copy_rules", "rule references unknown instruction", r["id"])
    seq = {s["id"] for s in inv["sequence_generators"]}
    for r in inv["naming_rules"]:
        for p in r["patterns"]:
            if p["sequence_generator"] and p["sequence_generator"] not in seq:
                ok = False
                findings.error("UNRESOLVED_SEQUENCE", "naming_rules", "pattern references unknown generator", r["id"])
    return ok and not any(f["severity"] == "error" and f["code"] in {
        "UNRESOLVED_LOV_REFERENCE", "LOV_ATTACH_UNKNOWN_TYPE", "LOV_ATTACH_UNKNOWN_PROPERTY", "UNRESOLVED_SUB_LOV",
        "UNRESOLVED_NAMING_RULE", "NAMING_ATTACH_UNKNOWN_TYPE", "NAMING_ATTACH_UNKNOWN_PROPERTY",
        "DEEP_COPY_UNRESOLVED_RELATION", "DEEP_COPY_UNKNOWN_SOURCE_TYPE", "DEEP_COPY_UNKNOWN_TARGET_TYPE",
        "MISSING_PARENT_TYPE", "CIRCULAR_INHERITANCE", "UNRESOLVED_COMPOUND_SOURCE",
    } for f in findings.items)


def reconcile(summary: dict, inv: dict, findings: Findings) -> list[dict]:
    """Recompute each non-null summary count via an independent path and compare."""
    def ids(key, flt=lambda i: True):
        return {i["id"] for i in inv[key] if flt(i)}

    custom = lambda i: i.get("customization_classification") == "custom"  # noqa: E731
    custom_types = {t["internal_name"] for t in inv["custom_business_object_types"] if custom(t)}
    custom_props = ids("custom_properties", custom)
    custom_lovs = [l for l in inv["custom_lovs"] if custom(l)]
    custom_rules = {r["internal_name"] for r in inv["naming_rules"] if custom(r)}
    expected = {
        "custom_item_type_count": len(ids("custom_item_types", custom)),
        "unique_custom_property_count": len(custom_props),
        "type_property_association_count": len({(m["type"], m["property"]) for m in inv["type_property_mappings"]
                                                 if m["definition_id"] in custom_props and m["type"] in custom_types}),
        "custom_lov_definition_count": len({l["id"] for l in custom_lovs}),
        # entries, not distinct values: duplicates are flagged separately (DUPLICATE_LOV_VALUE)
        "lov_value_entry_count": sum(1 for l in custom_lovs for _ in l["values"]),
        "naming_rule_count": len(custom_rules),
        "sequence_generator_count": len({s["id"] for s in inv["sequence_generators"] if s["naming_rule"] in custom_rules}),
        "deep_copy_rule_count": len(ids("deep_copy_rules", custom)),
        "deep_copy_relationship_instruction_count": len(ids("deep_copy_instructions", custom)),
        "revision_generation_rule_count": len(ids("revision_generation_rules", custom)),
        "revision_selection_rule_count": len(ids("revision_selection_rules")),
    }
    results = []
    for key, exp in expected.items():
        actual = summary.get(key)
        if actual is None:
            results.append({"count": key, "summary": None, "recomputed": exp, "status": "not_applicable_null"})
            continue
        ok = actual == exp
        results.append({"count": key, "summary": actual, "recomputed": exp, "status": "passed" if ok else "failed"})
        if not ok:
            findings.error("COUNT_RECONCILIATION_MISMATCH", "general",
                           f"summary {actual} != recomputed {exp}", key)
    return results


def run_checks(findings: Findings, not_applicable: set[int]) -> list[dict]:
    out = []
    for num, title, codes in CHECKS:
        hits = [f for f in findings.items if f["code"] in codes]
        errors = sum(1 for f in hits if f["severity"] == "error")
        warnings = len(hits) - errors
        if num in not_applicable and not hits:
            status = "not_applicable"
        elif errors:
            status = "failed"
        elif warnings:
            status = "warnings"
        else:
            status = "passed"
        out.append({"check": num, "title": title, "status": status, "errors": errors,
                    "warnings": warnings, "finding_codes": codes})
    return out
