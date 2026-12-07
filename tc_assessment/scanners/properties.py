"""PropertyScanner: property definitions and type-property associations.

Definition sources (all verified element shapes in a Tc2312 model):

* ``TcClass/TcAttribute``             persistent attribute owned by a POM class
* ``TcAttributeAttach/TcAttribute``   persistent attribute added to an existing class
* ``<type element>/TcProperty``       runtime/relation/table property owned by a type
* ``TcPropertyAttach/TcProperty``     property added to an existing type
* ``TcCompoundPropertyRule``          compound (derived) property on ``destTypeName``

A definition's identity is ``(owner, property name)``; ``owner`` is the class or type that
declares it. Type-property *associations* are computed by walking the type hierarchy (closest
definition wins, so inherited definitions are never double-counted). Form types receive the
attributes of their ``formStorageClassName`` class.
"""

from __future__ import annotations

from collections import defaultdict

from ..model_index import TYPE_TAGS, ModelIndex
from ..sources.bmide import RawElement
from .common import CategoryResult, Findings, boolish

CATEGORY = "custom_properties"


class PropertyCatalog:
    """All property definitions in the model (standard + custom), keyed by owner."""

    def __init__(self, index: ModelIndex, findings: Findings) -> None:
        self.index = index
        self.by_class: dict[str, dict[str, dict]] = defaultdict(dict)
        self.by_type: dict[str, dict[str, dict]] = defaultdict(dict)
        self.constants: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        self.constant_defaults: dict[str, str] = {}
        self.duplicates: list[dict] = []
        self._findings = findings
        self._build()
        self._table_cache: dict[str, dict[str, dict]] = {}

    # ------------------------------------------------------------------ build
    def _put(self, table: dict, owner: str, name: str, d: dict) -> None:
        if name in table[owner]:
            prev = table[owner][name]
            same = prev["_sig"] == d["_sig"]
            self.duplicates.append({"id": d["id"], "identical": same,
                                    "evidence": prev["evidence"] + d["evidence"]})
            return
        table[owner][name] = d

    def _attr_def(self, owner: str, a: RawElement, provider: RawElement) -> dict:
        at = a.attrib
        return {
            "id": f"prop:{owner}.{at.get('attributeName')}",
            "internal_name": at.get("attributeName"),
            "owner": owner,
            "owner_kind": "class",
            "storage": "persistent",
            "data_type": at.get("attributeType"),
            "is_array": boolish(at.get("isArray")),
            "array_length": at.get("arrayLength"),
            "max_string_length": at.get("maxStringLength"),
            "reference_target": at.get("typedRefClassName") or None,
            "initial_value": at.get("initialValue"),
            "nulls_allowed": boolish(at.get("isNullsAllowed")),
            "is_transient": boolish(at.get("isTransient")),
            "constraints": {k: at.get(k) for k in ("lowerBoundValue", "upperBoundValue", "isUnique",
                                                    "isCandidateKey") if at.get(k) not in (None, "")},
            "description": at.get("description") or None,
            "template": provider.template,
            "evidence": [provider.evidence()],
            "_sig": a.signature(),
        }

    def _prop_def(self, owner: str, p: RawElement, provider: RawElement) -> dict:
        at = p.attrib
        storage = (at.get("propTypeName") or "unknown").lower()
        return {
            "id": f"prop:{owner}.{at.get('propName')}",
            "internal_name": at.get("propName"),
            "owner": owner,
            "owner_kind": "type",
            "storage": storage,
            "data_type": at.get("propValueType"),
            "is_array": boolish(at.get("isArray")),
            "array_length": at.get("arrayLength"),
            "max_string_length": at.get("propMaxStringLength"),
            "reference_target": at.get("referencedType") or None,
            "initial_value": None,
            "nulls_allowed": None,
            "is_transient": storage == "runtime" or None,
            "constraints": {},
            "description": at.get("description") or None,
            "template": provider.template,
            "evidence": [provider.evidence()],
            "_sig": p.signature(),
        }

    def _build(self) -> None:
        ix = self.index
        for cls in ix.by_tag.get("TcClass", []):
            for a in cls.children:
                if a.tag == "TcAttribute":
                    self._put(self.by_class, cls.get("className"), a.get("attributeName"),
                              self._attr_def(cls.get("className"), a, cls))
        for att in ix.by_tag.get("TcAttributeAttach", []):
            for a in att.children:
                if a.tag == "TcAttribute":
                    self._put(self.by_class, att.get("className"), a.get("attributeName"),
                              self._attr_def(att.get("className"), a, att))
        for tag in TYPE_TAGS - {"OperationInputType"}:
            for t in ix.by_tag.get(tag, []):
                for p in t.children:
                    if p.tag == "TcProperty":
                        self._put(self.by_type, t.get("typeName"), p.get("propName"),
                                  self._prop_def(t.get("typeName"), p, t))
        for att in ix.by_tag.get("TcPropertyAttach", []):
            for p in att.children:
                if p.tag == "TcProperty":
                    self._put(self.by_type, att.get("typeName"), p.get("propName"),
                              self._prop_def(att.get("typeName"), p, att))
        for r in ix.by_tag.get("TcCompoundPropertyRule", []):
            owner, name = r.get("destTypeName"), r.get("destPropertyName")
            self._put(self.by_type, owner, name, {
                "id": f"prop:{owner}.{name}", "internal_name": name, "owner": owner,
                "owner_kind": "type", "storage": "compound", "data_type": None,
                "is_array": None, "array_length": None, "max_string_length": None,
                "reference_target": None, "initial_value": None, "nulls_allowed": None,
                "is_transient": True,
                "constraints": {},
                "compound_source": {"type": r.get("sourceTypeName"), "property": r.get("sourcePropertyName"),
                                    "path": r.get("pathToSource"), "read_only": boolish(r.get("isReadOnly"))},
                "description": r.get("description") or None,
                "template": r.template, "evidence": [r.evidence()], "_sig": r.signature(),
            })
        for c in ix.by_tag.get("TcPropertyConstant", []):
            self.constant_defaults[c.get("name")] = c.get("defaultValue")
        for c in ix.by_tag.get("TcPropertyConstantAttach", []):
            self.constants[(c.get("typeName"), c.get("propertyName"))][c.get("constantName")] = c.get("value")

    # ------------------------------------------------------------------ queries
    def all_definitions(self):
        for table in (self.by_class, self.by_type):
            for props in table.values():
                yield from props.values()

    def type_table(self, type_name: str) -> dict[str, dict]:
        """``{prop_name: {"def": d, "defined_on": type, "relation": direct|inherited}}``."""
        if type_name in self._table_cache:
            return self._table_cache[type_name]
        ix = self.index
        chain, _ = ix.ancestors(type_name)
        lineage = [type_name] + chain
        table: dict[str, dict] = {}
        consumed_classes: set[str] = set()

        def offer(props: dict[str, dict], defined_on: str, direct: bool, via: str) -> None:
            for name, d in props.items():
                if name not in table:
                    table[name] = {"def": d, "defined_on": defined_on,
                                   "relation": "direct" if direct else "inherited", "via": via}

        for depth, t in enumerate(lineage):
            offer(self.by_type.get(t, {}), t, depth == 0, "type")
            tel = ix.types.get(t)
            cls = tel.get("typeClassName") if tel is not None else None
            if cls and cls not in consumed_classes:
                consumed_classes.add(cls)
                # A class's attributes are direct only for the type that owns the class; a
                # type-only subtype sharing its parent's class inherits them.
                offer(self.by_class.get(cls, {}), t if cls == t else cls, depth == 0 and cls == t, "class")
            if tel is not None and tel.tag == "TcForm" and tel.get("formStorageClassName"):
                storage = tel.get("formStorageClassName")
                for sdepth, sc in enumerate([storage] + ix.class_ancestors(storage)):
                    if sc not in consumed_classes:
                        consumed_classes.add(sc)
                        offer(self.by_class.get(sc, {}), sc, depth == 0 and sdepth == 0, "form_storage")
        # Class ancestors not represented by any type in the lineage.
        root_cls = ix.types[type_name].get("typeClassName") if type_name in ix.types else None
        if root_cls:
            for sc in ix.class_ancestors(root_cls):
                if sc not in consumed_classes:
                    consumed_classes.add(sc)
                    offer(self.by_class.get(sc, {}), sc, False, "class")
        self._table_cache[type_name] = table
        return table

    def constants_for(self, type_names: list[str], prop: str) -> dict[str, str]:
        merged: dict[str, str] = {}
        for t in reversed(type_names):  # closest type wins
            merged.update(self.constants.get((t, prop), {}))
        return merged


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def scan_properties(index: ModelIndex, types_inventory: dict, findings: Findings
                    ) -> tuple[dict, CategoryResult, PropertyCatalog]:
    result = CategoryResult(name=CATEGORY, sources=["bmide_templates"])
    result.set_status("in_progress")
    catalog = PropertyCatalog(index, findings)

    for dup in catalog.duplicates:
        scope_templates = {e["template"] for e in dup["evidence"]}
        if any(index.template_class(t) in ("custom", "unknown") for t in scope_templates):
            findings.add("warning" if dup["identical"] else "error",
                         "DUPLICATE_PROPERTY_DEFINITION", CATEGORY,
                         ("identical" if dup["identical"] else "conflicting") + " duplicate definition",
                         dup["id"], dup["evidence"])

    # ---- unique custom definitions
    custom_defs: dict[str, dict] = {}
    for d in catalog.all_definitions():
        scope = index.template_class(d["template"])
        if scope not in ("custom", "unknown"):
            continue
        result.resources_discovered += 1
        owner_types = _types_for_owner(index, d)
        consts = catalog.constants_for(owner_types, d["internal_name"]) if owner_types else {}
        display = None
        for t in owner_types or [d["owner"]]:
            display = index.display(f"Property{{::}}{t}{{::}}{d['internal_name']}")
            if display:
                break
        entry = _public(d) | {
            "display_name": display,
            "customization_classification": scope,
            "mapped_types": owner_types,
            "cardinality": None if d["is_array"] is None else ("multiple" if d["is_array"] else "single"),
            **_with_basis("required", _required(consts, d, catalog.constant_defaults)),
            "default_value": consts.get("InitialValue", d.get("initial_value")) or None,
            **_with_basis("read_only", _read_only(consts, d, catalog.constant_defaults)),
            "calculated": d["storage"] in ("compound", "runtime") if d["storage"] != "unknown" else None,
            "persistent": d["storage"] == "persistent" if d["storage"] != "unknown" else None,
            "property_constants": consts,
            "lov_references": [],  # filled by linker
            "retrieval_status": "retrieved",
        }
        if not owner_types:
            findings.warning("PROPERTY_OWNER_NOT_MAPPED", CATEGORY,
                             f"owner {d['owner']!r} is not mapped to any scanned type", d["id"], d["evidence"])
        if d["reference_target"] and d["reference_target"] not in index.classes and d["reference_target"] not in index.types:
            findings.warning("UNRESOLVED_REFERENCE_TARGET", CATEGORY,
                             f"reference target {d['reference_target']!r} not found", d["id"], d["evidence"])
        src = d.get("compound_source")
        if src:
            src_def = catalog.type_table(src["type"]).get(src["property"]) if src["type"] in index.types else None
            entry["data_type_derived_from_source"] = src_def["def"]["data_type"] if src_def else None
            if src["type"] not in index.types:
                findings.error("UNRESOLVED_COMPOUND_SOURCE", CATEGORY,
                               f"compound source type {src['type']!r} not found", d["id"], d["evidence"])
            elif src["property"] not in catalog.type_table(src["type"]):
                findings.error("UNRESOLVED_COMPOUND_SOURCE", CATEGORY,
                               f"compound source property {src['type']}.{src['property']} not found",
                               d["id"], d["evidence"])
        custom_defs[d["id"]] = entry
        result.resources_retrieved += 1

    # ---- associations for custom-scope types (+ standard types extended with custom properties)
    scope_types = [t["internal_name"] for t in types_inventory["custom_business_object_types"]]
    scope_types += [t["internal_name"] for t in types_inventory["standard_types_extended"]]
    mappings, per_type = [], {}
    for tname in sorted(set(scope_types)):
        table = catalog.type_table(tname)
        direct = sorted(n for n, r in table.items() if r["relation"] == "direct")
        inherited = sorted(n for n, r in table.items() if r["relation"] == "inherited")
        custom_direct = [n for n in direct if table[n]["def"]["id"] in custom_defs]
        custom_inherited = [n for n in inherited if table[n]["def"]["id"] in custom_defs]
        for n in custom_direct + custom_inherited:
            r = table[n]
            mappings.append({
                "type": tname, "property": n, "definition_id": r["def"]["id"],
                "relation": r["relation"], "defined_on": r["defined_on"], "via": r["via"],
            })
        per_type[tname] = {
            "direct_property_count": len(direct),
            "direct_custom_property_count": len(custom_direct),
            "inherited_property_count": len(inherited),
            "inherited_custom_property_count": len(custom_inherited),
            "total_property_count": len(table),
            "direct_properties": direct,
            "direct_custom_properties": custom_direct,
            "inherited_custom_properties": custom_inherited,
        }

    # ---- shared properties & same-name definitions
    usage = defaultdict(set)
    for m in mappings:
        usage[m["definition_id"]].add(m["type"])
    shared = [{"definition_id": k, "types": sorted(v)} for k, v in sorted(usage.items()) if len(v) > 1]
    by_name = defaultdict(list)
    for d in custom_defs.values():
        by_name[d["internal_name"]].append(d["id"])
    same_name = [{"internal_name": n, "definitions": sorted(ids)} for n, ids in sorted(by_name.items()) if len(ids) > 1]
    for s in same_name:
        findings.warning("SAME_NAME_PROPERTY_DEFINITIONS", CATEGORY,
                         f"property name defined by {len(s['definitions'])} owners", s["internal_name"])
    unmapped = [d for d in custom_defs.values() if d["id"] not in usage]

    by_dtype = defaultdict(int)
    for d in custom_defs.values():
        by_dtype[d["data_type"] or "unknown"] += 1

    result.set_status("completed")
    result.count_verified = True
    inventory = {
        "custom_properties": sorted(custom_defs.values(), key=lambda d: d["id"]),
        "type_property_mappings": sorted(mappings, key=lambda m: (m["type"], m["property"])),
        "property_statistics": {
            "per_type": per_type,
            "by_data_type": dict(sorted(by_dtype.items())),
            "shared_properties": shared,
            "same_name_definitions": same_name,
            "custom_definitions_without_type_association": [d["id"] for d in unmapped],
        },
    }
    return inventory, result, catalog


def _types_for_owner(index: ModelIndex, d: dict) -> list[str]:
    if d["owner_kind"] == "type":
        return [d["owner"]] if d["owner"] in index.types else []
    out = [t for t, el in index.types.items() if el.get("typeClassName") == d["owner"] and el.tag != "OperationInputType"]
    form = index.form_storage_classes.get(d["owner"])
    if form:
        out.append(form)
    return sorted(set(out))


def _with_basis(field: str, value_basis: tuple) -> dict:
    value, basis = value_basis
    return {field: value, f"{field}_basis": basis}


def _required(consts: dict, d: dict, defaults: dict) -> tuple:
    if "Required" in consts:
        return boolish(consts["Required"]), "attached Required constant"
    if d.get("nulls_allowed") is False:
        return True, "database NOT NULL (isNullsAllowed=false)"
    if defaults.get("Required") is not None:
        return boolish(defaults["Required"]), "Required constant default (TcPropertyConstant.defaultValue)"
    return None, "unknown"


def _read_only(consts: dict, d: dict, defaults: dict) -> tuple:
    src = d.get("compound_source")
    m = consts.get("Modifiable")
    basis = "attached Modifiable constant"
    if m is None and src and src.get("read_only") is not None:
        return src["read_only"], "compound rule isReadOnly"
    if m is None:
        m, basis = defaults.get("Modifiable"), "Modifiable constant default (TcPropertyConstant.defaultValue)"
    if m == "Read":
        return True, basis
    if m in ("Write", "WriteOnlyIfNull"):
        return False, basis
    return None, "unknown" if m is None else f"uninterpreted Modifiable value {m!r}"
