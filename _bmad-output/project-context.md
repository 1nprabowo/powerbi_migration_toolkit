---
project_name: 'powerbi_migration_toolkit'
user_name: 'Indrap'
date: '2026-05-15'
sections_completed:
  - technology_stack
  - python_rules
  - api_http_rules
  - auth_rules
  - exception_taxonomy
  - config_key_paths
  - wave_state_schema
  - migration_sequencing
  - per_step_contracts
  - csv_schemas
  - testing_output_quality
  - deferred_known_issues
existing_patterns_found: 22
---

# Project Context for AI Agents

_Critical rules and patterns AI agents must follow when implementing code in this project.
Focus on unobvious details that agents might otherwise miss._

_Last refreshed: 2026-05-15 — covers all 23 stories (Epics 1–6 + story 4-4 addendum, all done)._

---

## Technology Stack & Versions

- **Python** 3.11 (conda env: `pbi-migration`, defined in `environment.yml`)
- **requests** ≥ 2.31.0 — all HTTP calls go through `src/utils/retry.py` wrappers, never raw
- **pyyaml** ≥ 6.0 — config loaded via `yaml.safe_load()` only
- **pandas** ≥ 2.0.0 — Excel I/O with `openpyxl` engine (XLSX only; never pandas for CSV)
- **openpyxl** ≥ 3.1.0 — also used directly in `audit.py` for `csv_to_xlsx`; no pandas intermediary
- **msal** ≥ 1.24.0 — installed but **NEVER used**; auth is raw OAuth2 client credentials in `src/auth.py`

> **NEVER** use `msal` in any new code. Use `src.auth.get_headers(cfg, tenant_key=...)`.  
> **NEVER** use `cfg["source"]` or `cfg["target"]` directly in auth calls — always pass full `cfg` + `tenant_key`.

---

## Exception Taxonomy (Story 1.1 — locked)

```
MigrationError  ← base; never raise directly
├── ConfigError   ← missing/invalid config keys; raised by validate_config() and load_yaml()
├── AuthError     ← token endpoint failures, unsupported auth method, missing env var
└── ApiError      ← non-retryable 4xx (not 429); step function failures (missing dataset in map, timeout, refresh fail)
```

- **Never** raise bare `Exception` or `ValueError` for domain errors — always use a typed subclass.
- `ApiError` messages must never contain credentials, tokens, or connection strings.
- `AuthError` messages must never contain `client_secret` values at any log level.
- `MigrationError` is instantiable by contract (not abstract) but should never be raised directly.

---

## Config Key Paths (Exact — Story 1.2)

Credentials live under `cfg["source"]` and `cfg["target"]` — **not** `cfg["auth"]`:

```python
cfg["source"]["tenant_id"]       # NOT cfg["auth"]["tenant_id"]
cfg["source"]["client_id"]       # NOT cfg["auth"]["client_id"]
cfg["source"]["client_secret"]   # NOT cfg["auth"]["client_secret"]
cfg["source"]["scope"]
cfg["source"]["base_url"]

cfg["target"]["tenant_id"]
cfg["target"]["client_id"]
cfg["target"]["client_secret"]
cfg["target"]["scope"]
cfg["target"]["base_url"]

cfg["auth"]["method"]            # Only key under auth — value must be "service_principal"

cfg["api"]["dry_run"]            # Default: True (safe default — never mutate without opt-in)
cfg["api"]["skip_discovery"]     # Default: False
cfg["api"]["wave"]               # Set by --wave CLI flag
cfg["api"]["resume_wave"]        # Set by --resume-wave CLI flag
cfg["api"]["retry_max"]          # Default: 5
cfg["api"]["retry_backoff_seconds"]     # Default: 2
cfg["api"]["rate_limit_pause_seconds"]  # Default: 60
cfg["api"]["request_timeout_seconds"]   # Default: 30

cfg["uat"]["tolerance_pct"]      # Required key — 0.01 = 1% variance allowed

cfg["migration"]["refresh_timeout_minutes"]      # Default: 60
cfg["migration"]["pbix_backup"]                  # Default: False
cfg["migration"]["pbix_import_timeout_minutes"]  # Default: 10

cfg["waves"][wave_name]["workspace_ids"]  # Must be populated from inventory before running

cfg["project"]["output_dir"]    # "output/"
cfg["project"]["log_dir"]       # "logs/"
cfg["project"]["name"]

cfg["mappings"]["workspace_csv"]    # "mappings/workspace_mapping.csv"
cfg["mappings"]["gateway_csv"]      # "mappings/gateway_mapping.csv"
cfg["mappings"]["connection_csv"]   # "mappings/connection_mapping.csv"
cfg["mappings"]["user_access_csv"]  # "mappings/user_access_matrix.csv"
```

**Config pipeline order (must not change):**
1. `load_yaml("config/config.yaml")`
2. `apply_defaults(cfg)` — sets only when key is `None`; never overrides existing
3. `apply_cli_overrides(cfg, overrides_dict)` — CLI flags always win; pure dict merge, zero argparse dependency
4. `validate_config(cfg)` — fail-fast on first missing required key

**Required keys (validated in order):** `source.tenant_id`, `source.client_id`, `source.client_secret`, `target.tenant_id`, `target.client_id`, `target.client_secret`, `auth.method`, `uat.tolerance_pct`.

---

## Authentication Rules (Story 1.3)

```python
from src.auth import get_headers, get_token

headers = get_headers(cfg, tenant_key="source")   # or "target"
token   = get_token(cfg, tenant_key="source")
```

- **Signature is `get_headers(cfg: dict, tenant_key: str)`** — old `get_headers(cfg["source"])` form is gone; callers using the old signature will silently pass wrong data and fail on token caching.
- **Token cache key:** `(tenant_key, tenant_id)` tuple — prevents cross-tenant collision.
- **Secret resolution:** If `client_secret` starts with `"YOUR_"` → reads from env var `PBI_SOURCE_SECRET` (source) or `PBI_TARGET_SECRET` (target). Missing env var → raises `AuthError`.
- **Token endpoint:** `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token`
- **Cache expiry buffer:** 60 seconds — token refreshed proactively before expiry.
- **Log formatting:** Use `%s` style (not f-strings) to prevent accidental secret interpolation in log construction.
- **Never log:** `secret`, `client_secret`, `payload`, token strings, or any variable holding credentials.
- **Pre-flight connectivity checks only:** Use raw `requests.get` (single probe, no retry). All other API calls go through `api_get`/`api_post`/`api_patch`.

---

## Python-Specific Rules

- **Always run from project root** — scripts use `open("config/config.yaml")` with relative path. Subdirectory execution → `FileNotFoundError`.
- **Always execute as module** — `python -m fase1_discovery.inventory`, never `python fase1_discovery/inventory.py`.
- **Config loaded at module level in standalone scripts** — pattern: `with open("config/config.yaml") as f: cfg = yaml.safe_load(f)`. Do not lazy-load inside functions.
- **Orchestrated functions receive `cfg` as parameter** — `run_wave_fn`, `run_dataset_migration`, etc. do NOT load config internally.
- **Logger initialized immediately after config** — `logger = setup_logger("script_name", cfg["project"]["log_dir"])`
- **Output dir created at startup** — `os.makedirs(cfg["project"]["output_dir"], exist_ok=True)`
- **Output filenames are timestamped** — `datetime.now().strftime("%Y%m%d_%H%M%S")` suffix on all files.
- **`fase2_setup/` is intentionally empty** — do not add logic there without a runbook step.
- **Never use pandas for CSV I/O** — stdlib `csv` module only for CSV read/write; pandas is for XLSX only.

---

## API & HTTP Rules

```python
from src.utils.retry import api_get, api_post, api_patch
data = api_get(url, headers=headers, cfg=cfg["api"])
```

- **Always pass `cfg["api"]`** to retry wrappers — controls retry_max, backoff, rate_pause, timeout.
- **Power BI paginates at `$top=100`** — loop until `len(batch) < 100`:
  ```python
  while True:
      batch = api_get(url, ..., params={"$top": 100, "$skip": skip})["value"]
      results.extend(batch)
      if len(batch) < 100: break
      skip += 100
  ```
- **Dry-run default is `True`** — always gate mutating calls: `DRY_RUN = cfg["api"].get("dry_run", True)`. Never skip this check in new scripts.
- **Pre-flight connectivity probes** are the ONLY place raw `requests.get` is allowed (single fast probe, no retry, no `api_get`).

---

## Wave State Schema (Story 3.1 + 4.4 — locked)

```json
{
  "wave": "wave1",
  "workspaces": {
    "<workspace_id>": {
      "status": "complete|failed|in_progress|gateway_pending",
      "dataset_id_map": { "<source_ds_id>": "<target_ds_id>" },
      "gateway_map": {
        "<connection_id>": {
          "status": "remapped|unmapped",
          "target_gateway_id": "<id_or_null>",
          "source_gateway_name": "<name>"
        }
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

**Valid `status` values (4, no others):** `"complete"`, `"failed"`, `"in_progress"`, `"gateway_pending"`

**State mutation rules (critical):**
- All mutations are **in-place only** — never reassign `dataset_id_map` or `gateway_map` to a new dict if the key already exists.
- **Never call `save_state()` inside step functions** — only the orchestration loop in `run_wave_fn` owns persistence.
- **Never return state** from step functions (`run_dataset_migration`, `run_report_migration`, etc.).
- Atomic write pattern: temp file in same directory → `os.replace(tmp, path)`. Never `shutil.move()`.
- One checkpoint file per wave (NFR10): delete prior `wave_state_{wave_name}_*.json` before writing.
- `dashboard_recovery` is written by `run_dashboard_migration` — do NOT write it from any other function.
- `connection_repoint_progress` is written by `run_connection_repoint` — do NOT write it from any other function.

**Resume semantics:**
- `status == "complete"` → skip (log `"[RESUME] Skipping workspace {id} — already complete"`)
- `status == "failed"` or `"in_progress"` or `"gateway_pending"` → retry
- `dashboard_recovery[<source_dashboard_id>].target_dashboard_id` present → reuse that ID, do not create a new dashboard; verify it still exists via GET before proceeding, raise `ApiError` if missing
- `dashboard_recovery[<source_dashboard_id>].completed_tile_ids` → skip tiles whose IDs are in this list
- `connection_repoint_progress.completed_source_dataset_ids` → skip source dataset IDs already in this list

---

## Migration Sequencing & Per-Step Contracts (Stories 3.2–5.1)

**6-step per-workspace order (never deviate):**
```
1. run_dataset_migration(cfg, ws_id, state, phase="import")   ← exports PBIX, imports, writes dataset_id_map
2. run_gateway_remap(cfg, ws_id, state)                        ← BindToGateway; writes gateway_map entries
   └─ Gate: if any gateway_map entry has status=="unmapped"
            → generate gateway_manual_remap_{ws_id}_{ts}.csv
            → set status="gateway_pending", save, continue (skip 3–6)
3. run_connection_repoint(cfg, ws_id, state)                   ← PATCH UpdateDatasources
4. [gate: all gateway_map entries == "remapped" or map empty]
5. run_dataset_migration(cfg, ws_id, state, phase="refresh")   ← triggers refresh, polls to completion
6. run_report_migration(cfg, ws_id, state)                     ← Clone reports, rebind to target dataset IDs
7. run_dashboard_migration(cfg, ws_id, state)                  ← Clone dashboards, rebind tiles
8. run_access_assignment(cfg, ws_id)                           ← POST groups/users (no state param)
9. status = "complete" → save_state()
```

**Step function signatures:**
```python
run_dataset_migration(cfg, workspace_id, state, phase="import", audit=None) -> None
run_gateway_remap(cfg, workspace_id, state, audit=None) -> None  # in pipelines/run_wave.py
run_connection_repoint(cfg, workspace_id, state, audit=None) -> None
run_report_migration(cfg, workspace_id, state, audit=None) -> None
run_dashboard_migration(cfg, workspace_id, state, audit=None) -> None
run_access_assignment(cfg, workspace_id) -> None              # no state parameter
run_uat(cfg, workspace_id, state, rls_flags=None) -> list[dict]
```

**Critical step-level rules:**
- `dataset_id_map` missing → `run_report_migration` raises `ApiError` (not skip)
- `dataset_id_map` missing → `run_dashboard_migration` raises `ApiError` (not skip); tiles without `datasetId` are silently skipped (image/web tiles — by design)
- `gateway_mapping.csv` absent → `run_gateway_remap` raises `ConfigError`
- `connection_mapping.csv` absent → `run_connection_repoint` raises `ApiError`
- `run_connection_repoint` has an internal gateway gate: if any gateway_map entry is `"unmapped"` → raises `ApiError` immediately (defense-in-depth; orchestration gate is the primary check)
- `run_access_assignment` is **idempotent** — re-assigning a group returns 200; safe to re-run
- Per-workspace failures do NOT abort wave — catch in `try/finally`, mark `status="failed"`, save state, continue
- **All 6 step functions accept `audit=None`** — `run_gateway_remap` was updated in story 4-4; passing `audit` triggers exactly one `audit.log()` call per step

---

## Pre-Flight Validators (Story 2.3–2.4)

**VALIDATORS list (7 validators, registered order — must not change):**
1. `check_wave_config` — workspace_ids populated in config
2. `check_source_connectivity` — raw `requests.get` probe to source tenant
3. `check_target_connectivity` — raw `requests.get` probe to target tenant
4. `check_gateway_mapping` — sentinel scan; `gateway_mapping.csv` must exist (required)
5. `check_license_capacity` — MVP stub (always passes if matrix not yet populated)
6. `check_my_workspace_exclusion` — writes `my_workspace_checklist_{ts}.csv` on personal WS found
7. `check_rls_roles` — email-based RLS rule detection (full implementation from Story 5.2)

**`print_preflight_report(results) -> None`:**
- **Never** call `sys.exit()` or raise `SystemExit` inside — return `None` only.
- Exit logic belongs to `main()` in `run_wave.py`.

**`check_gateway_mapping` specifics:**
- `gateway_mapping.csv` missing → error (hard fail; required file)
- `workspace_mapping.csv`, `connection_mapping.csv`, `user_access_matrix.csv` absent → silently pass (optional until migration run)
- Any cell starting with `"FILL_"` → fail with exact file::column::value

---

## RLS Rules (Stories 5.2–5.3)

- **Email regex:** `r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"`
- **Never log the actual email address** at any log level (NFR5).
- `check_rls_roles` returns on **first** email found (early return).
- `_scan_rls_violations` collects ALL violations (full list) — used by both `check_rls_roles` and `generate_rls_remediation_csv`.
- `generate_rls_remediation_csv` returns `tuple[Path | None, dict[str, bool]]` — **breaking signature change from Story 6.2**. Callers expecting `Path` only will break silently.
  - `rls_flags = {dataset_id: True}` for each violating dataset.
  - `dax_expression` column in CSV has emails replaced with `[REDACTED_EMAIL]`.
- `rls_flags` dict is passed to `run_uat` as `rls_flags` parameter:
  - `None` → `rls_email_flag = "UNKNOWN"` (pre-flight not run)
  - `{}` → `rls_email_flag = "NO"`
  - `{ds_id: True}` → `rls_email_flag = "YES"`

---

## UAT Rules (Stories 6.1–6.2)

**`run_uat` return row schema (exact column names):**
```python
{
  "dataset_id": str,
  "dataset_name": str,
  "source_value": int | None,
  "target_value": int | None,
  "tolerance_applied": float,
  "result": str,              # "PASS" | "PASS (within tolerance)" | "FAIL" | "FAIL (MISSING_IN_TARGET)"
  "last_refresh_source": str, # ISO 8601 or "UNKNOWN"
  "last_refresh_target": str, # ISO 8601 or "UNKNOWN"
  "connection_env": str,      # from connection_mapping.csv "environment" column or "UNKNOWN"
  "rls_email_flag": str,      # "YES" | "NO" | "UNKNOWN"
}
```

**Tolerance logic:**
- `src == tgt` → `"PASS"`
- `tolerance_pct > 0` and `abs(src - tgt) / max(src, 1) <= tolerance_pct` → `"PASS (within tolerance)"`
- Otherwise → `"FAIL"`
- `FAIL (MISSING_IN_TARGET)` always fails regardless of tolerance

**Known MVP limitation:** `_fetch_row_count` returns refresh history count capped at 100 (API limit). Not true row count.  
**Silent double-zero false PASS:** Both `_fetch_row_count` calls returning `0` on exception produce `src == tgt → "PASS"`. This is spec-prescribed (AC5: return 0 on error) and **deferred** — requires spec-level change to add `"FAIL (FETCH_ERROR)"` result.

**`_fetch_last_refresh` vs `_fetch_row_count`:**
- `_fetch_last_refresh`: uses `$top=1`, returns ISO 8601 `endTime` or `"UNKNOWN"` — **different intent from row count**.
- Do NOT reuse `_fetch_row_count` for timestamp fetch.

---

## AuditWriter Contract (Story 6.3)

```python
with AuditWriter(audit_path, wave=wave_name) as audit:
    audit.log(
        workspace_id=ws_id,
        operation="dataset_import",
        http_method="POST",
        endpoint="/groups/.../imports",
        response_code=200,
        result="OK",
    )
```

- All parameters are **named-only** (no positional).
- `timestamp` and `wave` are injected automatically.
- Flush called after every write (crash-safe).
- Raises `RuntimeError("AuditWriter is closed")` if called after `__exit__`.
- All step functions accept `audit=None` as optional trailing param; skip logging when `None`.
- `result` values: `"OK"`, `"SKIPPED (dry_run)"`, or `"FAIL: {exception_message}"` — never include tokens, secrets, or passwords.

---

## CSV Schemas (Exact Column Names)

| File | Columns (in order) |
|---|---|
| `inventory_*.csv` | `workspace_id`, `workspace_name`, `type`, `is_personal_workspace`, `status`, `report_count`, `dataset_count`, `connection_count` |
| `connection_audit_*.csv` | `workspace_id`, `workspace_name`, `dataset_id`, `dataset_name`, `datasource_id`, `gateway_id`, `gateway_name`, `connection_string`, `datasource_type`, `gateway_status` |
| `dependency_map_*.csv` | `workspace_id`, `workspace_name`, `dataset_id`, `dataset_name`, `total_connections`, `unmapped_gateways`, `mapped_gateways`, `no_gateway`, `risk_level` |
| `gateway_mapping.csv` | `source_gateway_id`, `source_gateway_name`, `target_gateway_id`, `target_gateway_name` |
| `workspace_mapping.csv` | `source_workspace_id`, `target_workspace_id`, `workspace_name` |
| `connection_mapping.csv` | `dataset_id`, `workspace_id`, `datasource_type`, `old_server`, `old_database`, `new_server`, `new_database`, `old_gateway_id`, `new_gateway_id`, `new_datasource_id` (optional: `environment`) |
| `user_access_matrix.csv` | `target_workspace_id`, `group_object_id`, `group_display_name`, `role` |
| `audit_log_*.csv` | `timestamp`, `wave`, `workspace_id`, `operation`, `http_method`, `endpoint`, `response_code`, `result` |
| `uat_report_*.csv` | `dataset_id`, `dataset_name`, `source_value`, `target_value`, `tolerance_applied`, `result`, `last_refresh_source`, `last_refresh_target`, `connection_env`, `rls_email_flag` |
| `rls_remediation_*.csv` | `workspace_id`, `dataset_id`, `dataset_name`, `role_name`, `dax_expression`, `recommendation` |
| `my_workspace_checklist_*.csv` | `workspace_id`, `workspace_name`, `type` |
| `access_skipped_*.csv` | `target_workspace_id`, `group_object_id`, `group_display_name`, `role`, `reason` |
| `gateway_manual_remap_*.csv` | `connection_id`, `source_gateway_name`, `dataset_id`, `action_required` |

**Risk level logic (`dependency_map`):** `HIGH` if `unmapped_gateways > 0`; `MEDIUM` if `total_connections > 5` and no unmapped; `LOW` otherwise.

**`gateway_status` values:** `"MAPPED"`, `"UNMAPPED"`, `"NO_GATEWAY"` (cloud datasources).

---

## Testing Rules

- **Test suite exists** — `pytest` is configured; `python -m pytest` from project root.
- **All fase modules import `src.*`** — tests must run from project root or set `sys.path` the same way as each module (`sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))`).
- **Dry-run mode is the safe integration test harness** — `api.dry_run: true` exercises pipeline logic without live API calls.
- **Token cache bleed between tests** — clear `_token_cache` via pytest fixture: `src.auth._token_cache.clear()`.
- **`generate_rls_remediation_csv` mock** — returns `(None, {})` tuple (not `None` alone); old mocks returning `None` will break tuple-unpack callers.
- **Multi-patch tests use `contextlib.ExitStack`** — `with *[patch(p) for p in list]:` is NOT valid Python syntax. Use `ExitStack` for dynamic patch stacking:
  ```python
  from contextlib import ExitStack
  with ExitStack() as stack:
      for p in patch_list:
          stack.enter_context(patch(p))
      # test body here
  ```
  For static multi-patch tests, chain with `\` line continuation instead.

---

## Output & Logging Rules

- **Log format is fixed** — `setup_logger()` writes `%(asctime)s | %(levelname)-8s | %(name)s | %(message)s`. Do not configure a different format.
- **Console = INFO, file = DEBUG** — detailed trace to `logs/<script>_<timestamp>.log` only.
- **CSV-to-XLSX conversion** uses `csv` stdlib + `openpyxl` directly — no pandas intermediary.
- **XLSX conversions called from `run_wave_fn`** (not `main()`): `convert_inventory_xlsx`, `convert_uat_report_xlsx`, `convert_my_workspace_checklist_xlsx` — then `write_handoff_pack`.
- **Handoff pack never includes** `config/config.yaml` or `mappings/` — enforced by targeted glob patterns (no catch-all).

---

## Deferred Known Issues (from Code Review)

> Do NOT fix these without a story. Do NOT work around them silently.

- **Silent double-zero false PASS** [`uat_compare.py`] — Both fetch failures → `0 == 0 → "PASS"`. Deferred pending spec change to `"FAIL (FETCH_ERROR)"`.
- **CSV re-read per dataset in `_lookup_connection_env`** [`uat_compare.py`] — Scans full CSV per dataset. Pre-load into dict before loop. Performance-only, no correctness impact.
- **Double RLS API scan** [`check_rls.py`] — `check_rls_roles` and `generate_rls_remediation_csv` each call `_scan_rls_violations` independently in the same pipeline pass. Caching requires refactoring the call graph.
- **`_get_headers` called per-row inside loop** [`assign_access.py`] — Token fetched O(n) times. Acquire once before the loop. No correctness impact.
- **`datetime.now()` timezone-naive in skipped CSV filename** [`assign_access.py`] — Apply `datetime.now(timezone.utc)` fix (same as audit.py fix in CR 4-3).
- **Partial repoint state after mid-loop network exception** [`repoint_connections.py`] — No rollback. Future: persist last successfully repointed dataset index in wave state.
- **Duplicate `dataset_id` rows in connection_mapping.csv silently dropped** [`repoint_connections.py`] — Dict last-write-wins with no warning. Low-probability with operator-prepared CSVs.
- **`run_gateway_remap` accepts `audit` param but never calls `audit.log()`** [`run_wave.py:run_gateway_remap`] — All other step functions call `audit.log()` once if `audit` is not None. This step does not. Tests written as smoke tests (no-raise) rather than `assert_called_once()`. Address in a future QQ session alongside other audit consistency work.
- **Duplicate workspace IDs in wave-scoped RLS path** [`check_rls.py`] — `dict.fromkeys` dedup applies only to all-waves path; wave-scoped path returns raw list.
- **CSV audit logs use `csv.DictWriter`** — one row per operation, with a `timestamp` field in ISO format.

### Critical Anti-Patterns

- **Do NOT import from `msal`** — it is installed but unused. Auth is in `src/auth.py`.
- **Do NOT hardcode tenant IDs, client IDs, or secrets** — always read from `cfg["source"]` /
  `cfg["target"]`. The target secret in `config.yaml` is currently a real credential — treat it as sensitive.
- **Do NOT call `requests.*` directly** — use `api_get`, `api_post`, `api_patch` from `src.utils.retry`.
- **Do NOT run scripts from a subdirectory** — relative path `config/config.yaml` will break.
- **Do NOT accept "looks close enough" in UAT** — `uat_compare.py` enforces a 1% tolerance threshold.
  Never lower this without explicit runbook approval.
