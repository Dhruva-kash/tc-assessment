"""In-memory index of the scanned business model with per-element template provenance."""

from __future__ import annotations

from collections import defaultdict

from .sources.bmide import RawElement, TemplateInfo

# Top-level elements that define business-object types (verified tag set from a Tc2312 model:
# every top-level element carrying both typeName and parentTypeName).
TYPE_TAGS = {
    "TcStandardType", "TcForm", "TcRuntimeType", "TcDataset", "TcItemElement",
    "TcStructureContext", "TcLink", "TcIntDataCapture", "TcAppInterface", "OperationInputType",
}

# Tags the scanners consume. Standard templates are only materialized for these (memory);
# custom/unknown templates are materialized completely so unhandled content can be reported.
HANDLED_TAGS = TYPE_TAGS | {
    "TcClass", "TcAttributeAttach", "TcPropertyAttach", "TcCompoundPropertyRule",
    "TcPropertyConstant", "TcPropertyConstantAttach", "TcTypeConstantAttach",
    "TcLOV", "LOVDynamic", "TcLOVExtent", "TcLOVAttach", "TcLOVValueSubLOVAttach",
    "TcNamingRule", "TcNamingRuleAttach", "TcRevNamingRule", "TcDeepCopyRule",
}

# Root sentinel used by BMIDE for "no parent" (BusinessObject -> NULL, POM_object class -> NULL).
NO_PARENT = {"", "NULL"}

ROOT_KINDS = [  # (ancestor type, kind) - first match walking up the hierarchy wins
    ("ItemRevision", "item_revision"),
    ("Item", "item"),
    ("Form", "form"),
    ("Dataset", "dataset"),
    ("ImanRelation", "relation"),
    ("WorkspaceObject", "workspace_object"),
]


class ModelIndex:
    def __init__(self, templates: list[TemplateInfo]) -> None:
        self.templates: dict[str, TemplateInfo] = {t.name: t for t in templates}
        self.by_tag: dict[str, list[RawElement]] = defaultdict(list)
        self.types: dict[str, RawElement] = {}
        self.classes: dict[str, RawElement] = {}
        self.duplicate_definitions: list[dict] = []
        self.localization: dict[str, str] = {}
        self.non_add_elements: list[RawElement] = []
        self.form_storage_classes: dict[str, str] = {}  # storage class -> form type

    # ------------------------------------------------------------------ loading
    def add(self, el: RawElement) -> None:
        if el.section != "Add":
            self.non_add_elements.append(el)
            return
        self.by_tag[el.tag].append(el)
        if el.tag in TYPE_TAGS:
            self._register_unique(self.types, el.get("typeName"), el, "type")
            if el.tag == "TcForm" and el.get("formStorageClassName"):
                self.form_storage_classes[el.get("formStorageClassName")] = el.get("typeName")
        elif el.tag == "TcClass":
            self._register_unique(self.classes, el.get("className"), el, "class")

    def _register_unique(self, table: dict, key: str | None, el: RawElement, what: str) -> None:
        if not key:
            self.duplicate_definitions.append({"kind": what, "name": None, "problem": "missing name",
                                               "evidence": [el.evidence()]})
            return
        if key in table:
            prev = table[key]
            same = prev.signature() == el.signature()
            self.duplicate_definitions.append({
                "kind": what, "name": key,
                "problem": "identical duplicate" if same else "conflicting duplicate",
                "evidence": [prev.evidence(), el.evidence()],
            })
            return
        table[key] = el

    def add_localization(self, entries: dict[str, str]) -> None:
        self.localization.update(entries)

    # ------------------------------------------------------------------ queries
    def template_class(self, template: str) -> str:
        t = self.templates.get(template)
        return t.classification if t else "unknown"

    def is_custom(self, el: RawElement) -> bool:
        return self.template_class(el.template) == "custom"

    def in_custom_scope(self, el: RawElement) -> bool:
        """Custom, or unknown (unknown is reported, never silently dropped)."""
        return self.template_class(el.template) in ("custom", "unknown")

    def display(self, key: str) -> str | None:
        return self.localization.get(key)

    def ancestors(self, type_name: str) -> tuple[list[str], str | None]:
        """Parent chain excluding the type itself.

        Returns ``(chain, problem)`` where problem is ``None``, ``"missing:<name>"`` for an
        unresolved parent, or ``"cycle:<name>"`` for circular inheritance.
        """
        chain: list[str] = []
        seen = {type_name}
        el = self.types.get(type_name)
        while el is not None:
            parent = el.get("parentTypeName")
            if parent is None or parent in NO_PARENT:
                return chain, None
            if parent in seen:
                return chain, f"cycle:{parent}"
            seen.add(parent)
            chain.append(parent)
            el = self.types.get(parent)
            if el is None:
                return chain, f"missing:{parent}"
        return chain, None

    def type_kind(self, type_name: str) -> str:
        el = self.types.get(type_name)
        if el is not None and el.tag == "OperationInputType":
            return "operation_input"
        if type_name in self.form_storage_classes:
            return "form_storage"
        chain, _ = self.ancestors(type_name)
        lineage = [type_name] + chain
        for root, kind in ROOT_KINDS:
            if root in lineage:
                return kind
        return "other"

    def class_ancestors(self, class_name: str) -> list[str]:
        chain, seen = [], {class_name}
        el = self.classes.get(class_name)
        while el is not None and el.get("parentClassName") not in (None, *NO_PARENT):
            p = el.get("parentClassName")
            if p in seen:
                break
            seen.add(p)
            chain.append(p)
            el = self.classes.get(p)
        return chain
