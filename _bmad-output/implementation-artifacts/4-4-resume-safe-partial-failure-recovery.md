# Story 4.4: Resume-Safe Partial Failure Recovery

Status: review

## Context

This is a stabilization addendum story created after the main implementation sprint completed.
It bundles the highest-value operational hardening items from deferred work:

1. **Orphaned target dashboard on mid-tile failure**
2. **Connection repoint resume safety**
3. **Gateway remap audit logging parity**

### Pre-story API Verification (2026-05-15)

Power BI dashboard metadata is **not sufficient** to detect migration-created orphan dashboards from
remote API state alone.

Verified docs:
- `GET /groups/{groupId}/dashboards`
- `GET /groups/{groupId}/dashboards/{dashboardId}`
- `POST /groups/{groupId}/dashboards`

Practical fields returned are limited to:
- `id`
- `displayName`
- `embedUrl`
- `isReadOnly`

There is **no reliable metadata** for:
- `createdAt`
- `createdBy`
- migration correlation ID / tag
- tile count on dashboard object
- incomplete / partially populated status

**Design implication:** orphan dashboard recovery must be driven by **persisted checkpoint state**,
with API used only to verify that a known `target_dashboard_id` still exists.

---

## Story

As an operator,
I want the migration wave to resume safely after mid-loop failures in gateway, connection,
and dashboard steps,
so that re-runs do not duplicate dashboard tiles, restart completed repoints blindly, or lose
traceability for gateway remap execution.

---

## Acceptance Criteria

### AC 1 — Dashboard clone progress is checkpointed in workspace state

`run_dashboard_migration(cfg, workspace_id, state, audit=None)` persists enough progress in
`state["workspaces"][workspace_id]` to resume safely after a failure during the per-dashboard tile loop.

Minimum required tracked data per source dashboard:
- `target_dashboard_id`
- source dashboard ID
- completed tile progress sufficient to avoid duplicate tile clones on resume

Acceptable representations include either:
- a set/list of completed source tile IDs, or
- an ordered progress marker that is sufficient to skip already-cloned tiles deterministically

The story must **not** rely on remote dashboard metadata alone to infer partial progress.

### AC 2 — Dashboard resume reuses known target dashboard by stored ID

When rerunning a workspace after an earlier failure in `run_dashboard_migration`:
- if checkpoint state already contains a `target_dashboard_id` for a given source dashboard,
  the function does **not** create a new empty target dashboard
- instead, it verifies existence of that dashboard by ID in the target workspace and resumes tile cloning
- if the stored target dashboard ID no longer exists, the function raises an actionable `ApiError`
  explaining that checkpoint state is inconsistent with the target tenant and the operator must decide
  whether to clean up and rerun

### AC 3 — Dashboard tile clone resume does not duplicate already cloned tiles

When a failure occurs after one or more tile clone calls succeed but before the dashboard finishes:
- a later rerun resumes from checkpointed tile progress
- tile clones already recorded as complete are skipped
- remaining tiles continue cloning into the same stored target dashboard
- no second empty dashboard is created for the same source dashboard
- dry-run behavior remains non-mutating and does not persist fake completed tile progress

### AC 4 — Connection repoint progress is checkpointed and resume-safe

`run_connection_repoint(cfg, workspace_id, state, audit=None)` records progress in
`state["workspaces"][workspace_id]` such that reruns after a mid-loop failure do not blindly restart
from the first dataset.

Required behavior:
- per-dataset repoint completion is tracked in checkpoint state
- rerun skips datasets already marked successfully repointed
- unrepointed datasets continue processing in deterministic order
- existing gateway gate behavior remains unchanged
- dry-run remains non-mutating and does not mark datasets as repointed

### AC 5 — Gateway remap emits audit log parity with sibling orchestration steps

`run_gateway_remap(cfg, workspace_id, state, audit=None)` emits exactly one `audit.log(...)` call when
`audit` is not None, aligned with existing step patterns such as:
- `run_dataset_migration`
- `run_connection_repoint`
- `run_report_migration`
- `run_dashboard_migration`
- `run_access_assignment`

Existing gateway remap functional behavior must remain unchanged.

### AC 6 — Checkpoint persistence remains owned by orchestration loop

None of the modified phase functions call `save_state()` directly.
All new resume metadata is stored by mutating the shared `state` dict in-place; persistence remains
owned by `pipelines/run_wave.py` in the existing `finally: save_state(...)` path.

### AC 7 — Tests cover partial-failure recovery behavior

Required test coverage:

1. `tests/fase3_migration/test_migrate_dashboards.py`
- dashboard create is skipped on resume when checkpoint already contains `target_dashboard_id`
- completed tile(s) are skipped on resume
- missing stored target dashboard ID in target tenant raises actionable `ApiError`
- no duplicate tile clone calls occur across simulated failure + rerun flow

2. `tests/fase3_migration/test_repoint_connections.py`
- repointed datasets are skipped on rerun
- unrepointed datasets continue processing
- simulated mid-loop failure followed by rerun results in exactly-once repoint per dataset

3. `tests/fase3_migration/test_gateway_remap.py`
- when `audit` is provided, `audit.log()` is called exactly once

4. Regression gate
- full `python -m pytest tests/ -x -q` passes after implementation

---

## Tasks

- [x] Task 1: Add dashboard recovery progress state to `fase3_migration/migrate_dashboards.py` (AC 1–3, 6)
  - [x] Define per-dashboard recovery structure under `state["workspaces"][workspace_id]`
  - [x] Persist `target_dashboard_id` immediately after successful Add Dashboard call
  - [x] Persist per-tile completion markers after successful tile clone calls
  - [x] Reuse stored `target_dashboard_id` on rerun instead of creating a new dashboard
  - [x] Verify stored target dashboard exists before resuming
  - [x] Raise actionable `ApiError` if stored dashboard ID is missing remotely
  - [x] Keep dry-run non-mutating

- [x] Task 2: Add connection repoint resume progress to `fase3_migration/repoint_connections.py` (AC 4, 6)
  - [x] Define per-dataset repoint completion markers under workspace state
  - [x] Record completion only after successful repoint call
  - [x] Skip already completed datasets on rerun
  - [x] Keep gateway gating and CSV validation behavior unchanged
  - [x] Keep dry-run non-mutating

- [x] Task 3: Add gateway remap audit parity in `pipelines/run_wave.py` (AC 5)
  - [x] Add one `audit.log(...)` call in `run_gateway_remap` when `audit` is provided
  - [x] Mirror sibling step pattern closely

- [x] Task 4: Update tests for recovery and audit parity (AC 7)
  - [x] Extend `tests/fase3_migration/test_migrate_dashboards.py`
  - [x] Extend `tests/fase3_migration/test_repoint_connections.py`
  - [x] Update `tests/fase3_migration/test_gateway_remap.py`
  - [x] Run full regression suite

---

## Dev Notes

### State design constraint

Do not invent a metadata-only orphan detection heuristic based on dashboard name or list ordering.
Checkpoint state is the authoritative recovery source. Remote API is used only to verify existence of
an already-known `target_dashboard_id`.

### Dashboard resume design constraint

Simply storing `target_dashboard_id` is not enough. The implementation must also store tile progress.
Otherwise a rerun will clone tiles into the same dashboard a second time, creating duplicates.

### Connection resume design constraint

Connection repoint currently iterates `dataset_id_map.items()`. Resume logic must preserve a stable
and deterministic skip policy across reruns. The simplest acceptable design is per-source-dataset or
per-target-dataset completion markers stored in workspace state.

### Suggested state shape

One acceptable shape is:

```python
state["workspaces"][workspace_id]["dashboard_recovery"] = {
    "<source_dashboard_id>": {
        "target_dashboard_id": "<uuid>",
        "completed_tile_ids": ["tile-1", "tile-2"]
    }
}

state["workspaces"][workspace_id]["connection_repoint_progress"] = {
    "completed_source_dataset_ids": ["ds-src-1", "ds-src-2"]
}
```

Exact structure may differ, but it must be readable, checkpoint-serializable JSON, and directly usable
on rerun without extra remote inference.

### Files expected to change

- `fase3_migration/migrate_dashboards.py`
- `fase3_migration/repoint_connections.py`
- `pipelines/run_wave.py`
- `tests/fase3_migration/test_migrate_dashboards.py`
- `tests/fase3_migration/test_repoint_connections.py`
- `tests/fase3_migration/test_gateway_remap.py`

### Related deferred items absorbed by this story

- Orphaned target dashboard on mid-tile failure
- Partial repoint state after mid-loop network exception
- `run_gateway_remap` does not call `audit.log()`

## Dev Agent Record

### File List

- `fase3_migration/migrate_dashboards.py` — added checkpoint-driven dashboard recovery and tile resume skipping
- `fase3_migration/repoint_connections.py` — added per-dataset repoint progress tracking and resume skipping
- `pipelines/run_wave.py` — added `audit.log()` parity for `run_gateway_remap`
- `tests/fase3_migration/test_migrate_dashboards.py` — added resume recovery tests for dashboard reuse, tile skipping, and inconsistent checkpoint handling
- `tests/fase3_migration/test_repoint_connections.py` — added resume progress tests for repoint skipping and completion marker persistence
- `tests/fase3_migration/test_gateway_remap.py` — tightened audit behavior to `assert_called_once()`

### Change Log

- 2026-05-15: Implemented resume-safe partial failure recovery for dashboard migration and connection repointing, plus gateway remap audit parity.

### Completion Notes

- Dashboard recovery now stores `target_dashboard_id` plus `completed_tile_ids` under workspace state and reuses the stored dashboard on rerun after verifying existence by ID.
- Connection repoint now stores `completed_source_dataset_ids` under workspace state and skips already completed datasets on rerun.
- `run_gateway_remap` now emits one audit log entry when `audit` is provided, matching sibling orchestration steps.
- Validation: focused recovery/audit tests passed, then full regression suite passed with `382 passed`.
