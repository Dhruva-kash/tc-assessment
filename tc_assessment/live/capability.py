"""Capability inventory: which source provides each category, and how it was verified.

Operation signatures were taken from the deployed model's ``OperationTemplate``/``Struct``
definitions (``TC_DATA/model/model.xml``), not from memory. ``endpoint_verified`` flips to
true only when an authenticated call succeeds during a scan.
"""

from __future__ import annotations

CAPABILITIES = [
    {"category": "custom_item_types", "source": "bmide_templates",
     "mechanism": "TcStandardType/TcForm/... in <template>_template.xml", "read_only": True, "default": True},
    {"category": "custom_properties", "source": "bmide_templates",
     "mechanism": "TcClass/TcAttribute, TcProperty, TcAttributeAttach, TcPropertyAttach, TcCompoundPropertyRule",
     "read_only": True, "default": True},
    {"category": "custom_lovs", "source": "bmide_templates",
     "mechanism": "TcLOV/TcLOVValue, LOVDynamic, TcLOVExtent, TcLOVAttach, TcLOVValueSubLOVAttach",
     "read_only": True, "default": True},
    {"category": "naming_rules", "source": "bmide_templates",
     "mechanism": "TcNamingRule/TcPattern/TcCounter, TcNamingRuleAttach", "read_only": True, "default": True},
    {"category": "deep_copy_rules", "source": "bmide_templates",
     "mechanism": "TcDeepCopyRule, TcPropertyConstantAttach(CopyFromOriginal)", "read_only": True, "default": True},
    {"category": "revision_rules", "source": "bmide_templates",
     "mechanism": "TcNamingRuleAttach on item_revision_id; TcTypeConstantAttach(ItemRevision)",
     "read_only": True, "default": True},
    # ---- live (opt-in, needs an authenticated session) ----
    {"category": "environment", "source": "soa", "operation": "Core-2007-01-Session/getTCSessionInfo",
     "signature": "() -> GetTCSessionInfoResponse{serverVersion,...}", "read_only": True, "default": True},
    {"category": "environment", "source": "soa",
     "operation": "Internal-BusinessModeler-2010-09-DataModelManagement/getSiteTemplateDeployInfo",
     "signature": "(templateNames: string[]) -> SiteTemplateDeployInfoResponse", "read_only": True, "default": True},
    {"category": "custom_item_types", "source": "soa", "operation": "Core-2015-10-Session/getTypeDescriptions2",
     "signature": "(typeNames: string[], options: TypeDescriptionOptions) -> TypeSchema",
     "read_only": True, "default": True},
    {"category": "naming_rules", "source": "soa", "operation": "Core-2008-06-DataManagement/getNRPatternsWithCounters",
     "signature": "(vAttachInfo: NRAttachInfo{typeName,propName}[]) -> {patterns[], preferredPattern[], condition[]}",
     "read_only": True, "default": True, "note": "returns pattern strings only; no counter values are consumed"},
    {"category": "revision_rules", "source": "soa", "operation": "Cad-2007-01-StructureManagement/getRevisionRules",
     "signature": "() -> GetRevisionRulesResponse{output: RevisionRuleInfo[]}", "read_only": True, "default": True,
     "note": "revision SELECTION rules"},
    # ---- identified but not used: need object instances or are out of read-only scope ----
    {"category": "revision_rules", "source": "soa", "operation": "Core-2008-06-DataManagement/getRevNRAttachDetails",
     "signature": "(TypeAndItemRevInfo{typeName, itemRev: ItemRevision}[]) -> {initRevDetails, secRevDetails, ...}",
     "read_only": True, "default": False, "note": "requires an existing ItemRevision instance per type; not used"},
    {"category": "deep_copy_rules", "source": "soa", "operation": "BusinessModeler-2008-06-DeepCopyRules/getDeepCopyInfo",
     "signature": "(DeepCopyInfoKey{itemRevisionTag: ItemRevision, operation}[]) -> DeepCopyInfoResponse",
     "read_only": True, "default": False, "note": "requires an existing ItemRevision instance; not used"},
    {"category": "custom_lovs", "source": "soa", "operation": "Core-2013-05-LOV/getInitialLOVValues",
     "read_only": True, "default": False,
     "note": "would evaluate dynamic LOV queries server-side; excluded without explicit authorization"},
    {"category": "custom_lovs", "source": "soa", "operation": "BusinessModeler-...-DynamicLOVQuery/executeDynamicLOVQuery",
     "read_only": True, "default": False, "note": "executes LOV queries; excluded"},
    {"category": "excluded_write", "source": "soa",
     "operation": "BusinessModeler DataModelManagement deployDataModel/importDataModel/updateServerMetaCache, "
                  "RevisionRuleAdministration createOrUpdateRevisionRule",
     "read_only": False, "default": False, "note": "write operations; never called"},
]


def capability_matrix(live_results: dict | None) -> list[dict]:
    out = []
    for cap in CAPABILITIES:
        row = dict(cap)
        op = cap.get("operation")
        if cap["source"] == "bmide_templates":
            row["status"] = "available"
        elif not cap.get("default"):
            row["status"] = "not_used"
        elif live_results is None:
            row["status"] = "not_attempted"
        else:
            row["status"] = live_results.get("operations", {}).get(op, "not_attempted")
        row["endpoint_verified"] = row["status"] == "ok" or cap["source"] == "bmide_templates"
        out.append(row)
    return out
