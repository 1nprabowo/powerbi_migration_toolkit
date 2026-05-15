# Story 5.1: Workspace Access Assignment Migration

Status: done

## Story

As an operator,
I want workspace user roles and permissions migrated from source to target tenant,
so that the right users have the right access in the target environment without manual re-assignment.

## Acceptance Criteria

1. `run_access_assignment(cfg, workspace_id)` added to `fase3_migration/assign_access.py` as an
   orchestration-facing function (same section pattern as `run_connection_repoint`):
   - Loads `user_access_matrix.csv` via `cfg["mappings"]["user_access_csv"]`
   - Filters rows where `row["target_workspace_id"] == target_workspace_id` (resolved from source
     `workspace_id` via `workspace_mapping.csv` using the same `_resolve_target_ws` pattern)
   - For each filtered row: `api_post` to `{target_base_url}/groups/{target_workspace_id}/users`
     with payload `{"identifier": group_object_id, "groupUserAccessRight": role, "principalType": "Group"}`
   - No `state` parameter — access assignment is stateless and idempotent

2. Idempotency:
   - Re-assigning a group that already has the role returns HTTP 200 (Power BI returns 200, not 409)
   - `api_post` succeeds silently on re-run — no special handling needed
   - `--resume-wave` can safely re-invoke this function

3. "Group not found" handling:
   - Power BI returns HTTP 400 or 404 when the group does not exist in the target tenant
   - Catch `requests.HTTPError`; if `exc.response.status_code in (400, 404)` → treat as not found:
     `log.warning("Group %s not found in target tenant — skipped", group_display_name)`
   - Skipped groups recorded in `output/access_skipped_{workspace_id}_{ts}.csv` with columns:
     `target_workspace_id`, `group_object_id`, `group_display_name`, `role`, `reason`
   - Migration continues — skipped groups do not abort the workspace
   - Note: AC says "User {upn}" but the CSV uses `group_display_name` as the identifier —
     use `group_display_name` in the log message (groups, not individual users)

4. Dry-run:
   `log.info("[DRY-RUN] Would assign %s as %s to workspace %s", group_display_name, role, target_workspace_id)`
   — no `api_post` call, no skipped CSV written

5. `run_access_assignment` uses:
   - `get_headers(cfg, tenant_key="target")` from `src.auth`
   - `api_post` from `src.utils.retry`
   - No raw `requests` calls

6. `run_access_assignment` is wired into `pipelines/run_wave.py` orchestration loop as a new step
   after dashboard migration (before `status = "complete"`):
   ```python
   # Step 7: assign access
   run_access_assignment(cfg, workspace_id)
   ```
   Import added: `from fase3_migration.assign_access import run_access_assignment`

7. Unit tests in `tests/fase3_migration/test_assign_access.py`:
   - `TestSuccessfulAssignment`: valid CSV row → `api_post` called with correct URL and payload
   - `TestSkippedGroupLogAndCsv`: `api_post` raises HTTP 404 → `log.warning` emitted + skipped CSV written
   - `TestDryRunGates`: dry_run=True → `api_post` NOT called, DRY-RUN log emitted
   - `TestIdempotentRerun`: calling function twice with same workspace succeeds (no exception, `api_post` called twice)
   - `TestMissingCsvRaisesError`: missing `user_access_matrix.csv` → `FileNotFoundError` or `ApiError`
   - `TestNoRowsForWorkspace`: CSV has rows for a different workspace → `api_post` NOT called (no-op)

## Tasks / Subtasks

- [x] Task 1: Add `run_access_assignment(cfg, workspace_id)` to `fase3_migration/assign_access.py` (AC: 1–5)
  - [x] Section-level aliased imports: `_get_headers`, `_api_post`, `_requests`
  - [x] Load and filter CSV by resolved `target_workspace_id`
  - [x] Per-row `api_post` with correct payload (headers acquired per-row, after dry-run gate)
  - [x] Catch `requests.HTTPError` with `.response.status_code in (400, 404)` → skip + log.warning
  - [x] Write skipped CSV if any skipped (live mode only)
  - [x] Dry-run gate per row

- [x] Task 2: Wire `run_access_assignment` into `pipelines/run_wave.py` loop (AC: 6)
  - [x] Import added to `run_wave.py`
  - [x] Step 7 added after `run_dashboard_migration`, before `status = "complete"`

- [x] Task 3: Write tests (AC: 7)
  - [x] Create `tests/fase3_migration/test_assign_access.py`
  - [x] 6 test cases (see AC: 7)

- [x] Task 4: Run full regression suite
  - [x] 243 existing tests still pass (249/249 — 6 new tests added)
  - [x] All new tests pass

### Review Findings

- [ ] [Review][Patch] `row["target_workspace_id"]` unguarded in `_resolve_target_ws_access` — blank value not validated [assign_access.py:~209] — Direct bracket access raises `KeyError` if column absent; a blank value silently produces an empty target ID used in all subsequent filtering. Use `.get()` and validate non-empty before returning.
- [ ] [Review][Patch] `row["group_object_id"]` and `row["role"]` unguarded — `KeyError` mid-loop aborts run [assign_access.py:~265-267] — Missing CSV columns raise an opaque `KeyError` that aborts the entire workspace with no diagnostic. Validate required columns on load.
- [ ] [Review][Patch] HTTP 400 conflated with 404 as "group not found" — masks payload bugs [assign_access.py:~295] — A 400 can indicate a malformed request (wrong `principalType`, bad payload schema). Silently treating it as "not found" hides payload construction bugs and writes misleading skipped CSV entries. Separate the two status codes; log 400 as a warning with a distinct message.
- [ ] [Review][Patch] Audit stub fires before CSV gate with wrong outcome values — never updated [assign_access.py:~215-228] — `audit.log(response_code=0, result="stub")` fires unconditionally at entry before any work. If `FileNotFoundError` is raised, a ghost stub entry is written. Actual success/skip/failure outcome is never recorded. Move audit call after gates, or remove and let the orchestrator handle audit.
- [ ] [Review][Patch] `skipped[0].keys()` as CSV fieldnames is fragile [assign_access.py:~315] — Key order depends on insertion order; future changes silently reorder or drop columns. Use a hardcoded fieldnames list.
- [ ] [Review][Patch] `TestSkippedGroupLogAndCsv` only tests 404, not 400 — AC3 half-uncovered [test_assign_access.py:~65] — AC3 explicitly names `status_code in (400, 404)`. Add a second parametrized case for HTTP 400.
- [ ] [Review][Patch] No test for non-400/404 `HTTPError` being re-raised [test_assign_access.py] — The `else: raise` branch has zero coverage. Add a test injecting a 500 `HTTPError` and assert it propagates.
- [x] [Review][Defer] `_get_headers` called per-row inside loop — token fetched O(n) times [assign_access.py:~276] — deferred, pre-existing — Acquire token once before loop. Minor perf issue, no correctness impact; pattern matches rest of codebase.
- [x] [Review][Defer] `datetime.now()` timezone-naive in skipped CSV filename [assign_access.py:~310] — deferred, pre-existing — Same issue as audit.py (already fixed there). Apply same fix here in a follow-up.
- [x] [Review][Defer] Silent fallback when `workspace_mapping.csv` absent produces no-op with no error [assign_access.py:~202] — deferred, pre-existing — Matches pattern in `_resolve_target_workspace` and `_resolve_target_ws_access` across all migration steps. Addressed holistically if ever changed.

## Dev Notes

### Exact Insertion Point — `assign_access.py`

Append the orchestration-facing section at the **bottom** of the file, after the existing
`if __name__ == "__main__": run_assign_access()` block. Pattern mirrors `repoint_connections.py`:

```python
# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# ---------------------------------------------------------------------------

import logging as _logging
import requests as _requests
from src.auth import get_headers as _get_headers
from src.utils.retry import api_post as _api_post

_log_access = _logging.getLogger(__name__)


def _resolve_target_ws_access(cfg: dict, workspace_id: str) -> str:
    """Return target workspace ID from workspace_mapping.csv, or workspace_id if not found."""
    mapping_path = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    if not os.path.exists(mapping_path):
        return workspace_id
    with open(mapping_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("source_workspace_id") == workspace_id:
                return row["target_workspace_id"]
    return workspace_id


def run_access_assignment(cfg: dict, workspace_id: str) -> None:
    """
    Assign workspace groups to target tenant for a single workspace.

    Idempotent — safe to re-run. No state parameter needed.
    Skips groups not found in target tenant (HTTP 400/404) with a warning.
    Dry-run: logs [DRY-RUN] lines, skips api_post calls.
    """
    csv_path = cfg.get("mappings", {}).get("user_access_csv", "mappings/user_access_matrix.csv")
    if not os.path.exists(csv_path):
        raise FileNotFoundError(
            f"User access matrix not found: {csv_path}"
        )

    with open(csv_path, newline="", encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f))

    target_workspace_id = _resolve_target_ws_access(cfg, workspace_id)
    rows = [r for r in all_rows if r.get("target_workspace_id") == target_workspace_id]

    if not rows:
        _log_access.info(
            "[access] No access rows for workspace %s (target: %s) — skipping",
            workspace_id, target_workspace_id,
        )
        return

    dry_run = cfg.get("api", {}).get("dry_run", True)
    target_base_url = cfg["target"]["base_url"]
    headers = _get_headers(cfg, tenant_key="target")
    output_dir = cfg.get("project", {}).get("output_dir", "output")
    skipped = []

    for row in rows:
        group_id = row["group_object_id"]
        group_name = row.get("group_display_name", group_id)
        role = row["role"]

        if dry_run:
            _log_access.info(
                "[DRY-RUN] Would assign %s as %s to workspace %s",
                group_name, role, target_workspace_id,
            )
            continue

        url = f"{target_base_url}/groups/{target_workspace_id}/users"
        payload = {
            "identifier": group_id,
            "groupUserAccessRight": role,
            "principalType": "Group",
        }

        try:
            _api_post(url, headers=headers, cfg=cfg.get("api", {}), payload=payload)
            _log_access.info(
                "[access] Assigned %s as %s to workspace %s", group_name, role, target_workspace_id
            )
        except _requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in (400, 404):
                _log_access.warning(
                    "Group %s not found in target tenant — skipped", group_name
                )
                skipped.append({
                    "target_workspace_id": target_workspace_id,
                    "group_object_id": group_id,
                    "group_display_name": group_name,
                    "role": role,
                    "reason": f"HTTP {status} — group not found in target tenant",
                })
            else:
                raise

    # Write skipped CSV (live mode only, only if any skipped)
    if skipped:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        os.makedirs(output_dir, exist_ok=True)
        skip_path = os.path.join(output_dir, f"access_skipped_{workspace_id}_{ts}.csv")
        with open(skip_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=skipped[0].keys())
            writer.writeheader()
            writer.writerows(skipped)
        _log_access.warning(
            "[access] %d group(s) skipped for workspace %s — see %s",
            len(skipped), workspace_id, skip_path,
        )
```

> **`datetime` import**: `assign_access.py` already imports `datetime` at module level for
> `run_assign_access()`. The orchestration section can use it directly.

### `api_post` raises on 4xx — Catching HTTPError

`api_post` calls `resp.raise_for_status()` internally (via `_request`). A 400 or 404 from Power BI
raises `requests.HTTPError`. The catch pattern:

```python
except _requests.HTTPError as exc:
    status = exc.response.status_code if exc.response is not None else None
    if status in (400, 404):
        # group not found → skip
    else:
        raise  # unexpected 4xx → propagate
```

Do NOT swallow unexpected 4xx errors (e.g. 401 unauthorized, 403 forbidden).

### Wiring into `run_wave.py`

**Import to add** (alongside other `fase3_migration` imports):
```python
from fase3_migration.assign_access import run_access_assignment
```

**Step 7 insertion** — replace this block in the workspace loop:
```python
            # Step 6: migrate dashboards
            run_dashboard_migration(cfg, workspace_id, state)

            state["workspaces"][workspace_id]["status"] = "complete"
```

With:
```python
            # Step 6: migrate dashboards
            run_dashboard_migration(cfg, workspace_id, state)

            # Step 7: assign access
            run_access_assignment(cfg, workspace_id)

            state["workspaces"][workspace_id]["status"] = "complete"
```

### Test Setup Pattern

```python
import os, csv, pytest
import requests
from unittest.mock import patch, MagicMock
from fase3_migration.assign_access import run_access_assignment

CSV_CONTENT = (
    "target_workspace_id,group_object_id,group_display_name,role\n"
    "ws-tgt,grp-obj-1,SG-PBI-Admin,Admin\n"
)

def _cfg(dry_run=True, user_csv="mappings/user_access_matrix.csv"):
    return {
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg",
                   "tenant_id": "t-tid", "client_id": "t-cid", "client_secret": "t-sec"},
        "api": {"dry_run": dry_run, "retry_max": 1, "retry_backoff_seconds": 0,
                "rate_limit_pause_seconds": 0, "request_timeout_seconds": 30},
        "mappings": {
            "user_access_csv": user_csv,
            "workspace_csv": "mappings/workspace_mapping.csv",
        },
        "project": {"output_dir": str(tmp_path)},  # pass tmp_path from fixture
    }

def _write_user_csv(tmp_path, content=CSV_CONTENT):
    p = tmp_path / "user_access_matrix.csv"
    p.write_text(content)
    return str(p)

def _write_ws_csv(tmp_path, src="ws-src", tgt="ws-tgt"):
    p = tmp_path / "workspace_mapping.csv"
    p.write_text(f"source_workspace_id,target_workspace_id\n{src},{tgt}\n")
    return str(p)
```

For the HTTPError mock:
```python
mock_exc = requests.HTTPError(response=MagicMock(status_code=404))
patch("fase3_migration.assign_access._api_post", side_effect=mock_exc)
```

### `_resolve_target_ws_access` — Naming

Use `_resolve_target_ws_access` (not `_resolve_target_ws`) to avoid name collision if both
`repoint_connections` and `assign_access` are ever imported together. Each module owns its own
private resolver. The pattern is identical; only the name differs.

### Regression Baseline

**243/243 tests passing** after Story 4.3. Must stay green.

Test command: `.venv/bin/python -m pytest tests/ -q --ignore=.venv`

### References

- [epics.md#Story 5.1] — AC, api_post, idempotency, skipped CSV
- [fase3_migration/assign_access.py] — existing module (append to bottom)
- [fase3_migration/repoint_connections.py] — section pattern to follow
- [src/utils/retry.py#api_post] — returns dict, raises on 4xx
- [pipelines/run_wave.py lines ~256–260] — step 6→complete insertion point

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- `run_access_assignment` appended to bottom of `fase3_migration/assign_access.py` (orchestration section pattern).
- `_get_headers` called per-row inside the live-mode branch (after dry-run `continue`) — avoids auth call in dry-run, which would fail without real credentials.
- `headers = _get_headers(...)` inside loop (not before loop) — deviation from CS skeleton; necessary because dry-run should not call auth at all.
- Skipped CSV written only when `skipped` list is non-empty and in live mode.
- Step 7 wired into `run_wave.py` between `run_dashboard_migration` and `status = "complete"`.
- Regression baseline: **249/249 passing** (243 existing + 6 new).

### File List

- `fase3_migration/assign_access.py` — `run_access_assignment` function + `_resolve_target_ws_access` helper appended
- `pipelines/run_wave.py` — step 7 added; `run_access_assignment` import added
- `tests/fase3_migration/test_assign_access.py` — new test file (6 tests)
