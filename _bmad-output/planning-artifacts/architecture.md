---
stepsCompleted:
  - step-01-init
  - step-02-context
  - step-03-starter
  - step-04-decisions
  - step-05-patterns
  - step-06-structure
  - step-07-validation
  - step-08-complete
inputDocuments:
  - _bmad-output/planning-artifacts/prd.md
  - _bmad-output/planning-artifacts/implementation-readiness-report-2026-05-12.md
  - _bmad-output/project-context.md
workflowType: 'architecture'
lastStep: 8
status: 'complete'
completedAt: '2026-05-12'
project_name: 'powerbi_migration_toolkit'
user_name: 'Indrap'
date: '2026-05-12'
---

# Architecture Decision Document

_This document builds collaboratively through step-by-step discovery. Sections are appended as we work through each architectural decision together._

## Project Context Analysis

### Requirements Overview

**Functional Requirements:** 39 FRs across 9 capability areas. The dominant concerns architecturally are: wave orchestration with checkpoint recovery (FR1–FR5), a unified pre-flight validation pipeline (FR6–FR11), dual-tenant auth abstraction (FR12–FR14), strict sequenced asset migration (FR15–FR20), gateway auto-remap with co-primary manual fallback (FR21–FR23), and operator-facing CLI with 6 distinct flags (FR26–FR28, FR37–FR39).

**Non-Functional Requirements:** 14 NFRs. The most architecturally significant: NFR14 (dry-run must exercise same code paths as live run), NFR11 (no partial workspace state on failure), NFR12 (resume idempotency), NFR5–NFR8 (secrets never logged, tokens never persisted).

**Scale & Complexity:**
- Primary domain: Python CLI tool / module package
- Complexity level: Medium
- Estimated architectural components: 8

### Technical Constraints & Dependencies

- Python 3.11, conda env `pbi-migration`
- All HTTP via `src/utils/retry.py` — never raw `requests`
- Auth via `src/auth.py` — `msal` must NOT be used for new code
- Config at `config/config.yaml` loaded at module level via `yaml.safe_load()`
- All scripts run as `python -m <module>` from project root
- Output files timestamped with `datetime.now().strftime("%Y%m%d_%H%M%S")`
- Existing `fase2_setup/` intentionally empty — do not add logic without runbook step
- Power BI REST API paginates at `$top=100` — loop required on all list endpoints
- `uat:` config section currently missing from `config.yaml` — must be added

### Cross-Cutting Concerns Identified

- **Dry-run gating:** Every mutating call must check `cfg["api"].get("dry_run", True)` — enforced by a single pattern, not scattered checks
- **Structured logging:** Logger initialized immediately after config in every script — consistent across all new code
- **Retry/rate-limit handling:** All API calls via `api_get`, `api_post`, `api_patch` with `cfg["api"]` controls
- **Checkpoint state:** Wave progress persisted to disk on any failure to enable `--resume-wave`
- **Secret safety:** Credentials must never appear in logs, console output, or output files

## Starter Template Evaluation

### Primary Technology Domain

Python CLI tool / module package — brownfield project. No new scaffolding required.

### Existing Project Structure (Authoritative Baseline)

```
config/           # Runtime config (yaml.safe_load)
src/
  auth.py         # Token acquisition — msal forbidden
  utils/
    logger.py     # Structured logging
    retry.py      # All HTTP call wrappers
fase1_discovery/  # Inventory & connection audit
fase2_setup/      # Intentionally empty — do not add without runbook step
fase3_migration/  # Migrate datasets, repoint connections, assign access
fase4_uat/        # UAT comparison
pipelines/
  run_wave.py     # Wave orchestrator (entry point)
mappings/         # CSV reference data
tests/
```

### Architectural Decisions Established by Existing Structure

**Language & Runtime:** Python 3.11, conda env `pbi-migration`

**Module Execution Pattern:** All scripts run as `python -m <module>` from project root — never as standalone scripts

**Layering Convention:** `pipelines/` orchestrates → `faseN_*/` implements phase logic → `src/` provides shared infrastructure

**Testing Infrastructure:** `tests/` present — pytest assumed. All new code must have unit tests.

**No Build Tooling Required:** Pure Python, no compilation step

## Core Architectural Decisions

### Decision Priority Analysis

**Critical Decisions (Block Implementation):**
- Auth abstraction design (SP support)
- CLI flag → config merge strategy
- Config schema validation
- Pre-flight validation pipeline design
- Checkpoint state persistence

**Deferred Decisions (Post-MVP):**
- Environment variable overrides layer (placeholder in merge order, not implemented MVP)
- Full audit trail via JSONL (revisit if compliance requirements emerge)

---

### Authentication & Security

**Decision: Auth Abstraction — Single-function branch in `src/auth.py`**

`src/auth.py` gets a single `get_token(cfg)` entry point that branches on `cfg["auth"]["method"]`. SP auth uses `requests` directly against `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token` (client credentials grant) — `msal` is never used. OAuth2 path remains as-is. All downstream scripts call `get_token(cfg)` only — no conditional imports.

- Rationale: One call site, same interface, no signature changes across fase modules
- Affects: `src/auth.py`, all fase scripts that acquire tokens

---

### Data Architecture

**Decision: Checkpoint State — JSON with Atomic Write**

Wave state is persisted to `output/wave_state_{timestamp}.json`. Writes use an atomic temp-file-then-rename pattern:

```python
import json, os, tempfile

def save_state(path: str, state: dict) -> None:
    dir_ = os.path.dirname(path)
    with tempfile.NamedTemporaryFile('w', dir=dir_, delete=False, suffix='.tmp') as f:
        json.dump(state, f, indent=2)
        tmp_path = f.name
    os.replace(tmp_path, path)  # atomic on all OS
```

`os.replace()` is atomic on all POSIX and Windows filesystems — crash-safety is equivalent to JSONL without replay complexity. JSONL revisited only if a full audit trail is required for compliance.

- Rationale: Stdlib only, crash-safe, simple to read/debug, no replay logic needed
- Affects: `pipelines/run_wave.py`, `--resume-wave` implementation

---

### API & Communication Patterns

**Decision: CLI Flags → Config Merge — Single `cfg` dict, explicit priority order**

`argparse` in `run_wave.py` builds an override dict merged onto YAML config before any downstream call. Merge priority is explicitly documented in code:

```python
# Priority order: CLI flags > env vars (future) > YAML defaults
cfg = load_yaml("config.yaml")
cfg = apply_defaults(cfg)          # safe fallbacks for optional keys
# cfg = apply_env_overrides(cfg)   # placeholder — not implemented MVP
cfg = apply_cli_overrides(cfg, args)  # CLI always wins — documented explicitly
```

`cfg` is the single source of truth. All downstream scripts read from `cfg` only — no kwargs added to function signatures.

Default values for optional keys prevent `KeyError` deep in fase modules:

```python
DEFAULTS = {
    "api.dry_run": True,           # safe default
    "api.skip_discovery": False,
    "auth.method": "service_principal",
}
```

- Rationale: No downstream signature changes, operator clarity via comments, fail-safe defaults
- Affects: `pipelines/run_wave.py`, all `faseN` entry points

---

### Infrastructure & Deployment

**Decision: Pre-Flight Validation Pipeline — Registered validator list with severity**

`fase1_discovery/` exposes `run_preflight(cfg, fail_fast=False) -> list[ValidationResult]`. A `VALIDATORS` list is the single registration point. `fail_fast` stops on the first `severity="error"` result only — warnings are always collected.

```python
def run_preflight(cfg, fail_fast=False) -> list[ValidationResult]:
    results = []
    for validator in VALIDATORS:
        result = validator(cfg)
        results.append(result)
        if fail_fast and not result.passed and result.severity == "error":
            break
    return results

def print_preflight_report(results: list[ValidationResult]) -> None:
    for r in results:
        status = "✅" if r.passed else "❌"
        print(f"{status} {r.name}: {r.message}")
    errors = [r for r in results if not r.passed and r.severity == "error"]
    if errors:
        print(f"\n{len(errors)} check(s) failed. Migration blocked.")
```

- Rationale: `--validate-only` maps cleanly to one function call; easy to add new validators; severity distinction prevents warnings blocking migration
- Affects: `fase1_discovery/`, `pipelines/run_wave.py`

**Decision: Config Schema Validation — `validate_config(cfg)` at wave start**

A `validate_config(cfg)` call raises `ConfigError` with actionable message on any missing required key. Combined with the pre-flight pipeline, the canonical execution order in `run_wave.py` is:

```python
def main(args):
    cfg = load_yaml("config.yaml")
    cfg = apply_defaults(cfg)
    cfg = apply_cli_overrides(cfg, args)

    validate_config(cfg)                    # fails fast on missing required keys

    if args.validate_only:
        results = run_preflight(cfg)
        print_preflight_report(results)
        return

    run_wave(cfg)
```

Required keys to validate: `source.tenant_id`, `target.tenant_id`, `auth.method`, `auth.client_id`, `auth.client_secret`, `uat.tolerance_pct`.

The `uat:` section must be added to `config/config.yaml` as part of implementation.

- Rationale: Catches misconfiguration at entry point, not buried in a fase module; consistent with existing `yaml.safe_load()` pattern
- Affects: `src/config.py` (new), `pipelines/run_wave.py`, `config/config.yaml`

---

### Decision Impact Analysis

**Implementation Sequence:**
1. `src/auth.py` — add `get_token(cfg)` with SP branch
2. `config/config.yaml` — add `uat:` section and `auth.method` key
3. `src/config.py` (new) — `load_yaml`, `apply_defaults`, `apply_cli_overrides`, `validate_config`
4. `pipelines/run_wave.py` — add `argparse`, wire canonical `main()` execution order
5. `fase1_discovery/` — implement `ValidationResult`, `VALIDATORS`, `run_preflight`, `print_preflight_report`
6. All downstream fase scripts — consume `cfg` passed from `run_wave`, no direct YAML loads

**Cross-Component Dependencies:**
- Config validation must run before pre-flight (validators assume required keys exist)
- CLI merge must run before config validation (flags may supply required values)
- Auth abstraction is independent but must be available before any fase module runs

## Implementation Patterns & Consistency Rules

### Critical Conflict Points Identified

7 areas where AI agents could make incompatible choices if not specified:

1. How error types are defined and raised
2. How API calls are structured (get vs post wrappers)
3. How output files are named and where they land
4. How dry-run gating is written at the call site
5. How logging is initialized and used within a module
6. How `cfg` is passed through call chains
7. How new validators are added to the pre-flight pipeline

---

### Naming Patterns

**Module & File Naming:**
- Phase modules use `snake_case` filenames matching their function: `inventory.py`, `migrate_datasets.py`
- New shared utilities go in `src/utils/` — never in `src/` root unless it's auth or config
- New helper added to a fase module stays in that fase's directory, not promoted unless used by 2+ fases

**Function Naming:**
- Phase entry points: `run_{phase}(cfg)` — e.g. `run_inventory(cfg)`, `run_migration(cfg)`
- API wrappers: `api_get(cfg, path)`, `api_post(cfg, path, payload)`, `api_patch(cfg, path, payload)`
- Validators: `check_{what}(cfg) -> ValidationResult` — e.g. `check_source_connectivity(cfg)`
- Output writers: `write_{what}_report(data, output_dir)` — e.g. `write_inventory_report(workspaces, output_dir)`

**Variable Naming:**
- Config dict is always `cfg` — never `config`, `conf`, `settings`
- Workspace identifiers: `workspace_id` (never `ws_id`, `wid`)
- Dataset identifiers: `dataset_id` (never `ds_id`, `did`)
- Gateway identifiers: `gateway_id`

---

### Structure Patterns

**Config Access Pattern:**
- Always access nested config with `.get()` and an explicit default — never bare dict access:
  ```python
  # CORRECT
  dry_run = cfg["api"].get("dry_run", True)

  # WRONG — raises KeyError if missing
  dry_run = cfg["api"]["dry_run"]
  ```

**`cfg` Pass-Through:**
- `cfg` is passed as the first argument to every phase function and validator
- Never re-load YAML inside a fase module — `cfg` from `run_wave.py` is the only source
- Never mutate `cfg` inside a fase module — treat it as read-only after `apply_cli_overrides`

**Output File Organization:**
```
output/
  wave_state_{YYYYMMDD_HHMMSS}.json     # checkpoint state
  inventory_{YYYYMMDD_HHMMSS}.csv       # fase1 output
  migration_log_{YYYYMMDD_HHMMSS}.csv   # fase3 output
  uat_report_{YYYYMMDD_HHMMSS}.csv      # fase4 output
  handoff_pack_{YYYYMMDD_HHMMSS}.zip    # final deliverable
```
Timestamp format: `datetime.now().strftime("%Y%m%d_%H%M%S")` — always this format, no variants.

---

### Format Patterns

**Error Handling:**

All custom exceptions inherit from a single base defined in `src/exceptions.py` (new):
```python
class MigrationError(Exception):
    """Base for all toolkit exceptions."""

class ConfigError(MigrationError):
    """Raised by validate_config() on missing/invalid keys."""

class AuthError(MigrationError):
    """Raised by get_token() on auth failure."""

class ApiError(MigrationError):
    """Raised by api_get/post/patch on non-retryable HTTP errors."""
```

- Never raise bare `Exception` or `ValueError` for migration-domain errors
- Fase modules raise `MigrationError` subclasses; `run_wave.py` catches them and writes to state

**API Response Pattern:**

All Power BI list responses are paginated — always loop:
```python
# CORRECT — handles pagination
def get_all_workspaces(cfg) -> list[dict]:
    results, url = [], f"{BASE_URL}/groups?$top=100"
    while url:
        r = api_get(cfg, url)
        results.extend(r.get("value", []))
        url = r.get("@odata.nextLink")
    return results
```

**Dry-Run Gating:**
```python
# CORRECT — single consistent pattern
if not cfg["api"].get("dry_run", True):
    api_post(cfg, url, payload)
    log.info("Created dataset %s", dataset_id)
else:
    log.info("[DRY-RUN] Would create dataset %s", dataset_id)
```

---

### Communication Patterns

**Logging:**
```python
# Every module initializes logger the same way — immediately after imports
import logging
log = logging.getLogger(__name__)

# Log levels:
# DEBUG    — per-item API call detail (workspace_id, dataset_id)
# INFO     — phase milestones, counts, dry-run notices
# WARNING  — recoverable issues (missing gateway mapping, skipped item)
# ERROR    — non-retryable failures (auth failure, API 4xx)
# CRITICAL — unrecoverable, about to abort wave
```

Credentials, tokens, and client secrets must **never** appear at any log level.

**Validator Registration:**
```python
# fase1_discovery/__init__.py — VALIDATORS is the single registration point
VALIDATORS = [
    check_source_connectivity,
    check_target_connectivity,
    check_gateway_mapping,
    check_license_capacity,
    check_my_workspace_exclusion,
    check_rls_roles,
]
```
New validators are added to `VALIDATORS` list here — never inserted inline in `run_wave.py`.

---

### Enforcement Guidelines

**All AI agents MUST:**
- Import `log = logging.getLogger(__name__)` at module top — never `print()` for operational output
- Gate every mutating API call with `if not cfg["api"].get("dry_run", True):`
- Use `api_get`/`api_post`/`api_patch` from `src/utils/retry.py` — never raw `requests`
- Paginate all list endpoints with `$top=100` + `@odata.nextLink` loop
- Raise `MigrationError` subclasses for domain errors — never bare `Exception`
- Write output files to `output/` with `datetime.now().strftime("%Y%m%d_%H%M%S")` timestamps
- Pass `cfg` as first argument — never re-load YAML, never mutate `cfg`

**Anti-Patterns to Avoid:**
```python
# ❌ Raw requests
r = requests.get(url, headers=headers)
# ✅ Use wrapper
r = api_get(cfg, url)

# ❌ Silent dry-run skip (no log)
if not cfg["api"]["dry_run"]:
    api_post(cfg, url, payload)
# ✅ Always log dry-run intent
if not cfg["api"].get("dry_run", True):
    api_post(cfg, url, payload)
    log.info("Migrated dataset %s", dataset_id)
else:
    log.info("[DRY-RUN] Would migrate dataset %s", dataset_id)

# ❌ Bare exception
raise Exception("Something went wrong")
# ✅ Domain exception
raise ApiError(f"POST /datasets failed: {response.status_code}")
```

## Project Structure & Boundaries

### Complete Project Directory Structure

```
powerbi_migration_toolkit/
├── config/
│   └── config.yaml                    # MODIFIED — add uat:, auth.method, defaults
├── mappings/
│   ├── connection_mapping.csv         # existing
│   ├── gateway_mapping.csv            # NEW — gateway name → target gateway id
│   ├── user_access_matrix.csv         # existing
│   └── workspace_mapping.csv          # existing
├── output/                            # NEW directory (gitignored)
│   ├── wave_state_{ts}.json           # checkpoint state (atomic write)
│   ├── inventory_{ts}.csv             # fase1 output
│   ├── migration_log_{ts}.csv         # fase3 output
│   ├── uat_report_{ts}.csv            # fase4 output
│   └── handoff_pack_{ts}.zip          # final deliverable
├── src/
│   ├── __init__.py
│   ├── auth.py                        # MODIFIED — add get_token(cfg), SP branch
│   ├── config.py                      # NEW — load_yaml, apply_defaults, apply_cli_overrides, validate_config
│   ├── exceptions.py                  # NEW — MigrationError, ConfigError, AuthError, ApiError
│   └── utils/
│       ├── __init__.py
│       ├── logger.py                  # existing
│       └── retry.py                   # existing — api_get, api_post, api_patch
├── fase1_discovery/
│   ├── __init__.py                    # MODIFIED — export VALIDATORS, run_preflight, print_preflight_report
│   ├── inventory.py                   # existing — MODIFIED to use get_token(cfg)
│   ├── connection_audit.py            # existing — MODIFIED to use get_token(cfg)
│   ├── dependency_map.py              # existing
│   └── validators/
│       ├── __init__.py                # NEW — imports all check_* functions into VALIDATORS list
│       ├── check_source.py            # NEW — check_source_connectivity(cfg)
│       ├── check_target.py            # NEW — check_target_connectivity(cfg)
│       ├── check_gateway.py           # NEW — check_gateway_mapping(cfg)
│       ├── check_license.py           # NEW — check_license_capacity(cfg)
│       ├── check_my_workspace.py      # NEW — check_my_workspace_exclusion(cfg)
│       └── check_rls.py              # NEW — check_rls_roles(cfg)
├── fase2_setup/
│   └── __init__.py                    # intentionally empty — do not add without runbook step
├── fase3_migration/
│   ├── __init__.py
│   ├── migrate_datasets.py            # existing — MODIFIED dry-run gating + get_token(cfg)
│   ├── repoint_connections.py         # existing — MODIFIED dry-run gating + get_token(cfg)
│   └── assign_access.py              # existing — MODIFIED dry-run gating + get_token(cfg)
├── fase4_uat/
│   ├── __init__.py
│   └── uat_compare.py                 # existing — MODIFIED to use cfg["uat"] section
├── pipelines/
│   ├── __init__.py
│   └── run_wave.py                    # MODIFIED — argparse, canonical main(), state management
├── tests/
│   ├── __init__.py
│   ├── test_auth.py                   # NEW — SP and OAuth2 branches
│   ├── test_config.py                 # NEW — validate_config, apply_defaults, cli overrides
│   ├── test_exceptions.py             # NEW — exception hierarchy
│   ├── fase1_discovery/
│   │   ├── test_validators.py         # NEW — each check_* function
│   │   ├── test_inventory.py          # NEW
│   │   └── test_connection_audit.py   # NEW
│   ├── fase3_migration/
│   │   ├── test_migrate_datasets.py   # NEW — dry-run and live paths
│   │   ├── test_repoint_connections.py
│   │   └── test_assign_access.py
│   ├── fase4_uat/
│   │   └── test_uat_compare.py        # NEW
│   └── pipelines/
│       └── test_run_wave.py           # NEW — CLI arg parsing, merge order, state save/load
├── docs/                              # existing
├── environment.yml                    # existing
└── README.md                          # existing
```

### Architectural Boundaries

**Boundary 1 — Entry Point / Orchestration:**
`pipelines/run_wave.py` is the only entry point. It owns: argument parsing, config loading + merging, config validation, pre-flight invocation, wave state lifecycle, and top-level error handling. Nothing else calls fase modules directly.

**Boundary 2 — Shared Infrastructure (`src/`):**
`src/` provides auth, config, exceptions, and HTTP wrappers. No fase module imports from another fase module. All cross-fase sharing goes through `src/`.

**Boundary 3 — Phase Modules (`faseN_*/`):**
Each fase module is self-contained. It receives `cfg` and returns results/raises `MigrationError`. It does not know about other fase modules or the wave state file.

**Boundary 4 — External API Surface:**
All Power BI REST API calls exit through `src/utils/retry.py` wrappers only. The two tenant surfaces (source/target) are distinguished by `cfg["source"]` vs `cfg["target"]` — each set has its own token from `get_token(cfg, tenant="source"|"target")`.

**Boundary 5 — Output:**
All writes to `output/` go through named writer functions (`write_inventory_report`, `write_migration_log`, etc.) — fase modules never open file handles directly.

### Requirements to Structure Mapping

| FR Category | Primary Location |
|---|---|
| Wave Orchestration (FR1–FR5) | `pipelines/run_wave.py` + `output/wave_state_{ts}.json` |
| Pre-Flight Validation (FR6–FR11) | `fase1_discovery/validators/` + `fase1_discovery/__init__.py` |
| Auth & Security (FR12–FR14) | `src/auth.py`, `src/config.py` |
| Asset Migration (FR15–FR20) | `fase3_migration/migrate_datasets.py`, `repoint_connections.py` |
| Gateway Management (FR21–FR23) | `fase3_migration/repoint_connections.py` + `mappings/gateway_mapping.csv` |
| RLS & Access (FR24–FR25) | `fase3_migration/assign_access.py` |
| Dry-Run & Execution Control (FR26–FR28) | `src/config.py` (apply_defaults) + `pipelines/run_wave.py` (argparse) |
| UAT & Verification (FR29–FR33) | `fase4_uat/uat_compare.py` + `config.yaml` (`uat:` section) |
| Audit & Output (FR34–FR36) | Writer functions in each fase module → `output/` |
| Handoff & Operator (FR37–FR39) | `pipelines/run_wave.py` (CLI flags) + `output/handoff_pack_{ts}.zip` |

**Cross-Cutting Concerns:**

| Concern | Location |
|---|---|
| Dry-run gating | Enforced at every mutating call in `fase3_*/`, `fase4_*/` |
| Logging | `log = logging.getLogger(__name__)` in every module |
| Error hierarchy | `src/exceptions.py` — imported everywhere |
| Pagination | Inside each `get_all_*` function in the relevant fase module |
| Checkpoint state | `save_state()` / `load_state()` in `pipelines/run_wave.py` |

### Integration Points

**Internal Data Flow:**
```
run_wave.py
  └─► load_yaml + apply_defaults + apply_cli_overrides → cfg
  └─► validate_config(cfg)
  └─► [optional] run_preflight(cfg) → print_preflight_report
  └─► fase1_discovery: run_inventory(cfg) → workspaces[], connections[]
  └─► save_state(state_path, state)
  └─► fase3_migration: run_migration(cfg, workspaces) → migration_log[]
  └─► save_state(state_path, state)
  └─► fase4_uat: run_uat(cfg, workspaces) → uat_results[]
  └─► write_handoff_pack(output_dir)
```

**External Integrations:**
- Power BI REST API (source tenant): auth via SP client credentials, base URL `https://api.powerbi.com/v1.0/myorg`
- Power BI REST API (target tenant): same pattern, different tenant credentials
- Azure AD token endpoint: `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token`
- Local filesystem: `mappings/` (read), `output/` (write), `config/` (read)

## Architecture Validation Results

### Coherence Validation ✅

All 5 architectural decisions are compatible and internally consistent. Patterns support all decisions without contradiction. Project structure enables all chosen patterns with clear, non-overlapping boundaries.

### Requirements Coverage Validation ✅

All 39 FRs architecturally supported across the 10 FR categories. All 14 NFRs addressed. PRD gap (`--skip-completed` Journey 3) resolved — maps to `--resume-wave` semantics.

### Implementation Readiness Validation ✅

All critical decisions documented with implementation-ready code patterns. Project structure is fully specified including NEW vs MODIFIED annotations. All 7 conflict points addressed with concrete examples and anti-patterns.

### Gap Analysis Results

**🟡 Minor Gap 1:** My Workspace detection internals not specified — implementation story must use `GET /groups?$filter=type eq 'PersonalGroup'` in Fase 1 inventory scan.

**🟡 Minor Gap 2:** `get_token()` tenant parameter signature ambiguous — implementation story must decide between `get_token(cfg, tenant_key="source")` passing config slice vs explicit credentials parameters.

**ℹ️ Note:** Add `output/` to `.gitignore` as first implementation task.

### Architecture Completeness Checklist

**Requirements Analysis**
- [x] Project context thoroughly analyzed
- [x] Scale and complexity assessed (Medium, 8 components)
- [x] Technical constraints identified (12 rules from project-context.md)
- [x] Cross-cutting concerns mapped (5 concerns, all assigned locations)

**Architectural Decisions**
- [x] Critical decisions documented with implementation-ready patterns
- [x] Technology stack fully specified (Python 3.11, stdlib only, no new deps)
- [x] Integration patterns defined (dual-tenant API, atomic state, argparse merge)
- [x] Performance considerations addressed (pagination, retry, rate limits via existing retry.py)

**Implementation Patterns**
- [x] Naming conventions established (`run_*`, `check_*`, `write_*`, `api_*`)
- [x] Structure patterns defined (`cfg` pass-through, output writers, no cross-fase imports)
- [x] Communication patterns specified (logging levels, VALIDATORS registration)
- [x] Process patterns documented (dry-run gating, error hierarchy, checkpoint state)

**Project Structure**
- [x] Complete directory structure defined (all files, NEW/MODIFIED annotated)
- [x] Component boundaries established (5 named boundaries)
- [x] Integration points mapped (internal data flow + external integrations)
- [x] Requirements to structure mapping complete (all 10 FR categories mapped)

### Architecture Readiness Assessment

**Overall Status:** READY FOR IMPLEMENTATION

**Confidence Level:** High — all 16 checklist items confirmed, 0 critical gaps, 2 minor gaps deferred to implementation stories

**Key Strengths:**
- Zero new external dependencies — stdlib only additions
- Dry-run safety is the default (True), preventing accidental live runs
- Atomic state write makes `--resume-wave` crash-safe at no complexity cost
- Pre-flight pipeline is extensible by adding to `VALIDATORS` list — no core changes

**Areas for Future Enhancement:**
- Environment variable override layer (placeholder in merge order, not implemented MVP)
- JSONL audit trail if compliance audit requirements emerge
- Parallel workspace processing (Post-MVP per PRD scoping decision)

### Implementation Handoff

**AI Agent Guidelines:**
- Follow all architectural decisions exactly as documented
- Enforce all patterns in the Implementation Patterns & Consistency Rules section
- Respect the 5 architectural boundaries — especially no cross-fase imports
- Refer to this document for all architectural questions before deviating

**First Implementation Steps (in order):**
1. Add `output/` to `.gitignore`
2. Create `src/exceptions.py` — MigrationError hierarchy
3. Create `src/config.py` — load_yaml, apply_defaults, apply_cli_overrides, validate_config
4. Modify `src/auth.py` — add `get_token(cfg)` with SP branch (resolve tenant parameter in story)
5. Modify `config/config.yaml` — add `uat:` section, `auth.method` key
6. Modify `pipelines/run_wave.py` — argparse + canonical main() execution order
7. Create `fase1_discovery/validators/` package — all 6 check_* functions
