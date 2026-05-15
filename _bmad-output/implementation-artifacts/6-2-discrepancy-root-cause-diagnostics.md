# Story 6.2: Discrepancy Root-Cause Diagnostics

Status: done

## Story

As an operator,
I want root-cause diagnostics attached to every UAT discrepancy,
So that I can identify whether a mismatch is caused by stale refresh, wrong connection
environment, or an RLS email rule — not just that the numbers differ.

## Acceptance Criteria

1. **`generate_rls_remediation_csv` return signature change** (breaking change, limited scope):
   - Current: `generate_rls_remediation_csv(cfg, output_dir) -> Path | None`
   - New: `generate_rls_remediation_csv(cfg, output_dir) -> tuple[Path | None, dict[str, bool]]`
   - Second element is `rls_flags`: `{dataset_id: True}` for every dataset that had at least one
     email-based violation found by `_scan_rls_violations`. Clean datasets are absent from the dict
     (callers use `.get(ds_id, False)`).
   - Exactly one API scan — `_scan_rls_violations` called once, result used for both CSV write and
     `rls_flags` construction.

2. **`run_wave.py` caller update** — `--validate-only` block:
   ```python
   csv_path, rls_flags = generate_rls_remediation_csv(cfg, output_dir=output_dir)
   ```
   `rls_flags` is stored but not used in the `--validate-only` path itself — it will be passed to
   `run_uat` in Story 6.3/6.4's wave integration. For now, store it so the return type is consumed.

3. **`run_uat` signature update**:
   - Current: `run_uat(cfg, workspace_id, state, target_workspace_id=None) -> list[dict]`
   - New: `run_uat(cfg, workspace_id, state, target_workspace_id=None, rls_flags=None) -> list[dict]`
   - `rls_flags: dict | None` — `None` means pre-flight was not run (operator skipped `--validate-only`).
   - When `rls_flags is None`, `rls_email_flag` = `"UNKNOWN"` — explicitly honest about uncertainty.
   - When `rls_flags` is `{}` (empty dict from a clean scan), `rls_email_flag` = `"NO"`.
   - When `rls_flags.get(ds_id, False)` is `True`, `rls_email_flag` = `"YES"`.

4. **Diagnostic fields added to each row in `run_uat` return value**:

   Each row dict gains four new keys:
   ```
   "last_refresh_source": str   # ISO 8601 timestamp or "UNKNOWN"
   "last_refresh_target": str   # ISO 8601 timestamp or "UNKNOWN"
   "connection_env":      str   # environment tag or "UNKNOWN"
   "rls_email_flag":      str   # "YES" | "NO" | "UNKNOWN"
   ```

   These fields are populated for **all** rows — PASS rows, FAIL rows, and
   `FAIL (MISSING_IN_TARGET)` rows alike. For `MISSING_IN_TARGET`, `last_refresh_target`
   is always `"UNKNOWN"` (no target dataset exists to query).

5. **`last_refresh_source` / `last_refresh_target` — implementation**:
   - Reuse the same `/refreshes?$top=1` endpoint already used in Story 6.1's `_fetch_row_count`.
   - Add a new private function `_fetch_last_refresh(base_url, workspace_id, dataset_id, headers, api_cfg) -> str`:
     - Calls `GET .../datasets/{dataset_id}/refreshes?$top=1`
     - Returns `response["value"][0].get("endTime", "UNKNOWN")` if `value` is non-empty, else `"UNKNOWN"`
     - Returns `"UNKNOWN"` on any exception — never raises
   - `_fetch_last_refresh` is module-level in `uat_compare.py` — tests patch via
     `fase4_uat.uat_compare._fetch_last_refresh`

6. **`connection_env` — implementation**:
   - `connection_mapping.csv` (path from `cfg["mappings"].get("connection_csv", "mappings/connection_mapping.csv")`)
     does **not** have an `environment` column in its current schema. This is a known gap.
   - **MVP approach**: if the CSV has an `environment` column, use `row["environment"]` for the
     matching `dataset_id`; if the column is absent or the dataset has no row in the CSV, return
     `"UNKNOWN"`.
   - Add private function `_lookup_connection_env(dataset_id, connection_csv_path) -> str`:
     - Opens CSV with `csv.DictReader`. If `"environment"` not in `fieldnames` → return `"UNKNOWN"`.
     - If file not found → return `"UNKNOWN"`.
     - If matching `dataset_id` row found and `environment` value is non-empty → return that value.
     - Otherwise → return `"UNKNOWN"`.
   - `_lookup_connection_env` is module-level — tests can call it directly without patching.

7. **Diagnostic fields for `FAIL (MISSING_IN_TARGET)` rows**:
   - `last_refresh_source`: fetched normally (source dataset exists)
   - `last_refresh_target`: always `"UNKNOWN"` (no target dataset)
   - `connection_env`: looked up from CSV using source `dataset_id`
   - `rls_email_flag`: resolved from `rls_flags` as normal

8. **Mock updates required** — three locations (all change `return_value=None` → `return_value=(None, {})`):
   - `tests/fase1_discovery/test_check_rls.py` — `TestGenerateRlsRemediationCsv`
   - `tests/pipelines/test_run_wave.py` — `TestValidateOnly`
   - `tests/fase1_discovery/test_validators.py` — `TestValidateOnlyExitCode`

9. **Unit tests in `tests/fase4_uat/test_uat_compare.py`** — new test class `TestRunUatDiagnostics`:
   - `test_last_refresh_source_populated` — FAIL row has `last_refresh_source` set from mock
   - `test_last_refresh_target_populated` — FAIL row has `last_refresh_target` set from mock
   - `test_connection_env_unknown_when_no_column` — CSV without `environment` column → `"UNKNOWN"`
   - `test_rls_email_flag_yes_when_in_rls_flags` — `rls_flags={"ds-1": True}` → `"YES"`
   - `test_rls_email_flag_no_when_empty_dict` — `rls_flags={}` → `"NO"`
   - `test_rls_email_flag_unknown_when_none` — `rls_flags=None` → `"UNKNOWN"`
   - `test_missing_in_target_last_refresh_target_unknown` — MISSING row → target refresh = `"UNKNOWN"`

   **New test class `TestFetchLastRefresh`**:
   - `test_returns_end_time` — non-empty value list → returns `endTime`
   - `test_returns_unknown_on_empty_list` — empty list → `"UNKNOWN"`
   - `test_returns_unknown_on_exception` — api_get raises → `"UNKNOWN"`

   **New test class `TestLookupConnectionEnv`**:
   - `test_returns_unknown_when_no_env_column` — CSV without `environment` column → `"UNKNOWN"`
   - `test_returns_env_value_when_column_present` — CSV with `environment` column and matching row → value returned

   All new tests patch `fase4_uat.uat_compare.api_get` and `fase4_uat.uat_compare.get_headers`
   where needed. `_lookup_connection_env` is called directly (no patching needed — uses `tmp_path`).

## Dev Notes

### `_fetch_last_refresh` — exact implementation

> **IMPORTANT — do NOT reuse `_fetch_row_count` for this purpose.**
> `_fetch_row_count` uses `$top=100` and returns `len(value)` (a count).
> `_fetch_last_refresh` uses `$top=1` and returns `value[0]["endTime"]` (a timestamp string).
> Two separate functions, two separate intents — do not merge or reuse.

```python
def _fetch_last_refresh(base_url, workspace_id, dataset_id, headers, api_cfg):
    try:
        data = api_get(
            f"{base_url}/groups/{workspace_id}/datasets/{dataset_id}/refreshes",
            headers=headers,
            cfg=api_cfg,
            params={"$top": 1},
        )
        value = data.get("value", [])
        if value:
            return value[0].get("endTime", "UNKNOWN")
        return "UNKNOWN"
    except Exception:
        log.debug("last refresh unavailable for dataset %s", dataset_id)
        return "UNKNOWN"
```

### `_lookup_connection_env` — exact implementation
```python
def _lookup_connection_env(dataset_id, connection_csv_path):
    try:
        with open(connection_csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if "environment" not in (reader.fieldnames or []):
                return "UNKNOWN"
            for row in reader:
                if row.get("dataset_id") == dataset_id:
                    return row["environment"] or "UNKNOWN"
    except FileNotFoundError:
        pass
    return "UNKNOWN"
```

### `rls_email_flag` lookup logic
```python
if rls_flags is None:
    rls_email_flag = "UNKNOWN"
elif rls_flags.get(ds_id, False):
    rls_email_flag = "YES"
else:
    rls_email_flag = "NO"
```

### `generate_rls_remediation_csv` new return shape
```python
# At end of function, before return:
rls_flags = {v["dataset_id"]: True for v in violations}
return out_path, rls_flags          # violations found
# When no violations:
return None, {}
```

### Updated `run_wave.py` validate-only block
```python
csv_path, rls_flags = generate_rls_remediation_csv(cfg, output_dir=output_dir)
if csv_path:
    log.info("RLS remediation CSV written: %s", csv_path)
# rls_flags available for run_uat calls (Stories 6.3/6.4 integration)
```

### connection_mapping.csv schema gap
The `environment` column does not exist in the current `mappings/connection_mapping.csv`.
The `_lookup_connection_env` implementation handles this gracefully — `"UNKNOWN"` is the safe
default. Operators can add the column manually; the function will pick it up without code changes.
Do NOT add the column to the CSV in this story — that is operator data, not code.

### Task Checklist

- [ ] Task 1: Update `fase1_discovery/validators/check_rls.py`
  - [ ] Change `generate_rls_remediation_csv` to return `tuple[Path | None, dict[str, bool]]`
  - [ ] Build `rls_flags` from violations before return: `{v["dataset_id"]: True for v in violations}`
  - [ ] `return None, {}` when no violations

- [ ] Task 2: Update `pipelines/run_wave.py`
  - [ ] Unpack `csv_path, rls_flags = generate_rls_remediation_csv(...)`
  - [ ] Keep `rls_flags` in scope (used in 6.3/6.4 integration)

- [ ] Task 3: Update three mock sites (all `return_value=None` → `return_value=(None, {})`)
  - [ ] `tests/fase1_discovery/test_check_rls.py` — `TestGenerateRlsRemediationCsv` (6 tests)
  - [ ] `tests/pipelines/test_run_wave.py` — `TestValidateOnly` (3 tests)
  - [ ] `tests/fase1_discovery/test_validators.py` — `TestValidateOnlyExitCode` (2 tests)

- [ ] Task 4: Update `fase4_uat/uat_compare.py`
  - [ ] Add `import csv` at top
  - [ ] Add `_fetch_last_refresh(base_url, workspace_id, dataset_id, headers, api_cfg) -> str`
  - [ ] Add `_lookup_connection_env(dataset_id, connection_csv_path) -> str`
  - [ ] Update `run_uat` signature: add `rls_flags=None`
  - [ ] Fetch `last_refresh_source` and `last_refresh_target` per dataset (including MISSING rows)
  - [ ] Lookup `connection_env` via `_lookup_connection_env`
  - [ ] Resolve `rls_email_flag` from `rls_flags`
  - [ ] Add all four fields to every row dict

- [ ] Task 5: Add tests to `tests/fase4_uat/test_uat_compare.py`
  - [ ] `TestFetchLastRefresh` — 3 tests
  - [ ] `TestLookupConnectionEnv` — 2 tests
  - [ ] `TestRunUatDiagnostics` — 7 tests

- [ ] Task 6: Run full regression — expect 269 existing + 12 new = 281 passing

- [ ] Task 7: Update sprint status → `6-2-discrepancy-root-cause-diagnostics: review`

---

### Dev Agent Record

#### Agent Model Used

#### Debug Log References

#### Completion Notes List

#### File List

- `fase1_discovery/validators/check_rls.py` — `generate_rls_remediation_csv` return type changed
- `pipelines/run_wave.py` — unpack tuple from `generate_rls_remediation_csv`
- `tests/fase1_discovery/test_check_rls.py` — 6 mock updates
- `tests/pipelines/test_run_wave.py` — 3 mock updates
- `tests/fase1_discovery/test_validators.py` — 2 mock updates
- `fase4_uat/uat_compare.py` — `_fetch_last_refresh`, `_lookup_connection_env`, `run_uat` updated
- `tests/fase4_uat/test_uat_compare.py` — 12 new tests

---

## Code Review Findings (2026-05-15)

### Patched

1. **Duplicate class definitions in `test_uat_compare.py`** [test_uat_compare.py:183–317] —
   `TestFetchLastRefresh`, `TestLookupConnectionEnv`, `_diag_api_get`, and `TestRunUatDiagnostics`
   were each defined twice. Python silently overwrites class names at import time, so the first
   12 test methods were dead code and never executed. Removed the first (dead) set.

2. **`FileNotFoundError` path in `_lookup_connection_env` untested** [test_uat_compare.py] —
   AC6 requires `"UNKNOWN"` when the CSV file is not found. The `except FileNotFoundError: pass`
   branch existed in the implementation but had no test. Added
   `test_returns_unknown_when_file_not_found` to `TestLookupConnectionEnv`.

### Deferred

- **CSV re-read per dataset in `_lookup_connection_env`** — Already noted in 6-1 deferred work.
  No change.
- **Duplicate log line for CSV written** — `generate_rls_remediation_csv` logs internally and
  `run_wave.py` logs again. Low severity; removing would require plumbing changes to distinguish
  callers.

### Regression

317 / 317 passed, 0 warnings after all patches.
