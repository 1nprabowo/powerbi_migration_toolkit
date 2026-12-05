# Power BI Migration Toolkit

Reusable automation toolkit for migrating Power BI environments between tenants.

Built against: **PT A → PT B migration** (17 workspaces, 238 reports, 1,078 connections, 425 users)
Runbook: Power BI Tenant Migration Playbook v5.0

---

## Project Structure

```
powerbi_migration_toolkit/
├── config/
│   └── config.yaml              ← Central config (credentials, scope, waves)
├── fase1_discovery/
│   ├── inventory.py             ← Step 1.1: GET all workspaces/reports/datasets
│   ├── dependency_map.py        ← Step 1.2: Dataset → Report dependency graph
│   └── connection_audit.py      ← Step 1.3: Audit all 1,078 connections
├── fase3_migration/
│   ├── migrate_datasets.py      ← Step 3.2: Export PBIX → Import → Refresh
│   ├── repoint_connections.py   ← Step 3.4: Batch PATCH 1,078 datasource bindings
│   └── assign_access.py         ← Step 3.5: Assign Azure AD groups to workspaces
├── fase4_uat/
│   └── uat_compare.py           ← Step 4.1: Compare source vs target metrics
├── src/
│   ├── auth.py                  ← OAuth2 token acquisition (source + target)
│   └── utils/
│       ├── logger.py            ← Timestamped log to console + file
│       └── retry.py             ← Exponential backoff + 429 handling
├── pipelines/
│   └── run_wave.py              ← Orchestrator: run full pipeline per wave
├── mappings/                    ← Project-specific CSV mappings (not in git)
│   ├── connection_mapping.csv
│   ├── workspace_mapping.csv
│   └── user_access_matrix.csv
├── output/                      ← Generated per run (not in git)
├── logs/                        ← Log files per run (not in git)
├── environment.yml
└── .gitignore
```

---

## Quick Start

### 1. Setup

```bash
conda env create -f environment.yml
conda activate pbi-migration
```

### 2. Configure

```bash
cp config/config.yaml config/config_<client>.yaml
# Edit tenant IDs, client IDs, client secrets
# Set api.dry_run: true first
```

Set secrets as environment variables (never commit to git):
```bash
export PBI_SOURCE_SECRET="your-source-secret"
export PBI_TARGET_SECRET="your-target-secret"
```

### 3. Run Discovery (Fase 1)

```bash
# Step 1.1 — Inventory
python -m fase1_discovery.inventory

# Step 1.2 — Dependency map (pass inventory file from above)
python -m fase1_discovery.dependency_map --inventory output/inventory_YYYYMMDD_HHMMSS.xlsx

# Step 1.3 — Connection audit
python -m fase1_discovery.connection_audit --inventory output/inventory_YYYYMMDD_HHMMSS.xlsx
```

### 4. Prepare Mapping Files

After Fase 1, populate the CSVs in `mappings/`:
- `workspace_mapping.csv` — source_workspace_id → target_workspace_id
- `connection_mapping.csv` — old server/db → new server/db (from connection audit)
- `user_access_matrix.csv` — Azure AD group → workspace → role

### 5. Run Migration (Fase 3)

```bash
# DRY RUN first (api.dry_run: true in config)
python -m pipelines.run_wave --wave wave1 --skip-discovery

# After review, set dry_run: false and run live
python -m pipelines.run_wave --wave wave1 --skip-discovery
```

### 6. UAT (Fase 4)

```bash
python -m fase4_uat.uat_compare
```

---

## Reuse for New Projects

1. Duplicate `config/config.yaml` → rename to `config/config_<newclient>.yaml`
2. Fill in source/target tenant credentials
3. Prepare fresh mapping CSVs in `mappings/`
4. All scripts run unchanged

**What's reusable:** `src/auth.py`, `src/utils/`, all fase scripts (API calls are standard Power BI REST)

**What's project-specific:** `config/config_<client>.yaml`, `mappings/*.csv`, wave workspace IDs

---

## Critical Rules (from Runbook)

- **Sequencing**: Datasets → Reports → Dashboards → Connection re-pointing → Access
- **Never** assign users before datasets are migrated and refreshing cleanly
- **Always** run with `dry_run: true` first
- **100% of datasets** must complete one successful refresh before UAT sign-off
