# Story 6.1: UAT Source/Target State Comparison with Configurable Tolerance

Status: done

## Story

As an operator,
I want to compare source and target tenant asset states after migration with configurable numeric tolerance,
So that I can confirm the migration is correct before decommissioning the source tenant.

## Acceptance Criteria

1. `run_uat(cfg: dict, workspace_id: str, state: dict) -> list[dict]` in `fase4_uat/uat_compare.py`.
   - Current brownfield `uat_compare.py` is fully rewritten — all module-level globals removed.
   - Old `compare_workspace`, `check_refresh_health`, and the old `run_uat(workspace_filter)` are replaced.

2. **Input — state dict:** `state["workspaces"][workspace_id]["dataset_id_map"]` is a `{source_ds_id: target_ds_id}` dict written by `run_dataset_migration` (Story 3.3). `run_uat` reads it to resolve source → target dataset ID.

3. **Per-dataset comparison loop:**
   - `GET {source_url}/groups/{workspace_id}/datasets` → list source datasets
   - For each source dataset `(ds_id, ds_name)`:
     - Look up `target_ds_id = state["workspaces"][workspace_id]["dataset_id_map"].get(ds_id)`
     - If `target_ds_id` is `None` → append row with `result="FAIL (MISSING_IN_TARGET)"`, skip fetch for target
     - Otherwise: call `_fetch_row_count(source_url, workspace_id, ds_id, src_headers, api_cfg)` and `_fetch_row_count(target_url, target_workspace_id, target_ds_id, tgt_headers, api_cfg)`
     - Apply tolerance comparison (see AC 4) and append result row

4. **Tolerance comparison:**
   - `tolerance_pct = cfg.get("uat", {}).get("tolerance_pct", 0)` — default `0` (exact match required)
   - `source_val == target_val` → `result="PASS"`
   - `tolerance_pct > 0` and `abs(source_val - target_val) / max(source_val, 1) <= tolerance_pct` → `result="PASS (within tolerance)"`
   - Otherwise → `result="FAIL"`
   - `FAIL (MISSING_IN_TARGET)` is always `FAIL`, regardless of tolerance

5. **Row count proxy — `_fetch_row_count`:**
   - Signature: `_fetch_row_count(base_url: str, workspace_id: str, dataset_id: str, headers: dict, api_cfg: dict) -> int`
   - Calls `GET {base_url}/groups/{workspace_id}/datasets/{dataset_id}/refreshes?$top=100`
   - Returns `len(response.get("value", []))` — number of refresh records as the numeric comparison proxy
   - If the API call raises any exception, returns `0` and logs `log.debug("row count unavailable: %s", dataset_id)`
   - `_fetch_row_count` is private (module-level, not in class) — tests patch via `fase4_uat.uat_compare._fetch_row_count`

6. **Return value:** `list[dict]` — one row per source dataset. Each row:
   ```
   {
     "dataset_id":        str,   # source dataset ID
     "dataset_name":      str,
     "source_value":      int | None,   # None when MISSING_IN_TARGET
     "target_value":      int | None,   # None when MISSING_IN_TARGET
     "tolerance_applied": float,        # cfg tolerance_pct value (explicit, no silent pass)
     "result":            str,          # "PASS" | "PASS (within tolerance)" | "FAIL" | "FAIL (MISSING_IN_TARGET)"
   }
   ```

7. **Auth:** `get_headers(cfg, tenant_key="source")` and `get_headers(cfg, tenant_key="target")`. Target workspace ID is resolved via `state["workspaces"][workspace_id]["dataset_id_map"]` — the first target_ds_id's workspace is the same as the source (migration maps datasets within a workspace pair). Use `cfg["target"]["base_url"]` for target URL.

8. **No module-level I/O:** No `open("config/config.yaml")` at import time. All config is passed via `cfg` arg.

9. **Unit tests in `tests/fase4_uat/test_uat_compare.py`** (new file):
   - `TestRunUat` class covering:
     - `test_exact_match_pass` — source_val == target_val → `PASS`
     - `test_tolerance_pass` — within tolerance_pct → `PASS (within tolerance)`
     - `test_tolerance_fail_beyond_tolerance` — exceeds tolerance_pct → `FAIL`
     - `test_zero_tolerance_requires_exact_match` — tolerance_pct=0, values differ → `FAIL`
     - `test_missing_in_target` — dataset not in dataset_id_map → `FAIL (MISSING_IN_TARGET)`, source_value and target_value are `None`
   - `TestFetchRowCount` class covering:
     - `test_returns_refresh_count` — mocked API returns 3 refreshes → returns 3
     - `test_returns_zero_on_api_exception` — api_get raises → returns 0
   - All tests patch `fase4_uat.uat_compare.api_get` and `fase4_uat.uat_compare.get_headers`

## Dev Notes

### Target Workspace ID
The wave-level workspace mapping (source_ws_id → target_ws_id) is stored in `mappings/workspace_mapping.csv` and read by `run_connection_repoint`. For `run_uat`, accept `target_workspace_id` as an optional 4th parameter:
```python
def run_uat(cfg: dict, workspace_id: str, state: dict, target_workspace_id: str = None) -> list[dict]:
```
If `target_workspace_id` is `None`, use `workspace_id` as fallback (same workspace ID in both tenants). Tests pass it explicitly.

### State dict shape (for reference)
```python
state = {
    "wave": "wave1",
    "workspaces": {
        "ws-src-1": {
            "status": "complete",
            "dataset_id_map": {
                "src-ds-id-1": "tgt-ds-id-1",
                "src-ds-id-2": "tgt-ds-id-2",
            }
        }
    }
}
```

### Known Limitation — refresh count proxy is capped at 100 (MVP)

`_fetch_row_count` uses `GET .../refreshes?$top=100` and returns `len(value)`.
If a dataset has had more than 100 refreshes, the count is truncated at 100 on both
source and target — the comparison still works symmetrically (both sides capped the
same way), but the absolute value is not the true refresh count.

This is a **known MVP limitation**, not a bug. The Power BI API does not expose
a direct row-count endpoint without an Execute Queries call (which requires
additional permissions). The refresh-history proxy is sufficient for verifying
that datasets were refreshed post-migration. A future story can replace this
with `POST /groups/{id}/datasets/{id}/executeQueries` if exact counts are required.

The log line in `run_uat` must surface this:
```python
log.info("UAT row-count proxy: refresh history count (capped at 100 per dataset, MVP limitation)")
```

### `_fetch_row_count` — exact implementation
```python
def _fetch_row_count(base_url, workspace_id, dataset_id, headers, api_cfg):
    try:
        data = api_get(
            f"{base_url}/groups/{workspace_id}/datasets/{dataset_id}/refreshes",
            headers=headers,
            cfg=api_cfg,
            params={"$top": 100},
        )
        return len(data.get("value", []))
    except Exception:
        log.debug("row count unavailable for dataset %s", dataset_id)
        return 0
```

### Patching in tests
```python
# Patch at module level — not inside function
with patch("fase4_uat.uat_compare.api_get", ...), \
     patch("fase4_uat.uat_compare.get_headers", return_value={}):
    result = run_uat(cfg, "ws-src-1", state)
```

### Task Checklist

- [ ] Task 1: Rewrite `fase4_uat/uat_compare.py`
  - [ ] Remove all module-level globals (cfg load, logger, SOURCE_URL, etc.)
  - [ ] Add module-level imports: `api_get`, `get_headers` (so tests can patch at module level)
  - [ ] Implement `_fetch_row_count(base_url, workspace_id, dataset_id, headers, api_cfg) -> int`
  - [ ] Implement `run_uat(cfg, workspace_id, state, target_workspace_id=None) -> list[dict]`
  - [ ] Keep old functions as dead code with `# DEPRECATED` comment OR remove entirely (prefer remove)

- [ ] Task 2: Create `tests/fase4_uat/__init__.py` (empty, if not present)

- [ ] Task 3: Create `tests/fase4_uat/test_uat_compare.py`
  - [ ] `TestFetchRowCount` — 2 tests
  - [ ] `TestRunUat` — 5 tests

- [ ] Task 4: Run full regression suite — expect 262 existing + 7 new = 269 passing

- [ ] Task 5: Update sprint-status.yaml → `6-1-uat-source-target-state-comparison: review`

---

### Dev Agent Record

#### Agent Model Used

#### Debug Log References

#### Completion Notes List

#### File List

- `fase4_uat/uat_compare.py` — full rewrite (brownfield replaced)
- `tests/fase4_uat/__init__.py` — created if missing
- `tests/fase4_uat/test_uat_compare.py` — new test file (7 tests)

---

## Code Review Findings (2026-05-15)

### Patched

1. **`dataset["id"]` unguarded `KeyError`** [uat_compare.py:~84] —
   Bare `dataset["id"]` raises `KeyError` and aborts the entire loop when the Power BI API returns
   a dataset object without an `"id"` field. Fixed with `.get("id")` + `log.warning` + `continue`,
   matching the defensive pattern in `check_rls.py`.

2. **`endTime: null` → `_fetch_last_refresh` returns `None`** [uat_compare.py:~35] —
   `value[0].get("endTime", "UNKNOWN")` returns `None` when `endTime` is explicitly `null` in the
   API response. Downstream consumers that check `== "UNKNOWN"` silently miss the null case.
   Fixed with `value[0].get("endTime") or "UNKNOWN"`.

### Deferred

- **Silent double-zero false PASS** [uat_compare.py:~13,~113] — When both `_fetch_row_count`
  calls fail and return `0`, `src_val == tgt_val == 0 → "PASS"`, hiding a total outage. This is
  spec-prescribed behavior (AC5 mandates `return 0` on exception). Requires a spec-level change
  to introduce a `"FAIL (FETCH_ERROR)"` result string.
- **CSV re-read per dataset in `_lookup_connection_env`** [uat_compare.py:~44] —
  Opens and scans the full CSV for every dataset in the loop (O(N×M) disk I/O). Pre-loading into
  a dict before the loop would be more efficient. Deferred as performance-only.

### Regression

316 / 316 passed, 0 warnings after all patches.
