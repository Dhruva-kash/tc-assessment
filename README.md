# Teamcenter Configuration Assessment & Inventory

A read-only tool that inventories Teamcenter data-model customizations in six categories:

1. custom item types
2. custom properties
3. custom LOVs
4. naming rules and sequence generators
5. deep-copy rules
6. revision rules

It writes an evidence-backed JSON assessment. Every count can be reconciled with the detailed
records, and every finding points back to the source file, its SHA-256 hash and the element.

> **Source of record.** No "TC API" MCP connector was available when this tool was built, so the tool reads
> **BMIDE business-model templates** from `TC_DATA/model`. These are the files BMIDE deploys to
> the server. You can also run an **optional live pass** against the Teamcenter JSON SOA web tier
> (`/tc/JsonRestServices`) to cross-check the inventory and fetch database-only objects such as
> revision selection rules. The live pass needs credentials that you provide.

## Quick start

```bash
python -m tc_assessment scan --model-dir "C:/SIEMENSOG/tc2406/tc_data/model" --bmide-project "C:/SIEMENSOG/tc2406/BMIDE/a5workshop" --bmide-project "C:/SIEMENSOG/tc2406/BMIDE/a3dhruva" --environment-name "DHRUVA local" --output output
```

### Dashboard and shareable exe

`python -m tc_assessment.dashboard` opens a local dashboard in the browser. It finds the model folder
and the web tier URL, asks for the Teamcenter login in a form, runs the scan and shows the results.
The URL comes from the installation's own files (`midtierservers/midtierservers.properties`, the rich
client's `site_specific.properties`, and the deployed `.war` name), then common defaults. Each
candidate is checked with one credential-free `getTCSessionInfo` call. If the address entered doesn't
answer as Teamcenter, the scan switches to a discovered one and the report records this under
`live_verification.address_check`. Each scan is saved in its
own folder under `Documents\TC Assessment`. The server listens on 127.0.0.1 only, and every request needs
a per-launch random token. Credentials stay in memory for one scan and are never written anywhere.

To build a single `dist\TC-Assessment.exe` that needs no Python on the target machine, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build_exe.ps1
```

Share `dist\TC-Assessment.exe` together with `dist\HOW-TO-USE.txt`.

For a live scan from the command line on this workstation, run `scripts\run_live_scan.ps1`. It prompts for your Teamcenter login,
keeps it only in that process's environment and clears it when the scan ends:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\run_live_scan.ps1
```

Outputs, written to `output/`:

| File | Content |
|---|---|
| `teamcenter_assessment.json` | Full report (schema-validated on every run) |
| `teamcenter_assessment_summary.md` | Human-readable summary |
| `teamcenter_scan_errors.json` | Retrieval errors, validation errors and warnings, schema result |
| `teamcenter_inventory_schema.json` | JSON Schema (draft 2020-12) for the report |

Exit codes: `0` = complete, `1` = partial, `2` = failed, `3` = report failed schema validation.

## Installation

The tool needs Python 3.10 or later and the standard library only. Tests need `pytest`.

```bash
python -m pip install -e ".[test]"
```

## Configuration and authentication

| Setting | Flag / env | Notes |
|---|---|---|
| Deployed model dir | `--model-dir` / `TC_MODEL_DIR` | Required. Contains `master.xml`, `*_template.xml`, `*_dependency.xml`, `lang/` |
| BMIDE projects | `--bmide-project` (repeatable) | Used for drift and undeployed-template detection only. They never change the counts |
| Classification overrides | `--custom-template NAME`, `--standard-template NAME` | Resolve `unknown` templates |
| Live pass | `--live`, `--tc-url` / `TC_URL` | Opt-in |
| Credentials | `TC_USERNAME`, `TC_PASSWORD` or `TC_PASSWORD_FILE`, `TC_GROUP`, `TC_ROLE` | Read from the environment at login only. They are never stored, logged or written to reports |
| TLS | `TC_VERIFY_TLS` (default on), `TC_CA_BUNDLE` | Verification stays on unless you disable it explicitly |
| Timeouts and retries | `TC_TIMEOUT_S`, `TC_MAX_RETRIES` | Bounded exponential backoff |

See [.env.example](.env.example). It contains placeholders only.

### Required permissions

* **Template scan:** read access to `TC_DATA/model` (and to any BMIDE project folders).
* **Live pass:** a Teamcenter user that can log in and call the read-only operations below.
  A dedicated read-only assessment account is recommended. No write privileges are needed.

## What the live pass calls

These are all read-only. Operation signatures were taken from the model's own `OperationTemplate`
and `Struct` definitions. The server checks the session before routing a request, so an
endpoint's existence can only be confirmed with an authenticated session. The report records
each operation's outcome.

| Operation | Purpose |
|---|---|
| `Core-2011-06-Session/login`, `Core-2006-03-Session/logout` | Session |
| `Core-2007-01-Session/getTCSessionInfo` | Server version |
| `Internal-BusinessModeler-2010-09-DataModelManagement/getSiteTemplateDeployInfo` | Deployed template versions |
| `Core-2015-10-Session/getTypeDescriptions2` | Confirms that custom types and properties exist on the server |
| `Core-2008-06-DataManagement/getNRPatternsWithCounters` | Naming patterns. Returns pattern strings only and consumes no counters |
| `Cad-2007-01-StructureManagement/getRevisionRules` | Revision **selection** rules |

The client rejects any operation that is not on this allowlist before sending a request.
Operations that would run dynamic LOV queries, or that need object instances, are identified
but deliberately not called. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#capability-matrix).

## Running the tests

```bash
python -m pytest -q
```

The tests cover:

* unit tests on **synthetic** BMIDE fixtures, generated in `tests/conftest.py` and labelled as synthetic
* integration tests of the SOA client against a synthetic mock server
* one read-only probe of a real web tier (`TC_URL`, default `http://localhost:8080/tc`). It sends
  no credentials and is skipped when the server can't be reached.

Results from the latest run are in [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md).

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, repository layout, data flow, capability matrix, security
* [docs/METHODOLOGY.md](docs/METHODOLOGY.md): classification, counting rules, report schema, validation checks
* [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md): actual test and scan results

## Known limitations

* **The template files stand in for the database.** Without `--live`, the tool doesn't confirm
  that the deployed templates match the server's metamodel.
* **Revision schemes** are read from BMIDE revision naming rules (`TcRevNamingRule`, attached with
  `TcNamingRuleAttach ruleType="RevisionNamingRule"`). Types with no custom revision naming rule use
  Teamcenter's built-in default revision IDs, which are not counted.
* **Revision selection rules** are database objects. They are available only with `--live`, and
  without it the revision category (and so the overall status) stays `partial`.
* **Dynamic LOVs** are recorded as definitions. Their query clauses are kept verbatim and never
  executed.
* **Inherited deep-copy rules** from ancestor types are listed as *candidates*. Resolving which
  one overrides another needs server-side evaluation.
* **Change and Delete sections** in custom templates are listed and flagged, but not merged into
  the inventory.
* **Template classification** uses each template's `teamcenterTemplate` flag, cross-checked
  against its prefix shape. When the two conflict (for example `aut0authorizationaws`), the
  template is marked `unknown` until you resolve it with `--custom-template` or
  `--standard-template`.
* **Snapshot consistency:** source file hashes are re-checked at the end of the scan. The server
  offers no snapshot API.

## Troubleshooting

| Symptom | Cause / action |
|---|---|
| `overall: failed`, every count `null` | `--model-dir` is wrong or unreadable. Check `teamcenter_scan_errors.json` → `retrieval_errors` |
| `TEMPLATE_CLASSIFICATION_CONFLICT` | Confirm the template's ownership and pass `--custom-template` or `--standard-template` |
| `PROJECT_DEPLOYED_DRIFT` | The BMIDE project has edits that aren't deployed. The counts reflect the deployed model |
| Live `credentials_missing` | Set `TC_USERNAME` and `TC_PASSWORD` or `TC_PASSWORD_FILE`. No request was sent |
| Live `unavailable` | The web tier can't be reached. Check `TC_URL` (it must end in `/tc`) and that Tomcat and the pool manager are running |
| Live `authentication_failed` | Wrong credentials, or the group/role isn't valid for the user |
| Live `service_exception` on one operation | That operation version may not exist on this release. Other results are kept, and the capability matrix shows the status |
| `permission_denied` | The account lacks access. The category stays partial and the gap is reported, not hidden |
