# Source Tree Analysis — Power BI Migration Toolkit

**Generated:** 2026-05-15 | **Type:** Python monolith, phase-based data pipeline

---

## Annotated Directory Tree

```
powerbi_migration_toolkit/             ← Project root (always run from here)
│
├── config/                            ← CRITICAL: Central configuration
│   └── config.yaml                   ← Single source of truth for all credentials,
│                                        wave definitions, API behaviour, UAT thresholds.
│                                        Duplicate per client — never commit secrets.
│
├── src/                               ← CRITICAL: Shared library — imported by all phases
│   ├── __init__.py
│   ├── auth.py                        ← Entry point for all OAuth2 token acquisition
│   ├── config.py                      ← 4-step config pipeline; REQUIRED_KEYS; DEFAULTS
│   ├── exceptions.py                  ← MigrationError → ConfigError, AuthError, ApiError
│   └── utils/
│       ├── __init__.py
│       ├── audit.py                   ← AuditWriter context manager (crash-safe CSV writer)
│       ├── logger.py                  ← setup_logger() — console + timestamped file
│       └── retry.py                   ← api_get/post/patch — backoff + 429 handling
│
├── pipelines/                         ← ENTRY POINT for production runs
│   ├── __init__.py
│   └── run_wave.py                    ← argparse CLI → config pipeline → pre-flight →
│                                        phase sequencing → state persistence → handoff ZIP
│
├── fase1_discovery/                   ← Phase 1: Discovery & pre-flight validation
│   ├── __init__.py                    ← Exports: run_preflight, print_preflight_report
│   ├── inventory.py                   ← Step 1.1: GET workspaces/reports/datasets → CSV
│   ├── connection_audit.py            ← Step 1.3: Per-dataset gateway audit → CSV
│   ├── dependency_map.py              ← Step 1.2: Gateway coverage risk map → CSV
│   └── validators/                    ← Pre-flight validator registry
│       ├── __init__.py                ← VALIDATORS list, run_preflight(), print_preflight_report()
│       ├── check_gateway.py           ← Sentinel scan in all mapping CSVs
│       ├── check_license.py           ← Power BI Pro/Premium license check
│       ├── check_my_workspace.py      ← Detect personal workspace artefacts
│       ├── check_rls.py               ← RLS rule audit + email-based rule detection
│       ├── check_source.py            ← Source tenant API reachability
│       ├── check_target.py            ← Target tenant API reachability
│       └── check_wave_config.py       ← Wave workspace IDs configured
│
├── fase2_setup/                       ← Phase 2: Intentionally EMPTY — do not add logic
│   └── __init__.py
│
├── fase3_migration/                   ← Phase 3: Asset migration (strict order enforced)
│   ├── __init__.py
│   ├── migrate_datasets.py            ← FIRST: Export PBIX → Import → Refresh → Confirm
│   ├── migrate_reports.py             ← SECOND: Clone reports, re-bind to new dataset IDs
│   ├── migrate_dashboards.py          ← THIRD: Dashboard tile re-binding
│   ├── repoint_connections.py         ← FOURTH: PATCH all 1,078 datasource bindings
│   └── assign_access.py              ← LAST: POST AAD groups → workspace roles
│
├── fase4_uat/                         ← Phase 4: UAT verification
│   ├── __init__.py
│   └── uat_compare.py                 ← Source vs target comparison; tolerance gate;
│                                        root-cause diagnostics; audit CSV; Excel output
│
├── mappings/                          ← Operator-populated before migration (not in git)
│   ├── connection_mapping.csv         ← Dataset datasource old→new endpoint mapping
│   ├── gateway_mapping.csv            ← Source→target gateway ID mapping
│   ├── user_access_matrix.csv         ← AAD group → workspace → role assignments
│   └── workspace_mapping.csv          ← Source→target workspace ID mapping
│
├── output/                            ← Generated per-run outputs (not in git)
│   ├── inventory_<ts>.csv             ← Workspace/report/dataset inventory
│   ├── connection_audit_<ts>.csv      ← Per-datasource gateway status
│   ├── dependency_map_<ts>.csv        ← Per-dataset gateway risk level
│   ├── migration_log_<ts>.csv         ← Dataset migration results
│   ├── repoint_log_<ts>.csv           ← Connection repoint results
│   ├── access_log_<ts>.csv            ← Access assignment results
│   ├── audit_log_<wave>_<ts>.csv      ← Full operation audit trail
│   ├── uat_report_<ts>.csv            ← UAT comparison results
│   └── handoff_pack_<wave>_<ts>.zip   ← Cold-handoff deliverable package
│
├── logs/                              ← Per-script per-run log files (not in git)
│   ├── migrate_datasets_<ts>.log      ← DEBUG + INFO from dataset migration
│   ├── repoint_connections_<ts>.log
│   ├── assign_access_<ts>.log
│   └── ...
│
├── tests/                             ← pytest test suite — mirrors source structure
│   ├── __init__.py
│   ├── test_auth.py
│   ├── test_config.py
│   ├── test_exceptions.py
│   ├── fase1_discovery/               ← Tests for discovery + validators
│   ├── fase3_migration/               ← Tests for all migration modules
│   ├── fase4_uat/                     ← Tests for UAT comparison
│   ├── pipelines/                     ← Integration tests for wave orchestration
│   └── src/utils/                     ← Tests for retry, logger, audit utilities
│
├── docs/                              ← Project documentation (this folder)
│   ├── index.md                       ← Master navigation
│   ├── project-overview.md
│   ├── architecture.md
│   ├── source-tree-analysis.md
│   ├── development-guide.md
│   ├── data-models.md
│   └── project-scan-report.json       ← Scan state (bmad-document-project)
│
├── environment.yml                    ← Conda env definition: pbi-migration, Python 3.11
├── README.md                          ← Quick start, structure overview, critical rules
└── .gitignore                         ← Excludes: output/, logs/, mappings/, .venv/
```

---

## Critical Folders Summary

| Folder              | Role                                    | Notes                                              |
|---------------------|-----------------------------------------|----------------------------------------------------|
| `config/`           | Single config source                    | Duplicate per client; never commit secrets         |
| `src/`              | Shared library                          | All phases import from here; never bypass retry.py |
| `pipelines/`        | Production entry point                  | `run_wave.py` is the main CLI                      |
| `fase1_discovery/`  | Discovery & pre-flight                  | Always run before migration                        |
| `fase3_migration/`  | Asset migration                         | Strict sequencing: datasets→reports→…→access       |
| `fase4_uat/`        | UAT verification                        | Run after all migration phases complete            |
| `mappings/`         | Operator-prepared input files           | Must be populated before running migration         |
| `output/`           | All generated outputs                   | Not in git; timestamped filenames                  |

---

## Entry Points

| Command                                                     | Purpose                                |
|-------------------------------------------------------------|----------------------------------------|
| `python -m pipelines.run_wave --wave wave1`                 | Run full migration wave (DRY RUN)      |
| `python -m pipelines.run_wave --wave wave1 --live`          | Run live migration                     |
| `python -m pipelines.run_wave --validate-only`              | Pre-flight checks only                 |
| `python -m pipelines.run_wave --wave wave1 --resume-wave`   | Resume from last checkpoint            |
| `python -m fase1_discovery.inventory`                       | Step 1.1: Workspace inventory          |
| `python -m fase1_discovery.connection_audit`                | Step 1.3: Connection & gateway audit   |
| `python -m fase1_discovery.dependency_map`                  | Step 1.2: Dataset dependency map       |
| `python -m fase3_migration.migrate_datasets`                | Step 3.2: Dataset migration only       |
| `python -m fase3_migration.repoint_connections`             | Step 3.4: Connection repointing only   |
| `python -m fase3_migration.assign_access`                   | Step 3.5: Access assignment only       |
| `python -m fase4_uat.uat_compare`                           | Step 4: UAT comparison                 |
| `python -m pytest`                                          | Run full test suite                    |
