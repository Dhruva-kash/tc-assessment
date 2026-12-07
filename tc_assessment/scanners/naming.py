"""NamingRuleScanner: naming rules, their patterns, counters (sequence generators) and attachments.

Nothing here consumes counter values: initial/maximum values are the *configured* bounds from
``TcCounter``; the current/next value is never requested.

Pattern strings are parsed structurally only: double-quoted segments are literals and every
other run of identical characters is a placeholder of that width. Placeholder semantics are
given as an interpretation per the documented BMIDE pattern characters and labelled as such.
"""

from __future__ import annotations

from collections import defaultdict

from ..model_index import ModelIndex
from .common import CategoryResult, Findings, boolish, condition_status
from .properties import PropertyCatalog

CATEGORY = "naming_rules"
REVISION_NAMING_RULE = "RevisionNamingRule"

PLACEHOLDER_MEANING = {  # documented BMIDE naming-rule pattern characters
    "n": "numeric digit", "N": "numeric digit",
    "A": "uppercase letter", "a": "lowercase letter",
    "X": "uppercase alphanumeric", "x": "lowercase alphanumeric",
}


def parse_pattern(pattern: str) -> dict:
    segments, i, ok = [], 0, True
    while i < len(pattern):
        ch = pattern[i]
        if ch == '"':
            j = pattern.find('"', i + 1)
            if j < 0:
                ok = False
                segments.append({"kind": "literal", "text": pattern[i + 1:], "unterminated": True})
                break
            segments.append({"kind": "literal", "text": pattern[i + 1:j]})
            i = j + 1
        else:
            j = i
            while j < len(pattern) and pattern[j] == ch:
                j += 1
            segments.append({"kind": "placeholder", "char": ch, "width": j - i,
                             "interpretation": PLACEHOLDER_MEANING.get(ch)})
            i = j
    literal_prefix = segments[0]["text"] if segments and segments[0]["kind"] == "literal" else ""
    literal_suffix = segments[-1]["text"] if len(segments) > 1 and segments[-1]["kind"] == "literal" else ""
    width = sum(len(s["text"]) if s["kind"] == "literal" else s["width"] for s in segments)
    uninterpreted = sorted({s["char"] for s in segments if s["kind"] == "placeholder" and not s["interpretation"]})
    return {
        "segments": segments, "prefix": literal_prefix or None, "suffix": literal_suffix or None,
        "rendered_width": width, "well_formed": ok, "uninterpreted_placeholders": uninterpreted,
        "interpretation_basis": "documented BMIDE pattern characters; not verified against server",
    }


def scan_naming(index: ModelIndex, catalog: PropertyCatalog, findings: Findings) -> tuple[dict, CategoryResult]:
    result = CategoryResult(name=CATEGORY, sources=["bmide_templates"])
    result.set_status("in_progress")

    rules = {}
    for el in index.by_tag.get("TcNamingRule", []):
        name = el.get("name")
        if name in rules:
            findings.error("DUPLICATE_NAMING_RULE", CATEGORY, "naming rule defined more than once", name,
                           [rules[name].evidence(), el.evidence()])
            continue
        rules[name] = el

    attaches = [{
        "rule": a.get("ruleName"), "type": a.get("typeName"), "property": a.get("propertyName"),
        "rule_type": a.get("ruleType"), "case": a.get("case"), "condition": a.get("conditionName"),
        "status": condition_status(a.get("conditionName")), "override": boolish(a.get("override")),
        "template": a.template, "evidence": [a.evidence()], "_el": a,
    } for a in index.by_tag.get("TcNamingRuleAttach", [])
        # Revision naming rules (revision schemes) are attached the same way but belong to revision_rules.
        if a.get("ruleType") != REVISION_NAMING_RULE]

    custom_rule_names = {n for n, el in rules.items() if index.in_custom_scope(el)}
    relevant = [a for a in attaches if a["rule"] in custom_rule_names or index.in_custom_scope(a["_el"])
                or (a["type"] in index.types and index.in_custom_scope(index.types[a["type"]]))]

    for a in relevant:
        subj = f"{a['type']}.{a['property']}"
        if a["rule"] not in rules:
            findings.error("UNRESOLVED_NAMING_RULE", CATEGORY, f"rule {a['rule']!r} not defined", subj, a["evidence"])
        if a["type"] not in index.types:
            findings.error("NAMING_ATTACH_UNKNOWN_TYPE", CATEGORY, f"type {a['type']!r} not defined", subj, a["evidence"])
        elif a["property"] not in catalog.type_table(a["type"]):
            findings.error("NAMING_ATTACH_UNKNOWN_PROPERTY", CATEGORY,
                           f"property {a['property']!r} not found on {a['type']}", subj, a["evidence"])
        if a["status"] == "inactive":
            findings.warning("NAMING_ATTACH_INACTIVE", CATEGORY, "attachment condition is isFalse", subj, a["evidence"])

    slots = defaultdict(list)
    for a in relevant:
        if a["status"] != "inactive":
            slots[(a["type"], a["property"])].append(a)
    for (t, p), lst in sorted(slots.items()):
        if len({a["rule"] for a in lst}) > 1:
            findings.warning("CONFLICTING_NAMING_RULES", CATEGORY,
                             f"multiple naming rules on one property: {sorted(a['rule'] for a in lst)}",
                             f"{t}.{p}", [e for a in lst for e in a["evidence"]])

    # Naming rule + exhaustive LOV on the same property cannot both be satisfied in general.
    exhaustive = {}
    for att in index.by_tag.get("TcLOVAttach", []):
        lov = next((l for tag in ("TcLOV", "LOVDynamic", "TcLOVExtent") for l in index.by_tag.get(tag, [])
                    if l.get("name") == att.get("lovName")), None)
        if lov is None or lov.get("usage") != "Exhaustive":
            continue
        for info in att.children:
            if info.tag == "TcLOVAttachPropertyInfo" and condition_status(info.get("conditionName")) != "inactive":
                exhaustive[(att.get("typeName"), info.get("valuePropertyName"))] = (att.get("lovName"), att.evidence())
    for (t, p), lst in sorted(slots.items()):
        if (t, p) in exhaustive:
            lov, ev = exhaustive[(t, p)]
            findings.warning("NAMING_RULE_WITH_EXHAUSTIVE_LOV", CATEGORY,
                             f"naming rule(s) {sorted({a['rule'] for a in lst})} and exhaustive LOV {lov!r} "
                             "attached to the same property; generated values may not be valid LOV values",
                             f"{t}.{p}", [e for a in lst for e in a["evidence"]] + [ev])

    inventory_rules, generators = [], []
    for name in sorted(custom_rule_names):
        el = rules[name]
        result.resources_discovered += 1
        patterns = []
        for pi, pat in enumerate(c for c in el.children if c.tag == "TcPattern"):
            parsed = parse_pattern(pat.get("patternString") or "")
            counter = next((c for c in pat.children if c.tag == "TcCounter"), None)
            gen_flag = boolish(pat.get("generateCounters"))
            seq_id = None
            if counter is not None:
                seq_id = f"seq:{name}#{pi + 1}"
                init, maxv = counter.get("initialValue"), counter.get("maximumValue")
                width_ok = all(v is None or len(v) == parsed["rendered_width"] for v in (init, maxv))
                generators.append({
                    "id": seq_id, "naming_rule": name, "pattern_index": pi + 1,
                    "pattern": pat.get("patternString"),
                    "initial_value": init, "maximum_value": maxv,
                    "next_value": None, "next_value_status": "not_requested (would require server access; never consumed)",
                    "width_consistent_with_pattern": width_ok,
                    "evidence": [el.evidence()],
                })
                if not width_ok:
                    findings.warning("COUNTER_PATTERN_WIDTH_MISMATCH", CATEGORY,
                                     f"counter bounds {init!r}/{maxv!r} differ in length from pattern width "
                                     f"{parsed['rendered_width']}", name, [el.evidence()])
            if gen_flag and counter is None:
                findings.warning("UNRESOLVED_SEQUENCE", CATEGORY,
                                 "pattern has generateCounters=true but no TcCounter", name, [el.evidence()])
            if not parsed["well_formed"] or parsed["uninterpreted_placeholders"]:
                findings.warning("INCOMPLETE_NAMING_PATTERN", CATEGORY,
                                 f"pattern {pat.get('patternString')!r} could not be fully interpreted", name, [el.evidence()])
            patterns.append({
                "index": pi + 1, "pattern": pat.get("patternString"), "description": pat.get("description") or None,
                "generate_counters": gen_flag, "sequence_generator": seq_id, **parsed,
            })
        rule_attaches = [{k: v for k, v in a.items() if not k.startswith("_")} for a in attaches if a["rule"] == name]
        if not rule_attaches:
            findings.warning("NAMING_RULE_WITHOUT_TYPE_MAPPING", CATEGORY, "rule is not attached to any type/property",
                             name, [el.evidence()])
        inventory_rules.append({
            "id": f"naming:{name}",
            "internal_name": name,
            "package": el.get("packageName"),
            "source_template": el.template,
            "customization_classification": index.template_class(el.template),
            "implementation": "BMIDE naming rule (TcNamingRule)",
            "patterns": patterns,
            "attachments": rule_attaches,
            "applicable_types": sorted({a["type"] for a in rule_attaches}),
            "enforcement": "applied by Teamcenter on assignment/creation of the attached property",
            "priority": "pattern order as defined; a 'preferred' pattern can only be confirmed live",
            "evidence": [el.evidence()],
            "retrieval_status": "retrieved",
        })
        result.resources_retrieved += 1

    result.set_status("completed")
    result.count_verified = True
    return {
        "naming_rules": inventory_rules,
        "sequence_generators": generators,
        "naming_rule_attachments": [{k: v for k, v in a.items() if not k.startswith("_")} for a in relevant],
    }, result
