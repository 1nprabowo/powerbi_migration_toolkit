# Deferred Work

## Deferred from: code review of 5-2-rls-dax-audit (2026-05-15)

- **Double API scan** [check_rls.py] — `check_rls_roles` and `generate_rls_remediation_csv` each call `_scan_rls_violations` independently. When both run in the same pipeline pass, all dataset + roles API calls are duplicated. Caching/memoisation would require refactoring the call graph (4 files: `check_rls.py`, `validators/__init__.py`, `run_wave.py`, and `check_rls_roles` signature).

## Deferred from: code review of 5-1-workspace-access-assignment (2026-05-15)

- **Silent fallback when `workspace_mapping.csv` absent produces no-op** [assign_access.py:~202] — `_resolve_target_ws_access` returns source ID when mapping file is missing, causing row filter to silently produce zero rows. Matches pattern across all migration steps; address holistically if ever changed.

## Deferred from: code review of 4-3-connection-repointing (2026-05-15)

- **Partial repoint state after mid-loop network exception** [repoint_connections.py] — If `_api_patch` raises a network exception partway through the dataset loop, earlier repoints are not rolled back. Rollback/saga pattern is out of scope for this story. Future work: persist the last successfully repointed dataset index in wave state so re-runs can resume rather than restart.

## Deferred from: code review of 3-5-dashboard-tile-datasource-rebind (2026-05-15)

- **Orphaned target dashboard on mid-tile failure** [migrate_dashboards.py] — `api_post` for Add Dashboard succeeds, then `ApiError` (or network error) raised mid-tile loop leaves an empty dashboard in the target workspace with no rollback. Same pattern as the partial-repoint gap in `repoint_connections.py` — rollback/saga is out of scope. Future work: persist `target_dashboard_id` in wave state per dashboard so re-runs can detect the orphan and either reuse or delete it before re-creating.

- **`response["id"]` KeyError on unexpected Add Dashboard response** [migrate_dashboards.py:~104] — If the Add Dashboard API returns a response without an `"id"` field, a bare `KeyError` propagates (not `ApiError`). The orchestration loop will still catch it and mark the workspace failed, but the error message is cryptic. Pre-existing pattern across `migrate_reports.py` and other steps. Fix: wrap with explicit check and raise `ApiError` with a descriptive message.

## Deferred from: QA expansion session (2026-05-15)

- **`run_gateway_remap` does not call `audit.log()`** [run_wave.py] — All other step functions (`run_dataset_migration`, `run_connection_repoint`, `run_report_migration`, `run_dashboard_migration`, `run_access_assignment`) call `audit.log()` once when `audit` is not None. `run_gateway_remap` accepts the `audit` parameter but silently ignores it. Fix: add an `audit.log(...)` call consistent with the other steps. Tests in `test_gateway_remap.py` currently assert no-raise only; update to `assert_called_once()` after fix.

- **Dashboard tile datasource rebind missing** [migrate_dashboards.py] — Moved to story **3-5** (2026-05-15). See API research findings below.

  **API Research Findings (verified 2026-05-15)**:
  - `PATCH /groups/{groupId}/dashboards/{dashboardId}/tiles/{tileId}` — **DOES NOT EXIST** in the Power BI REST API. The pre-story assumption was wrong.
  - `DELETE tile` — **DOES NOT EXIST**. Individual tiles cannot be deleted via REST API.
  - `POST .../datasets/{datasetId}/Default.UpdateDatasources` — updates datasource connection strings on a dataset, NOT tile bindings. Unrelated.
  - **Correct mechanism: Clone Tile In Group** — `POST /groups/{groupId}/dashboards/{dashboardId}/tiles/{tileId}/Clone` with body `{ targetDashboardId, targetWorkspaceId, targetModelId (optional — rebinds to target dataset), targetReportId (optional), positionConflictAction }`. Scope: `Dashboard.ReadWrite.All`.

  **Architectural implication**: Since dashboard Clone copies tiles pointing to source datasets, and since those tiles cannot be PATCH'd or deleted after the fact, the correct approach is: (1) create an empty target dashboard via `POST /groups/{target_ws}/dashboards`; (2) for each source tile, call Clone Tile In Group targeting the new empty dashboard with `targetModelId` set to target dataset ID. No delete step required. Story 3-5 implements this.
