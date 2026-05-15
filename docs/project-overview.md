# Project Overview — Power BI Migration Toolkit

**Generated:** 2026-05-15 | **Scan level:** Deep | **Type:** Python Data Pipeline (CLI)

---

## What It Does

A reusable, phase-based automation toolkit for migrating Power BI environments
between Azure AD tenants. The toolkit orchestrates the full migration lifecycle:
discovery → validation → migration → UAT verification → handoff pack generation.

Built against: **Vale → PTVI migration** (17 workspaces, 238 reports, 1,078 connections, 425 users).
All API calls target the Power BI REST API v1.0.

---

## Quick Reference

| Attribute           | Value                                                         |
|---------------------|---------------------------------------------------------------|
| Language            | Python 3.11                                                   |
| Conda env           | `pbi-migration`                                               |
| Entry point         | `python -m pipelines.run_wave --wave wave1`                   |
| Auth method         | Service Principal (OAuth2 client credentials, no MSAL)        |
| DRY RUN default     | `api.dry_run: true` — always simulate first                   |
| Config file         | `config/config.yaml`                                          |
| Output directory    | `output/` (timestamped CSVs, ZIPs)                            |
| Log directory       | `logs/` (per-run, timestamped)                                |
| Test runner         | `pytest` (from project root)                                  |

---

## Repository Structure

```
powerbi_migration_toolkit/   ← monolith, single part
├── config/                  ← Central YAML configuration
├── src/                     ← Shared library (auth, config, exceptions, utils)
├── fase1_discovery/         ← Phase 1: Inventory, audit, validation
├── fase2_setup/             ← Phase 2: Intentionally empty (placeholder)
├── fase3_migration/         ← Phase 3: Dataset/report/dashboard migration, access
├── fase4_uat/               ← Phase 4: UAT comparison & audit log
├── pipelines/               ← Wave orchestrator (main entry point)
├── mappings/                ← Operator-populated CSV mapping files
├── output/                  ← Generated outputs (not in git)
├── logs/                    ← Log files (not in git)
└── tests/                   ← pytest test suite
```

---

## Tech Stack

| Category       | Technology          | Version       | Notes                                    |
|----------------|---------------------|---------------|------------------------------------------|
| Language       | Python              | 3.11          | Conda env `pbi-migration`                |
| HTTP client    | requests            | ≥ 2.31.0      | All calls via `src/utils/retry.py`       |
| Config parsing | PyYAML              | ≥ 6.0         | `yaml.safe_load()` only                  |
| Data I/O       | pandas + openpyxl   | ≥ 2.0 / ≥ 3.1 | Excel export for audit/handoff           |
| Auth library   | msal                | ≥ 1.24.0      | **Installed but NOT used** — see note    |
| Testing        | pytest              | (venv)        | `python -m pytest` from project root     |

> **msal note:** Do NOT use msal in new code. Auth is raw OAuth2 via `src.auth.get_headers()`.

---

## Architecture at a Glance

```
pipelines/run_wave.py (CLI)
    │
    ├── src/config.py        load_yaml → apply_defaults → validate_config
    ├── src/auth.py          get_token / get_headers (in-memory token cache)
    │
    ├── fase1_discovery/     Inventory → Connection audit → Dependency map → Pre-flight
    ├── fase3_migration/     Datasets → Reports → Dashboards → Connections → Access
    ├── fase4_uat/           Source vs target comparison → Audit CSV → Handoff ZIP
    │
    └── src/utils/
            retry.py         api_get / api_post / api_patch (backoff + 429 handling)
            audit.py         AuditWriter (CSV context manager, per-operation rows)
            logger.py        setup_logger (console INFO + file DEBUG, timestamped)
```

---

## Migration Sequencing Rule

**CRITICAL:** Always follow this order within each workspace — never deviate:

```
Datasets → Reports → Dashboards → Connection re-pointing → Access assignment
```

Never assign users before datasets are migrated and refreshing cleanly.

---

## Generated Documentation

- [Architecture](./architecture.md) — Full technical design and patterns
- [Source Tree Analysis](./source-tree-analysis.md) — Annotated directory structure
- [Development Guide](./development-guide.md) — Setup, CLI commands, testing
- [Data Models](./data-models.md) — CSV schemas for mappings and outputs
- [Index](./index.md) — Master navigation

---

## Reuse for New Projects

1. Duplicate `config/config.yaml` → `config/config_<client>.yaml`
2. Fill in source/target tenant IDs, client IDs, client secrets
3. Prepare fresh CSV mapping files in `mappings/`
4. All phase scripts and orchestration run unchanged

**Reusable:** `src/`, `fase1_discovery/`, `fase3_migration/`, `fase4_uat/`, `pipelines/`  
**Project-specific:** `config/config_<client>.yaml`, `mappings/*.csv`, wave workspace IDs
