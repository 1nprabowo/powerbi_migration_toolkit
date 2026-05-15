# Architecture — Power BI Migration Toolkit

**Generated:** 2026-05-15 | **Last updated:** 2026-05-15 (story 4-4: resume-safe partial failure recovery) | **Pattern:** Phase-based ETL Pipeline, CLI-driven

---

## Executive Summary

The toolkit is a **single-process Python CLI** that orchestrates a multi-phase Power BI
tenant migration. It is designed for repeatability across client engagements: only the
config YAML and mapping CSVs change between projects.

The primary entry point is `pipelines/run_wave.py`. A wave is a scoped subset of
workspaces processed in sequence through all migration phases. Atomicity is enforced via
a per-wave JSON state file; `--resume-wave` resumes from the last completed workspace.

---

## Architecture Pattern

**Phase-based ETL Pipeline with CLI Orchestration**

```
Operator
   │
   └──► python -m pipelines.run_wave --wave wave1 [--live] [--skip-discovery]
              │
              ├── Pre-flight validation (validators registry)
              │
              ├── FASE 1: Discovery (inventory → conn audit → dep map)
              │
              ├── FASE 3: Migration (per workspace, in strict order)
              │   ├── migrate_datasets     (export PBIX → import → refresh)
              │   ├── migrate_reports      (re-bind to new dataset IDs)
              │   ├── migrate_dashboards   (tile re-binding)
              │   ├── repoint_connections  (PATCH datasource endpoints)
              │   └── assign_access        (AAD groups → workspace roles)
              │
              ├── FASE 4: UAT (source vs target comparison + audit log)
              │
              └── Handoff pack (ZIP: audit CSV + UAT report + Excel)
```

---

## Module Responsibilities

### `src/` — Shared Core Library

| Module              | Responsibility                                                    |
|---------------------|-------------------------------------------------------------------|
| `auth.py`           | OAuth2 token acquisition; per-tenant in-memory cache (60s buffer) |
| `config.py`         | 4-step pipeline: load_yaml → apply_defaults → apply_cli_overrides → validate_config |
| `exceptions.py`     | Exception hierarchy: `MigrationError` → `ConfigError`, `AuthError`, `ApiError` |
| `utils/retry.py`    | `api_get/post/patch` with exponential backoff + 429 handling      |
| `utils/logger.py`   | `setup_logger()` — console INFO + timestamped file DEBUG          |
| `utils/audit.py`    | `AuditWriter` context manager — CSV row per API operation; flush-on-write for crash safety |

### `fase1_discovery/` — Discovery & Validation

| Module                       | Responsibility                                              |
|------------------------------|-------------------------------------------------------------|
| `inventory.py`               | GET all workspaces → reports → datasets → paginated (top=100) |
| `connection_audit.py`        | Per-dataset datasource fetch → gateway tag (MAPPED/UNMAPPED/NO_GATEWAY) |
| `dependency_map.py`          | Aggregates connection audit → per-dataset risk level (HIGH/MEDIUM/LOW) |
| `validators/__init__.py`     | `VALIDATORS` registry, `run_preflight()`, `print_preflight_report()` |
| `validators/check_gateway.py`| Sentinel (`FILL_*`) scan in all mapping CSVs                |
| `validators/check_license.py`| Power BI Pro/Premium license check on target                |
| `validators/check_my_workspace.py` | Detects personal workspace artefacts                  |
| `validators/check_rls.py`    | RLS rule audit; email-based rule detection                  |
| `validators/check_source.py` | Source tenant API reachability + credentials                |
| `validators/check_target.py` | Target tenant API reachability + credentials                |
| `validators/check_wave_config.py` | Wave workspace IDs populated in config              |

### `fase3_migration/` — Asset Migration

| Module                    | Responsibility                                                 |
|---------------------------|----------------------------------------------------------------|
| `migrate_datasets.py`     | Export PBIX → import into target → trigger refresh → confirm  |
| `migrate_reports.py`      | Clone reports into target workspace; re-bind to new dataset IDs |
| `migrate_dashboards.py`   | Dashboard tile re-binding; resume-safe via `dashboard_recovery` checkpoint state |
| `repoint_connections.py`  | PATCH UpdateDatasources API — cloud and on-prem gateway rebind; resume-safe via `connection_repoint_progress` checkpoint state |
| `assign_access.py`        | POST /groups/{id}/users — AAD groups → workspace roles        |

### `fase4_uat/` — UAT Verification

| Module           | Responsibility                                                       |
|------------------|----------------------------------------------------------------------|
| `uat_compare.py` | Source vs target refresh count + last refresh time comparison. Tolerance gate (configurable `uat.tolerance_pct`). Root-cause diagnostics per row. |

### `pipelines/` — Wave Orchestrator

| Module        | Responsibility                                                           |
|---------------|--------------------------------------------------------------------------|
| `run_wave.py` | `argparse` CLI → config pipeline → pre-flight → phase sequencing → wave state persistence → handoff ZIP |

---

## Authentication Design

```
get_token(cfg, tenant_key="source"|"target")
    │
    ├── Checks in-memory cache (tenant_key, tenant_id) → returns if valid (60s buffer)
    │
    ├── Resolves client_secret:
    │   ├── If value starts with "YOUR_" → reads PBI_SOURCE_SECRET / PBI_TARGET_SECRET env var
    │   └── Never logs the secret value at any log level
    │
    └── POST https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token
        grant_type=client_credentials
        → caches token with expires_at from response
```

**Security rules:**
- Never use `msal` — raw OAuth2 only
- Secrets only in env vars (`PBI_SOURCE_SECRET`, `PBI_TARGET_SECRET`)
- Tokens held in memory only — never written to disk or logged
- Cross-tenant cache isolation via `(tenant_key, tenant_id)` tuple key

---

## HTTP Retry Strategy

```python
# src/utils/retry.py

for attempt in 1..retry_max:
    response = requests.request(method, url, ...)
    
    if status == 429:
        sleep(Retry-After header or rate_limit_pause_seconds=60)
        continue
    
    if status >= 500:
        sleep(backoff_seconds * 2^(attempt-1))   # exponential
        continue
    
    raise_for_status()   # 4xx non-429 → ApiError immediately (no retry)
    return response

raise HTTPError("All retries exhausted")
```

Defaults (from `config.yaml`): `retry_max=5`, `retry_backoff_seconds=2`, `rate_limit_pause_seconds=60`, `timeout=30`.

---

## Config Pipeline

```python
cfg = load_yaml("config/config.yaml")        # yaml.safe_load()
cfg = apply_defaults(cfg)                    # safe defaults — dry_run=True, etc.
cfg = apply_cli_overrides(cfg, overrides)    # --live, --skip-discovery, etc.
validate_config(cfg)                         # fail-fast on missing required keys
```

**Required keys** (validated in order): `source.tenant_id`, `source.client_id`, `source.client_secret`, `target.tenant_id`, `target.client_id`, `target.client_secret`, `auth.method`, `uat.tolerance_pct`.

**DRY RUN:** `api.dry_run: true` is the default — no mutations without explicit opt-in (`--live` flag or `api.dry_run: false` in config).

---

## Wave State & Resumability

```json
// output/wave_state_<wave>_<timestamp>.json (written per workspace)
{
  "wave": "wave1",
  "workspaces": {
    "<workspace_id>": {
      "status": "completed|failed|in-progress|gateway_pending",
      "dataset_id_map": { "<source_id>": "<target_id>" },
      "gateway_map": {
        "<connection_id>": { "status": "remapped|unmapped", "target_gateway_id": "<id_or_null>", "source_gateway_name": "<name>" }
      },
      "dashboard_recovery": {
        "<source_dashboard_id>": {
          "target_dashboard_id": "<uuid>",
          "completed_tile_ids": ["<tile_id>", "..."]
        }
      },
      "connection_repoint_progress": {
        "completed_source_dataset_ids": ["<source_ds_id>", "..."]
      }
    }
  }
}
```

`--resume-wave` reads the latest state file and skips workspaces with `status=completed`.

**Resume-safe step fields:**
- `dashboard_recovery` — written by `migrate_dashboards.py` immediately after each `Add Dashboard` and each successful tile clone. On rerun, stores target dashboard ID is reused (not recreated), and already-cloned tiles are skipped. Raises `ApiError` if a stored target dashboard ID no longer exists in the target tenant.
- `connection_repoint_progress` — written by `repoint_connections.py` after each successful `UpdateDatasources` PATCH. On rerun, already-repointed datasets are skipped deterministically.

---

## Audit Logging

Every mutating API call is logged to `output/audit_log_<wave>_<timestamp>.csv` via `AuditWriter`:

```
timestamp | wave | workspace_id | operation | http_method | endpoint | response_code | result
```

`AuditWriter` flushes after every write → a mid-wave crash preserves all entries up to the failure point.

**Step audit coverage (all steps emit exactly one `audit.log()` call when `audit` is provided):** `dataset_migration`, `gateway_remap`, `connection_repoint`, `report_migration`, `dashboard_migration`, `access_assignment`.

---

## Exception Hierarchy

```
MigrationError (base — never raise directly)
├── ConfigError   — missing/invalid config keys; raised by config.py
├── AuthError     — token endpoint failures, missing env vars; raised by auth.py
└── ApiError      — non-retryable 4xx; raised by calling code after retry exhaustion
```

Never raise `Exception` or `ValueError` for migration-domain failures.

---

## Testing Architecture

```
tests/
├── test_auth.py                      # Unit: token acquisition, caching, env var resolution
├── test_config.py                    # Unit: load_yaml, apply_defaults, validate_config
├── test_exceptions.py                # Unit: exception hierarchy
├── fase1_discovery/
│   ├── test_inventory.py             # Unit: workspace fetch, CSV write
│   ├── test_connection_audit.py      # Unit: gateway tagging
│   ├── test_validators.py            # Unit: preflight validator registry
│   └── test_check_rls.py             # Unit: RLS rule detection
├── fase3_migration/
│   ├── test_migrate_datasets.py      # Unit: export/import/refresh
│   ├── test_migrate_reports.py       # Unit: report migration
│   ├── test_migrate_dashboards.py    # Unit: dashboard tile binding
│   ├── test_repoint_connections.py   # Unit: connection PATCH payload builder
│   ├── test_assign_access.py         # Unit: access matrix loader + role assignment
│   ├── test_gateway_remap.py         # Unit: gateway auto-remap
│   └── test_gateway_guide.py         # Unit: manual remap guide generation
├── fase4_uat/
│   └── test_uat_compare.py           # Unit: comparison logic, tolerance gate
└── pipelines/
    └── test_run_wave.py              # Integration: wave orchestration
```

Run all tests: `python -m pytest` from project root.

---

## Known Limitations & Deferred Work

See [_bmad-output/implementation-artifacts/deferred-work.md](../_bmad-output/implementation-artifacts/deferred-work.md) for the full deferred backlog.

Key known limitations:
- **UAT row count proxy:** `uat_compare.py` uses refresh history count (capped at 100) as a proxy for row count. Future: replace with `executeQueries` API for exact dataset row counts.
- **`fase2_setup/` is empty:** Do not add logic there without a runbook step to back it up.
- **msal is installed but unused:** Listed in `environment.yml` for reference; auth is raw OAuth2 only.
- **Single config file per run:** Multi-tenant parallel migrations require separate process invocations with different `--config` paths.
