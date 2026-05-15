# Story 3.5: Dashboard Tile Datasource Rebind

Status: done

## Context

Story 3.4 (`run_dashboard_migration`) was implemented with a gap: tile rebinding was
validated against `dataset_id_map` but never executed. The original assumption (a PATCH
endpoint for tiles) was confirmed **wrong** by pre-story API research (2026-05-15).

**API Research Summary** (do not re-research — facts are confirmed):

| Candidate endpoint | Status |
|---|---|
| `PATCH /groups/{grp}/dashboards/{dash}/tiles/{tile}` | **Does not exist** |
| `DELETE tile` | **Does not exist** — tiles cannot be individually deleted |
| `POST /datasets/{id}/Default.UpdateDatasources` | Exists but operates on dataset connection strings, not tile bindings |
| `POST /groups/{grp}/dashboards/{dash}/tiles/{tile}/Clone` | **Correct mechanism** — `targetModelId` rebinds tile to a different dataset |

**Architectural consequence**: The current "clone whole dashboard then loop over tiles"
approach leaves tiles permanently bound to source-workspace datasets because:
- There is no PATCH to update an existing tile's dataset binding
- There is no DELETE to remove the incorrectly-bound tile after the fact

The only working approach is **create empty target dashboard → clone each tile from
source with `targetModelId` at clone time**.

---

## Story

As an operator,
I want dashboard tiles to be rebound to their corresponding target-tenant datasets
immediately when the dashboard is migrated,
so that migrated dashboards render live data from the target tenant without broken tile links.

---

## Acceptance Criteria

### AC 1 — Empty target dashboard creation

`run_dashboard_migration` creates the target dashboard via `Add Dashboard In Group` instead
of `Clone Dashboard`:

- Calls `POST {target_url}/groups/{target_workspace_id}/dashboards` with body
  `{"name": dashboard["displayName"]}`
- Reads `target_dashboard_id` from the response JSON (`response["id"]`)
- Dry-run gate: when `cfg["api"]["dry_run"]` is True, skips this call and logs
  `"[DRY-RUN] Would create dashboard {dashboard_name} in workspace {target_workspace_id}"`

### AC 2 — Tile cloning with dataset rebind (tiles with `datasetId`)

For each tile in the source dashboard that has a non-None `datasetId`:

- Looks up `target_dataset_id = dataset_id_map[source_dataset_id]`
- If `source_dataset_id` is absent from `dataset_id_map`: raises
  `ApiError(f"No target dataset ID found for source dataset {source_dataset_id} — dataset migration may have failed")`
  (same error text as current code — no change to error semantics)
- Calls `POST {source_url}/groups/{workspace_id}/dashboards/{source_dashboard_id}/tiles/{tile_id}/Clone`
  with body:
  ```json
  {
    "targetDashboardId": "<target_dashboard_id>",
    "targetWorkspaceId": "<target_workspace_id>",
    "targetModelId": "<target_dataset_id>"
  }
  ```
- Uses `src_headers` (source-tenant auth) for this call — the Clone Tile endpoint is called
  on the **source** workspace
- Dry-run gate: when `cfg["api"]["dry_run"]` is True, skips the clone call and logs
  `"[DRY-RUN] Would clone tile {tile_id} rebound to dataset {target_dataset_id}"`

### AC 3 — Tile cloning without rebind (tiles without `datasetId`)

For each tile in the source dashboard with `datasetId` absent or None (image tiles, web
tiles, text tiles):

- Calls `POST {source_url}/groups/{workspace_id}/dashboards/{source_dashboard_id}/tiles/{tile_id}/Clone`
  with body:
  ```json
  {
    "targetDashboardId": "<target_dashboard_id>",
    "targetWorkspaceId": "<target_workspace_id>"
  }
  ```
- No `targetModelId` in the payload — tile cloned as-is
- No error raised
- Dry-run gate: when `cfg["api"]["dry_run"]` is True, skips the clone call and logs
  `"[DRY-RUN] Would clone tile {tile_id} (no dataset binding)"`

### AC 4 — Existing function contracts preserved

- `run_dashboard_migration(cfg, workspace_id, state, audit=None)` signature unchanged
- Function does NOT call `save_state()` — orchestration loop owns persistence
- Function does NOT return state — mutates in place (no new state writes needed)
- `get_headers(cfg, tenant_key="source"|"target")` call convention unchanged
- `ApiError` propagates to orchestration loop — workspace marked `failed` by caller
- `audit.log(...)` call at function entry preserved (already present; do not remove)

### AC 5 — Unit tests updated and passing

All tests in `tests/fase3_migration/test_migrate_dashboards.py` updated to match the
new "create empty dashboard + clone tiles" approach:

**Tests that must pass after the change:**

1. `TestRunDashboardMigrationHappyPath::test_dashboard_create_post_called`
   — `api_post` first call hits `POST .../dashboards` (not `.../Clone`)
   — response mock returns `{"id": "dash-tgt-1", "displayName": "SalesDashboard"}`

2. `TestRunDashboardMigrationHappyPath::test_tile_clone_post_called_with_target_model_id`
   — second `api_post` call hits `POST .../tiles/tile-1/Clone` with `targetModelId: "ds-tgt-1"`
   — `targetDashboardId` equals `"dash-tgt-1"` from the create response

3. `TestRunDashboardMigrationTileNoDataset::test_no_dataset_tile_cloned_without_model_id`
   — `api_post` second call hits `.../tiles/tile-img/Clone` without `targetModelId` key
   — no error raised even with empty `dataset_id_map`

4. `TestRunDashboardMigrationMissingDatasetId::test_missing_tile_dataset_raises_api_error`
   — `ApiError` raised with text `"No target dataset ID found for source dataset ds-src-1"`
   — error must trigger before the Clone Tile call

5. `TestRunDashboardMigrationDryRun::test_no_post_calls_in_dry_run`
   — `api_post` not called at all in dry-run mode

All 5 existing test classes must pass. Replace stale assertions
(`assert "/dashboards/dash-1/Clone" in url`) with assertions matching the new call pattern.
Do not delete test classes — update them.

---

## Tasks

- [x] Task 1: Refactor `run_dashboard_migration` in `fase3_migration/migrate_dashboards.py` (AC 1–4)
  - [x] Replace `POST .../dashboards/{dashboard_id}/Clone` with `POST .../dashboards` (Add Dashboard)
  - [x] Read `target_dashboard_id` from response: `response["id"]`
  - [x] Replace the "validate only" tile loop with Clone Tile In Group calls
  - [x] Tiles with `datasetId`: include `targetModelId` in payload
  - [x] Tiles without `datasetId`: clone without `targetModelId`
  - [x] Dry-run gates: one for create dashboard, one for each tile clone
  - [x] `ApiError` raise on missing `dataset_id_map` entry — preserve exact error text
  - [x] Keep `audit.log(...)` entry call, `_resolve_target_workspace`, `get_headers` usage

- [x] Task 2: Update `tests/fase3_migration/test_migrate_dashboards.py` (AC 5)
  - [x] Update `TestRunDashboardMigrationHappyPath`: mock `api_post` with `_post_side_effect`; assert second call URL contains `/tiles/tile-1/Clone` and payload has `targetModelId`
  - [x] Update `TestRunDashboardMigrationTileNoDataset`: assert Clone Tile called without `targetModelId` key in payload
  - [x] Update `TestRunDashboardMigrationMissingDatasetId`: error still raised (same text)
  - [x] Update `TestRunDashboardMigrationDryRun`: `api_post.assert_not_called()` unchanged
  - [x] Updated `TestRunDashboardMigrationMultipleDashboards` and `TestRunDashboardMigrationWorkspaceMapping` consistent with new approach

- [x] Task 3: Run regression suite
  - [x] `python -m pytest tests/ -x -q` — 378 passed, 0 regressions
  - [x] All 17 dashboard tests pass

---

## Dev Notes

### Call order inside the function (after refactor)

```
for dashboard in dashboards:
    # 1. Create empty target dashboard
    tgt_dash = api_post(POST .../dashboards, headers=tgt_headers, payload={"name": name})
    target_dashboard_id = tgt_dash["id"]

    # 2. Fetch source tiles
    tiles = api_get(GET .../tiles, headers=src_headers)

    # 3. Clone each tile
    for tile in tiles:
        if tile["datasetId"]:
            # validate map, raise ApiError if missing
            api_post(POST .../tiles/{id}/Clone, headers=src_headers, payload={
                "targetDashboardId": target_dashboard_id,
                "targetWorkspaceId": target_workspace_id,
                "targetModelId": target_dataset_id,
            })
        else:
            api_post(POST .../tiles/{id}/Clone, headers=src_headers, payload={
                "targetDashboardId": target_dashboard_id,
                "targetWorkspaceId": target_workspace_id,
            })
```

### Auth header note

`Clone Tile In Group` is called on the **source workspace** URL with **source-tenant headers**
(`src_headers`). The `targetWorkspaceId` in the body tells the API where to place the clone.

### `targetReportId` — out of scope

Tiles with `reportId` (pinned from a specific report page) ideally also pass `targetReportId`
so the tile links back to the migrated report. This is NOT in scope for this story because
`run_report_migration` does not write a `report_id_map` to state. Omitting `targetReportId`
means the tile renders its pinned visual correctly (bound to target dataset via `targetModelId`)
but does not deep-link to the target-workspace report. This is a known, documented limitation.
Address in a follow-up story if report deep-linking matters to stakeholders.

### Test mock pattern for `api_post` with two call types

Use `side_effect` with a list to return different values per call:

```python
mpost.side_effect = [
    {"id": "dash-tgt-1", "displayName": "SalesDashboard"},  # create dashboard
    {},                                                        # clone tile
]
```

Or use a `side_effect` function keyed on the URL:

```python
def _post_side(url, headers, cfg, payload=None):
    if "/tiles/" in url:
        return {}
    return {"id": "dash-tgt-1", "displayName": "SalesDashboard"}
mpost.side_effect = _post_side
```

### Files modified by this story

| File | Action |
|---|---|
| `fase3_migration/migrate_dashboards.py` | Refactor `run_dashboard_migration` |
| `tests/fase3_migration/test_migrate_dashboards.py` | Update existing tests |

No other files need changes. `run_wave.py` calls `run_dashboard_migration` with the same
signature — no change needed there.

---

## Dev Agent Record

### File List

- `fase3_migration/migrate_dashboards.py` — refactored
- `tests/fase3_migration/test_migrate_dashboards.py` — updated

### Change Log

- 2026-05-15: Replaced dashboard Clone approach with Add Dashboard + Clone Tile In Group with `targetModelId`. 17 dashboard tests updated; 378 total tests pass.

### Completion Notes

Replaced `POST .../dashboards/{id}/Clone` with `POST .../dashboards` (Add Dashboard) — reads `target_dashboard_id` from response. Each tile is then individually cloned via `POST .../tiles/{id}/Clone` with `targetModelId` (bound tiles) or without (image/web tiles). Dry-run skips all POSTs. `ApiError` on missing `dataset_id_map` entry preserved with exact error text. 378/378 tests pass.

### Review Findings

- [x] [Review][Defer] Orphaned target dashboard on mid-tile failure [migrate_dashboards.py] — deferred, pre-existing (same rollback gap as connection repointing)
- [x] [Review][Defer] `response["id"]` KeyError on unexpected Add Dashboard response [migrate_dashboards.py:~104] — deferred, pre-existing pattern across codebase
