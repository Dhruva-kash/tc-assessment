"""Human-readable Markdown summary of an assessment report."""

from __future__ import annotations


def _v(x):
    return "null (unverified)" if x is None else str(x)


def _esc(x) -> str:
    return str(x if x is not None else "").replace("|", "\\|").replace("\n", " ")


def render_summary(report: dict) -> str:
    a = report["assessment"]
    env, st, s, inv, val = a["environment"], a["status"], a["summary"], a["inventory"], a["validation"]
    L = []
    w = L.append
    w("# Teamcenter Configuration Assessment — Summary\n")
    w(f"- **Overall status:** `{st['overall']}` (complete: {str(st['complete']).lower()})")
    w(f"- **Scan window:** {env['scan_started_at']} → {env['scan_completed_at']}")
    w(f"- **Sources:** {env['connector_name']}")
    w(f"- **Teamcenter version:** {_v(env['teamcenter_version'])} — {env['teamcenter_version_basis']}")
    w(f"- **Custom templates:** {', '.join(a['scope']['custom_templates']) or 'none'}; "
      f"unknown: {', '.join(a['scope']['unknown_templates']) or 'none'}; "
      f"standard: {a['scope']['standard_template_count']}")
    w("")
    w("## Category status\n")
    w("| Category | Status | Discovered | Retrieved | Errors | Warnings | Count verified |")
    w("|---|---|---|---|---|---|---|")
    for name, c in st["categories"].items():
        w(f"| {name} | `{c['status']}` | {c['resources_discovered']} | {c['resources_retrieved']} | "
          f"{c['validation_errors']} | {c['validation_warnings']} | {str(c['count_verified']).lower()} |")
    w("")
    w("## Summary counts\n")
    w("| Count | Value | Basis |")
    w("|---|---|---|")
    for k, v in s.items():
        w(f"| {k} | {_v(v)} | {_esc(a['count_basis'].get(k, ''))} |")
    w("")
    w("## Custom business-object types\n")
    w("| Type | Display name | Kind | Parent | Direct custom props | Inherited props | Template | Class. |")
    w("|---|---|---|---|---|---|---|---|")
    for t in inv["custom_business_object_types"]:
        pc = t.get("property_counts") or {}
        w(f"| `{t['internal_name']}` | {_esc(t['display_name'])} | {t['kind']} | `{t['parent_type']}` | "
          f"{_v(pc.get('direct_custom_property_count'))} | {_v(pc.get('inherited_property_count'))} | "
          f"{t['source_template']} | {t['customization_classification']} |")
    w("")
    w("## Custom properties\n")
    w("| Property | Owner | Storage | Data type | Required | LOVs | Types |")
    w("|---|---|---|---|---|---|---|")
    for p in inv["custom_properties"]:
        w(f"| `{p['internal_name']}` | `{p['owner']}` | {p['storage']} | {_esc(p['data_type'])} | "
          f"{_v(p.get('required'))} | {', '.join(p['lov_references']) or '—'} | {', '.join(p['mapped_types'])} |")
    w("")
    w("## Custom LOVs\n")
    w("| LOV | Type | Class. | Values | Attached to |")
    w("|---|---|---|---|---|")
    for l in inv["custom_lovs"]:
        vals = ", ".join(f"{v['value']}" + ("" if v["status"] == "active" else f" ({v['status']})") for v in l["values"])
        w(f"| `{l['internal_name']}` | {l['lov_type']} | {l['classification']} | {_esc(vals) or '—'} | "
          f"{', '.join(l['referenced_properties']) or '— (orphaned)'} |")
    w("")
    w("## Naming rules\n")
    for r in inv["naming_rules"]:
        w(f"- `{r['internal_name']}` ({r['source_template']})")
        for p in r["patterns"]:
            w(f"  - pattern `{p['pattern']}` width {p['rendered_width']}, counters: {p['generate_counters']}")
        for at in r["attachments"]:
            w(f"  - attached to `{at['type']}.{at['property']}` (condition {at['condition']}, {at['status']})")
    w("")
    w("## Deep-copy rules\n")
    for r in inv["deep_copy_rules"]:
        w(f"- `{r['source_type']}` / `{r['operation']}`: {r['instruction_count']} instruction(s) "
          f"{r['behaviour_summary']}")
    for i in inv["deep_copy_instructions"]:
        w(f"  - {i['relationship']} → `{i['other_side_type']}`: {i['copy_type']} "
          f"(condition {i['condition']}, primary={i['is_target_primary']})")
    w("")
    w("## Revision rules\n")
    w(f"- Revision-generation rules (template): {len(inv['revision_generation_rules'])}")
    w(f"- Revision schemes: {_v(s['revision_scheme_count'])}")
    w(f"- Revision-selection rules: {_v(s['revision_selection_rule_count'])}")
    for m in inv.get("revision_type_mappings", []):
        subject = m.get("item_type") or m.get("revision_type")
        w(f"  - `{subject}` → revision type `{m['revision_type']}`; generation rules: "
          f"{', '.join(m['revision_generation_rules']) or 'none in templates'}; scheme: {m['revision_scheme_status']}")
    w("")
    w("## Validation\n")
    w(f"- Count reconciliation passed: {str(val['count_reconciliation_passed']).lower()}; "
      f"reference integrity passed: {str(val['reference_integrity_passed']).lower()}; "
      f"schema validation passed: {str(val.get('schema_validation', {}).get('passed')).lower()}")
    w("")
    w("| # | Check | Status | Errors | Warnings |")
    w("|---|---|---|---|---|")
    for c in val["checks"]:
        w(f"| {c['check']} | {c['title']} | `{c['status']}` | {c['errors']} | {c['warnings']} |")
    w("")
    if val["errors"]:
        w("### Errors\n")
        for f in val["errors"]:
            w(f"- **{f['code']}** [{f['category']}] `{_esc(f['subject'])}` — {_esc(f['message'])}")
        w("")
    if val["warnings"]:
        w("### Warnings\n")
        for f in val["warnings"]:
            w(f"- **{f['code']}** [{f['category']}] `{_esc(f['subject'])}` — {_esc(f['message'])}")
        w("")
    if a.get("project_sources"):
        w("## BMIDE project sources\n")
        for p in a["project_sources"]:
            d = p.get("drift", {})
            w(f"- `{p['name']}` ({p['classification']}): deployed={d.get('deployed')}, in_sync={d.get('in_sync')}, "
              f"+{len(d.get('added_in_project', []))} / -{len(d.get('removed_in_project', []))} elements")
            for loc in d.get("added_in_project", []):
                w(f"  - in project, not deployed: `{loc}`")
            for loc in d.get("removed_in_project", []):
                w(f"  - deployed, not in project: `{loc}`")
        w("")
    other = inv.get("other_custom_definitions", {}).get("by_element", {})
    if other:
        w("## Other custom-scope definitions (outside the six categories)\n")
        w("Listed so that no custom content disappears silently; templates classified `unknown` included.\n")
        for tag, v in other.items():
            templates = sorted({i["template"] for i in v["items"]})
            w(f"- `{tag}`: {v['count']} ({', '.join(templates)})")
        w("")
    w("## Limitations\n")
    for lim in st["limitations"]:
        w(f"- {lim}")
    w("")
    return "\n".join(L)
