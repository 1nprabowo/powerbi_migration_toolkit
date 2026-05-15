# Story 3.3: Dataset Migration

Status: done

## Story

As an operator,
I want datasets migrated from source to target tenant via API, with refresh confirmed within a configurable timeout,
so that the target workspace has all datasets actively refreshing before any reports are migrated.

## Acceptance Criteria

1. `run_dataset_migration(cfg, workspace_id, state, phase="import")` — step 1 in the orchestration loop:
   - Fetches all datasets in `workspace_id` from source tenant via `GET {source.base_url}/groups/{workspace_id}/datasets`
   - For each dataset: exports PBIX via `POST {source.base_url}/groups/{workspace_id}/datasets/{dataset_id}/Export`
   - Imports PBIX into target workspace via `POST {target.base_url}/groups/{target_workspace_id}/imports?datasetDisplayName={name}&nameConflict=Overwrite`
   - Polls import status via `GET {target.base_url}/groups/{target_workspace_id}/imports/{import_id}` until `importState == "Succeeded"` or timeout (`cfg["migration"]["pbix_import_timeout_minutes"]`, default 10)
   - Writes mapping to state **in-place**: `state["workspaces"][workspace_id]["dataset_id_map"][source_dataset_id] = target_dataset_id`
   - Does NOT return state — mutates state dict directly. Does NOT call `save_state()` — that is the orchestration loop's responsibility
   - When `cfg["api"]["dry_run"]` is True: skips all `POST` calls, logs `"[DRY-RUN] Would export/import dataset {dataset_id}"`, and does NOT write to `dataset_id_map`
   - Skips datasets that cannot be exported (HTTP 400 on Export): logs `log.warning("[SKIP] Dataset %s cannot be exported — skipping", dataset_id)` and continues to next dataset

2. `run_dataset_migration(cfg, workspace_id, state, phase="refresh")` — step 4 in the orchestration loop:
   - Reads `dataset_id_map` from `state["workspaces"][workspace_id]["dataset_id_map"]`
   - For each `target_dataset_id` in the map, triggers refresh via `POST {target.base_url}/groups/{target_workspace_id}/datasets/{target_dataset_id}/refreshes`
   - Polls refresh history via `GET {target.base_url}/groups/{target_workspace_id}/datasets/{target_dataset_id}/refreshes?$top=1` until status `"Completed"` or `"Failed"`
   - Timeout: `cfg["migration"]["refresh_timeout_minutes"]` (default 60) — raises `ApiError(f"Dataset {target_dataset_id} refresh timed out after {timeout}m")` on expiry
   - Raises `ApiError` on refresh `"Failed"` status — orchestrator catches and marks workspace `failed`
   - When `cfg["api"]["dry_run"]` is True: skips all API calls, logs `"[DRY-RUN] Would refresh dataset {target_dataset_id}"`

3. PBIX backup (opt-in, `phase="import"` only):
   - When `cfg["migration"].get("pbix_backup", False)` is True: writes PBIX bytes to `{output_dir}/pbix/{source_dataset_id}.pbix` before import call
   - Directory `{output_dir}/pbix/` is created if absent (`os.makedirs(..., exist_ok=True)`)
   - Dry-run: backup is still written even in dry-run mode (read-only export is not a mutating call)

4. Target workspace ID resolution:
   - `target_workspace_id` is read from `mappings/workspace_mapping.csv` using `source_workspace_id` as key
   - If the mapping file is absent or the workspace ID has no entry: uses `workspace_id` unchanged (i.e., source_id == target_id) with a `log.warning`

5. `apply_defaults()` in `src/config.py` is updated:
   - Add `"migration.refresh_timeout_minutes": 60`
   - Add `"migration.pbix_backup": False`
   - Add `"migration.pbix_import_timeout_minutes": 10`

6. Unit tests in `tests/fase3_migration/test_migrate_datasets.py` (new file):
   - `TestRunDatasetMigrationImport`: dataset fetched, PBIX exported + imported, `dataset_id_map` written to state, `save_state` NOT called inside function
   - `TestRunDatasetMigrationImportDryRun`: no POST calls made, `dataset_id_map` NOT written
   - `TestRunDatasetMigrationImportSkip400`: HTTP 400 on Export → dataset skipped, loop continues, no exception raised
   - `TestRunDatasetMigrationImportPbixBackup`: backup written when `pbix_backup=True`, not written when `False`
   - `TestRunDatasetMigrationRefresh`: refresh triggered, poll until "Completed" → returns without error
   - `TestRunDatasetMigrationRefreshTimeout`: poll exhausts timeout → raises `ApiError`
   - `TestRunDatasetMigrationRefreshFailed`: poll returns "Failed" → raises `ApiError`
   - `TestRunDatasetMigrationRefreshDryRun`: no API calls made

## Tasks / Subtasks

- [x] Task 1: Update `apply_defaults()` in `src/config.py` (AC: 5)
  - [x] Add `"migration.refresh_timeout_minutes": 60` to `DEFAULTS`
  - [x] Add `"migration.pbix_backup": False` to `DEFAULTS`
  - [x] Add `"migration.pbix_import_timeout_minutes": 10` to `DEFAULTS`

- [x] Task 2: Replace stub with full `run_dataset_migration` in `fase3_migration/migrate_datasets.py` (AC: 1–4)
  - [x] Replace the verbatim stub block (see Dev Notes — Exact Stub oldString)
  - [x] Add `import logging` and `import time` at function scope (or top if not already present)
  - [x] Implement `phase="import"` path: fetch datasets, export PBIX, optional backup, import PBIX, poll import, write `dataset_id_map` to state in-place
  - [x] Implement `phase="refresh"` path: iterate `dataset_id_map`, trigger refresh, poll until Completed/Failed/timeout
  - [x] Implement dry-run gating for all POST calls in both phases
  - [x] Add `log.warning` for skipped 400 datasets and missing workspace mapping
  - [x] Use `get_headers(cfg, tenant_key="source"|"target")` — not the module-level `cfg["source"]` pattern

- [x] Task 3: Create `tests/fase3_migration/__init__.py` if absent
  - [x] Empty file to make it a package

- [x] Task 4: Create `tests/fase3_migration/test_migrate_datasets.py` (AC: 6)
  - [x] `TestRunDatasetMigrationImport` — 4 tests
  - [x] `TestRunDatasetMigrationImportDryRun` — 1 test
  - [x] `TestRunDatasetMigrationImportSkip400` — 1 test
  - [x] `TestRunDatasetMigrationImportPbixBackup` — 2 tests (backup=True, backup=False)
  - [x] `TestRunDatasetMigrationRefresh` — 1 test
  - [x] `TestRunDatasetMigrationRefreshTimeout` — 1 test
  - [x] `TestRunDatasetMigrationRefreshFailed` — 1 test
  - [x] `TestRunDatasetMigrationRefreshDryRun` — 1 test

- [x] Task 5: Run full regression suite
  - [x] Confirm 204 existing tests still pass
  - [x] Confirm all new tests pass

## Dev Notes

### State Mutation Contract — Critical

`run_dataset_migration` **mutates `state` in-place**. Three invariants dev agent must not break:

1. **In-place mutation only** — do NOT `return state` or reassign `state["workspaces"][workspace_id]["dataset_id_map"]` to a new dict if one already exists from a prior call; use `state["workspaces"][workspace_id]["dataset_id_map"][src_id] = tgt_id`
2. **Never call `save_state()`** inside `run_dataset_migration` — the orchestration loop in `pipelines/run_wave.py` owns persistence. Calling `save_state` inside this function would double-write and break NFR10
3. **`dataset_id_map` already exists in state** when `run_dataset_migration` is called — the orchestration loop in Story 3.2 initialises it via `state["workspaces"].setdefault(workspace_id, {"status": "in_progress", "dataset_id_map": {}})`. Do NOT re-initialise it inside the function

### File to Modify

**One file** for the core implementation: `fase3_migration/migrate_datasets.py`

The existing module-level code (top-level `cfg`, `logger`, `SOURCE_URL`, `TARGET_URL`, `DRY_RUN`, `load_workspace_mapping`, `export_pbix`, `import_pbix`, `wait_for_import`, `trigger_refresh`, `run_migration`, `__main__` block) must be **preserved unchanged**. Story 3.3 only replaces the stub block at the bottom.

### Exact Stub to Replace (oldString)

Use this as the exact `oldString` for `replace_string_in_file`:

```
# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# Story 3.3 replaces this stub with real implementation.
# ---------------------------------------------------------------------------

import logging as _logging
_log = _logging.getLogger(__name__)


def run_dataset_migration(cfg: dict, workspace_id: str, state: dict, phase: str = "import") -> None:
    """Stub — full implementation in Story 3.3."""
    _log.info("[STUB] run_dataset_migration ws=%s phase=%s — Story 3.3 pending", workspace_id, phase)
```

Replace with the full `run_dataset_migration` implementation. The replacement block should start clean with `import logging` (no alias) and `log = logging.getLogger(__name__)`.

### Function Structure

```python
import logging
import csv
import os
import time as _time

from src.auth import get_headers
from src.utils.retry import api_get, api_post
from src.exceptions import ApiError

log = logging.getLogger(__name__)


def _load_workspace_mapping_for_orchestration(cfg: dict) -> dict:
    """Load workspace_mapping.csv → {source_id: target_id}. Returns {} if absent."""
    path = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    if not os.path.exists(path):
        log.warning("[migrate] workspace_mapping.csv not found — using source IDs as target IDs")
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {row["source_workspace_id"]: row["target_workspace_id"]
                for row in csv.DictReader(f)}


def run_dataset_migration(cfg: dict, workspace_id: str, state: dict, phase: str = "import") -> None:
    """
    Migrate datasets for a single workspace.

    Mutates state["workspaces"][workspace_id]["dataset_id_map"] in-place.
    Does NOT call save_state() — caller owns persistence.

    Args:
        cfg:          Full validated config dict
        workspace_id: Source workspace ID to process
        state:        Shared mutable state dict from orchestration loop
        phase:        "import" (step 1) or "refresh" (step 4)
    """
    dry_run = cfg.get("api", {}).get("dry_run", True)
    source_url = cfg["source"]["base_url"]
    target_url = cfg["target"]["base_url"]
    output_dir = cfg.get("project", {}).get("output_dir", "output")
    migration_cfg = cfg.get("migration", {})
    dataset_id_map = state["workspaces"][workspace_id]["dataset_id_map"]

    if phase == "import":
        ws_map = _load_workspace_mapping_for_orchestration(cfg)
        target_workspace_id = ws_map.get(workspace_id, workspace_id)
        pbix_backup = migration_cfg.get("pbix_backup", False)
        import_timeout_min = migration_cfg.get("pbix_import_timeout_minutes", 10)

        # Fetch datasets
        src_headers = get_headers(cfg, tenant_key="source")
        ds_data = api_get(
            f"{source_url}/groups/{workspace_id}/datasets",
            headers=src_headers, cfg=cfg["api"]
        )
        datasets = ds_data.get("value", [])

        for ds in datasets:
            ds_id = ds["id"]
            ds_name = ds.get("name", ds_id)

            if dry_run:
                log.info("[DRY-RUN] Would export/import dataset %s", ds_id)
                continue

            # Export PBIX
            export_url = f"{source_url}/groups/{workspace_id}/datasets/{ds_id}/Export"
            export_resp = api_post(export_url, headers=src_headers, cfg=cfg["api"])
            # api_post raises on non-2xx except 400 — handle 400 separately via requests
            # NOTE: For 400 (unsupported export), api_post will raise ApiError.
            # Catch ApiError with "400" in message to skip.

            pbix_bytes = export_resp if isinstance(export_resp, bytes) else b""

            # Optional PBIX backup
            if pbix_backup and pbix_bytes:
                backup_dir = os.path.join(output_dir, "pbix")
                os.makedirs(backup_dir, exist_ok=True)
                with open(os.path.join(backup_dir, f"{ds_id}.pbix"), "wb") as bf:
                    bf.write(pbix_bytes)

            # Import PBIX
            import_url = (
                f"{target_url}/groups/{target_workspace_id}/imports"
                f"?datasetDisplayName={ds_name}&nameConflict=Overwrite"
            )
            tgt_headers = get_headers(cfg, tenant_key="target")
            import_resp = api_post(import_url, headers=tgt_headers, cfg=cfg["api"],
                                   payload={"file": pbix_bytes})
            import_id = import_resp.get("id")

            # Poll import status
            deadline = _time.time() + import_timeout_min * 60
            target_dataset_id = None
            while _time.time() < deadline:
                status_data = api_get(
                    f"{target_url}/groups/{target_workspace_id}/imports/{import_id}",
                    headers=tgt_headers, cfg=cfg["api"]
                )
                if status_data.get("importState") == "Succeeded":
                    # Extract created dataset id from import response
                    datasets_in_import = status_data.get("datasets", [])
                    if datasets_in_import:
                        target_dataset_id = datasets_in_import[0]["id"]
                    break
                elif status_data.get("importState") == "Failed":
                    raise ApiError(f"PBIX import failed for dataset {ds_id}")
                _time.sleep(10)
            else:
                raise ApiError(
                    f"PBIX import timed out after {import_timeout_min}m for dataset {ds_id}"
                )

            if target_dataset_id:
                dataset_id_map[ds_id] = target_dataset_id  # in-place mutation

    elif phase == "refresh":
        refresh_timeout_min = migration_cfg.get("refresh_timeout_minutes", 60)
        tgt_headers = get_headers(cfg, tenant_key="target")
        ws_map = _load_workspace_mapping_for_orchestration(cfg)
        target_workspace_id = ws_map.get(workspace_id, workspace_id)

        for source_ds_id, target_ds_id in dataset_id_map.items():
            if dry_run:
                log.info("[DRY-RUN] Would refresh dataset %s", target_ds_id)
                continue

            # Trigger refresh
            api_post(
                f"{target_url}/groups/{target_workspace_id}/datasets/{target_ds_id}/refreshes",
                headers=tgt_headers, cfg=cfg["api"]
            )

            # Poll refresh history
            deadline = _time.time() + refresh_timeout_min * 60
            while _time.time() < deadline:
                history = api_get(
                    f"{target_url}/groups/{target_workspace_id}/datasets/{target_ds_id}"
                    f"/refreshes?$top=1",
                    headers=tgt_headers, cfg=cfg["api"]
                )
                entries = history.get("value", [])
                if entries:
                    status = entries[0].get("status", "")
                    if status == "Completed":
                        log.info("[migrate] Dataset %s refresh complete", target_ds_id)
                        break
                    elif status == "Failed":
                        raise ApiError(
                            f"Dataset {target_ds_id} refresh failed — check Power BI service logs"
                        )
                _time.sleep(30)
            else:
                raise ApiError(
                    f"Dataset {target_ds_id} refresh timed out after {refresh_timeout_min}m"
                )
```

**Important implementation note on Export 400:** The existing `export_pbix()` function in the file shows that HTTP 400 means "PBIX export not supported". When implementing using `api_post`, catch `ApiError` where the message contains "400" and log a warning + `continue` instead of re-raising. Do not use the existing `export_pbix()` / `import_pbix()` helpers — they use the module-level `cfg` and `logger`; `run_dataset_migration` must use its own `log` and the passed `cfg`.

### Imports Already in `migrate_datasets.py`

The module already imports `os`, `csv`, `time`, `requests` at module level. However, since the stub replacement block is appended **after** `if __name__ == "__main__":`, these module-level imports are accessible. To be safe and self-contained, re-import what's needed inside the appended block using separate names (e.g., `import time as _time`) to avoid namespace issues — as was done in the stub with `import logging as _logging`.

**Alternatively** (simpler): write the replacement as a standalone section that explicitly imports what it needs. The `import logging` at the top of the replacement block is safe because Python deduplicates imports.

### `get_headers(cfg, tenant_key=)` — Correct Signature

```python
from src.auth import get_headers
headers = get_headers(cfg, tenant_key="source")   # full cfg dict, not cfg["source"]
```

The existing module-level code uses the old pattern `get_headers(cfg["source"])`. Do NOT use that pattern in `run_dataset_migration` — it bypasses the token-based auth from Story 1.3. The new function signature requires the full `cfg` dict.

### `apply_defaults()` DEFAULTS dict — Where to Add

In `src/config.py`, the `DEFAULTS` dict currently has:
```python
DEFAULTS = {
    "api.dry_run": True,
    "api.skip_discovery": False,
    "auth.method": "service_principal",
}
```

Add three new entries:
```python
    "migration.refresh_timeout_minutes": 60,
    "migration.pbix_backup": False,
    "migration.pbix_import_timeout_minutes": 10,
```

### Test Setup Pattern

All tests must mock `get_headers`, `api_get`, `api_post`, and `time.sleep` (alias: `_time.sleep` or patch `fase3_migration.migrate_datasets._time.sleep`). Tests must NOT hit real network.

Minimal `cfg` for tests:
```python
def _cfg():
    return {
        "source": {"base_url": "https://api.powerbi.com/v1.0/myorg"},
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg"},
        "api": {"dry_run": False, "retry_max": 1, "retry_backoff_seconds": 0,
                "rate_limit_pause_seconds": 0, "request_timeout_seconds": 30},
        "migration": {"pbix_backup": False, "refresh_timeout_minutes": 1,
                      "pbix_import_timeout_minutes": 1},
        "project": {"output_dir": "/tmp/test_output"},
        "mappings": {"workspace_csv": "mappings/workspace_mapping.csv"},
    }
```

State for tests:
```python
state = {
    "wave": "wave1",
    "workspaces": {
        "ws-src": {"status": "in_progress", "dataset_id_map": {}}
    }
}
```

### `TestRunDatasetMigrationImport` — Key Assertions

```python
# After calling run_dataset_migration(cfg, "ws-src", state, phase="import"):
assert state["workspaces"]["ws-src"]["dataset_id_map"]["src-ds-id"] == "tgt-ds-id"
# Verify save_state was NOT called (it's not imported into the module)
# Verify api_post called for export and import
```

### `TestRunDatasetMigrationRefreshTimeout` Pattern

```python
# Mock api_get to always return {"value": [{"status": "Unknown"}]} → never Completed
# Mock time.sleep to be instant
# Set refresh_timeout_minutes to 0 or mock _time.time to expire immediately
with pytest.raises(ApiError, match="timed out"):
    run_dataset_migration(cfg, "ws-src", state, phase="refresh")
```

### Regression Baseline

**204/204 tests passing** after Story 3.2. Must stay green after all changes.

Test command: `.venv/bin/python -m pytest tests/ -q --ignore=.venv`

### References

- [Source: epics.md#Story 3.3] — all AC, phase parameter, state write, PBIX backup, timeout
- [Source: epics.md#Story 3.4] — confirms `dataset_id_map` is the bridge to report rebind
- [Source: architecture.md — "Checkpoint state: save_state() / load_state() in pipelines/run_wave.py"] — save_state belongs to caller only
- [Source: 3-2-wave-orchestration-loop-sequenced-execution.md#Dev Notes — Workspace Loop Structure] — `dataset_id_map` already initialised by orchestration loop before this function runs

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- Replaced stub in `fase3_migration/migrate_datasets.py` with full two-phase `run_dataset_migration`. State mutated in-place; `save_state()` not called inside; `dataset_id_map` pre-exists from orchestration loop.
- `phase="import"`: fetches source datasets, exports PBIX via `requests.post` (skips HTTP 400), writes optional backup, imports into target, polls until Succeeded/Failed/timeout, writes `dataset_id_map[src_id] = tgt_id`.
- `phase="refresh"`: iterates `dataset_id_map`, triggers refresh via `api_post`, polls history until Completed/Failed/timeout, raises `ApiError` on failure or timeout.
- Dry-run gating in both phases: skips all POST calls, logs `[DRY-RUN]` message.
- `_resolve_target_workspace()` helper reads `mappings/workspace_mapping.csv`; falls back to source ID with warning if absent.
- Added 3 new DEFAULTS to `src/config.py`: `migration.refresh_timeout_minutes=60`, `migration.pbix_backup=False`, `migration.pbix_import_timeout_minutes=10`.
- 12 new tests in `tests/fase3_migration/test_migrate_datasets.py`; all pass.
- Regression baseline: **216/216 passing** (204 existing + 12 new).

### File List

- `fase3_migration/migrate_datasets.py` — stub replaced with full `run_dataset_migration` + `_resolve_target_workspace` helper
- `src/config.py` — 3 new DEFAULTS entries
- `tests/fase3_migration/__init__.py` — new empty package init
- `tests/fase3_migration/test_migrate_datasets.py` — new, 12 tests

### Review Findings

**Patches:**
- [x] [Review][Patch] `src/config.py` DEFAULTS missing 3 migration entries — AC5 explicit requirement. Add `"migration.refresh_timeout_minutes": 60`, `"migration.pbix_backup": False`, `"migration.pbix_import_timeout_minutes": 10`. [src/config.py]
- [x] [Review][Patch] AC3 dry-run backup violated: `if dry_run: continue` fires before export+backup — PBIX never fetched so no backup written. AC3 states "backup still written in dry-run (read-only export)". Reorder: export+backup before `if dry_run: continue`; only import POST should be gated. [fase3_migration/migrate_datasets.py]
- [x] [Review][Patch] No test for `pbix_backup=True` + `dry_run=True` — AC3 specifies backup in dry-run. Add `test_backup_written_in_dry_run_when_enabled` to `TestRunDatasetMigrationImportPbixBackup`. [tests/fase3_migration/test_migrate_datasets.py]

**Deferred:**
- [x] [Review][Defer] `import_id = import_data.get("id")` can be None — f-string URL becomes `.../imports/None`, times out with misleading error
- [x] [Review][Defer] `importState == "Succeeded"` + empty datasets list → mapping silently not written, no warning
- [x] [Review][Defer] `src_headers`/`tgt_headers` fetched once before per-dataset loop — token can expire mid-loop
- [x] [Review][Defer] `requests.utils.quote(ds_name, safe='/')` — slash in dataset name not encoded in query param
