# Architecture

## Environment findings (Phase 1)

This is the discovery that the design is based on, done on the reference workstation on 2026-10-09.

| Item | Finding | Evidence |
|---|---|---|
| Repository | Empty at start, no existing conventions | `ls` of the project dir |
| "TC API" connector | **Not present** in the session. The only MCP servers were Docs, visualize and scheduled-tasks | connector status listing |
| Teamcenter install | `C:\SIEMENSOG\tc2406`, data model `tc2312.0000`, Oracle DB, pool manager, FSC, Tomcat09 | services, `tc_data/model/*.xml` headers |
| Deployed model | `tc_data/model`: `master.xml` includes 25 templates, plus `*_dependency.xml` and `lang/` | files |
| Custom templates | `a5workshop` (deployed). `a3dhruva` is a BMIDE project that is **not deployed** | `teamcenterTemplate="false"`, `installed_templates_tem.txt` |
| Classification anomaly | `aut0authorizationaws` carries `teamcenterTemplate="false"` but prefix `Aut0` | dependency file |
| Web tier | `http://localhost:8080/tc/JsonRestServices/...` responds | unauthenticated POST → `InvalidUserException` code 1000 |
| SOA routing | Session check happens before routing, so unknown and valid operations return the same error | probe of a nonexistent operation |
| Operation signatures | Taken from `OperationTemplate` / `Struct` in `model.xml` (2,424 operations, 4,462 structs) | scratch indexing script |
| Root sentinel | Root types and classes use `parentTypeName="NULL"` / `parentClassName="NULL"` | `foundation_template.xml` |
| Constant defaults | `Required`=false, `Modifiable`=Read, `CopyFromOriginal`=true (`TcPropertyConstant.defaultValue`) | `foundation_template.xml` |

## Components

The components follow the names recommended in the brief:

| Component | Module | Responsibility |
|---|---|---|
| TeamcenterClient | `live/client.py` | JSON SOA session, read-only allowlist, retries with backoff, timeouts, size cap, TLS, cancellation |
| CapabilityDiscovery | `live/capability.py` | Capability matrix with the verification status of each operation |
| Template source | `sources/bmide.py` | Safe streaming XML parsing (rejects DTDs, size limit), discovery of deployed and project templates, localization |
| Model index | `model_index.py` | Per-element template provenance, type/class hierarchy, cycle and missing-parent detection |
| Classification | `classification.py` | Template → custom / standard / unknown, with evidence |
| ItemTypeScanner | `scanners/item_types.py` | Types, inheritance, kinds, standard types extended by custom templates |
| PropertyScanner | `scanners/properties.py` | Definitions (class, type, attach, compound), associations, constants |
| LovScanner | `scanners/lovs.py` | Static, dynamic and extent LOVs, values, attachments, sub-LOV dependencies |
| NamingRuleScanner | `scanners/naming.py` | Rules, patterns (structural parse), counters as sequence generators, attachments |
| DeepCopyScanner | `scanners/deep_copy.py` | Instructions grouped into (type, operation) rules, `CopyFromOriginal` settings |
| RevisionRuleScanner | `scanners/revision.py` | Revision-ID generation rules, item→revision mapping, live selection rules |
| Normalization / Deduplication | inside the scanners and `model_index.py` | Stable IDs, `(owner, name)` identity, duplicate and conflict detection by structural signature |
| Linker | `services/linker.py` | Direct and inherited cross-links from types to rules, LOVs and properties. Also collects unhandled custom elements |
| Drift | `services/drift.py` | BMIDE project vs. deployed template (order-independent signatures) |
| CountingService | `services/counting.py` | Summary counts with null-vs-zero semantics and a documented basis for each count |
| ValidationService | `services/validation.py` | The 20 required checks, unique IDs, reference integrity, independent reconciliation |
| AssessmentReportBuilder | `report/builder.py` | Report assembly |
| ReportExporter | `report/exporter.py` | Four output files plus schema validation |
| Schema | `report/schema.py` | JSON Schema 2020-12 and a validator with no dependencies |
| AuditLogger | `audit.py` | Operations, resource references (SHA-256), retrieval errors, redaction |
| Orchestrator / CLI | `scan.py`, `cli.py` | Pipeline, failure isolation per category, SIGINT cancellation |

## Data flow

```
master.xml ─▶ discover_deployed ─▶ classify_templates ─▶ iter_template_elements ─▶ ModelIndex
                                                                                       │
     ┌─────────────── scanners (each guarded; a failure marks only its category) ◀─────┘
     ▼
 types ─▶ properties(PropertyCatalog) ─▶ lovs / naming / deep_copy ─▶ revision ─▶ linker
     │
     ├─▶ BMIDE projects ─▶ drift
     ├─▶ live (opt-in) ─▶ enrich/verify (never overwrites template values silently)
     ▼
 counting ─▶ validation (ids, refs, reconciliation, 20 checks) ─▶ builder ─▶ exporter (+schema check)
```

Standard templates are materialized only for the element tags that the scanners consume, to
keep memory down: the Foundation template alone is 35 MB. Custom and `unknown` templates are
materialized in full, so any content the scanners don't handle still appears under
`inventory.other_custom_definitions`.

## Capability matrix

| Category | Template source | Live operation (opt-in) | Not used, and why |
|---|---|---|---|
| Item types | `TcStandardType`, `TcForm`, `TcRuntimeType`, `TcDataset`, … | `getTypeDescriptions2` (existence and property check) | – |
| Properties | `TcClass/TcAttribute`, `TcProperty`, `*Attach`, `TcCompoundPropertyRule`, `TcPropertyConstantAttach` | `getTypeDescriptions2` | – |
| LOVs | `TcLOV`, `LOVDynamic`, `TcLOVExtent`, `TcLOVAttach`, `TcLOVValueSubLOVAttach` | – | `getInitialLOVValues` and `executeDynamicLOVQuery` would run queries |
| Naming rules | `TcNamingRule/TcPattern/TcCounter`, `TcNamingRuleAttach` | `getNRPatternsWithCounters` | Counter "next value" is never requested |
| Deep copy | `TcDeepCopyRule`, `CopyFromOriginal` constants | – | `getDeepCopyInfo` needs an ItemRevision instance |
| Revision | `TcRevNamingRule` + `TcNamingRuleAttach ruleType="RevisionNamingRule"` (schemes), `TcNamingRuleAttach` on `item_revision_id`, `TcTypeConstantAttach(ItemRevision)` | `getRevisionRules` (selection) | Not needed: schemes come from templates |
| Write operations | – | – | `deployDataModel`, `importDataModel`, `updateServerMetaCache`, `createOrUpdateRevisionRule`: never called |

Each report includes this matrix, with the run's status for every operation, under
`assessment.capabilities`.

## Security

* Read-only by construction. Template files are opened read-only. SOA operations must be on an
  allowlist, which is checked before any request is sent.
* Credentials come from environment variables or a password file at login only. Report and log
  content goes through a redaction step, and a test asserts that the password never appears in
  the report.
* TLS verification is on by default. You can configure a CA bundle.
* XML with a DTD or entity declarations is refused. File and response sizes are capped.
* Dynamic LOV queries and server-side expressions are never executed.
* Failures are isolated per category and per resource. Partial results are kept and labelled.

## Repository structure

```
tc_assessment/         application package (stdlib only)
  sources/ scanners/ services/ live/ report/
tests/                 pytest suite (synthetic fixtures in conftest.py)
docs/                  architecture, methodology, test results
output/                generated assessment outputs
.env.example           placeholder configuration
```
