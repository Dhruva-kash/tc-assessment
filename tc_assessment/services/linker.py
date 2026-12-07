"""Cross-links type entries with their properties, LOVs and rules (direct vs inherited)."""

from __future__ import annotations

from collections import defaultdict

from ..model_index import HANDLED_TAGS, ModelIndex
from ..scanners.common import Findings


def link_inventory(index: ModelIndex, inv: dict) -> None:
    per_type = inv["property_statistics"]["per_type"]

    lov_by_slot = defaultdict(list)
    for m in inv["property_lov_mappings"]:
        lov_by_slot[(m["type"], m["property"])].append(m["lov"])
    for p in inv["custom_properties"]:
        p["lov_references"] = sorted({lov for t in p["mapped_types"] for lov in lov_by_slot.get((t, p["internal_name"]), [])})

    # All deep-copy instructions in the model (incl. standard) for inherited applicability.
    dc_all = defaultdict(lambda: defaultdict(int))
    for el in index.by_tag.get("TcDeepCopyRule", []):
        dc_all[el.get("typeName")][el.get("operationName")] += 1

    for t in inv["custom_business_object_types"]:
        name = t["internal_name"]
        lineage = [name] + t["inheritance_hierarchy"]
        st = per_type.get(name, {})
        t["direct_properties"] = st.get("direct_properties", [])
        t["inherited_property_count"] = st.get("inherited_property_count")
        t["property_counts"] = {k: st.get(k) for k in (
            "direct_property_count", "direct_custom_property_count", "inherited_property_count",
            "inherited_custom_property_count", "total_property_count")}
        t["applicable_naming_rules"] = [
            {"rule": a["rule"], "property": a["property"], "status": a["status"],
             "relation": "direct" if a["type"] == name else f"inherited_from:{a['type']}"}
            for a in inv["naming_rule_attachments"] if a["type"] in lineage]
        t["applicable_lovs"] = [
            {"lov": m["lov"], "property": m["property"], "status": m["status"],
             "relation": "direct" if m["type"] == name else f"inherited_from:{m['type']}"}
            for m in inv["property_lov_mappings"] if m["type"] in lineage]
        direct_dc = [r["id"] for r in inv["deep_copy_rules"] if r["source_type"] == name]
        inherited_dc = [{"source_type": anc, "operation": op, "instruction_count": n,
                         "basis": "candidate: defined on ancestor; override resolution needs live check"}
                        for anc in t["inheritance_hierarchy"] for op, n in sorted(dc_all.get(anc, {}).items())]
        t["applicable_deep_copy_rules"] = {"direct": direct_dc, "inherited_candidates": inherited_dc}
        rev_lineage = set(lineage)
        rel = t.get("related_types") or {}
        if rel.get("ItemRevision"):
            rev_lineage |= {rel["ItemRevision"]} | set(index.ancestors(rel["ItemRevision"])[0])
        t["applicable_revision_rules"] = [g["id"] for g in inv["revision_generation_rules"]
                                          if g["applicable_type"] in rev_lineage]


def other_custom_definitions(index: ModelIndex, findings: Findings) -> dict:
    """Custom-scope content not consumed by any scanner, so nothing disappears silently."""
    by_tag = defaultdict(list)
    for tag, els in index.by_tag.items():
        if tag in HANDLED_TAGS:
            continue
        for el in els:
            if index.in_custom_scope(el):
                by_tag[tag].append({"template": el.template, "locator": el.locator(),
                                    "attributes": {k: v for k, v in el.attrib.items() if k != "description"}})
    non_add = []
    for el in index.non_add_elements:
        if index.in_custom_scope(el):
            non_add.append({"template": el.template, "section": el.section, "tag": el.tag, "locator": el.locator()})
    if non_add:
        findings.warning("NON_ADD_SECTION_CONTENT", "general",
                         f"{len(non_add)} custom-scope Change/Delete elements recorded but not merged into the inventory")
    return {
        "by_element": {tag: {"count": len(v), "items": v} for tag, v in sorted(by_tag.items())},
        "change_or_delete_elements": non_add,
    }
