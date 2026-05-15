---
title: 'Fix UAT connection CSV pre-load (eliminate per-dataset file scan)'
type: 'bugfix'
created: '2026-05-15'
status: 'done'
route: 'one-shot'
---

## Intent

**Problem:** `_lookup_connection_env` was called inside the `run_uat` dataset loop, opening and scanning the full `connection_mapping.csv` file for every dataset (O(datasets × rows)). Additionally, the "silent false PASS" deferred item was found to be already resolved in the existing implementation — `_fetch_row_count` returns `None` (not `0`) on exception and `run_uat` already emits `"FAIL (FETCH_ERROR)"` for `None` values.

**Approach:** Add `_load_connection_env_map(path) -> dict` to pre-load the CSV once into a `{dataset_id: environment}` dict before the loop. Replace the per-dataset `_lookup_connection_env` call with a `dict.get(ds_id, "UNKNOWN")` lookup. Keep `_lookup_connection_env` intact (it has direct test coverage).

## Suggested Review Order

1. [fase4_uat/uat_compare.py](../../fase4_uat/uat_compare.py) — new `_load_connection_env_map` function and `run_uat` call site
2. [tests/fase4_uat/test_uat_compare.py](../../tests/fase4_uat/test_uat_compare.py) — new `TestLoadConnectionEnvMap` class (4 cases)
3. [_bmad-output/implementation-artifacts/deferred-work.md](deferred-work.md) — Goal A section removed
