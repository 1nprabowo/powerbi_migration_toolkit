# Deferred Work

## Deferred from: code review of 5-2-rls-dax-audit (2026-05-15)

- **Double API scan** [check_rls.py] — `check_rls_roles` and `generate_rls_remediation_csv` each call `_scan_rls_violations` independently. When both run in the same pipeline pass, all dataset + roles API calls are duplicated. Caching/memoisation would require refactoring the call graph (4 files: `check_rls.py`, `validators/__init__.py`, `run_wave.py`, and `check_rls_roles` signature).

## Deferred from: code review of 5-1-workspace-access-assignment (2026-05-15)

- **Silent fallback when `workspace_mapping.csv` absent produces no-op** [assign_access.py:~202] — `_resolve_target_ws_access` returns source ID when mapping file is missing, causing row filter to silently produce zero rows. Matches pattern across all migration steps; address holistically if ever changed.

## Deferred from: code review of 4-3-connection-repointing (2026-05-15)

- **Partial repoint state after mid-loop network exception** [repoint_connections.py] — If `_api_patch` raises a network exception partway through the dataset loop, earlier repoints are not rolled back. Rollback/saga pattern is out of scope for this story. Future work: persist the last successfully repointed dataset index in wave state so re-runs can resume rather than restart.

## Deferred from: QA expansion session (2026-05-15)

- **`run_gateway_remap` does not call `audit.log()`** [run_wave.py] — All other step functions (`run_dataset_migration`, `run_connection_repoint`, `run_report_migration`, `run_dashboard_migration`, `run_access_assignment`) call `audit.log()` once when `audit` is not None. `run_gateway_remap` accepts the `audit` parameter but silently ignores it. Fix: add an `audit.log(...)` call consistent with the other steps. Tests in `test_gateway_remap.py` currently assert no-raise only; update to `assert_called_once()` after fix.

- **Dashboard tile datasource rebind missing** [migrate_dashboards.py] — `run_dashboard_migration` validates `dataset_id_map` for each tile but never issues a PATCH to rebind the tile's datasource to the target dataset. Reports are NOT affected — `run_report_migration` already rebinds at clone time via `targetModelId` in the Clone payload. Gap is dashboard tiles only.
  - Story title: **"Dashboard Tile Datasource Rebind"** (not "Tile Rebind PATCH")
  - File to modify: `fase3_migration/migrate_dashboards.py` only; `migrate_reports.py` does not need changes.
  - Pre-story research required: verify exact Power BI REST API endpoint for tile datasource update. Candidate: `PATCH /groups/{groupId}/dashboards/{dashboardId}/tiles/{tileId}` — confirm endpoint, payload schema, and whether `UpdateDatasources` applies to tiles or only to datasets.
