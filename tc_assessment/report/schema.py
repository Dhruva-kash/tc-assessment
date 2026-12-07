"""JSON Schema (draft 2020-12) for the assessment report, plus a small dependency-free validator.

The validator implements the subset used by this schema: type, enum, const, required,
properties, additionalProperties, items, minimum, $ref (local #/$defs), and format date-time.
"""

from __future__ import annotations

import re

from .. import REPORT_SCHEMA_VERSION

COUNT = {"type": ["integer", "null"], "minimum": 0}
STR_OR_NULL = {"type": ["string", "null"]}
TS = {"type": ["string", "null"], "format": "date-time"}
STATUS = {"enum": ["not_started", "in_progress", "completed", "partial", "failed", "unsupported"]}
CLASSIFICATION = {"enum": ["custom", "standard", "standard_extended", "unknown"]}

SUMMARY_KEYS = [
    "custom_item_type_count", "unique_custom_property_count", "type_property_association_count",
    "custom_lov_definition_count", "lov_value_entry_count", "naming_rule_count", "sequence_generator_count",
    "deep_copy_rule_count", "deep_copy_relationship_instruction_count", "revision_generation_rule_count",
    "revision_scheme_count", "revision_selection_rule_count",
]
CATEGORIES = ["custom_item_types", "custom_properties", "custom_lovs", "naming_rules", "deep_copy_rules",
              "revision_rules"]
INVENTORY_KEYS = ["custom_item_types", "custom_properties", "type_property_mappings", "custom_lovs",
                  "naming_rules", "sequence_generators", "deep_copy_rules", "revision_generation_rules",
                  "revision_schemes", "revision_selection_rules"]


def _obj(required: list[str], props: dict, additional=True) -> dict:
    return {"type": "object", "required": required, "properties": props, "additionalProperties": additional}


EVIDENCE = {"type": "array", "items": {"type": "object"}}

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "urn:tc-assessment:report:" + REPORT_SCHEMA_VERSION,
    "title": "Teamcenter Configuration Assessment Report",
    "type": "object",
    "required": ["assessment"],
    "additionalProperties": False,
    "properties": {"assessment": {"$ref": "#/$defs/assessment"}},
    "$defs": {
        "category": _obj(
            ["name", "status", "resources_discovered", "resources_retrieved", "resources_failed",
             "count_verified"],
            {"name": {"enum": CATEGORIES}, "status": STATUS, "resources_discovered": {"type": "integer", "minimum": 0},
             "resources_retrieved": {"type": "integer", "minimum": 0}, "resources_failed": {"type": "integer", "minimum": 0},
             "pages_requested": {"type": "integer"}, "pages_retrieved": {"type": "integer"},
             "retry_attempts": {"type": "integer"}, "missing_permissions": {"type": "array"},
             "unsupported_operations": {"type": "array"}, "count_verified": {"type": "boolean"}}),
        "item_type": _obj(
            ["id", "internal_name", "display_name", "kind", "parent_type", "inheritance_hierarchy",
             "customization_classification", "source_template", "direct_properties", "evidence", "retrieval_status"],
            {"id": {"type": "string"}, "internal_name": {"type": "string"}, "display_name": STR_OR_NULL,
             "uid": STR_OR_NULL, "kind": {"type": "string"}, "parent_type": STR_OR_NULL,
             "inheritance_hierarchy": {"type": "array", "items": {"type": "string"}},
             "customization_classification": CLASSIFICATION, "source_template": {"type": "string"},
             "direct_properties": {"type": "array", "items": {"type": "string"}},
             "inherited_property_count": COUNT, "evidence": EVIDENCE, "retrieval_status": {"type": "string"}}),
        "property": _obj(
            ["id", "internal_name", "owner", "owner_kind", "storage", "data_type", "mapped_types",
             "customization_classification", "evidence", "retrieval_status"],
            {"id": {"type": "string"}, "internal_name": {"type": "string"}, "owner": {"type": "string"},
             "owner_kind": {"enum": ["class", "type"]}, "storage": {"type": "string"}, "data_type": STR_OR_NULL,
             "required": {"type": ["boolean", "null"]}, "read_only": {"type": ["boolean", "null"]},
             "mapped_types": {"type": "array"}, "lov_references": {"type": "array"},
             "customization_classification": CLASSIFICATION, "evidence": EVIDENCE,
             "retrieval_status": {"type": "string"}}),
        "mapping": _obj(["type", "property", "definition_id", "relation"],
                        {"type": {"type": "string"}, "property": {"type": "string"},
                         "definition_id": {"type": "string"}, "relation": {"enum": ["direct", "inherited"]}}),
        "lov": _obj(
            ["id", "internal_name", "implementation", "classification", "values", "value_count",
             "customization_classification", "evidence", "retrieval_status"],
            {"id": {"type": "string"}, "internal_name": {"type": "string"},
             "implementation": {"enum": ["static", "dynamic_query", "dynamic_extent", "custom_implementation"]},
             "classification": {"enum": ["static", "dynamic"]},
             "values": {"type": "array", "items": _obj(["id", "value", "status", "order"],
                                                        {"id": {"type": "string"}, "value": STR_OR_NULL,
                                                         "status": {"enum": ["active", "inactive", "conditional"]},
                                                         "order": {"type": "integer"}})},
             "value_count": COUNT, "customization_classification": CLASSIFICATION, "evidence": EVIDENCE}),
        "naming_rule": _obj(["id", "internal_name", "patterns", "attachments", "customization_classification",
                             "evidence"],
                            {"id": {"type": "string"}, "patterns": {"type": "array"}, "attachments": {"type": "array"},
                             "customization_classification": CLASSIFICATION, "evidence": EVIDENCE}),
        "sequence_generator": _obj(["id", "naming_rule", "initial_value", "maximum_value", "next_value"],
                                   {"id": {"type": "string"}, "naming_rule": {"type": "string"},
                                    "initial_value": STR_OR_NULL, "maximum_value": STR_OR_NULL,
                                    "next_value": {"type": "null"}}),
        "deep_copy_rule": _obj(["id", "source_type", "operation", "instruction_ids", "instruction_count",
                                "customization_classification"],
                               {"id": {"type": "string"}, "instruction_ids": {"type": "array"},
                                "instruction_count": {"type": "integer", "minimum": 0},
                                "customization_classification": CLASSIFICATION}),
        "revision_generation_rule": _obj(["id", "category", "applicable_type", "customization_classification"],
                                         {"id": {"type": "string"}, "category": {"const": "revision_id_generation"},
                                          "customization_classification": CLASSIFICATION}),
        "revision_selection_rule": _obj(["id", "uid", "name", "category"],
                                        {"id": {"type": "string"}, "category": {"const": "revision_selection"}}),
        "finding": _obj(["severity", "code", "category", "message"],
                        {"severity": {"enum": ["error", "warning"]}, "code": {"type": "string"},
                         "category": {"type": "string"}, "message": {"type": "string"},
                         "subject": STR_OR_NULL, "evidence": EVIDENCE}),
        "assessment": _obj(
            ["name", "version", "schema_version", "environment", "scope", "status", "summary", "inventory",
             "validation", "evidence"],
            {
                "name": {"const": "Teamcenter Configuration Assessment"},
                "version": {"const": "1.0"},
                "schema_version": {"const": REPORT_SCHEMA_VERSION},
                "environment": _obj(
                    ["teamcenter_version", "environment_name", "connector_name", "scan_started_at",
                     "scan_completed_at"],
                    {"teamcenter_version": STR_OR_NULL, "environment_name": STR_OR_NULL,
                     "connector_name": {"type": "string"}, "scan_started_at": TS, "scan_completed_at": TS}),
                "scope": _obj(CATEGORIES, {c: {"type": "boolean"} for c in CATEGORIES}),
                "status": _obj(
                    ["overall", "complete", "categories_scanned", "categories_incomplete", "categories_failed",
                     "limitations", "categories"],
                    {"overall": STATUS, "complete": {"type": "boolean"},
                     "categories_scanned": {"type": "array", "items": {"enum": CATEGORIES}},
                     "categories_incomplete": {"type": "array", "items": {"enum": CATEGORIES}},
                     "categories_failed": {"type": "array", "items": {"enum": CATEGORIES}},
                     "limitations": {"type": "array", "items": {"type": "string"}},
                     "categories": _obj(CATEGORIES, {c: {"$ref": "#/$defs/category"} for c in CATEGORIES})}),
                "summary": _obj(SUMMARY_KEYS, {k: COUNT for k in SUMMARY_KEYS}, additional=False),
                "inventory": _obj(INVENTORY_KEYS, {
                    "custom_item_types": {"type": "array", "items": {"$ref": "#/$defs/item_type"}},
                    "custom_business_object_types": {"type": "array", "items": {"$ref": "#/$defs/item_type"}},
                    "custom_properties": {"type": "array", "items": {"$ref": "#/$defs/property"}},
                    "type_property_mappings": {"type": "array", "items": {"$ref": "#/$defs/mapping"}},
                    "custom_lovs": {"type": "array", "items": {"$ref": "#/$defs/lov"}},
                    "naming_rules": {"type": "array", "items": {"$ref": "#/$defs/naming_rule"}},
                    "sequence_generators": {"type": "array", "items": {"$ref": "#/$defs/sequence_generator"}},
                    "deep_copy_rules": {"type": "array", "items": {"$ref": "#/$defs/deep_copy_rule"}},
                    "revision_generation_rules": {"type": "array", "items": {"$ref": "#/$defs/revision_generation_rule"}},
                    "revision_schemes": {"type": "array"},
                    "revision_selection_rules": {"type": "array", "items": {"$ref": "#/$defs/revision_selection_rule"}},
                }),
                "validation": _obj(
                    ["pagination_completed", "permissions_verified", "duplicate_check_completed",
                     "count_reconciliation_passed", "reference_integrity_passed", "errors", "warnings"],
                    {"pagination_completed": {"type": "boolean"}, "permissions_verified": {"type": "boolean"},
                     "duplicate_check_completed": {"type": "boolean"},
                     "count_reconciliation_passed": {"type": "boolean"},
                     "reference_integrity_passed": {"type": "boolean"},
                     "errors": {"type": "array", "items": {"$ref": "#/$defs/finding"}},
                     "warnings": {"type": "array", "items": {"$ref": "#/$defs/finding"}}}),
                "evidence": _obj(["api_operations", "resource_references", "retrieval_errors"],
                                 {"api_operations": {"type": "array"}, "resource_references": {"type": "array"},
                                  "retrieval_errors": {"type": "array"}}),
            }),
    },
}

_TYPES = {
    "string": str, "object": dict, "array": list, "boolean": bool, "null": type(None),
    "integer": int, "number": (int, float),
}
_DT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")


def _is_type(value, t: str) -> bool:
    if t in ("integer", "number") and isinstance(value, bool):
        return False
    return isinstance(value, _TYPES[t])


def validate(instance, schema: dict = SCHEMA, root: dict | None = None, path: str = "$") -> list[str]:
    root = root or schema
    errs: list[str] = []
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/$defs/"), ref
        return validate(instance, root["$defs"][ref[8:]], root, path)
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(instance, t) for t in types):
            return [f"{path}: expected {types}, got {type(instance).__name__}"]
    if "const" in schema and instance != schema["const"]:
        errs.append(f"{path}: expected const {schema['const']!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errs.append(f"{path}: {instance!r} not in {schema['enum']}")
    if "minimum" in schema and isinstance(instance, (int, float)) and not isinstance(instance, bool) \
            and instance < schema["minimum"]:
        errs.append(f"{path}: {instance} < {schema['minimum']}")
    if schema.get("format") == "date-time" and isinstance(instance, str) and not _DT.match(instance):
        errs.append(f"{path}: not an ISO-8601 date-time with timezone: {instance!r}")
    if isinstance(instance, dict):
        for r in schema.get("required", []):
            if r not in instance:
                errs.append(f"{path}: missing required {r!r}")
        props = schema.get("properties", {})
        for k, v in instance.items():
            if k in props:
                errs += validate(v, props[k], root, f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unexpected property {k!r}")
            elif isinstance(schema.get("additionalProperties"), dict):
                errs += validate(v, schema["additionalProperties"], root, f"{path}.{k}")
    if isinstance(instance, list) and "items" in schema:
        for i, v in enumerate(instance):
            errs += validate(v, schema["items"], root, f"{path}[{i}]")
    return errs
