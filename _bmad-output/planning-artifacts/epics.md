---
stepsCompleted:
  - step-01-validate-prerequisites
  - step-02-design-epics
  - step-03-create-stories
  - step-04-final-validation
status: complete
completedAt: '2026-05-12'
inputDocuments:
  - _bmad-output/planning-artifacts/prd.md
  - _bmad-output/planning-artifacts/architecture.md
  - _bmad-output/planning-artifacts/implementation-readiness-report-2026-05-12.md
  - _bmad-output/project-context.md
---

# powerbi_migration_toolkit - Epic Breakdown

## Overview

This document provides the complete epic and story breakdown for powerbi_migration_toolkit, decomposing the requirements from the PRD and Architecture into implementable stories.

## Requirements Inventory

### Functional Requirements

FR1: Operator can execute a migration wave targeting all workspaces in the source tenant
FR2: Operator can execute a migration wave targeting a partial subset of workspaces — scope defined per-wave in config with no code changes required
FR3: Operator can resume a partially completed wave from the last successful checkpoint, skipping already-migrated workspaces
FR4: The system enforces migration sequence: datasets must complete and refresh before reports migrate; reports before dashboards; dashboards before connection re-pointing; connections before access assignment — deviation is not possible
FR5: Operator can skip Fase 1 discovery when prior inventory output already exists
FR6: Operator can run pre-flight checks in isolation without starting any migration (`--validate-only`)
FR7: The system detects and halts on `FILL_*` sentinel values in any mapping CSV before any API call is made
FR8: The system detects and halts when `workspace_ids` for a wave are empty
FR9: The system detects and halts when required config sections (`project`, `api`, `source`, `target`, `waves`, `uat`) are missing or malformed
FR10: The system detects unlicensed users in the target tenant and halts migration of reports for those users before they are migrated
FR11: The system detects reports in individual users' My Workspace and excludes them from automated migration, surfacing a manual handling checklist
FR12: Operator can authenticate to source and target tenants via Service Principal (Azure AD app registration) — non-interactive, no human login required
FR13: Operator can authenticate via OAuth2 user credentials as a development/backup fallback
FR14: Source and target tenant authentication are always independent — credentials are never shared or confused between tenants
FR15: The system migrates datasets from source to target tenant via API
FR16: The system migrates reports from source to target tenant via API
FR17: The system migrates dashboards from source to target tenant via API
FR18: The system migrates workspace access assignments (user roles and permissions) from source to target
FR19: The system re-points dataset connections to target-tenant data sources after migration
FR20: Operator can trigger a local PBIX file download as an explicit opt-in backup path before API-based migration
FR21: The system attempts automatic re-mapping of source gateway connections to target tenant gateways using gateway name matching
FR22: When auto-remap fails (gateway not found in target), the system surfaces a structured manual re-map guide as a co-primary workflow — the wave is not silently blocked or corrupted
FR23: The system halts dataset refresh attempts until all gateway connections for that workspace are confirmed re-mapped
FR24: The system audits all RLS DAX expressions and flags any that reference specific user email addresses before cutover
FR25: The system generates a remediation recommendation for email-based RLS rules (replace with AD group membership checks)
FR26: Operator can simulate a full wave without any mutating API calls (`--dry-run`), overriding the config file setting
FR27: Operator can execute a live migration with explicit opt-in (`--live`), overriding `dry_run: true` in config — `--dry-run` and `--live` are mutually exclusive
FR28: The system defaults to dry-run when no explicit execution flag is provided
FR29: Operator can compare source and target tenant asset states after migration
FR30: The system flags data discrepancies between source and target reports/datasets with a root-cause diagnostic: last refresh timestamp, connection environment (dev/staging/prod), and RLS email rule hits
FR31: UAT numeric comparison uses a configurable tolerance threshold; default is exact match
FR32: The system does not auto-pass on approximate matches — exact match or explicit tolerance override is required
FR33: The system generates a timestamped audit log of every API call, response code, and result for every wave run
FR34: The system generates timestamped Excel output for: inventory, dependency map, UAT comparison results
FR35: The system generates a manual checklist for My Workspace reports that cannot be auto-migrated
FR36: The system persists checkpoint state to disk on mid-wave failure, enabling `--resume-wave` without re-fetching already-processed data
FR37: A new operator can confirm their entire config is valid before starting any migration using `--validate-only`, with a structured pass/fail report
FR38: Every pre-flight failure produces an actionable error message identifying exactly what to fix and what to do next — no generic errors
FR39: The system produces structured exit codes: `0` = success, `1` = pre-flight failure, `2` = mid-wave failure with checkpoint saved

### NonFunctional Requirements

NFR1: The toolkit must process API pagination loops without timeout — each paginated request completes within the `timeout` value in `cfg["api"]` (default recommended: 30s)
NFR2: A dry-run of a 300-workspace wave completes within 30 minutes (no mutating calls — inventory + plan generation only)
NFR3: Rate-limit backoff must not cause a wave to stall indefinitely — maximum total pause per throttle event is bounded by `backoff` × `retry_max` as configured in `cfg["api"]`
NFR4: Audit log writes must not block migration progress — logging is non-blocking
NFR5: Service Principal credentials (`client_id`, `client_secret`, `tenant_id`) must never be logged, printed to console, or written to any output file
NFR6: Secrets starting with `YOUR_` in `config/config.yaml` must resolve from environment variables (`PBI_SOURCE_SECRET` / `PBI_TARGET_SECRET`) — raw secrets must not be committed to source control
NFR7: All API communication with Power BI endpoints uses HTTPS — no plain HTTP
NFR8: Access tokens are cached in memory only for the duration of the process — never persisted to disk
NFR9: The toolkit performs identically (same operator effort, same code path) whether a wave contains 1 workspace or 1,000 — scale is absorbed by the orchestrator loop, not the operator
NFR10: Checkpoint state storage must not grow unboundedly — only the most recent wave run's checkpoint is retained per wave name
NFR11: A mid-wave failure must not leave any workspace in an inconsistent partial state — either a workspace completes fully or it is recorded as failed in the checkpoint and excluded from the completed count
NFR12: `--resume-wave` must produce the same final state as a clean full wave run — idempotent for completed workspaces
NFR13: Pre-flight validation must catch all known blocking conditions before any mutating API call is made — zero tolerance for discovering blocking issues mid-wave
NFR14: Dry-run mode must exercise the same code paths as a live run (except the final mutating call) — a passing dry-run is a meaningful signal of live run success

### Additional Requirements

From Architecture document:

- Add `output/` to `.gitignore` — runtime artifacts must not be committed
- Create `src/exceptions.py` — MigrationError, ConfigError, AuthError, ApiError hierarchy; all domain errors use this, never bare Exception
- Create `src/config.py` — load_yaml, apply_defaults, apply_cli_overrides, validate_config; this is the canonical config pipeline
- Modify `src/auth.py` — add `get_token(cfg)` entry point with SP branch using requests (client credentials grant); msal must NOT be used
- Modify `config/config.yaml` — add `uat:` section, `auth.method` key, and safe defaults for optional keys
- Modify `pipelines/run_wave.py` — add argparse with 6 flags (`--wave`, `--dry-run`, `--live`, `--skip-discovery`, `--resume-wave`, `--validate-only`); canonical main() execution order
- Create `fase1_discovery/validators/` package — 6 check_* functions: check_source_connectivity, check_target_connectivity, check_gateway_mapping, check_license_capacity, check_my_workspace_exclusion, check_rls_roles
- Add `mappings/gateway_mapping.csv` — source gateway name → target gateway id lookup
- All list endpoints paginate with `$top=100` + `@odata.nextLink` loop — no single-page fetches
- Config merge priority: CLI flags > env vars (future, placeholder only) > YAML defaults
- My Workspace detection: `GET /groups?$filter=type eq 'PersonalGroup'` during Fase 1 inventory scan
- `get_token()` tenant parameter: use `get_token(cfg, tenant_key="source"|"target")` to pass correct credential slice
- Wave state JSON path: `output/wave_state_{YYYYMMDD_HHMMSS}.json`; atomic write via `tempfile + os.replace()`
- All output files timestamped: `datetime.now().strftime("%Y%m%d_%H%M%S")`
- No cross-fase imports — all sharing goes through `src/`

### UX Design Requirements

N/A — CLI tool, no UI.

### FR Coverage Map

| FR | Epic | Summary |
|---|---|---|
| FR1 | Epic 3 | Wave targeting all workspaces |
| FR2 | Epic 3 | Wave targeting partial subset |
| FR3 | Epic 3 | Resume from checkpoint |
| FR4 | Epic 3 | Enforced migration sequence |
| FR5 | Epic 2 | Skip Fase 1 with `--skip-discovery` |
| FR6 | Epic 2 | `--validate-only` flag |
| FR7 | Epic 2 | FILL_* sentinel detection |
| FR8 | Epic 2 | Empty workspace_ids detection |
| FR9 | Epic 1 | Required config sections validation |
| FR10 | Epic 2 | Unlicensed user detection |
| FR11 | Epic 2 | My Workspace exclusion + checklist |
| FR12 | Epic 1 | Service Principal auth |
| FR13 | Epic 1 | OAuth2 fallback auth |
| FR14 | Epic 1 | Independent source/target auth |
| FR15 | Epic 3 | Dataset migration |
| FR16 | Epic 3 | Report migration |
| FR17 | Epic 3 | Dashboard migration |
| FR18 | Epic 5 | Access assignment migration |
| FR19 | Epic 4 | Connection repointing |
| FR20 | Epic 3 | PBIX backup opt-in |
| FR21 | Epic 4 | Gateway auto-remap |
| FR22 | Epic 4 | Manual re-map guide on failure |
| FR23 | Epic 4 | Refresh gated on gateway confirmation |
| FR24 | Epic 5 | RLS email-based rule audit |
| FR25 | Epic 5 | RLS remediation recommendations |
| FR26 | Epic 1 | `--dry-run` flag |
| FR27 | Epic 1 | `--live` flag |
| FR28 | Epic 1 | Default to dry-run |
| FR29 | Epic 6 | Source/target state comparison |
| FR30 | Epic 6 | Discrepancy root-cause diagnostics |
| FR31 | Epic 6 | Configurable UAT tolerance |
| FR32 | Epic 6 | No auto-pass on approximate match |
| FR33 | Epic 6 | Timestamped audit log |
| FR34 | Epic 6 | Timestamped Excel output |
| FR35 | Epic 6 | My Workspace manual checklist |
| FR36 | Epic 3 | Checkpoint state persistence |
| FR37 | Epic 2 | `--validate-only` structured report |
| FR38 | Epic 2 | Actionable pre-flight error messages |
| FR39 | Epic 1 | Structured exit codes |

## Epic List

### Epic 1: Safe Project Foundation & CLI Entry Point
Operators can run `python -m pipelines.run_wave --help` and get a working CLI. Config is loaded, validated, and auth works with Service Principal. Any misconfiguration produces an actionable `ConfigError`. Exit codes are structured.
**FRs covered:** FR9, FR12, FR13, FR14, FR26, FR27, FR28, FR39

### Epic 2: Fase 1 — Discovery, Inventory & Pre-Flight Validation
Operators can audit the source tenant and run `--validate-only` to get a structured pass/fail report before touching live data. All 6 pre-flight checks run with actionable error messages.
**FRs covered:** FR5, FR6, FR7, FR8, FR10, FR11, FR37, FR38

### Epic 3: Core Wave Orchestration & Asset Migration
Operators can run a wave that migrates datasets, reports, and dashboards with enforced sequence. Dry-run is default. Checkpoint state enables `--resume-wave`.
**FRs covered:** FR1, FR2, FR3, FR4, FR15, FR16, FR17, FR20, FR36

### Epic 4: Connection Repointing & Gateway Management
Operators can re-point dataset connections to target data sources and remap gateway connections by name. When auto-remap fails, a structured manual re-map guide is produced. No refresh runs until gateway is confirmed.
**FRs covered:** FR19, FR21, FR22, FR23

### Epic 5: Access Assignment & RLS Integrity
Operators can migrate workspace user roles/permissions to the target tenant. RLS DAX expressions are audited for email-based rules with remediation recommendations.
**FRs covered:** FR18, FR24, FR25

### Epic 6: UAT Verification, Audit Logging & Handoff Pack
Operators can compare source and target asset states post-migration with configurable tolerance and root-cause diagnostics. The system produces audit logs, Excel outputs, My Workspace checklist, and a handoff pack.
**FRs covered:** FR29, FR30, FR31, FR32, FR33, FR34, FR35

---

## Epic 1: Safe Project Foundation & CLI Entry Point

Operators can run `python -m pipelines.run_wave --help` and get a working CLI. Config is loaded, validated, and auth works with Service Principal. Any misconfiguration produces an actionable `ConfigError`. Exit codes are structured.

### Story 1.1: Exception Hierarchy & Output Directory Bootstrap

As an operator,
I want the toolkit to raise typed, descriptive exceptions for all domain errors (config, auth, API),
So that failures are immediately actionable and never appear as bare Python tracebacks.

**Acceptance Criteria:**

**Given** the toolkit codebase
**When** `src/exceptions.py` is created
**Then** it defines `MigrationError`, `ConfigError`, `AuthError`, `ApiError` — all inheriting from `MigrationError`
**And** `output/` directory is added to `.gitignore`
**And** all four exception types can be imported from `src.exceptions`
**And** existing modules have no reference to bare `Exception` or `ValueError` for domain errors

### Story 1.2: Config Pipeline — Load, Defaults, Validate

**Depends on:** Story 1.1 (`ConfigError` from `src.exceptions` must exist before this story is implemented)

As an operator,
I want the toolkit to load `config/config.yaml`, apply safe defaults for optional keys, and validate all required sections at startup,
So that misconfiguration raises a clear `ConfigError` at the entry point — not a `KeyError` buried in a fase module.

**Acceptance Criteria:**

**Given** `src/config.py` is created with `load_yaml`, `apply_defaults`, `validate_config`
**When** `config.yaml` is missing a required section (e.g. `source.tenant_id`)
**Then** `validate_config(cfg)` raises `ConfigError` with a message identifying the exact missing key and what to do
**And** `apply_defaults(cfg)` sets `api.dry_run=True`, `api.skip_discovery=False`, `auth.method="service_principal"` when those keys are absent
**And** `config.yaml` is updated to include `uat:` section, `auth.method` key, and documented defaults
**And** `validate_config` checks for all required keys: `source.tenant_id`, `target.tenant_id`, `auth.method`, `auth.client_id`, `auth.client_secret`, `uat.tolerance_pct`
**And** unit tests in `tests/test_config.py` cover: valid config, each missing required key, defaults applied correctly

### Story 1.3: Service Principal Auth with Independent Tenant Tokens

**Depends on:** Story 1.1 (`AuthError` from `src.exceptions` must exist before this story is implemented)

As an operator,
I want to authenticate to source and target tenants via Service Principal without any interactive login,
So that the toolkit can run non-interactively in automated environments.

**Acceptance Criteria:**

**Given** `src/auth.py` is modified to add `get_token(cfg, tenant_key="source"|"target")`
**When** `cfg["auth"]["method"] == "service_principal"`
**Then** `get_token` sends a POST to `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token` using `client_credentials` grant with `requests` directly (msal never imported)
**And** source and target credentials are always read from `cfg[tenant_key]` — never crossed
**And** tokens are returned as plain strings and held in memory only — never written to disk or logged
**And** `client_secret` never appears in any log output at any level
**And** when `cfg["auth"]["method"] == "oauth2"`, the existing OAuth2 path is used unchanged
**And** `AuthError` is raised with a clear message on HTTP 4xx/5xx from the token endpoint
**And** secrets starting with `YOUR_` in config resolve from `PBI_SOURCE_SECRET` / `PBI_TARGET_SECRET` env vars
**And** unit tests in `tests/test_auth.py` cover SP branch, OAuth2 branch, missing env var, token endpoint failure

### Story 1.4: CLI Entry Point with Argparse and Canonical main()

**Depends on:** Stories 1.2 and 1.3. Safe execution order: 1.1 → 1.2 & 1.3 (parallel) → 1.4

As an operator,
I want to run `python -m pipelines.run_wave --wave wave1 --dry-run` and get a functioning CLI with `--help` output,
So that all execution options are discoverable and the config merge order is explicit and documented.

**Acceptance Criteria:**

**Given** `pipelines/run_wave.py` is modified to add `argparse` and a `main(args)` function
**When** operator runs `python -m pipelines.run_wave --help`
**Then** all 6 flags are listed: `--wave`, `--dry-run`, `--live`, `--skip-discovery`, `--resume-wave`, `--validate-only`
**And** `--dry-run` and `--live` are mutually exclusive (argparse `mutually_exclusive_group`)
**And** omitting both `--dry-run` and `--live` defaults to dry-run (FR28)
**And** CLI merge order is: `load_yaml` → `apply_defaults` → `apply_cli_overrides` — with comment in code stating "CLI flags always win"
**And** `validate_config(cfg)` is called after merge, before any other logic
**And** `--validate-only` calls `run_preflight(cfg)` + `print_preflight_report(results)` and exits with code `1` if any error-severity check fails, `0` otherwise
**And** exit codes are: `0` = success, `1` = pre-flight failure, `2` = mid-wave failure with checkpoint saved
**And** unit tests in `tests/pipelines/test_run_wave.py` cover: arg parsing, merge order, mutual exclusion, exit codes

---

## Epic 2: Fase 1 — Discovery, Inventory & Pre-Flight Validation

Operators can audit the source tenant and run `--validate-only` to get a structured pass/fail report before touching live data. All pre-flight checks run with actionable error messages.

### Story 2.1: Tenant Inventory — Workspaces, Reports, Datasets, Connections

**Depends on:** Epic 1 complete (SP auth + config pipeline)

As an operator,
I want to run Fase 1 inventory to get a complete picture of all workspaces, reports, datasets, and connections in the source tenant,
So that I can populate `workspace_ids` in config and validate the mapping CSVs before any migration.

**Acceptance Criteria:**

**Given** valid SP credentials in `cfg` and source tenant is reachable
**When** `run_inventory(cfg)` is called
**Then** all workspaces are fetched with `$top=100` + `@odata.nextLink` pagination loop — no single-page truncation
**And** for each workspace: reports, datasets, and datasource connections are fetched
**And** My Workspace entries are detected via `GET /groups?$filter=type eq 'PersonalGroup'` and flagged separately — not included in migratable workspace list
**And** output is written to `output/inventory_{YYYYMMDD_HHMMSS}.csv` via `write_inventory_report()`
**And** `log.info` is emitted for each workspace processed (workspace_id, name, item counts)

**Given** a single workspace returns HTTP 403 or times out during inventory
**When** `run_inventory(cfg)` processes that workspace
**Then** that workspace is skipped with `log.warning("workspace {workspace_id} skipped: {error}")` — the inventory run does NOT abort
**And** skipped workspaces are recorded in the output CSV with status `FETCH_FAILED`
**And** the final log line reports total workspaces fetched vs skipped

**Given** `cfg["api"].get("skip_discovery", False)` is True
**When** `main()` in `run_wave.py` checks the flag
**Then** Fase 1 inventory is skipped entirely and the prior inventory output file is used
**And** `log.info("[SKIP-DISCOVERY] Using existing inventory — Fase 1 skipped")` is emitted

**And** unit tests in `tests/fase1_discovery/test_inventory.py` cover: pagination, My Workspace detection, 403 skip behaviour, output file written, skip_discovery flag

### Story 2.2: Connection Audit & Dependency Map

**Depends on:** Story 2.1 (reads workspace and connection data produced by `run_inventory(cfg)` — requires inventory output to exist before this story is implemented)

As an operator,
I want a connection audit that maps every dataset connection to its gateway and data source,
So that I can validate `connection_mapping.csv` and `gateway_mapping.csv` are complete before running a wave.

**Acceptance Criteria:**

**Given** `run_inventory(cfg)` has been executed and inventory output exists
**When** `run_connection_audit(cfg)` is called
**Then** all dataset datasource connections are enumerated including `gateway_id`, `gateway_name`, `connection_string`
**And** `dependency_map.py` produces a dependency graph: workspace → datasets → connections → gateways
**And** output is written to `output/dependency_map_{YYYYMMDD_HHMMSS}.csv`
**And** any connection whose `gateway_name` has no match in `mappings/gateway_mapping.csv` is flagged as `UNMAPPED`
**And** if inventory output does not exist, `run_connection_audit` raises `ConfigError("Inventory output not found. Run Fase 1 inventory first.")`
**And** unit tests in `tests/fase1_discovery/test_connection_audit.py` cover: gateway match, unmapped flag, output written, missing inventory raises clear error

### Story 2.3: Pre-Flight Validation Pipeline — VALIDATORS Registry

**Depends on:** Stories 2.1 and 2.2 (several validators require inventory/audit data). Safe execution order: 2.1 → 2.2 & 2.3 (parallel) → 2.4

As an operator,
I want a single `run_preflight(cfg)` call that runs all registered checks and reports results with severity,
So that every blocking condition is caught before any mutating API call is made.

**Acceptance Criteria:**

**Given** `fase1_discovery/validators/` package is created with 7 `check_*` functions
**When** `run_preflight(cfg)` is called
**Then** it iterates `VALIDATORS` list in registration order: `check_wave_config`, `check_source_connectivity`, `check_target_connectivity`, `check_gateway_mapping`, `check_license_capacity`, `check_my_workspace_exclusion`, `check_rls_roles`
**And** each validator returns `ValidationResult(name, passed, message, severity)` — severity is `"error"` or `"warning"`
**And** `fail_fast=True` stops iteration on first `severity="error"` failure — warnings never stop iteration
**And** `print_preflight_report(results)` prints `✅`/`❌` per check, and a final count of failed error-severity checks
**And** `run_wave.py --validate-only` uses this pipeline and exits `0` (all pass) or `1` (any error)

**Note:** `check_rls_roles` is registered as a stub that always returns `passed=True, severity="warning", message="RLS audit deferred — run Epic 5 for full RLS analysis"`. Full implementation is delivered in Epic 5. The stub ensures the pipeline runs end-to-end without omitting the slot.

**And** unit tests cover: full pipeline run, fail_fast stops on first error, warnings don't stop iteration, stub `check_rls_roles` returns expected result

### Story 2.4: Pre-Flight Check Implementations — Wave Config, Connectivity, Sentinel, License, My Workspace

**Depends on:** Story 2.3 (VALIDATORS registry must exist before checks are wired in)

As an operator,
I want each pre-flight check to produce an actionable error message that tells me exactly what to fix,
So that I never discover a blocking condition mid-wave after mutating API calls have already started.

**Acceptance Criteria:**

**Given** `check_wave_config(cfg)` runs
**When** `cfg["waves"][wave_name]["workspace_ids"]` is empty or the wave name is not found in config
**Then** `passed=False, severity="error"` with message: `"workspace_ids for wave '{wave_name}' is empty. Run Fase 1 inventory and populate this field."`
**And** this check is the first in `VALIDATORS` so it halts before any connectivity or API call is attempted

**Given** `check_source_connectivity(cfg)` runs
**When** `GET /groups?$top=1` on source tenant returns HTTP 200
**Then** `passed=True`
**When** it returns any non-200 response or times out
**Then** `passed=False, severity="error"` with message: `"Source tenant unreachable: {status_code}. Verify source.tenant_id and SP credentials."`

**Given** `check_target_connectivity(cfg)` runs
**When** `GET /groups?$top=1` on target tenant returns HTTP 200
**Then** `passed=True`, else `passed=False, severity="error"` with equivalent message for target

**Given** `check_gateway_mapping(cfg)` runs
**When** any dataset connection from the audit has no match in `mappings/gateway_mapping.csv`
**Then** `passed=False, severity="error"` listing the unmapped gateway name and: `"Add a row to mappings/gateway_mapping.csv: {source_gateway_name} → {target_gateway_id}"`
**When** any mapping CSV row contains a `FILL_*` sentinel value
**Then** `passed=False, severity="error"` with the exact file, column, and row containing the sentinel

**Given** `check_license_capacity(cfg)` runs
**When** any user in `user_access_matrix.csv` has no Power BI Pro or Premium license in the target tenant
**Then** `passed=False, severity="error"` with the user's UPN and: `"Assign a Power BI Pro or Premium license to {upn} in the target tenant before migrating"`

**Given** `check_my_workspace_exclusion(cfg)` runs
**When** My Workspace items are present in the inventory
**Then** `passed=True, severity="warning"` — My Workspace items are excluded automatically
**And** `output/my_workspace_checklist_{ts}.csv` is generated listing all My Workspace reports requiring manual handling
**And** warning message: `"{count} My Workspace reports excluded from automated migration. See output/my_workspace_checklist_{ts}.csv"`

**Given** `check_rls_roles(cfg)` stub runs
**When** called
**Then** returns `passed=True, severity="warning", message="RLS audit deferred — run Epic 5 for full RLS analysis"`

**And** unit tests cover each check scenario above with mocked API responses and CSV fixtures

---

## Epic 3: Core Wave Orchestration & Asset Migration

Operators can run a wave that migrates datasets, reports, and dashboards with enforced sequence. Dry-run is default and exercises the same code paths. Checkpoint state persisted atomically — `--resume-wave` skips completed workspaces.

### Story 3.1: Wave State — Atomic Checkpoint Persistence

**Depends on:** Epic 1 complete (config pipeline + `src/exceptions.py`)

As an operator,
I want wave progress saved to disk atomically after each workspace completes,
So that a mid-wave failure preserves all completed work and `--resume-wave` can skip them safely.

**Acceptance Criteria:**

**Given** `save_state(path, state)` and `load_state(path)` are implemented in `pipelines/run_wave.py`
**When** `save_state(path, state)` is called
**Then** state is written to a temp file first, then atomically renamed via `os.replace()` — crash during write never corrupts the previous checkpoint
**And** before writing, `save_state()` scans `output/` for any existing `wave_state_{wave_name}_*.json` and deletes it — only one checkpoint per wave name is retained at any time (NFR10)
**And** state file path is `output/wave_state_{wave_name}_{YYYYMMDD_HHMMSS}.json`

**Given** `main()` starts a fresh wave run (no `--resume-wave`)
**When** `main()` initialises execution
**Then** `main()` creates a new empty state object `{"wave": wave_name, "workspaces": {}}` and passes it to `run_wave(cfg, state)`
**And** `run_wave()` never creates or loads state — it only calls `save_state()` after each workspace

**Given** `--resume-wave` flag is passed
**When** `main()` calls `load_state(path)`
**Then** workspaces listed as `"status": "complete"` in the state file are skipped — not re-processed**And** workspaces with `"status": "gateway_pending"` or `"status": "failed"` are **retried** — not skipped**And** `log.info("[RESUME] Skipping workspace {workspace_id} — already complete")` is emitted for each skipped workspace
**And** the final state after a resumed run is identical to a clean full run (NFR12)

**Given** a workspace fails mid-processing
**When** the exception is caught by the orchestration loop
**Then** that workspace is recorded as `"status": "failed"` in state — not as partial
**And** no other workspace's state is affected (NFR11)

**And** state object schema: `{"wave": str, "workspaces": {workspace_id: {"status": "complete"|"failed"|"in_progress", "dataset_id_map": {source_id: target_id}}}}`
**And** unit tests cover: atomic write, old checkpoint deleted on save, resume skips completed, failed workspace recorded correctly

### Story 3.2: Wave Orchestration Loop — Sequenced Execution

**Depends on:** Story 3.1 (state object initialized by `main()`, passed to `run_wave()`)

As an operator,
I want to run `python -m pipelines.run_wave --wave wave1 --dry-run` and have datasets migrate before reports, and reports before dashboards — with no way to execute out of order,
So that the strict dependency sequence is enforced by the system, not by operator discipline.

**Acceptance Criteria:**

**Given** `run_wave(cfg, state)` orchestration loop is implemented
**When** a wave is executed
**Then** `main()` creates or loads state and passes it into `run_wave(cfg, state)` — `run_wave` never initialises state itself
**And** for each workspace, the per-workspace execution order is enforced structurally in this exact sequence:
  1. `run_dataset_migration(cfg, workspace_id, state, phase="import")` — import datasets to target, write `dataset_id_map` to state
  2. `run_gateway_remap(cfg, workspace_id, state)` — remap gateway connections, write `gateway_map` to state
  3. `run_connection_repoint(cfg, workspace_id, state)` — repoint datasource connections (gated: raises if any gateway still unmapped)
  4. `run_dataset_migration(cfg, workspace_id, state, phase="refresh")` — trigger and confirm dataset refresh; only runs after step 3 confirms all entries in `gateway_map` are `"remapped"`
  5. `run_report_migration(cfg, workspace_id, state)` — migrate reports, rebind to target datasets
  6. `run_dashboard_migration(cfg, workspace_id, state)` — migrate dashboards
**And** deviation from this order is not possible — each step is called in sequence within the workspace loop, never in parallel
**And** each workspace is processed as an atomic unit — either it completes fully or it is marked `failed` and the loop moves to the next workspace
**And** `save_state()` is called after each workspace completes or fails
**And** `log.info` milestones emitted: wave start, per-workspace start/complete/fail, wave complete with counts

**Given** `--dry-run` is active (default)
**When** the orchestration loop runs
**Then** all code paths execute identically — only the final mutating API call is gated (NFR14)
**And** `log.info("[DRY-RUN] Would migrate dataset {dataset_id}")` is logged for each gated call
**And** a dry-run completes without making any `POST`/`PATCH` calls to the Power BI API

**Given** `--wave wave1` targets a subset defined in `cfg["waves"]["wave1"]["workspace_ids"]`
**When** orchestration runs
**Then** only those workspace IDs are processed — other tenant workspaces are untouched (FR2)

**And** unit tests cover: sequence enforcement, dry-run gates, workspace subset targeting, checkpoint saved per workspace, state initialised by caller not by run_wave

### Story 3.3: Dataset Migration

**Depends on:** Story 3.2 (orchestration loop calls dataset migration as first phase per workspace)

As an operator,
I want datasets migrated from source to target tenant via API, with refresh confirmed within a configurable timeout,
So that the target workspace has all datasets actively refreshing before any reports are migrated.

**Acceptance Criteria:**

**Given** `migrate_datasets.py` is modified to use `get_token(cfg, tenant_key=)`, dry-run gating, and a `phase` parameter
**When** `run_dataset_migration(cfg, workspace_id, state, phase="import")` is called (step 1 in orchestration sequence)
**Then** each dataset is imported to the target workspace via the Power BI REST API
**And** after import, the target dataset ID is written to `state["workspaces"][workspace_id]["dataset_id_map"][source_dataset_id] = target_dataset_id`
**And** no refresh is triggered in the `phase="import"` call — function returns after writing `dataset_id_map`
**And** in dry-run mode, import calls are gated — `log.info("[DRY-RUN] Would import dataset {dataset_id}")` emitted

**When** `run_dataset_migration(cfg, workspace_id, state, phase="refresh")` is called (step 4 in orchestration sequence, after connection repointing)
**Then** a refresh is triggered for each dataset in `dataset_id_map` and polled until status is `"Completed"` or timeout is exceeded
**And** refresh polling respects `cfg["migration"].get("refresh_timeout_minutes", 60)` — `apply_defaults()` sets this default
**And** if refresh does not complete within timeout, `ApiError(f"Dataset {dataset_id} refresh timed out after {timeout}m")` is raised — orchestrator marks workspace `failed`
**And** in dry-run mode, refresh calls are gated — `log.info("[DRY-RUN] Would refresh dataset {dataset_id}")` emitted

**And** PBIX backup triggered when `cfg["migration"].get("pbix_backup", False)` is True, writing to `output/pbix/{dataset_id}.pbix` before API migration in the `phase="import"` call (FR20)
**And** `apply_defaults()` in `src/config.py` is updated to include `migration.refresh_timeout_minutes=60` and `migration.pbix_backup=False`
**And** unit tests cover: phase=import only imports, phase=refresh only refreshes, dry-run gates both phases, dataset_id_map written to state, refresh timeout raises ApiError, PBIX backup opt-in

### Story 3.4: Report & Dashboard Migration

**Depends on:** Story 3.3 (`dataset_id_map` must be populated in state before report rebind can execute)

As an operator,
I want reports and dashboards migrated from source to target tenant via API, correctly rebound to their corresponding target-tenant datasets,
So that migrated reports immediately bind to live target-tenant data without manual reconnection.

**Acceptance Criteria:**

**Given** `migrate_reports.py` (new) is created
**When** `run_report_migration(cfg, workspace_id, state)` is called
**Then** for each report, the target dataset ID is looked up from `state["workspaces"][workspace_id]["dataset_id_map"][source_dataset_id]`
**And** if the source dataset ID has no entry in `dataset_id_map`, `ApiError(f"No target dataset ID found for source dataset {source_dataset_id} — dataset migration may have failed")` is raised — no silent skip
**And** the report is migrated and rebound to the mapped target dataset ID
**And** in dry-run mode, all mutating calls are gated with `[DRY-RUN]` log lines

**Given** `migrate_dashboards.py` (new) is created
**When** `run_dashboard_migration(cfg, workspace_id, state)` is called
**Then** each dashboard and its tiles are migrated to the target workspace
**And** in dry-run mode, all mutating calls are gated

**And** both modules use `get_token(cfg, tenant_key=)`, `api_post`/`api_patch` wrappers, `log = logging.getLogger(__name__)` — no direct `requests` calls
**And** `ApiError` propagates to the orchestrator on non-retryable failures — workspace marked `failed` in state
**And** unit tests cover: dataset rebind from state map, missing mapping raises ApiError, dry-run gates, ApiError propagation

---

## Epic 4: Connection Repointing & Gateway Management

Operators can re-point dataset connections to target data sources and remap gateway connections by name. When auto-remap fails, a structured manual re-map guide is produced. No refresh runs until gateway is confirmed.

### Story 4.1: Gateway Mapping CSV & Auto-Remap

**Depends on:** Epic 2 Story 2.2 (connection audit provides source gateway names); Epic 3 Story 3.3 (datasets must exist in target before gateway repoint)

As an operator,
I want the toolkit to automatically remap source gateway connections to target-tenant gateways by matching gateway names,
So that most gateway migrations complete without manual intervention.

**Acceptance Criteria:**

**Given** `mappings/gateway_mapping.csv` does not exist at all
**When** `run_gateway_remap(cfg, workspace_id, state)` is called
**Then** `ConfigError("gateway_mapping.csv not found at mappings/gateway_mapping.csv. Create the file before running migration.")` is raised — pre-flight should prevent reaching this point, but defense-in-depth applies since `--validate-only` is skippable

**Given** `mappings/gateway_mapping.csv` exists with columns `source_gateway_name`, `target_gateway_id`
**When** `run_gateway_remap(cfg, workspace_id, state)` is called
**Then** for each dataset connection in the workspace, the source gateway name is looked up in `gateway_mapping.csv`
**And** if a match is found, the connection is updated to the target gateway ID via `api_patch` — auto-remap succeeds
**And** `log.info("Gateway auto-remapped: {source_gateway_name} → {target_gateway_id}")` is emitted
**And** in dry-run mode, the patch call is gated — `log.info("[DRY-RUN] Would remap gateway {source_gateway_name} → {target_gateway_id}")` emitted
**And** the result is written to `state["workspaces"][workspace_id]["gateway_map"]`: `{connection_id: {"status": "remapped"|"unmapped", "target_gateway_id": ...}}`
**And** unit tests cover: successful auto-remap, CSV lookup, missing CSV raises ConfigError, dry-run gate, result written to state

### Story 4.2: Gateway Manual Re-Map Guide on Auto-Remap Failure

**Depends on:** Story 4.1 (`gateway_map` in state must exist to know which connections are unmapped)

As an operator,
I want a structured manual re-map guide generated when auto-remap fails and the wave to continue to the next workspace,
So that I know exactly what to fix — and a resumed wave can retry the workspace after I've done so.

**Acceptance Criteria:**

**Given** `run_gateway_remap(cfg, workspace_id, state)` has run and one or more connections have `"status": "unmapped"`
**When** the orchestration loop checks gateway state
**Then** `output/gateway_manual_remap_{workspace_id}_{ts}.csv` is generated listing: `connection_id`, `source_gateway_name`, `dataset_id`, `action_required`
**And** `action_required` column contains: `"Register gateway '{source_gateway_name}' in target tenant, then add row to mappings/gateway_mapping.csv"`
**And** `log.warning("Gateway manual remap required for workspace {workspace_id} — see output/gateway_manual_remap_{workspace_id}_{ts}.csv")` is emitted
**And** the wave does NOT abort — it records the workspace and continues to the next workspace (FR22)
**And** the workspace is recorded in state as `"status": "gateway_pending"` — distinct from `"failed"` and `"complete"`

**Given** `--resume-wave` is passed and state contains workspaces with `"status": "gateway_pending"`
**When** `main()` loads state and calls `run_wave(cfg, state)`
**Then** `gateway_pending` workspaces are **retried** — they are NOT skipped (unlike `"complete"` workspaces)
**And** `log.info("[RESUME] Retrying workspace {workspace_id} — previous status: gateway_pending")` is emitted

**And** unit tests cover: guide generated on unmapped connection, workspace marked `gateway_pending`, wave continues to next workspace, resume retries gateway_pending

### Story 4.3: Connection Repointing to Target Data Sources

**Depends on:** Story 4.1 (gateway remap must be confirmed before any refresh is attempted — FR23)

As an operator,
I want dataset connections re-pointed to target-tenant data sources after gateway remap is confirmed,
So that refreshes run against the correct target environment rather than the source tenant's data sources.

**Acceptance Criteria:**

**Given** all gateway connections for a workspace are confirmed remapped (`"status": "remapped"` for all entries in `state["workspaces"][workspace_id]["gateway_map"]`)
**When** `run_connection_repoint(cfg, workspace_id, state)` is called
**Then** each dataset's datasource connection is updated via `api_patch` using the target connection string from `mappings/connection_mapping.csv`
**And** if a dataset's source connection has no row in `connection_mapping.csv`, `ApiError(f"No target connection found for source connection {connection_id} — add row to connection_mapping.csv")` is raised
**And** if any connection for the workspace has `"status": "unmapped"` in `state["workspaces"][workspace_id]["gateway_map"]`, the function raises `ApiError("Gateway remap incomplete — cannot repoint connections until all gateways are remapped")` — FR23 enforced
**And** in dry-run mode, all patch calls are gated with `[DRY-RUN]` log lines
**And** `repoint_connections.py` uses `get_token(cfg, tenant_key=)`, `api_patch` from `src/utils/retry.py` — no raw `requests`
**And** unit tests cover: successful repoint, missing mapping raises ApiError, gateway_pending blocks repoint, dry-run gates

---

## Epic 5: Access Assignment & RLS Integrity

Operators can migrate workspace user roles/permissions to the target tenant. RLS DAX expressions are audited for email-based rules scoped to the wave's workspaces, with actionable remediation recommendations. The `check_rls_roles` stub from Epic 2 is replaced with full implementation.

### Story 5.1: Workspace Access Assignment Migration

**Depends on:** Epic 3 Story 3.4 (target workspace must exist before access can be assigned)

As an operator,
I want workspace user roles and permissions migrated from source to target tenant,
So that the right users have the right access in the target environment without manual re-assignment.

**Acceptance Criteria:**

**Given** `assign_access.py` is modified to use `get_token(cfg, tenant_key=)` and dry-run gating
**When** `run_access_assignment(cfg, workspace_id)` is called in live mode
**Then** all workspace members from `user_access_matrix.csv` are assigned to the target workspace with their roles (`Admin`, `Member`, `Contributor`, `Viewer`) via `api_post`
**And** access assignment is idempotent — re-assigning a user who already has the role returns HTTP 200 and is safe to re-run without state tracking. No `state` parameter is needed; `--resume-wave` can safely re-invoke this function.
**And** if a user from `user_access_matrix.csv` is not present in the target tenant, `log.warning("User {upn} not found in target tenant — skipped")` is emitted and migration continues (not aborted)
**And** skipped users are recorded in `output/access_skipped_{workspace_id}_{ts}.csv` for operator follow-up
**And** in dry-run mode, all assignment calls are gated — `log.info("[DRY-RUN] Would assign {upn} as {role} to workspace {workspace_id}")` emitted
**And** `assign_access.py` uses `get_token(cfg, tenant_key=)`, `api_post` from `src/utils/retry.py` — no raw `requests`
**And** unit tests in `tests/fase3_migration/test_assign_access.py` cover: successful assignment, missing user skip + log, skipped CSV written, dry-run gates, idempotent re-run (second call on same workspace succeeds)

### Story 5.2: RLS DAX Audit — Email-Based Rule Detection

**Depends on:** Epic 2 Story 2.1 (inventory must provide dataset list); Story 5.1 can run in parallel — no dependency

As an operator,
I want RLS DAX expressions audited for email-based rules scoped to the wave's workspaces,
So that I can fix hardcoded email references before they break in the target tenant.

**Acceptance Criteria:**

**Given** `check_rls_roles(cfg)` in `fase1_discovery/validators/check_rls.py` is upgraded from stub to full implementation
**When** `check_rls_roles(cfg)` is called with `--wave wave1`
**Then** only datasets belonging to workspaces in `cfg["waves"][wave_name]["workspace_ids"]` are audited — not all datasets in the tenant
**And** when called via `--validate-only` without `--wave`, all workspaces across all configured waves are audited
**And** each RLS role definition's DAX filter expression is scanned for email address patterns (regex: `[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}`)
**And** if any email-based DAX rule is found, result is `passed=False, severity="error"` with message listing dataset name and role name (not the email itself)
**And** if no email-based rules are found, result is `passed=True`
**And** `log.info` emitted per dataset scanned: `"RLS audit: {dataset_id} — {n} roles checked"` — email addresses never logged at any level (NFR5)
**And** unit tests cover: wave-scoped scan, email pattern match, no-match pass, full tenant scan on validate-only, email not logged

### Story 5.3: RLS Remediation Recommendations

**Depends on:** Story 5.2 (audit must identify email-based rules before recommendations can be generated)

As an operator,
I want a remediation recommendation for each email-based RLS rule with a clear fix template,
So that I know exactly how to fix the rule — not just that it's broken.

**Acceptance Criteria:**

**Given** `check_rls_roles(cfg)` found one or more email-based DAX rules
**When** the pre-flight report is printed
**Then** for each flagged rule, a remediation line is appended: `"[dataset_name / role_name] Email-based RLS detected. Replace with AD group membership check — see remediation CSV"`

**And** `output/rls_remediation_{ts}.csv` is generated with these columns:
- `dataset_id`, `dataset_name`, `role_name`
- `dax_expression`: original expression with email replaced by `[REDACTED_EMAIL]` e.g. `USERPRINCIPALNAME() = "[REDACTED_EMAIL]"` — NFR5 compliant, no raw email in output files
- `recommendation`: actionable fix template with explicit placeholder: `Replace with: USERNAME() IN GROUPMEMBERS("{ad_group_name}") — ask your AD admin for the security group that includes the redacted email address`

**And** `{ad_group_name}` is a literal placeholder in the CSV — the system cannot determine the correct AD group automatically; the operator fills it in after consulting their AD admin
**And** unit tests cover: recommendation generated per flagged rule, CSV columns correct, email redacted in `dax_expression`, `recommendation` contains literal `{ad_group_name}` placeholder

---

## Epic 6: UAT Verification, Audit Logging & Handoff Pack

Operators can compare source and target asset states post-migration with configurable tolerance and root-cause diagnostics. The system produces audit logs, Excel outputs, a My Workspace manual checklist, and a handoff pack ZIP that a cold-handoff engineer can run from the runbook alone.

**FRs:** FR29, FR30, FR31, FR32, FR33, FR34, FR35
**Relevant NFRs:** NFR4 (audit log writes non-blocking / incremental), NFR5 (secrets never in output files)
**Depends on:** Epics 3, 4, 5 complete

### Story 6.1: UAT Source/Target State Comparison with Configurable Tolerance

**Depends on:** Epics 3, 4, 5 complete (target workspace must be fully migrated before UAT runs)

As an operator,
I want to compare source and target tenant asset states after migration with configurable numeric tolerance,
So that I can confirm the migration is correct before decommissioning the source tenant.

**Acceptance Criteria:**

**Given** `uat_compare.py` is modified to use `get_token(cfg, tenant_key=)` and reads `cfg["uat"]` section
**When** `run_uat(cfg, workspace_id)` is called
**Then** for each dataset in the source workspace, source and target row counts and numeric measure values are fetched and compared
**And** comparison uses `cfg["uat"].get("tolerance_pct", 0)` — default is `0` (exact match required, FR32)
**And** if `tolerance_pct > 0`, values within tolerance are marked `PASS (within tolerance)` — tolerance value is explicit in the report column `tolerance_applied`; there is no silent auto-pass
**And** discrepancies beyond tolerance are marked `FAIL`
**And** if a dataset exists in source but has no counterpart in `state["workspaces"][workspace_id]["dataset_id_map"]`, it is marked `FAIL (MISSING_IN_TARGET)` — missing asset is treated as a discrepancy, not a separate category requiring separate handling. This case is explicitly tested and must not be skipped by the developer.
**And** `run_uat` uses `state["workspaces"][workspace_id]["dataset_id_map"]` to resolve source dataset ID → target dataset ID before fetching target values
**And** unit tests cover: exact match pass, tolerance pass, tolerance fail (beyond tolerance), zero-tolerance exact match required, source dataset missing in target → `FAIL (MISSING_IN_TARGET)`

### Story 6.2: Discrepancy Root-Cause Diagnostics

**Depends on:** Story 6.1 (comparison results must exist before diagnostics can be generated)

As an operator,
I want root-cause diagnostics attached to every UAT discrepancy,
So that I can identify whether a mismatch is caused by stale refresh, wrong connection environment, or an RLS email rule — not just that the numbers differ.

**Acceptance Criteria:**

**Given** `run_uat(cfg, workspace_id, rls_flags)` is called with an `rls_flags: dict[str, bool]` parameter — a `{dataset_id: True/False}` mapping produced by `check_rls_roles()` in Epic 5 and passed by the caller
**When** `run_uat` finds one or more `FAIL` discrepancies
**Then** for each `FAIL` row, four diagnostic fields are populated in `output/uat_report_{ts}.csv`:
  - `last_refresh_source`: timestamp of source dataset's last successful refresh (ISO 8601); `UNKNOWN` if unavailable
  - `last_refresh_target`: timestamp of target dataset's last successful refresh (ISO 8601); `UNKNOWN` if unavailable
  - `connection_env`: environment tag derived from `connection_mapping.csv` `environment` column for the dataset's connection; `UNKNOWN` if no match found
  - `rls_email_flag`: `YES` if `rls_flags.get(source_dataset_id, False)` is `True`, else `NO` — lookup only; `check_rls_roles()` is **not** re-invoked inside `run_uat`
**And** `rls_flags` defaults to `{}` if not provided — callers that skip RLS audit get `NO` for all rows, which is safe and explicit
**And** `FAIL (MISSING_IN_TARGET)` rows also receive all four diagnostic fields populated where possible (refresh timestamps will be `UNKNOWN` for missing target)
**And** unit tests cover: each diagnostic field populated correctly, `UNKNOWN` when refresh or env tag absent, `rls_email_flag=YES` cross-referenced from provided `rls_flags` dict, `rls_email_flag=NO` when dataset absent from dict, `check_rls_roles` not called inside `run_uat`

### Story 6.3: Timestamped Audit Log & Excel Output Files

**Depends on:** Stories 6.1 and 6.2 for UAT XLSX; audit log entries are written incrementally from Epic 3 onward — this story adds the writer infrastructure and the Excel conversion step

As an operator,
I want timestamped audit logs and Excel output files for every wave run,
So that I have a complete paper trail of every API call and a human-readable record for stakeholder review.

**Acceptance Criteria:**

**Given** a wave run completes (dry-run or live)
**When** `run_wave(cfg, state)` finishes
**Then** `output/audit_log_{wave_name}_{ts}.csv` is written with columns: `timestamp`, `wave`, `workspace_id`, `operation`, `http_method`, `endpoint`, `response_code`, `result`
**And** audit log entries are written incrementally via an `AuditWriter` context manager opened at the start of `run_wave` and flushed after each operation — so a mid-wave crash preserves all entries up to the failure point (NFR4). The `AuditWriter` is passed as a parameter to downstream functions that need to record entries.
**And** `output/inventory_{ts}.xlsx` is produced by converting the **existing** `output/inventory_{ts}.csv` (written in Story 2.1) — the base filename and timestamp match the CSV exactly. No fresh API calls are made; this is a format conversion step only.
**And** `output/uat_report_{ts}.xlsx` is produced by converting the `output/uat_report_{ts}.csv` written in Story 6.2 — same pairing rule as above
**And** `output/my_workspace_checklist_{ts}.xlsx` lists all My Workspace items identified during inventory in Story 2.1 (FR35); if no My Workspace items exist, an empty sheet with headers is written
**And** no audit log entry contains credentials, tokens, or client secrets (NFR5)
**And** unit tests cover: incremental write (entries present if writer flushed mid-wave before completion), XLSX is conversion of existing CSV with matching timestamp, no secrets in log, empty My Workspace checklist written with headers

### Story 6.4: Handoff Pack — Cold-Handoff Ready Deliverable

**Depends on:** Story 6.3 (all output files must exist before pack is assembled)

As an operator,
I want a single handoff pack ZIP generated at wave completion that contains all output artefacts,
So that a data engineer with no prior knowledge of the toolkit can execute a follow-up wave from the runbook alone.

**Acceptance Criteria:**

**Given** `write_handoff_pack(output_dir, wave_name)` is implemented in `pipelines/run_wave.py`
**When** called at the end of a completed wave
**Then** `write_handoff_pack` scans `output_dir` using per-type filename glob patterns to discover which files exist — it does not accept an explicit file list from the caller. The patterns are:
  - `audit_log_{wave_name}_*.csv`
  - `inventory_*.csv`, `inventory_*.xlsx`
  - `uat_report_*.csv`, `uat_report_*.xlsx`
  - `my_workspace_checklist_*.xlsx`
  - `rls_remediation_*.csv` (included if present; omitted if absent)
  - `gateway_remap_*.csv` (included if present; omitted if absent)
  - `access_skipped_*.csv` (included if present; omitted if absent)
**And** `output/handoff_pack_{wave_name}_{ts}.zip` is created containing all matched files
**And** the ZIP does NOT contain `config/config.yaml` or any file from `mappings/` — no credentials or sensitive config in the handoff pack (NFR5)
**And** `log.info("Handoff pack written: output/handoff_pack_{wave_name}_{ts}.zip ({n} files)")` is emitted with file count
**And** if no output files match any pattern, `log.warning("No output files found for wave {wave_name} — handoff pack not created")` is emitted and no ZIP is written
**And** unit tests cover: ZIP contains all expected file types matched by pattern, config.yaml excluded, mappings/ excluded, no matching files → warning not error, file count in log message correct
