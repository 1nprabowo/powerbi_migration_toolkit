---
stepsCompleted:
  - step-01-init
  - step-02-discovery
  - step-02b-vision
  - step-02c-executive-summary
  - step-03-success
  - step-04-journeys
  - step-05-domain
  - step-06-innovation
  - step-07-project-type
  - step-08-scoping
  - step-09-functional
  - step-10-nonfunctional
  - step-11-polish
  - step-12-complete
inputDocuments:
  - _bmad-output/project-context.md
briefCount: 0
researchCount: 0
brainstormingCount: 0
projectDocsCount: 1
workflowType: 'prd'
classification:
  projectType: cli_tool
  domain: enterprise_bi_migration
  complexity: medium
  projectContext: brownfield
---

# Product Requirements Document - powerbi_migration_toolkit

**Author:** Indrap
**Date:** 2026-05-12

## Executive Summary

The **powerbi_migration_toolkit** is a configuration-driven, API-first Python toolkit that automates the end-to-end migration of Power BI assets — workspaces, datasets, reports, dashboards, connections, and RLS access — between Microsoft tenants. It replaces a fully manual process (download PBIX → republish → repoint → configure RLS) with a wave-based orchestrator that handles sequencing, retries, pagination, dry-run safety, and audit output automatically.

**Target users:** Data engineers responsible for Power BI tenant migrations — including engineers who did not build the toolkit and are running it for the first time on a new project.

**Core problem solved:** Manual migration is not just slow — it is error-prone at every step. A missed RLS rule, a wrong connection string, or an out-of-sequence operation leaves users with broken reports and no audit trail. At scale (hundreds of workspaces, thousands of reports), the manual approach is operationally infeasible.

### What Makes This Special

**Scale-invariant effort.** A migration with 10 workspaces and one with 1,000 workspaces require the same operator effort: populate the config, validate the mapping CSVs, run the wave. The toolkit absorbs all sequencing complexity (datasets → reports → dashboards → connections → access), enforces dry-run by default, retries on rate limits, and produces timestamped audit outputs.

**Zero-bug handoff target.** The toolkit is designed to be picked up by any data engineer or consultant on any project. Configuration validation, strict sequencing guards, dry-run defaults, and structured logging are not optional features — they are the product. A new operator should be able to run a full wave with zero defects without needing the original author present.

**Core insight:** Automating migration doesn't just save time — it raises the quality floor. When the machine enforces the sequence, checks the config, and dry-runs before touching live data, human error is removed from the critical path.

## Project Classification

| Attribute | Value |
|---|---|
| **Project Type** | CLI tool / Python module package |
| **Domain** | Enterprise BI / Power BI tenant migration |
| **Complexity** | Medium — no regulatory compliance, high operational risk (live tenant data, sequencing constraints, API rate limits) |
| **Project Context** | Brownfield — existing working codebase being hardened and productized for reuse |

## Success Criteria

### User Success

- **Tenant parity:** Every asset selected for migration (configurable: all workspaces or a defined subset) exists and functions identically in the target tenant — workspaces, datasets, reports, dashboards, connections, and RLS rules match source exactly.
- **Scheduler health:** All dataset refresh schedules are running on the target tenant with no errors within 24 hours of cutover. Stale or missing data is a migration failure.
- **Zero access-denied false signals:** All target-tenant user licenses are confirmed active *before* any reports are migrated. Reports migrated ahead of user licensing produce misleading UAT failures.
- **No broken embeds:** All SharePoint pages, Teams tabs, and third-party app embeds using Power BI URLs are updated to target-tenant URLs as part of the cutover checklist. Post-go-live URL errors are a migration failure.

### Business Success

- **Revert rate ≤ 0:** The toolkit produces zero wave reverts to manual process. Three reverts breaks the project timeline. The sequencing guard (datasets before reports, gateway before connections) and dry-run must prevent conditions that force a revert.
- **Scope flexibility:** A single config change determines whether the migration covers all workspaces or a defined subset — no code changes required between projects.
- **Handoff ready:** A data engineer with no prior knowledge of the toolkit can execute a full wave from the runbook alone, without escalating to the original author.

### Technical Success

- **No data, report, dataset, dashboard, connection, workspace, or semantic model loss** at any point during or after migration.
- **Strict migration sequence enforced:** Datasets must be migrated and refreshing cleanly before reports are migrated. Reports migrated before datasets break immediately and produce misleading errors.
- **Gateway re-mapped before any refresh:** On-premises connections via Data Gateway are the highest-risk item. A new gateway must be registered in the target tenant and all gateway connections re-mapped *before* any refresh is attempted.
- **RLS DAX validated:** All RLS rules referencing specific user email addresses are flagged before cutover. Email-based RLS breaks if addresses differ between tenants — rules must be replaced with AD group membership checks.
- **Re-auth notification:** Datasets that require user re-authentication after migration are identified and affected users are notified with re-auth instructions *before* cutover.
- **My Workspace handled:** Reports in individual users' My Workspace cannot be moved via REST API. The toolkit must detect these, exclude them from automated migration, and surface a manual handling checklist.
- **Mapping CSV pre-validation:** All `FILL_*` sentinel values in `connection_mapping.csv`, `workspace_mapping.csv`, and `user_access_matrix.csv` are caught and halted before any live run begins.
- **UAT zero-tolerance:** "Looks close enough" is not a passing UAT result. Data discrepancies indicate a dataset pointing to the wrong environment (dev/staging vs. production). UAT must enforce exact match on numeric values within tolerance threshold.

### Measurable Outcomes

| Outcome | Target |
|---|---|
| Asset loss during migration | 0 |
| Wave reverts to manual | 0 |
| Post-cutover refresh errors (within 24h) | 0 |
| Broken embeds post-go-live | 0 |
| RLS access-denied incidents in UAT (after license confirmation) | 0 |
| My Workspace reports handled (manual checklist generated) | 100% identified |
| FILL_* sentinel values reaching a live run | 0 |

## Project Scoping & Phased Development

### MVP Strategy & Philosophy

**MVP Approach:** Reliability-first. The MVP proves the toolkit can be handed to any data engineer on any project and complete a full wave with zero bugs. Feature richness is secondary to operational safety and handoff-readiness.

**Resource:** Solo development, AI-assisted. MVP scope is sized for single-operator execution only.

### MVP Feature Set

**Core User Journeys Supported:**
- Author running Wave 1 (happy path)
- New engineer cold handoff
- Gateway conflict (auto-remap + co-primary manual path)
- UAT failure with root-cause diagnostics

**Must-Have Capabilities:**
- Automated migration: datasets, reports, dashboards, connections, access assignments
- Wave-based orchestration — configurable workspace scope (all or subset)
- Strict sequence enforcement: datasets → reports → dashboards → connections → access
- Service Principal auth (primary); OAuth2 (development/backup fallback)
- API-to-API migration; local PBIX download as explicit opt-in only
- Data Gateway: auto-remap attempted first; manual re-map guide surfaced as co-primary path when auto fails — both are first-class workflows
- Pre-flight validator: sentinels, empty wave IDs, missing config sections, unlicensed users
- My Workspace detection + manual handling checklist
- RLS DAX audit: flag email-based rules pre-cutover
- CLI flags: `--wave`, `--dry-run`, `--live`, `--skip-discovery`, `--resume-wave`, `--validate-only`
- Checkpoint state on failure (enables `--resume-wave`)
- Timestamped audit logs + Excel output
- UAT comparison with root-cause diagnostics (refresh age, connection env, RLS email check)

**Nice-to-Have (MVP, if time permits):**
- Console progress reporting per workspace during run
- Structured exit codes (`0` / `1` / `2`)

### Growth Features (Post-MVP)

- **Multi-engineer parallel execution:** Split a wave’s workspace list across multiple operators; each runs an independent sub-wave with isolated checkpoint state; audit logs merged post-run into single report
- Re-auth notification system
- Embed URL inventory and update checklist (SharePoint, Teams, third-party)
- Risk scoring per workspace (5+ dependent reports = HIGH risk, flagged automatically)
- Wave status dashboard / progress reporting during run

### Vision (Future)

- Self-service configuration wizard for non-technical operators
- Multi-project template library (reusable wave configs across client engagements)
- Automated rollback: detect failure conditions mid-wave and revert completed steps

### Risk Mitigation Strategy

**Technical risks:**
- *Gateway API metadata insufficient for auto-remap:* Manual re-map path is co-primary — toolkit is not blocked if auto-remap fails
- *Rate limits at scale:* All calls go through retry wrappers; `rate_limit_pause` is config-controlled

**Resource risks:**
- *Solo development:* MVP scoped to single-operator execution only; multi-engineer parallelism deferred to Growth
- *Knowledge concentration:* Handoff-readiness (actionable pre-flight errors, runbook, `--validate-only`) is itself an MVP requirement — mitigates bus-factor risk

## CLI Tool Specific Requirements

### Project-Type Overview

A fully scriptable Python module package — no interactive prompts during execution. All configuration is file-driven (`config/config.yaml` + mapping CSVs). Designed for both the original author and cold-handoff operators running from the command line.

### Command Structure

Primary entry point: `python -m pipelines.run_wave`

| Flag | Description |
|---|---|
| `--wave <wave_name>` | Target wave to execute (e.g. `wave1`, `wave2`) |
| `--dry-run` | Simulate the full migration without executing any mutating API calls. Default behavior when `dry_run: true` in config. Overrides config file. |
| `--live` | Execute live migration. Explicit opt-in required — overrides `dry_run: true` in config. Prevents accidental live runs. |
| `--skip-discovery` | Skip Fase 1 inventory if outputs already exist. Avoids unnecessary re-runs against source tenant (rate-limit risk). |
| `--resume-wave` | Resume a partially completed wave from the last successful checkpoint. Skips already-completed workspaces. Use after mid-wave failures (e.g. gateway not found). |
| `--validate-only` | Run pre-flight checks only — sentinel detection, license validation, config validation, CSV integrity — without starting any migration. Safe for new operators to confirm config before first dry-run. |

### Output Formats

- **Console:** Progress per workspace during run (workspace name, current fase, status)
- **Audit log:** Timestamped `.log` file — every API call, response code, and result
- **Excel reports:** Timestamped `.xlsx` for inventory output, dependency map, UAT comparison results
- **Manual checklist:** Plain text or Excel listing My Workspace reports that require manual handling

### Config Schema

- Single YAML file at `config/config.yaml`, loaded at module level via `yaml.safe_load()`
- No config values via CLI flags (except the execution-mode flags above)
- Pre-flight validator catches missing or malformed config keys before any run
- Required sections: `project`, `api`, `source`, `target`, `waves`, `uat`

### Scripting Support

- All scripts are Python modules — invoked as `python -m <module>`, never as direct file paths
- No interactive prompts during execution — safe for CI/CD or scheduled automation
- Exit codes: `0` = success, `1` = pre-flight failure, `2` = mid-wave failure with checkpoint saved
- Checkpoint state persisted to disk on failure — enables `--resume-wave` without data re-fetch

### Implementation Considerations

- `--dry-run` and `--live` are mutually exclusive; `--live` requires explicit flag — never the default
- `--resume-wave` reads checkpoint state from last run's audit output; wave must have been started with audit logging enabled
- `--validate-only` exits after pre-flight with a structured pass/fail report — zero API calls to source or target tenant

## Domain-Specific Requirements

### Power BI Platform Constraints

- **REST API pagination:** All list endpoints paginate at `$top=100`. Every collection fetch must loop until `len(batch) < 100`. Missing this causes silent data truncation — not an error, just incomplete inventory.
- **My Workspace limitation:** Reports in individual users' My Workspace cannot be moved via the Power BI REST API. These must always be detected, excluded from automated migration, and surfaced as a manual handling checklist.
- **Data Gateway is non-portable:** A gateway registered in the source tenant cannot be copied or transferred. A new gateway must be registered in the target tenant and all gateway datasource connections re-mapped before any refresh is attempted. Auto re-map is attempted first using source gateway metadata; manual intervention is required only if gateway not found in target.
- **Token scope separation:** Source and target tenant authentication are independent flows — `cfg["source"]` and `cfg["target"]` must never be confused. `msal` is installed but must NOT be used for new code.
- **Rate limit risk at scale:** 1,078 connections is sufficient to trigger API throttling. All API calls must go through `src/utils/retry.py` wrappers with `cfg["api"]`-controlled backoff and `rate_limit_pause`.
- **Embed URL breakage:** External embeds in SharePoint, Teams tabs, and third-party apps use tenant-specific URLs. All embeds must be inventoried pre-migration and URL-updated as a mandatory cutover checklist step.

### Technical Constraints

- **Primary auth: Service Principal.** All production migrations authenticate via Azure AD app registration — non-interactive, automatable, no human login required. This is the required model for any live migration run.
- **Fallback auth: OAuth2 user credentials** via `src/auth.py` — supported for local development, testing, or the rare case where a user explicitly needs to download PBIX files locally as a backup copy before re-publishing via API.
- **Data flow: API-to-API by default.** All asset migration goes directly source tenant API → target tenant API. Local PBIX download is an explicit opt-in backup path, not the standard migration route.
- **Dry-run as default:** `dry_run=True` must gate all mutating API calls. Every script must check `cfg["api"].get("dry_run", True)` before any write operation — no exceptions.
- **Config-relative execution:** All scripts use relative paths from project root. Must always run as `python -m fase1_discovery.inventory`, never as a direct file path.

## User Journeys

### Journey 1: Indrap — Author Running Wave 1 (Happy Path)

**Persona:** Senior data engineer who built the toolkit. Knows every constraint. Running it on the first real project: 17 workspaces, 238 reports, 1,078 connections.

**Opening scene:** Indrap has the inventory output. He fills `waves.wave1.workspace_ids` in `config/config.yaml` from the inventory Excel, validates the three mapping CSVs, and runs `python -m pipelines.run_wave --wave wave1`. Pre-flight runs: all `FILL_*` sentinels clear, `uat:` config block present, user licenses confirmed. Dry-run plan is printed to console and log.

**Rising action:** He reviews the plan, flips `dry_run: false`, reruns. Datasets migrate first — all refresh cleanly in the target tenant. Reports migrate next, then dashboards. Connections are re-pointed. Access assignments applied last.

**Climax:** Every dataset refreshes cleanly in target *before* a single report is migrated. The sequence guard worked exactly as designed.

**Resolution:** Timestamped audit log and Excel report generated. Project manager signs off. Zero manual interventions. Zero broken reports.

---

### Journey 2: New Engineer — Cold Handoff (Critical Reusability Path)

**Persona:** A consultant at a different company, six months later. Never seen this codebase. No Indrap to call. Has a new client migration to run.

**Opening scene:** She clones the repo, sets up the conda env from `environment.yml`, reads the README, fills in `config/config.yaml` for the new client.

**Rising action:** She runs the wave. Pre-flight immediately halts: *"workspace_ids for wave1 is empty — populate from inventory output before running."* She runs Fase 1 inventory first, fills the IDs. Reruns — pre-flight catches a `FILL_*` sentinel in `connection_mapping.csv`. She fixes it. Dry-run succeeds. Pre-flight also surfaces 12 reports in users' My Workspace — the toolkit generates a manual handling checklist for those.

**Climax:** She completes the live migration without ever contacting the toolkit author. Every pre-flight error guided her to the next fix in sequence.

**Resolution:** Zero bugs. She files the manual My Workspace checklist with the client's IT team. Sends the audit log to the project lead.

---

### Journey 3: Edge Case — On-Premises Gateway Conflict

**Persona:** Same new engineer, second wave. Three workspaces use on-premises Data Gateway connections.

**Opening scene:** The wave hits a gateway-connected workspace. The toolkit reads source gateway metadata, finds `Corp-GW-02` in the target tenant, and auto-remaps all three datasets' connections. Refreshes run cleanly — operator sees nothing unusual in the log.

**Rising action:** Next workspace — the toolkit finds gateway `Corp-GW-01`, which does not exist in the target tenant. Instead of silently continuing, it halts that workspace's migration and outputs a clear error: *"Gateway 'Corp-GW-01' not found in target tenant. Register gateway in target tenant admin portal, then re-run with `--resume-wave wave1 --skip-completed`."*

**Climax:** The engineer registers the gateway, reruns with the resume flag. Auto-remap succeeds this time. No workspace was left in a broken partial state.

**Resolution:** All gateway connections resolved. No broken refreshes discovered 24 hours post-cutover.

---

### Journey 4: UAT Failure — Root Cause Surfaced

**Persona:** Migration operator / project lead running UAT sign-off after cutover.

**Opening scene:** UAT comparison runs between source and target. `Sales_Dashboard` shows revenue figures 12% lower in target than source.

**Rising action:** Instead of just flagging a mismatch, the toolkit outputs a root-cause diagnostic:
- *Dataset `Sales_Model` — last refreshed 14 hours ago in target (source: 2 hours ago)*
- *Likely cause: Refresh schedule not triggered; connection string resolves to `staging` environment*
- *RLS audit: 2 rules reference `john.doe@source-tenant.com` — not found in target AD*

**Climax:** The operator corrects the connection string to point to production, re-triggers the refresh, and flags the two RLS rules for AD group replacement. Re-runs UAT. All values match within tolerance.

**Resolution:** Root cause found and fixed on first attempt. No hours of guessing. UAT signed off.

---

### Journey Requirements Summary

| Journey | Capabilities Required |
|---|---|
| Author — Wave 1 happy path | Pre-flight validator, dry-run gate, sequence enforcement, audit log, Excel report output |
| New engineer — cold handoff | Actionable pre-flight errors, CSV sentinel detection, My Workspace checklist, resume-wave flag |
| Gateway edge case | Auto gateway re-map from source metadata, fallback manual error with resume flag, no silent failures |
| UAT failure — root cause | Root-cause diagnostics (refresh age, connection env, RLS email check) in UAT diff output |

## Functional Requirements

### Wave Orchestration

- **FR1:** Operator can execute a migration wave targeting all workspaces in the source tenant
- **FR2:** Operator can execute a migration wave targeting a partial subset of workspaces — scope defined per-wave in config with no code changes required
- **FR3:** Operator can resume a partially completed wave from the last successful checkpoint, skipping already-migrated workspaces
- **FR4:** The system enforces migration sequence: datasets must complete and refresh before reports migrate; reports before dashboards; dashboards before connection re-pointing; connections before access assignment — deviation is not possible
- **FR5:** Operator can skip Fase 1 discovery when prior inventory output already exists

### Pre-Flight Validation

- **FR6:** Operator can run pre-flight checks in isolation without starting any migration (`--validate-only`)
- **FR7:** The system detects and halts on `FILL_*` sentinel values in any mapping CSV before any API call is made
- **FR8:** The system detects and halts when `workspace_ids` for a wave are empty
- **FR9:** The system detects and halts when required config sections (`project`, `api`, `source`, `target`, `waves`, `uat`) are missing or malformed
- **FR10:** The system detects unlicensed users in the target tenant and halts migration of reports for those users before they are migrated
- **FR11:** The system detects reports in individual users' My Workspace and excludes them from automated migration, surfacing a manual handling checklist

### Authentication & Security

- **FR12:** Operator can authenticate to source and target tenants via Service Principal (Azure AD app registration) — non-interactive, no human login required
- **FR13:** Operator can authenticate via OAuth2 user credentials as a development/backup fallback
- **FR14:** Source and target tenant authentication are always independent — credentials are never shared or confused between tenants

### Asset Migration

- **FR15:** The system migrates datasets from source to target tenant via API
- **FR16:** The system migrates reports from source to target tenant via API
- **FR17:** The system migrates dashboards from source to target tenant via API
- **FR18:** The system migrates workspace access assignments (user roles and permissions) from source to target
- **FR19:** The system re-points dataset connections to target-tenant data sources after migration
- **FR20:** Operator can trigger a local PBIX file download as an explicit opt-in backup path before API-based migration

### Data Gateway Management

- **FR21:** The system attempts automatic re-mapping of source gateway connections to target tenant gateways using gateway name matching
- **FR22:** When auto-remap fails (gateway not found in target), the system surfaces a structured manual re-map guide as a co-primary workflow — the wave is not silently blocked or corrupted
- **FR23:** The system halts dataset refresh attempts until all gateway connections for that workspace are confirmed re-mapped

### RLS & Access Integrity

- **FR24:** The system audits all RLS DAX expressions and flags any that reference specific user email addresses before cutover
- **FR25:** The system generates a remediation recommendation for email-based RLS rules (replace with AD group membership checks)

### Dry-Run & Execution Control

- **FR26:** Operator can simulate a full wave without any mutating API calls (`--dry-run`), overriding the config file setting
- **FR27:** Operator can execute a live migration with explicit opt-in (`--live`), overriding `dry_run: true` in config — `--dry-run` and `--live` are mutually exclusive
- **FR28:** The system defaults to dry-run when no explicit execution flag is provided

### UAT & Verification

- **FR29:** Operator can compare source and target tenant asset states after migration
- **FR30:** The system flags data discrepancies between source and target reports/datasets with a root-cause diagnostic: last refresh timestamp, connection environment (dev/staging/prod), and RLS email rule hits
- **FR31:** UAT numeric comparison uses a configurable tolerance threshold; default is exact match
- **FR32:** The system does not auto-pass on approximate matches — exact match or explicit tolerance override is required

### Audit & Output

- **FR33:** The system generates a timestamped audit log of every API call, response code, and result for every wave run
- **FR34:** The system generates timestamped Excel output for: inventory, dependency map, UAT comparison results
- **FR35:** The system generates a manual checklist for My Workspace reports that cannot be auto-migrated
- **FR36:** The system persists checkpoint state to disk on mid-wave failure, enabling `--resume-wave` without re-fetching already-processed data

### Handoff & Operator Experience

- **FR37:** A new operator can confirm their entire config is valid before starting any migration using `--validate-only`, with a structured pass/fail report
- **FR38:** Every pre-flight failure produces an actionable error message identifying exactly what to fix and what to do next — no generic errors
- **FR39:** The system produces structured exit codes: `0` = success, `1` = pre-flight failure, `2` = mid-wave failure with checkpoint saved

## Non-Functional Requirements

### Performance

- **NFR1:** The toolkit must process API pagination loops without timeout — each paginated request completes within the `timeout` value in `cfg["api"]` (default recommended: 30s)
- **NFR2:** A dry-run of a 300-workspace wave completes within 30 minutes (no mutating calls — inventory + plan generation only)
- **NFR3:** Rate-limit backoff must not cause a wave to stall indefinitely — maximum total pause per throttle event is bounded by `backoff` × `retry_max` as configured in `cfg["api"]`
- **NFR4:** Audit log writes must not block migration progress — logging is non-blocking

### Security

- **NFR5:** Service Principal credentials (`client_id`, `client_secret`, `tenant_id`) must never be logged, printed to console, or written to any output file
- **NFR6:** Secrets starting with `YOUR_` in `config/config.yaml` must resolve from environment variables (`PBI_SOURCE_SECRET` / `PBI_TARGET_SECRET`) — raw secrets must not be committed to source control
- **NFR7:** All API communication with Power BI endpoints uses HTTPS — no plain HTTP
- **NFR8:** Access tokens are cached in memory only for the duration of the process — never persisted to disk

### Scalability

- **NFR9:** The toolkit performs identically (same operator effort, same code path) whether a wave contains 1 workspace or 1,000 — scale is absorbed by the orchestrator loop, not the operator
- **NFR10:** Checkpoint state storage must not grow unboundedly — only the most recent wave run's checkpoint is retained per wave name

### Reliability

- **NFR11:** A mid-wave failure must not leave any workspace in an inconsistent partial state — either a workspace completes fully or it is recorded as failed in the checkpoint and excluded from the completed count
- **NFR12:** `--resume-wave` must produce the same final state as a clean full wave run — idempotent for completed workspaces
- **NFR13:** Pre-flight validation must catch all known blocking conditions before any mutating API call is made — zero tolerance for discovering blocking issues mid-wave
- **NFR14:** Dry-run mode must exercise the same code paths as a live run (except the final mutating call) — a passing dry-run is a meaningful signal of live run success

