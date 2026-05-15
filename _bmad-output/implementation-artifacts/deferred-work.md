# Deferred Work

## Deferred from: code review of 5-2-rls-dax-audit (2026-05-15)

- **Double API scan** [check_rls.py] — `check_rls_roles` and `generate_rls_remediation_csv` each call `_scan_rls_violations` independently. When both run in the same pipeline pass, all dataset + roles API calls are duplicated. Caching/memoisation would require refactoring the call graph (4 files: `check_rls.py`, `validators/__init__.py`, `run_wave.py`, and `check_rls_roles` signature).

## Deferred from: code review of 5-1-workspace-access-assignment (2026-05-15)

- **Silent fallback when `workspace_mapping.csv` absent produces no-op** [assign_access.py:~202] — `_resolve_target_ws_access` returns source ID when mapping file is missing, causing row filter to silently produce zero rows. Matches pattern across all migration steps; address holistically if ever changed.

## Deferred from: code review of 4-3-connection-repointing (2026-05-15)

- **Partial repoint state after mid-loop network exception** [repoint_connections.py] — If `_api_patch` raises a network exception partway through the dataset loop, earlier repoints are not rolled back. Rollback/saga pattern is out of scope for this story. Future work: persist the last successfully repointed dataset index in wave state so re-runs can resume rather than restart.
