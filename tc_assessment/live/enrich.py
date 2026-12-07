"""Live verification pass: cross-checks the template inventory against a running server.

The template inventory remains the inventory of record. Live results are attached as
``live_verification`` evidence and only *add* information (server version, revision
selection rules) or flag mismatches; they never overwrite template-derived values silently.
Response shapes that do not match expectations are recorded as such, never guessed.
"""

from __future__ import annotations

import logging

from ..audit import AuditLogger
from ..config import LiveConfig
from .client import (Cancelled, ConnectorUnavailable, CredentialsMissing, OperationNotAllowed,
                     SoaServiceException, TeamcenterClient, model_objects, partial_errors)

log = logging.getLogger(__name__)

REV_RULE_POLICY = {"types": [{"name": "RevisionRule", "properties": [
    {"name": "object_name"}, {"name": "object_desc"}, {"name": "owning_user"}]}]}


def run_live(cfg: LiveConfig, audit: AuditLogger, inventory: dict, templates: list[str],
             client: TeamcenterClient | None = None, credentials=None) -> dict:
    out = {"attempted": True, "connected": False, "authenticated": False, "operations": {},
           "server_version": None, "site": None, "template_deploy_info": None,
           "type_checks": [], "naming_pattern_checks": [], "revision_selection_rules": None,
           "missing_permissions": [], "errors": [], "retry_attempts": 0}
    client = client or TeamcenterClient(cfg, audit, credentials=credentials)

    def attempt(op, body, policy=None):
        log.info("server call %s", op.split("/")[-1])
        try:
            data = client.call(op, body, policy)
            out["operations"][op] = "ok"
            pe = partial_errors(data)
            if pe:
                out["errors"].append({"operation": op, "partial_errors": pe})
            return data
        except SoaServiceException as exc:
            status = "permission_denied" if exc.is_permission else "service_exception"
            out["operations"][op] = status
            if exc.is_permission:
                out["missing_permissions"].append(op)
            out["errors"].append({"operation": op, "error": str(exc)})
            audit.record_error("live", op, str(exc))
        except OperationNotAllowed as exc:
            out["operations"][op] = "blocked_not_read_only"
            out["errors"].append({"operation": op, "error": str(exc)})
        return None

    try:
        log.info("logging in to %s", cfg.base_url)
        client.login()
        out["connected"] = out["authenticated"] = True
        out["operations"]["Core-2011-06-Session/login"] = "ok"
    except CredentialsMissing as exc:
        out["operations"]["Core-2011-06-Session/login"] = "credentials_missing"
        out["errors"].append({"operation": "login", "error": str(exc)})
        return out
    except ConnectorUnavailable as exc:
        out["operations"]["Core-2011-06-Session/login"] = "unavailable"
        out["errors"].append({"operation": "login", "error": str(exc)})
        audit.record_error("live", "login", str(exc))
        return out
    except SoaServiceException as exc:
        if exc.qname == "HTTPError":
            # The address answered over HTTP but is not a Teamcenter JSON web service (e.g. 404).
            msg = f"No Teamcenter web service at {cfg.base_url} ({exc.message})."
            out["operations"]["Core-2011-06-Session/login"] = "unavailable"
            out["errors"].append({"operation": "login", "error": msg})
            audit.record_error("live", "login", msg)
            return out
        out["connected"] = True
        out["operations"]["Core-2011-06-Session/login"] = "authentication_failed"
        out["errors"].append({"operation": "login", "error": str(exc)})
        audit.record_error("live", "login", str(exc))
        return out

    try:
        info = attempt("Core-2007-01-Session/getTCSessionInfo", {})
        if info:
            out["server_version"] = info.get("serverVersion")

        deploy = attempt("Internal-BusinessModeler-2010-09-DataModelManagement/getSiteTemplateDeployInfo",
                         {"templateNames": templates})
        if deploy:
            out["site"] = {"id": deploy.get("siteID"), "name": deploy.get("siteName")}
            out["template_deploy_info"] = deploy.get("templatesDeployInfo")

        type_names = [t["internal_name"] for t in inventory["custom_business_object_types"]]
        stats = inventory["property_statistics"]["per_type"]
        if type_names:
            schema = attempt("Core-2015-10-Session/getTypeDescriptions2", {"typeNames": type_names, "options": {}})
            if schema is not None:
                out["type_checks"] = _compare_types(schema, type_names, stats)

        if cfg.naming_patterns:
            attaches = [(a["type"], a["property"]) for a in inventory["naming_rule_attachments"]]
            if attaches:
                body = {"vAttachInfo": [{"typeName": t, "propName": p} for t, p in attaches]}
                nr = attempt("Core-2008-06-DataManagement/getNRPatternsWithCounters", body)
                if nr is not None:
                    out["naming_pattern_checks"] = _compare_patterns(nr, attaches, inventory["naming_rules"])

        if cfg.revision_selection_rules:
            rr = attempt("Cad-2007-01-StructureManagement/getRevisionRules", {}, REV_RULE_POLICY)
            if rr is not None:
                out["revision_selection_rules"] = _revision_rules(rr)
    except ConnectorUnavailable as exc:
        out["errors"].append({"operation": "live_scan", "error": str(exc)})
        audit.record_error("live", "live_scan", str(exc))
    except Cancelled as exc:
        out["errors"].append({"operation": "live_scan", "error": f"cancelled during {exc}"})
    finally:
        out["retry_attempts"] = client.retry_attempts
        client.logout()
    return out


def _compare_types(schema: dict, requested: list[str], stats: dict) -> list[dict]:
    types = schema.get("types")
    if not isinstance(types, list):
        return [{"type": None, "status": "unrecognized_response_shape", "response_keys": sorted(schema)[:20]}]
    by_name = {t.get("name"): t for t in types if isinstance(t, dict)}
    checks = []
    for name in requested:
        t = by_name.get(name)
        if t is None:
            checks.append({"type": name, "status": "not_returned_by_server"})
            continue
        pd = t.get("propertyDescriptors")
        if isinstance(pd, dict):
            live_props = set(pd)
        elif isinstance(pd, list):
            live_props = {p.get("name") for p in pd if isinstance(p, dict)}
        else:
            checks.append({"type": name, "status": "present", "property_check": "unrecognized_shape"})
            continue
        st = stats.get(name, {})
        template_custom = set(st.get("direct_custom_properties", [])) | set(st.get("inherited_custom_properties", []))
        checks.append({
            "type": name, "status": "present",
            "server_parent_type": t.get("parentTypeName"),
            "server_property_count": len(live_props),
            "template_property_count": st.get("total_property_count"),
            "custom_properties_missing_on_server": sorted(template_custom - live_props),
        })
    return checks


def _compare_patterns(resp: dict, attaches: list[tuple], rules: list[dict]) -> list[dict]:
    pats = resp.get("patterns")
    if not isinstance(pats, list) or len(pats) != len(attaches):
        return [{"status": "unrecognized_response_shape", "response_keys": sorted(resp)[:20]}]
    template_patterns = {}
    for r in rules:
        for a in r["attachments"]:
            template_patterns[(a["type"], a["property"])] = [p["pattern"] for p in r["patterns"]]
    out = []
    for (t, p), entry, pref, cond in zip(attaches, pats, resp.get("preferredPattern") or [None] * len(pats),
                                         resp.get("condition") or [None] * len(pats)):
        live = (entry or {}).get("patternStrings") or []
        tmpl = template_patterns.get((t, p))
        out.append({"type": t, "property": p, "server_patterns": live, "preferred_pattern": pref,
                    "condition": cond, "template_patterns": tmpl,
                    "matches_template": None if tmpl is None else sorted(live) == sorted(tmpl)})
    return out


def _revision_rules(resp: dict) -> list[dict] | None:
    output = resp.get("output")
    if not isinstance(output, list):
        return None
    objs = model_objects(resp)
    rules = []
    for o in output:
        ref = (o or {}).get("revRule") or {}
        uid = ref.get("uid") if isinstance(ref, dict) else ref
        mo = objs.get(uid, {}) if uid else {}
        props = mo.get("props", {})

        def val(name):
            v = props.get(name, {})
            vals = v.get("uiValues") or v.get("dbValues") or []
            return vals[0] if vals else None

        rules.append({"id": f"revsel:{uid}", "uid": uid, "name": val("object_name"),
                      "description": val("object_desc"), "category": "revision_selection",
                      "override_folder_count": len(o.get("overrideFolders") or []),
                      "evidence": [{"operation": "Cad-2007-01-StructureManagement/getRevisionRules"}]})
    return sorted(rules, key=lambda r: (r["name"] or "", r["uid"] or ""))
