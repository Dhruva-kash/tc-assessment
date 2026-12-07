"""RevisionRuleScanner: revision-generation (ID) configuration and revision-selection rules.

Three different things are kept strictly apart:

* **Revision schemes** - BMIDE *revision naming rules* (``TcRevNamingRule``): the initial,
  secondary and supplemental revision ID formats and start values, plus "exclude skip letters".
  They are attached to types with ``TcNamingRuleAttach ruleType="RevisionNamingRule"`` (schema:
  ``TcBusinessData.xsd``), so they are template metadata and are counted from the templates.
* **Revision ID generation by naming rule** - ordinary naming rules (``TcNamingRule``) attached to
  ``item_revision_id`` (verified in Foundation: ``ItemPDR``).
* **Revision selection** - ``RevisionRule`` objects (e.g. "Latest Working") that choose among
  existing revisions. They are database objects, not template metadata; only a live session
  (``Cad-2007-01-StructureManagement.getRevisionRules``) can list them.
"""

from __future__ import annotations

from ..model_index import ModelIndex
from .common import CategoryResult, Findings, condition_status

CATEGORY = "revision_rules"
REVISION_ID_PROPERTY = "item_revision_id"
REVISION_NAMING_RULE = "RevisionNamingRule"


def _rev_details(el) -> dict | None:
    if el is None:
        return None
    if el.tag == "TcSupplementalRevDetails":
        return {"format": el.get("supplementalRevFormat"), "description": el.get("supplementalRevDesc") or None}
    return {"format": el.get("revisionType"), "start": el.get("revisionStart"),
            "description": el.get("revisionDescription") or None}


def _schemes(index: ModelIndex, findings: Findings, result: CategoryResult) -> list[dict]:
    """Revision naming rules defined or attached in custom scope, with their attachments."""
    defs = {}
    for el in index.by_tag.get("TcRevNamingRule", []):
        name = el.get("name")
        if name in defs:
            findings.error("DUPLICATE_REVISION_NAMING_RULE", CATEGORY, "revision naming rule defined more than once",
                           name, [defs[name].evidence(), el.evidence()])
            continue
        defs[name] = el
    attaches = [a for a in index.by_tag.get("TcNamingRuleAttach", []) if a.get("ruleType") == REVISION_NAMING_RULE]

    def custom_attach(a):
        tdef = index.types.get(a.get("typeName"))
        return index.in_custom_scope(a) or (tdef is not None and index.in_custom_scope(tdef))

    names = {n for n, el in defs.items() if index.in_custom_scope(el)}
    names |= {a.get("ruleName") for a in attaches if custom_attach(a)}
    out = []
    for name in sorted(n for n in names if n):
        el = defs.get(name)
        mine = [a for a in attaches if a.get("ruleName") == name]
        result.resources_discovered += 1
        if el is None:
            findings.error("UNRESOLVED_REVISION_NAMING_RULE", CATEGORY, "attached revision naming rule not defined",
                           name, [a.evidence() for a in mine])
        kids = {c.tag: c for c in el.children} if el is not None else {}
        out.append({
            "id": f"revscheme:{name}",
            "name": name,
            "category": "revision_scheme",
            "mechanism": "revision naming rule (TcRevNamingRule)",
            "defined": el is not None,
            "exclude_skip_letters": (el.get("excludeSkipLetters") == "true") if el is not None else None,
            "initial": _rev_details(kids.get("TcInitRevDetails")),
            "secondary": _rev_details(kids.get("TcSecondaryRevDetails")),
            "supplemental": _rev_details(kids.get("TcSupplementalRevDetails")),
            "attachments": [{"type": a.get("typeName"), "property": a.get("propertyName"),
                             "condition": a.get("conditionName"),
                             "condition_status": condition_status(a.get("conditionName")),
                             "source_template": a.template, "evidence": [a.evidence()]} for a in mine],
            "source_template": el.template if el is not None else None,
            "customization_classification": index.template_class(el.template) if el is not None else "unknown",
            "evidence": ([el.evidence()] if el is not None else []) + [a.evidence() for a in mine],
        })
        if el is not None and not mine:
            findings.warning("UNATTACHED_REVISION_NAMING_RULE", CATEGORY,
                             "revision naming rule is not attached to any type", name, [el.evidence()])
        if el is not None:
            result.resources_retrieved += 1
    return out


def scan_revision(index: ModelIndex, types_inventory: dict, findings: Findings) -> tuple[dict, CategoryResult]:
    result = CategoryResult(name=CATEGORY, sources=["bmide_templates"])
    result.set_status("in_progress")

    rules = {el.get("name"): el for el in index.by_tag.get("TcNamingRule", [])}
    generation = []
    schemes = _schemes(index, findings, result)
    for a in index.by_tag.get("TcNamingRuleAttach", []):
        if a.get("propertyName") != REVISION_ID_PROPERTY or a.get("ruleType") == REVISION_NAMING_RULE:
            continue
        tdef = index.types.get(a.get("typeName"))
        if not (index.in_custom_scope(a) or (tdef is not None and index.in_custom_scope(tdef))):
            continue
        result.resources_discovered += 1
        rule = rules.get(a.get("ruleName"))
        generation.append({
            "id": f"revgen:{a.get('typeName')}|{a.get('ruleName')}",
            "category": "revision_id_generation",
            "mechanism": "naming rule attached to item_revision_id",
            "naming_rule": a.get("ruleName"),
            "patterns": [p.get("patternString") for p in rule.children if p.tag == "TcPattern"] if rule else None,
            "applicable_type": a.get("typeName"),
            "condition": a.get("conditionName"),
            "condition_status": condition_status(a.get("conditionName")),
            "source_template": a.template,
            "customization_classification": index.template_class(a.template),
            "evidence": [a.evidence()],
        })
        if rule is None:
            findings.error("UNRESOLVED_REVISION_NAMING_RULE", CATEGORY, "attached naming rule not defined",
                           a.get("typeName"), [a.evidence()])
        result.resources_retrieved += 1

    # Item type -> revision type mapping and which generation rule (if any) applies.
    mappings = []
    for t in types_inventory["custom_business_object_types"]:
        if t["kind"] not in ("item", "item_revision"):
            continue
        rev_type = (t.get("related_types") or {}).get("ItemRevision") if t["kind"] == "item" else t["internal_name"]
        lineage = [rev_type] + index.ancestors(rev_type)[0] if rev_type else []
        applicable = [g["id"] for g in generation if g["applicable_type"] in lineage]
        scope = set(lineage)
        if t["kind"] == "item":
            scope |= {t["internal_name"], *index.ancestors(t["internal_name"])[0]}
        attached = [sc["name"] for sc in schemes
                    if any(a["type"] in scope and a["condition_status"] != "inactive" for a in sc["attachments"])]
        mappings.append({
            "item_type" if t["kind"] == "item" else "revision_type": t["internal_name"],
            "revision_type": rev_type,
            "revision_generation_rules": applicable,
            "revision_scheme": attached[0] if len(attached) == 1 else (attached or None),
            "revision_scheme_status": "attached in templates" if attached else
                                      "no custom revision naming rule attached (Teamcenter default revision IDs)",
        })
        if t["kind"] == "item" and not rev_type:
            findings.warning("ITEM_TYPE_WITHOUT_REVISION_TYPE", CATEGORY,
                             "no ItemRevision type constant found", t["internal_name"], t["evidence"])

    # Revision-related type constants set by custom-scope templates (recorded verbatim).
    rev_constants = [{
        "type": c.get("typeName"), "constant": c.get("constantName"), "value": c.get("value"),
        "source_template": c.template, "evidence": [c.evidence()],
    } for c in index.by_tag.get("TcTypeConstantAttach", [])
        if index.in_custom_scope(c) and "Revis" in (c.get("constantName") or "") and c.get("constantName") != "ItemRevision"]

    # Templates fully cover revision schemes and generation rules; selection rules need a live session.
    result.set_status("partial")
    result.count_verified = False
    result.unsupported_operations.append("revision selection rules: database objects, live session required")
    result.notes.append("revision scheme and generation-rule counts are verified from templates; "
                        "the selection-rule count stays null until a live scan supplies it")
    return {
        "revision_generation_rules": generation,
        "revision_schemes": schemes,
        "revision_selection_rules": [],
        "revision_type_mappings": mappings,
        "revision_related_constants": rev_constants,
    }, result
