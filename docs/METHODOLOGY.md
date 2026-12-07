# Classification, counting and report methodology

## 1. What counts as "custom"

Every definition inherits its classification from the template that declares it:

1. Explicit configuration (`--custom-template`, `--standard-template`) wins.
2. `teamcenterTemplate="true"` in `<name>_dependency.xml` → **standard**.
3. `teamcenterTemplate="false"` → **custom**, unless a declared prefix has the Siemens product
   shape `^[A-Z][a-z]{1,3}[0-9]$` (for example `Fnd0`, `Aut0`, `Dma1`). That contradicts the flag,
   so the template becomes **unknown** and a `TEMPLATE_CLASSIFICATION_CONFLICT` warning is raised.
4. No flag → **unknown**.

`unknown` definitions are listed in the inventory with their classification, but they are
**excluded** from the summary counts and counted separately under
`summary_extended.unclassified`. A standard type that a custom template changes (by attaching
a property, LOV, naming rule, deep-copy rule or constant to it) is reported as
**standard_extended**.

## 2. Identity and deduplication

| Entity | Stable key |
|---|---|
| Type | `typeName` (unique across all templates; duplicates are flagged) |
| Property definition | `(owner, name)`, where the owner is the declaring class or type |
| Type–property association | `(type, property)`; walking the hierarchy, the closest definition wins |
| LOV | `name`. A value is `(lov, value)` |
| Naming rule | `name`. A sequence generator is `(rule, pattern index)` |
| Deep-copy instruction | `(type, operation, relation, relation kind, other-side type, isTargetPrimary, condition)` |
| Deep-copy rule | `(source type, operation)` |
| Revision generation rule | `(type, naming rule)` attached to `item_revision_id` |
| Revision selection rule | Database UID (live only) |

Display names are never used as keys. Duplicates are detected with an order-independent
structural signature: identical duplicates produce a warning, conflicting ones an error.

## 3. Property association rules

* For a type *T*, walk `[T] + ancestors`.
* At each level, collect:
  * the type's own `TcProperty` and attached properties
  * the attributes of the type's `typeClassName` (each class is consumed once)
  * for forms, the attributes of `formStorageClassName` and of that class's ancestors
* A class attribute is **direct** only for the type that owns the class (`typeClassName == T`).
  A subtype that shares its parent's class **inherits** those attributes.
* `required` resolves in this order:
  1. an attached `Required` constant
  2. `isNullsAllowed="false"` (database NOT NULL)
  3. the `Required` constant default
* `read_only` resolves in this order:
  1. an attached `Modifiable` constant
  2. the compound rule's `isReadOnly`
  3. the `Modifiable` constant default
* Every resolved value carries a `*_basis` field.

## 4. Summary counts

| Count | Definition |
|---|---|
| `custom_item_type_count` | Custom types whose hierarchy reaches `Item` |
| `unique_custom_property_count` | Unique `(owner, name)` definitions in custom templates |
| `type_property_association_count` | (custom type, custom property) pairs, direct + inherited |
| `custom_lov_definition_count` | `TcLOV` + `LOVDynamic` + `TcLOVExtent` in custom templates |
| `lov_value_entry_count` | `TcLOVValue` entries of custom static LOVs |
| `naming_rule_count` / `sequence_generator_count` | `TcNamingRule` / `TcCounter` under custom rules |
| `deep_copy_rule_count` / `deep_copy_relationship_instruction_count` | (type, operation) groups / `TcDeepCopyRule` elements |
| `revision_generation_rule_count` | Naming rules attached to `item_revision_id` by custom scope (template-verified) |
| `revision_scheme_count` | `TcRevNamingRule` elements in custom scope (defined in a custom template, or attached by one / to a custom type) |
| `revision_selection_rule_count` | `RevisionRule` objects from live `getRevisionRules`; `null` without `--live` |

**Null vs. zero.** A count is an integer only when its category scan completed. `0` means the
scan completed and found nothing; `null` means the count is unknown or unverified.
`revision_generation_rule_count` depends only on templates, so it is reported when the template
scan finished, even though the revision category as a whole stays `partial`.

**Reconciliation.** Every non-null summary count is recomputed by a separate path over the
inventory, using ID sets rather than list lengths. Any mismatch is reported as
`COUNT_RECONCILIATION_MISMATCH`. The per-count results are in `validation.reconciliation`.

## 5. Category status

| Status | Meaning |
|---|---|
| `completed` | Every in-scope template file was parsed, and the scanner finished without an internal error |
| `partial` | Some template could not be read (counts become `null`), or some data needs the server (`revision_rules` without live schemes) |
| `failed` | The source was unavailable or the scanner raised an error. Results from other categories are kept |

`overall` is `completed` only when all six categories are `completed`, so a partial scan can
never be marked complete. In the reference environment `revision_rules` is always `partial`,
because no API can list revision schemes by type.

## 6. Report schema

[`output/teamcenter_inventory_schema.json`](../output/teamcenter_inventory_schema.json) (JSON
Schema 2020-12) is a strict superset of the minimum schema in the brief:

* `assessment.summary` allows exactly the 12 required keys, each an integer ≥ 0 or `null`.
* Timestamps are ISO-8601 with a timezone.
* `schema_version` is versioned (`1.0.0`).
* Extensions:
  * `summary_extended`, `count_basis`
  * inventory extras: `custom_business_object_types`, `standard_types_extended`,
    `operation_input_types`, `property_statistics`, `property_lov_mappings`, `lov_dependencies`,
    `naming_rule_attachments`, `deep_copy_instructions`, `revision_type_mappings`,
    `revision_related_constants`, `other_custom_definitions`
  * `templates`, `project_sources`, `capabilities`, `live_verification`
  * `validation.checks` / `reconciliation` / `schema_validation`

Evidence: each inventory item has `evidence: [{ref, template, locator}]`, and `ref` resolves to
`evidence.resource_references[]`, which records the path, size, mtime and SHA-256.

## 7. Validation checks

| # | Check | Finding codes |
|---|---|---|
| 1 | Duplicate type definitions | `DUPLICATE_TYPE_DEFINITION` |
| 2 | Missing parent types | `MISSING_PARENT_TYPE` |
| 3 | Circular inheritance | `CIRCULAR_INHERITANCE` |
| 4 | Duplicate property definitions | `DUPLICATE_PROPERTY_DEFINITION`, `SAME_NAME_PROPERTY_DEFINITIONS` |
| 5 | Broken type–property mappings | `BROKEN_TYPE_PROPERTY_MAPPING`, `PROPERTY_OWNER_NOT_MAPPED`, `UNRESOLVED_COMPOUND_SOURCE`, `UNRESOLVED_REFERENCE_TARGET` |
| 6 | Unresolved LOV references | `UNRESOLVED_LOV_REFERENCE`, `LOV_ATTACH_UNKNOWN_*`, `UNRESOLVED_SUB_LOV` |
| 7 | Inaccessible dynamic LOV sources | `DYNAMIC_LOV_NOT_EXECUTED` |
| 8 | Orphaned or unused LOVs | `ORPHANED_LOV`, `LOV_ONLY_INACTIVE_ATTACHMENTS`, `LOV_ATTACH_INACTIVE`, `EMPTY_STATIC_LOV`, `MULTIPLE_LOVS_ON_PROPERTY`, `DUPLICATE_LOV_VALUE` |
| 9 | Naming rules without a valid type mapping | `NAMING_RULE_WITHOUT_TYPE_MAPPING`, `NAMING_ATTACH_UNKNOWN_*`, `UNRESOLVED_NAMING_RULE` |
| 10 | Unresolved sequences | `UNRESOLVED_SEQUENCE`, `COUNTER_PATTERN_WIDTH_MISMATCH`, `INCOMPLETE_NAMING_PATTERN` |
| 11 | Conflicting naming rules | `CONFLICTING_NAMING_RULES`, `NAMING_RULE_WITH_EXHAUSTIVE_LOV` |
| 12 | Unresolved deep-copy relations | `DEEP_COPY_UNRESOLVED_RELATION`, `DEEP_COPY_UNRESOLVED_REFERENCE_PROPERTY` |
| 13 | Missing source or target types | `DEEP_COPY_UNKNOWN_SOURCE_TYPE`, `DEEP_COPY_UNKNOWN_TARGET_TYPE`, `CONFLICTING_DEEP_COPY_INSTRUCTIONS` |
| 14 | Revision rules without a type mapping | `ITEM_TYPE_WITHOUT_REVISION_TYPE`, `UNRESOLVED_REVISION_NAMING_RULE` |
| 15 | Inconsistent revision schemes | Not applicable until schemes can be retrieved |
| 16 | Incomplete pagination | Not applicable: files are read whole, and the live operations used are not paginated |
| 17 | Permission omissions | `PERMISSION_DENIED` (live) |
| 18 | API failures and partial collection | `RETRIEVAL_ERROR`, `SOURCE_PARSE_FAILED`, `LIVE_VERIFICATION_NOT_RUN`, `LIVE_MISMATCH` |
| 19 | Duplicate entities | `DUPLICATE_ENTITY_ID`, `TEMPLATE_NOT_IN_MASTER` |
| 20 | Summary vs. records | `COUNT_RECONCILIATION_MISMATCH` |

## 8. Naming pattern interpretation

Patterns are parsed **structurally**: quoted text is a literal, and each other run of identical
characters is a placeholder of that width. The tool checks that the counter's initial and
maximum values have the same length as the rendered pattern.

Placeholder meanings come from the documented BMIDE pattern characters (`n`/`N` digit, `A`/`a`
letter, `X`/`x` alphanumeric). They are labelled as an interpretation that hasn't been verified
against the server. Any other character is reported as uninterpreted.
