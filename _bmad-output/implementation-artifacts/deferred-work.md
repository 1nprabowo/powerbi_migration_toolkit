# Deferred Work

## Deferred from: code review of 6-1-uat-source-target-comparison (2026-05-15)

- **Silent double-zero false PASS** [uat_compare.py] — Both `_fetch_row_count` calls returning `0` on exception produce `src_val == tgt_val → "PASS"`, hiding a total outage. Spec-prescribed AC5 behavior (`return 0`); requires a spec-level change to add `"FAIL (FETCH_ERROR)"` result.
- **CSV re-read per dataset in `_lookup_connection_env`** [uat_compare.py] — Scans the full connection CSV for every dataset in the loop. Pre-load into a dict before the loop. Performance-only, no correctness impact.

## Deferred from: code review of 5-2-rls-dax-audit (2026-05-15)

- **Double API scan** [check_rls.py] — `check_rls_roles` and `generate_rls_remediation_csv` each call `_scan_rls_violations` independently. When both run in the same pipeline pass, all dataset + roles API calls are duplicated. Caching/memoisation would require refactoring the call graph.
- **Duplicate workspace IDs in wave-scoped path** [check_rls.py:~36] — `dict.fromkeys` dedup is applied only in the all-waves else-branch; the `if wave_name` path returns raw list. Operator-prepared configs make duplicates unlikely; low-priority cleanup.

## Deferred from: code review of 5-1-workspace-access-assignment (2026-05-15)

- **`_get_headers` called per-row inside loop** [assign_access.py:~276] — Token fetched O(n) times. Acquire once before the loop. No correctness impact; same pattern exists across codebase.
- **`datetime.now()` timezone-naive in skipped CSV filename** [assign_access.py:~310] — Same issue as `audit.py` (fixed in code review of 4-3). Apply same `datetime.now(timezone.utc)` fix here.
- **Silent fallback when `workspace_mapping.csv` absent produces no-op** [assign_access.py:~202] — `_resolve_target_ws_access` returns source ID when mapping file is missing, causing row filter to silently produce zero rows. Matches pattern across all migration steps; address holistically if ever changed.

- **Partial repoint state after mid-loop network exception** [repoint_connections.py:~300-319] — If `_api_patch` raises a network exception partway through the dataset loop, earlier repoints are not rolled back. Rollback/saga pattern is out of scope for this story. Future work: persist the last successfully repointed dataset index in wave state so re-runs can resume rather than restart.
- **Duplicate `dataset_id` rows in CSV silently dropped** [repoint_connections.py:~258] — Dict comprehension last-write-wins; earlier rows are lost with no warning. Operator-prepared CSVs make this low-probability, but a future improvement would warn (or raise) when duplicates are detected during ingestion.
- **`workspace_id` missing from `state["workspaces"]` → unhandled `KeyError`** [repoint_connections.py:~243] — A missing workspace key indicates a bug in the orchestration layer (which populates state before calling this function). The correct fix is a defensive guard in the orchestration loop, not in `run_connection_repoint`.
