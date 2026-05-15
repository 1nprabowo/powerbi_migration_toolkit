# Story 2.1: Tenant Inventory — Workspaces, Reports, Datasets, Connections

Status: done

## Story

As an operator,
I want to run Fase 1 inventory to get a complete picture of all workspaces, reports, datasets, and connections in the source tenant,
so that I can populate `workspace_ids` in config and validate the mapping CSVs before any migration.

## Acceptance Criteria

1. `run_inventory(cfg)` accepts the full config dict — no module-level config load, no `open("config/config.yaml")` at import time
2. All workspaces are fetched with `$top=100` + `@odata.nextLink` pagination loop — no single-page truncation
3. For each workspace: reports, datasets, and datasource connections are fetched
4. My Workspace entries are detected via `GET /groups?$filter=type eq 'PersonalGroup'` — flagged with `is_personal_workspace=True` in output, NOT included in migratable workspace list
5. Output written to `output/inventory_{YYYYMMDD_HHMMSS}.csv` (CSV, not Excel — pandas not required)
6. `log.info` emitted for each workspace processed: workspace_id, name, report count, dataset count
7. A single workspace returning HTTP 403 or timing out is skipped with `log.warning("workspace {workspace_id} skipped: {error}")` — inventory run does NOT abort
8. Skipped workspaces appear in the output CSV with `status=FETCH_FAILED`
9. Final log line reports: `"Inventory complete: {fetched} workspaces fetched, {skipped} skipped"`
10. Unit tests in `tests/fase1_discovery/test_inventory.py` cover: pagination, My Workspace detection, 403 skip behaviour, output CSV written, `run_inventory(cfg)` signature works without config file on disk

## Tasks / Subtasks

- [x] Task 1: Rewrite `fase1_discovery/inventory.py` (AC: 1–9)
  - [x] Remove module-level `open("config/config.yaml")`, `yaml.safe_load`, module-level `cfg`, `logger`, `BASE_URL`, `API_CFG` — move all into `run_inventory(cfg)`
  - [x] Change `run_inventory()` signature to `run_inventory(cfg: dict) -> str`
  - [x] Implement workspace fetch with `$top=100` + `@odata.nextLink` pagination (see Dev Notes)
  - [x] Detect My Workspace via `type == "PersonalGroup"` — flag, do not include in migratable list
  - [x] Per-workspace: fetch reports, datasets, connections; catch HTTP 403 / timeout per workspace
  - [x] Write output to `output/inventory_{ts}.csv` with columns: workspace_id, workspace_name, type, is_personal_workspace, status, report_count, dataset_count, connection_count
  - [x] Update `get_headers` call to new signature: `get_headers(cfg, tenant_key="source")`
  - [x] Update `if __name__ == "__main__"` block to call `src.config` pipeline then `run_inventory(cfg)`
- [x] Task 2: Create `tests/fase1_discovery/__init__.py` and `tests/fase1_discovery/test_inventory.py` (AC: 10)
  - [x] Test pagination: mock API returns two pages of 100 + 1 partial, assert all 201 workspaces collected
  - [x] Test My Workspace detection: workspace with `type="PersonalGroup"` is flagged `is_personal_workspace=True` and absent from migratable list
  - [x] Test 403 skip: workspace that raises HTTP 403 → appears in CSV with `status=FETCH_FAILED`, run continues
  - [x] Test output CSV written to correct path with correct columns
  - [x] Test `run_inventory(cfg)` accepts dict — no config file needed on disk

## Dev Notes

### Current State of `fase1_discovery/inventory.py`

The file has module-level config loading and uses the **old** `get_headers` signature:
```python
headers = get_headers(cfg["source"])   # OLD — breaks with AuthError
```
Story 1.3 changed this to `get_headers(cfg, tenant_key="source")`. **Every call in this file must be updated.**

Also uses `pd.ExcelWriter` with `openpyxl` — replace with CSV output (stdlib `csv` module). Removes dependency on pandas + openpyxl for this module.

### `run_inventory(cfg)` Structure

```python
import csv, os, logging
from datetime import datetime
from src.auth import get_headers
from src.exceptions import ApiError
from src.utils.retry import api_get

log = logging.getLogger(__name__)

def run_inventory(cfg: dict) -> str:
    base_url = cfg["source"]["base_url"]
    api_cfg = cfg["api"]
    output_dir = cfg["project"]["output_dir"]
    os.makedirs(output_dir, exist_ok=True)

    # Fetch all workspaces with pagination
    workspaces = _fetch_all_workspaces(cfg, base_url, api_cfg)

    rows = []
    fetched, skipped = 0, 0

    for ws in workspaces:
        ws_id = ws["id"]
        ws_name = ws.get("name", "Unknown")
        is_personal = ws.get("type") == "PersonalGroup"

        if is_personal:
            rows.append({..., "is_personal_workspace": True, "status": "EXCLUDED"})
            continue  # do not fetch reports/datasets for personal workspaces

        try:
            reports = _fetch_reports(cfg, base_url, api_cfg, ws_id)
            datasets = _fetch_datasets(cfg, base_url, api_cfg, ws_id)
            connections = _fetch_connections(cfg, base_url, api_cfg, ws_id)
            rows.append({..., "status": "OK", ...})
            log.info("[inventory] workspace %s (%s): %d reports, %d datasets, %d connections",
                     ws_name, ws_id, len(reports), len(datasets), len(connections))
            fetched += 1
        except Exception as exc:
            log.warning("[inventory] workspace %s skipped: %s", ws_id, exc)
            rows.append({..., "status": "FETCH_FAILED"})
            skipped += 1

    out_path = _write_csv(rows, output_dir)
    log.info("[inventory] Inventory complete: %d workspaces fetched, %d skipped", fetched, skipped)
    return out_path
```

### Pagination Pattern

Power BI paginates via `@odata.nextLink` OR by count (`< $top`). Use both:

```python
def _fetch_all_workspaces(cfg, base_url, api_cfg):
    headers = get_headers(cfg, tenant_key="source")
    url = f"{base_url}/groups"
    params = {"$top": 100, "$skip": 0}
    all_ws = []
    while True:
        data = api_get(url, headers=headers, cfg=api_cfg, params=params)
        batch = data.get("value", [])
        all_ws.extend(batch)
        if len(batch) < 100:
            break
        params["$skip"] += 100
    return all_ws
```

My Workspace filter for detection only — use `GET /groups?$filter=type eq 'PersonalGroup'` as a separate call if needed, or rely on `ws.get("type") == "PersonalGroup"` in the full workspace list (both approaches acceptable — inline check preferred for simplicity).

### Connections Fetch

```python
def _fetch_connections(cfg, base_url, api_cfg, workspace_id):
    """GET /groups/{id}/datasets then GET /datasets/{id}/datasources per dataset."""
    headers = get_headers(cfg, tenant_key="source")
    datasets = api_get(f"{base_url}/groups/{workspace_id}/datasets",
                       headers=headers, cfg=api_cfg).get("value", [])
    connections = []
    for ds in datasets:
        srcs = api_get(f"{base_url}/datasets/{ds['id']}/datasources",
                       headers=headers, cfg=api_cfg).get("value", [])
        connections.extend(srcs)
    return connections
```

### CSV Output Schema

Columns in exact order:
```
workspace_id, workspace_name, type, is_personal_workspace, status,
report_count, dataset_count, connection_count
```

`status` values: `"OK"` | `"FETCH_FAILED"` | `"EXCLUDED"` (personal workspace)

### `if __name__ == "__main__"` Block

Update to use the Story 1.2 config pipeline:
```python
if __name__ == "__main__":
    from src.config import load_yaml, apply_defaults, validate_config
    cfg = load_yaml("config/config.yaml")
    apply_defaults(cfg)
    validate_config(cfg)
    out = run_inventory(cfg)
    print(f"Inventory saved to: {out}")
```

### `get_headers` — Breaking Change from Story 1.3

**Old (broken):**
```python
headers = get_headers(cfg["source"])
```
**New (correct):**
```python
headers = get_headers(cfg, tenant_key="source")
```

Every helper function (`_fetch_all_workspaces`, `_fetch_reports`, `_fetch_datasets`, `_fetch_connections`) must use the new signature. There are NO exceptions.

### Test Structure

```python
# tests/fase1_discovery/test_inventory.py
import pytest, csv, os
from unittest.mock import patch, MagicMock
from fase1_discovery.inventory import run_inventory

def _cfg(tmp_path):
    return {
        "source": {
            "tenant_id": "src-tid", "client_id": "cid",
            "client_secret": "sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
            "base_url": "https://api.powerbi.com/v1.0/myorg",
        },
        "auth": {"method": "service_principal"},
        "api": {"retry_max": 1, "retry_backoff_seconds": 0,
                "rate_limit_pause_seconds": 0, "request_timeout_seconds": 5,
                "dry_run": True, "skip_discovery": False},
        "project": {"name": "test", "log_dir": str(tmp_path), "output_dir": str(tmp_path)},
    }
```

Mock `src.auth.get_headers` at `fase1_discovery.inventory.get_headers` and `src.utils.retry.api_get` at `fase1_discovery.inventory.api_get`.

### `tests/fase1_discovery/__init__.py`

Create empty file — needed for the package.

### What NOT to Do

- Do NOT keep `pandas` / `openpyxl` in this file — use stdlib `csv` module
- Do NOT use module-level `open("config/config.yaml")` — all config comes through `cfg` parameter
- Do NOT call `get_headers(cfg["source"])` — use `get_headers(cfg, tenant_key="source")`
- Do NOT abort the entire run when a single workspace fails — catch per-workspace, log, record `FETCH_FAILED`
- Do NOT fetch reports/datasets for `PersonalGroup` workspaces — flag and skip immediately
- Do NOT implement `skip_discovery` logic here — that is handled in `run_wave_fn()` in `pipelines/run_wave.py`

### Regression Guard

After implementation, run:
```
.venv/bin/python -m pytest tests/ -v --ignore=.venv
```
Expected: all existing 96 tests pass + new `tests/fase1_discovery/test_inventory.py` tests.

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

None

### Completion Notes List

- Removed module-level config load, pandas, openpyxl, `setup_logger` from `inventory.py` — now zero import-time side effects
- All `get_headers` calls updated to new signature: `get_headers(cfg, tenant_key="source")`
- Old no-arg `run_inventory()` and helper functions (`get_workspaces`, `get_reports`, `get_datasets`) replaced with param-accepting equivalents
- CSV output replaces Excel — stdlib `csv` only
- Pagination via `$top`/`$skip` loop (stops when `len(batch) < 100`)
- PersonalGroup detection inline via `ws.get("type") == "PersonalGroup"`
- Per-workspace exception catch → `FETCH_FAILED` row, run continues
- 11 tests written across 4 test classes; regression baseline 96 → 107 (all passing)

### File List

- `fase1_discovery/inventory.py` — fully rewritten
- `tests/fase1_discovery/__init__.py` — created (empty)
- `tests/fase1_discovery/test_inventory.py` — created (11 tests)

### Review Findings

- [x] [Review][Patch] ws["id"] KeyError aborts entire run outside try/except — changed to ws.get("id") with None guard + continue [inventory.py]
- [x] [Review][Patch] _fetch_connections redundantly re-fetches datasets — signature changed to accept datasets list; caller passes already-fetched list [inventory.py]
- [x] [Review][Patch] Personal workspaces not counted — added excluded counter; final log now: "fetched, skipped, excluded" [inventory.py]
- [x] [Review][Defer] Stale token risk in _fetch_all_workspaces pagination loop — get_headers called once before loop; long runs may expire mid-pagination [inventory.py:54] — deferred; token lifetime is 1hr; realistic tenant page count is <10; low risk
- [x] [Review][Defer] Unbounded pagination loop — no circuit-breaker for runaway or pathological API responses [inventory.py:22] — deferred; Power BI tenant cap ~1000 workspaces; memory risk negligible
- [x] [Review][Defer] _write_csv failure after full collection loses all rows — no partial-save recovery [inventory.py:121] — deferred; disk error mid-run is operator infra problem; out of MVP scope
- [x] [Review][Defer] Workspace/dataset IDs interpolated into URLs without validation — SSRF if API response is tampered [inventory.py:36,57] — deferred; tool runs in trusted operator environment; not a network-exposed service
