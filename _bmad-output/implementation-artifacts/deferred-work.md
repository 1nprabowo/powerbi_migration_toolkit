# Deferred Work

## Deferred from: code review of 4-3-connection-repointing (2026-05-15)

- **Partial repoint state after mid-loop network exception** [repoint_connections.py:~300-319] — If `_api_patch` raises a network exception partway through the dataset loop, earlier repoints are not rolled back. Rollback/saga pattern is out of scope for this story. Future work: persist the last successfully repointed dataset index in wave state so re-runs can resume rather than restart.
- **Duplicate `dataset_id` rows in CSV silently dropped** [repoint_connections.py:~258] — Dict comprehension last-write-wins; earlier rows are lost with no warning. Operator-prepared CSVs make this low-probability, but a future improvement would warn (or raise) when duplicates are detected during ingestion.
- **`workspace_id` missing from `state["workspaces"]` → unhandled `KeyError`** [repoint_connections.py:~243] — A missing workspace key indicates a bug in the orchestration layer (which populates state before calling this function). The correct fix is a defensive guard in the orchestration loop, not in `run_connection_repoint`.
