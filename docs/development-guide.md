# Development Guide — Power BI Migration Toolkit

**Generated:** 2026-05-15

---

## Prerequisites

| Requirement       | Version / Notes                                           |
|-------------------|-----------------------------------------------------------|
| Python            | 3.11 (managed via conda)                                  |
| conda / miniconda | Any recent version                                        |
| Power BI tenants  | Service Principal registered in both source and target    |
| Azure AD          | SP granted Power BI API permissions in both tenants       |

---

## Environment Setup

### 1. Create conda environment

```bash
conda env create -f environment.yml
conda activate pbi-migration
```

### 2. Configure credentials

```bash
cp config/config.yaml config/config_<client>.yaml
# Edit: source.tenant_id, source.client_id, target.tenant_id, target.client_id
# Leave client_secret values as-is — they will be resolved from env vars
```

Set secrets as environment variables (never commit to git):

```bash
export PBI_SOURCE_SECRET="your-source-service-principal-secret"
export PBI_TARGET_SECRET="your-target-service-principal-secret"
```

The toolkit resolves these automatically when `client_secret` starts with `"YOUR_"` in the config.

### 3. Populate mapping files

Before running any migration phase, populate the CSVs in `mappings/`:

| File                    | When to populate                                    |
|-------------------------|-----------------------------------------------------|
| `gateway_mapping.csv`   | After running `connection_audit` — fill gateway IDs |
| `workspace_mapping.csv` | Before migration — map source→target workspace IDs  |
| `connection_mapping.csv`| Before connection repointing — fill datasource details |
| `user_access_matrix.csv`| Before access assignment — fill AAD group + role    |

Replace all `FILL_*` sentinel placeholder values before running. The pre-flight validator will catch any remaining sentinels.

---

## Running the Pipeline

### Full wave run (recommended)

```bash
# Always DRY RUN first (default when api.dry_run: true in config):
python -m pipelines.run_wave --wave wave1

# After reviewing dry-run output, run live:
python -m pipelines.run_wave --wave wave1 --live

# Skip discovery if inventory is already fresh:
python -m pipelines.run_wave --wave wave1 --live --skip-discovery

# Resume after a failure:
python -m pipelines.run_wave --wave wave1 --live --resume-wave

# Pre-flight checks only (no migration):
python -m pipelines.run_wave --validate-only

# Custom config path:
python -m pipelines.run_wave --wave wave1 --config config/config_newclient.yaml
```

### Run individual phases

Always execute as module from project root:

```bash
# Phase 1: Discovery
python -m fase1_discovery.inventory
python -m fase1_discovery.connection_audit
python -m fase1_discovery.dependency_map

# Phase 3: Migration (run in order — datasets MUST come first)
python -m fase3_migration.migrate_datasets
python -m fase3_migration.migrate_reports
python -m fase3_migration.migrate_dashboards
python -m fase3_migration.repoint_connections
python -m fase3_migration.assign_access

# Phase 4: UAT
python -m fase4_uat.uat_compare
```

> **NEVER** run as `python fase3_migration/migrate_datasets.py` — this breaks relative imports.  
> **ALWAYS** run from the project root directory.

---

## Critical Sequencing Rule

```
Datasets → Reports → Dashboards → Connection re-pointing → Access assignment
```

- Never run `assign_access` before all datasets in the workspace are migrated and refreshing cleanly.
- Never run `repoint_connections` before PBIX import is complete.

---

## Configuration Reference

Key `config.yaml` sections:

| Section             | Key                      | Default  | Notes                                                |
|---------------------|--------------------------|----------|------------------------------------------------------|
| `api`               | `dry_run`                | `true`   | **Set `false` only when ready to execute live**      |
| `api`               | `retry_max`              | `5`      | Max retry attempts per API call                      |
| `api`               | `retry_backoff_seconds`  | `2`      | Base for exponential backoff                         |
| `api`               | `rate_limit_pause_seconds` | `60`   | Pause on 429 response                                |
| `api`               | `request_timeout_seconds`| `30`     | Per-request timeout                                  |
| `uat`               | `tolerance_pct`          | `0.01`   | 1% variance allowed in UAT comparison                |
| `uat`               | `require_100pct_refresh` | `true`   | All datasets must have completed one refresh         |
| `scope`             | `workspace_filter`       | `[]`     | Empty = all workspaces; list IDs to filter           |
| `waves.wave1`       | `workspace_ids`          | `[]`     | Populate from inventory output                       |

---

## Testing

```bash
# Run full test suite from project root:
python -m pytest

# Run a specific module's tests:
python -m pytest tests/fase3_migration/test_migrate_datasets.py

# Run with verbose output:
python -m pytest -v

# Run with test output (print statements visible):
python -m pytest -s
```

Tests are organized to mirror the source layout:

```
tests/
├── test_auth.py                        ← src/auth.py
├── test_config.py                      ← src/config.py
├── test_exceptions.py                  ← src/exceptions.py
├── fase1_discovery/                    ← fase1_discovery/ modules + validators
├── fase3_migration/                    ← fase3_migration/ modules
├── fase4_uat/                          ← fase4_uat/uat_compare.py
├── pipelines/                          ← pipelines/run_wave.py (integration)
└── src/utils/                          ← src/utils/ (retry, logger, audit)
```

---

## Output Files

All output files are written to `output/` with a timestamped suffix (`%Y%m%d_%H%M%S`). Never depend on a fixed output filename — always glob for the latest:

```python
from glob import glob
files = sorted(glob("output/inventory_*.csv"))
latest = files[-1]
```

Handoff packs are written as `output/handoff_pack_<wave>_<timestamp>.zip` and contain the audit CSV, UAT Excel, and a summary checklist.

---

## Logging

Each script writes to both console (INFO) and a timestamped log file (DEBUG):

```
logs/<script_name>_<timestamp>.log
```

Log format: `%(asctime)s | %(levelname)-8s | %(name)s | %(message)s`

To diagnose API failures, check the DEBUG-level log file — it includes full request details that are filtered from console output.

---

## Adding a New Project

1. **Duplicate config:** `cp config/config.yaml config/config_<client>.yaml`
2. **Fill credentials:** tenant IDs, client IDs; set env vars for secrets
3. **Populate mappings:** All 4 CSV files in `mappings/` (replace all `FILL_*` values)
4. **Run discovery:** `python -m fase1_discovery.inventory` then audit + dep_map
5. **Configure waves:** Add workspace IDs to `waves.wave1.workspace_ids` in config
6. **Dry run:** `python -m pipelines.run_wave --wave wave1`
7. **Go live:** `python -m pipelines.run_wave --wave wave1 --live`
8. **UAT:** `python -m fase4_uat.uat_compare`

---

## Common Issues

| Symptom                              | Cause                                          | Fix                                              |
|--------------------------------------|------------------------------------------------|--------------------------------------------------|
| `FileNotFoundError: config/config.yaml` | Not running from project root              | `cd /path/to/powerbi_migration_toolkit` first   |
| `ImportError: No module named 'src'` | Running as script, not module                  | Use `python -m fase3_migration.migrate_datasets` |
| `AuthError: client_secret is placeholder` | Env var not set                          | `export PBI_SOURCE_SECRET=...`                  |
| `ConfigError: Sentinel value 'FILL_*'` | Mapping CSV has unfilled placeholder         | Edit `mappings/*.csv`, replace all `FILL_*`     |
| `429 Rate limit hit`                 | Too many API calls (normal during large runs)  | Handled automatically by retry.py               |
| `PBIX export not supported`          | Dataset is live connection or push dataset     | Skip — document as manual migration step        |
| `ConfigError: Missing required key 'source.tenant_id'` | Key absent from config YAML | Add the missing key to `config/config.yaml`. Required keys: `source.tenant_id`, `source.client_id`, `source.client_secret`, `target.tenant_id`, `target.client_id`, `target.client_secret`, `auth.method`, `uat.tolerance_pct` |
| `AuthError: Token request failed [401]` | Wrong `client_id` or `client_secret` for the tenant | Verify SP app registration in Azure AD for the failing tenant. Re-check `source.client_id` / `target.client_id` and re-export the secret env var (`PBI_SOURCE_SECRET` / `PBI_TARGET_SECRET`) |
| `AuthError: Token request failed [400]` | `tenant_id` is incorrect or SP not in that tenant | Double-check `source.tenant_id` / `target.tenant_id` against Azure portal. Ensure the SP is registered in that tenant's Azure AD |
| `Gateway manual remap required` warning in logs | `connection_audit` found gateways with no auto-mapping | Open `output/gateway_manual_remap_<timestamp>.csv`, fill in the `target_gateway_id` and `target_gateway_name` columns, then copy the rows into `mappings/gateway_mapping.csv` before re-running |
