# Story 2.2: Connection Audit & Dependency Map

Status: done

## Story

As an operator,
I want a connection audit that maps every dataset connection to its gateway and data source,
So that I can validate `connection_mapping.csv` is complete and identify unmapped gateways before running a wave.

## Acceptance Criteria

1. `run_connection_audit(cfg: dict) -> str` in `fase1_discovery/connection_audit.py` accepts the full config dict — no module-level config load, no `open("config/config.yaml")` at import time
2. `run_connection_audit(cfg)` locates the most recent `inventory_*.csv` in `cfg["project"]["output_dir"]`; if none found, raises `ConfigError("Inventory output not found. Run Fase 1 inventory first.")`
3. For each non-EXCLUDED workspace in the inventory CSV, `GET /groups/{workspace_id}/datasets` is called, then `GET /groups/{workspace_id}/datasets/{dataset_id}/datasources` per dataset
4. Each datasource is cross-referenced against `mappings/gateway_mapping.csv` — `gateway_status` is `MAPPED` (gateway_id found in mapping), `UNMAPPED` (gateway_id present but no mapping row), or `NO_GATEWAY` (no gateway_id on the datasource)
5. If `mappings/gateway_mapping.csv` does not exist, all connections with a `gateway_id` are treated as `UNMAPPED` — no crash, no `ConfigError`
6. Output written to `output/connection_audit_{YYYYMMDD_HHMMSS}.csv` with columns: `workspace_id, workspace_name, dataset_id, dataset_name, datasource_id, gateway_id, gateway_name, connection_string, datasource_type, gateway_status`
7. A single workspace or dataset that raises an exception during fetch is logged with `log.warning` and skipped — the audit run does NOT abort
8. `run_dependency_map(cfg: dict) -> str` in `fase1_discovery/dependency_map.py` accepts full config dict — no module-level config, no `open(...)` at import time
9. `run_dependency_map(cfg)` locates the most recent `connection_audit_*.csv` in `cfg["project"]["output_dir"]`; if none found, raises `ConfigError("Connection audit output not found. Run connection audit first.")`
10. `run_dependency_map(cfg)` produces `output/dependency_map_{YYYYMMDD_HHMMSS}.csv` with columns: `workspace_id, workspace_name, dataset_id, dataset_name, total_connections, unmapped_gateways, mapped_gateways, no_gateway, risk_level`
11. `risk_level` is `HIGH` when `unmapped_gateways > 0`, `MEDIUM` when `total_connections > 5` and no unmapped, `LOW` otherwise
12. Unit tests in `tests/fase1_discovery/test_connection_audit.py` cover: no inventory raises `ConfigError`, gateway MAPPED/UNMAPPED/NO_GATEWAY status, missing `gateway_mapping.csv` handled gracefully, output CSV written with correct columns, workspace fetch failure skips workspace without aborting

## Tasks / Subtasks

- [x] Task 1: Rewrite `fase1_discovery/connection_audit.py` (AC: 1–7)
  - [x] Remove module-level `open("config/config.yaml")`, `yaml.safe_load`, module-level `cfg`, `logger`, `BASE_URL`, `API_CFG` — all state into `run_connection_audit(cfg)`
  - [x] Remove `pandas`, `argparse`, `openpyxl` imports — stdlib `csv`, `glob`, `os`, `logging` only
  - [x] Implement `_find_latest_inventory(output_dir)` — glob `inventory_*.csv`, sort, return last; raise `ConfigError` if empty
  - [x] Implement `_load_workspace_ids(inventory_path)` — read inventory CSV, exclude rows where `status` is `EXCLUDED` or `FETCH_FAILED`
  - [x] Implement `_load_gateway_mapping(mappings_dir)` — read `gateway_mapping.csv` if it exists, return dict keyed by `source_gateway_id`; return empty dict if file absent
  - [x] Implement `_fetch_datasets_for_workspace(cfg, base_url, workspace_id)` and `_fetch_datasources_for_dataset(cfg, base_url, workspace_id, dataset_id)` — both call `get_headers(cfg, tenant_key="source")`
  - [x] Implement `_write_audit_csv(rows, output_dir)` — timestamped CSV, `connection_audit_{ts}.csv`
  - [x] Implement `run_connection_audit(cfg)` — orchestrates above helpers, per-workspace/dataset try/except with log.warning, returns CSV path
  - [x] Remove old `audit_connections(inventory_path)` function and `classify_connection()` helper entirely
  - [x] Keep `if __name__ == "__main__"` block calling `src.config` pipeline then `run_connection_audit(cfg)`

- [x] Task 2: Rewrite `fase1_discovery/dependency_map.py` (AC: 8–11)
  - [x] Remove module-level `open(...)`, `yaml.safe_load`, pandas, `argparse` — stdlib only
  - [x] Implement `_find_latest_audit(output_dir)` — glob `connection_audit_*.csv`, raise `ConfigError` if none
  - [x] Implement `run_dependency_map(cfg)` — reads audit CSV, groups by `(workspace_id, dataset_id)`, computes counts and `risk_level`, writes `dependency_map_{ts}.csv`
  - [x] Remove old `build_dependency_map(inventory_path)` function
  - [x] Keep `if __name__ == "__main__"` calling config pipeline then `run_dependency_map(cfg)`

- [x] Task 3: Create `mappings/gateway_mapping.csv` stub (AC: 4–5)
  - [x] Create with header + one FILL_ row: `source_gateway_id,source_gateway_name,target_gateway_id,target_gateway_name`

- [x] Task 4: Write `tests/fase1_discovery/test_connection_audit.py` (AC: 12)
  - [x] `TestInventoryNotFound` — no `inventory_*.csv` in output_dir → `ConfigError`
  - [x] `TestGatewayMapped` — datasource with `gateway_id` that exists in `gateway_mapping.csv` → `gateway_status=MAPPED`
  - [x] `TestGatewayUnmapped` — datasource with `gateway_id` not in mapping → `gateway_status=UNMAPPED`
  - [x] `TestNoGateway` — datasource with no `gateway_id` → `gateway_status=NO_GATEWAY`
  - [x] `TestMissingGatewayMappingFile` — `gateway_mapping.csv` absent → no crash, gateways treated as UNMAPPED
  - [x] `TestCsvOutputColumns` — output CSV has all 10 expected columns
  - [x] `TestWorkspaceFetchFailureSkipped` — workspace dataset fetch raises exception → audit continues, other workspaces still processed
  - [x] `TestNoDiskConfig` — `run_connection_audit(cfg)` runs with dict only, no config file on disk

## Dev Notes

### Current State of Files Being Rewritten

**`fase1_discovery/connection_audit.py` (current — bad):**
```python
# module-level — crashes on import if config/config.yaml missing
with open("config/config.yaml") as f:
    cfg = yaml.safe_load(f)
# old get_headers signature — broken since Story 1.3
headers = get_headers(cfg["source"])
# pandas/openpyxl output — not installed
import pandas as pd
# entry point signature — takes excel path, not cfg
def audit_connections(inventory_path: str) -> str
```
All of this is replaced. The old `classify_connection()` helper (connection_category, auth_category, risk_flag) is also removed — Story 2.2 uses `gateway_status` (MAPPED/UNMAPPED/NO_GATEWAY) instead.

**`fase1_discovery/dependency_map.py` (current — bad):**
```python
# module-level config load crash + old signature
with open("config/config.yaml") as f:
    cfg = yaml.safe_load(f)
# reads from Excel inventory — incompatible with Story 2.1 CSV output
df_reports = pd.read_excel(inventory_path, sheet_name="Reports")
# entry point takes excel path, not cfg
def build_dependency_map(inventory_path: str) -> str
```
All replaced. Dependency map now reads from `connection_audit_*.csv`, not from inventory Excel.

### New `connection_audit.py` Structure

```python
"""
fase1_discovery/connection_audit.py — Connection & Gateway Audit
"""
import csv
import os
import logging
from datetime import datetime
from glob import glob

from src.auth import get_headers
from src.utils.retry import api_get
from src.exceptions import ConfigError

log = logging.getLogger(__name__)

_AUDIT_COLUMNS = [
    "workspace_id", "workspace_name", "dataset_id", "dataset_name",
    "datasource_id", "gateway_id", "gateway_name", "connection_string",
    "datasource_type", "gateway_status",
]


def _find_latest_inventory(output_dir: str) -> str:
    files = sorted(glob(os.path.join(output_dir, "inventory_*.csv")))
    if not files:
        raise ConfigError("Inventory output not found. Run Fase 1 inventory first.")
    return files[-1]


def _load_gateway_mapping(mappings_dir: str) -> dict:
    """Returns {source_gateway_id: row_dict}. Empty dict if file absent."""
    path = os.path.join(mappings_dir, "gateway_mapping.csv")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return {row["source_gateway_id"]: row for row in csv.DictReader(f)}


def _load_workspace_ids(inventory_path: str) -> list:
    with open(inventory_path) as f:
        return [
            {"workspace_id": r["workspace_id"], "workspace_name": r["workspace_name"]}
            for r in csv.DictReader(f)
            if r.get("status") not in ("EXCLUDED", "FETCH_FAILED")
        ]


def _fetch_datasets_for_workspace(cfg, base_url, workspace_id):
    headers = get_headers(cfg, tenant_key="source")
    data = api_get(f"{base_url}/groups/{workspace_id}/datasets",
                   headers=headers, cfg=cfg["api"])
    return data.get("value", [])


def _fetch_datasources_for_dataset(cfg, base_url, workspace_id, dataset_id):
    headers = get_headers(cfg, tenant_key="source")
    data = api_get(f"{base_url}/groups/{workspace_id}/datasets/{dataset_id}/datasources",
                   headers=headers, cfg=cfg["api"])
    return data.get("value", [])


def _write_audit_csv(rows: list, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(output_dir, f"connection_audit_{ts}.csv")
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_AUDIT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


def run_connection_audit(cfg: dict) -> str:
    output_dir = cfg["project"]["output_dir"]
    base_url = cfg["source"]["base_url"]

    inventory_path = _find_latest_inventory(output_dir)
    log.info("[conn_audit] Using inventory: %s", inventory_path)

    gateway_map = _load_gateway_mapping("mappings")
    log.info("[conn_audit] Loaded %d gateway mappings", len(gateway_map))

    workspaces = _load_workspace_ids(inventory_path)
    log.info("[conn_audit] Auditing %d workspaces", len(workspaces))

    rows = []
    for ws in workspaces:
        workspace_id = ws["workspace_id"]
        workspace_name = ws["workspace_name"]

        try:
            datasets = _fetch_datasets_for_workspace(cfg, base_url, workspace_id)
        except Exception as exc:
            log.warning("[conn_audit] Skipping workspace %s: %s", workspace_id, exc)
            continue

        for ds in datasets:
            dataset_id = ds.get("id", "")
            dataset_name = ds.get("name", "Unknown")

            try:
                datasources = _fetch_datasources_for_dataset(
                    cfg, base_url, workspace_id, dataset_id
                )
            except Exception as exc:
                log.warning("[conn_audit] Skipping dataset %s: %s", dataset_id, exc)
                continue

            for src in datasources:
                gateway_id = src.get("gatewayId") or ""
                gateway_name = src.get("gatewayName") or ""
                conn = src.get("connectionDetails", {})
                connection_string = conn.get("server") or conn.get("url") or ""

                if not gateway_id:
                    gateway_status = "NO_GATEWAY"
                elif gateway_id in gateway_map:
                    gateway_status = "MAPPED"
                else:
                    gateway_status = "UNMAPPED"
                    log.warning("[conn_audit] Unmapped gateway %s (%s) for dataset %s",
                                gateway_id, gateway_name, dataset_id)

                rows.append({
                    "workspace_id": workspace_id,
                    "workspace_name": workspace_name,
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "datasource_id": src.get("datasourceId", ""),
                    "gateway_id": gateway_id,
                    "gateway_name": gateway_name,
                    "connection_string": connection_string,
                    "datasource_type": src.get("datasourceType", ""),
                    "gateway_status": gateway_status,
                })

    out_path = _write_audit_csv(rows, output_dir)
    unmapped = sum(1 for r in rows if r["gateway_status"] == "UNMAPPED")
    log.info("[conn_audit] Audit complete: %d connections, %d unmapped gateways",
             len(rows), unmapped)
    return out_path


if __name__ == "__main__":
    from src.config import load_yaml, apply_defaults, validate_config
    cfg = load_yaml("config/config.yaml")
    apply_defaults(cfg)
    validate_config(cfg)
    out = run_connection_audit(cfg)
    print(f"Connection audit saved to: {out}")
```

### New `dependency_map.py` Structure

```python
"""
fase1_discovery/dependency_map.py — Dataset→Connection→Gateway Dependency Map
"""
import csv
import os
import logging
from collections import defaultdict
from datetime import datetime
from glob import glob

from src.exceptions import ConfigError

log = logging.getLogger(__name__)

_DEP_COLUMNS = [
    "workspace_id", "workspace_name", "dataset_id", "dataset_name",
    "total_connections", "unmapped_gateways", "mapped_gateways", "no_gateway",
    "risk_level",
]


def _find_latest_audit(output_dir: str) -> str:
    files = sorted(glob(os.path.join(output_dir, "connection_audit_*.csv")))
    if not files:
        raise ConfigError(
            "Connection audit output not found. Run connection audit first."
        )
    return files[-1]


def _write_dep_csv(rows: list, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(output_dir, f"dependency_map_{ts}.csv")
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_DEP_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


def run_dependency_map(cfg: dict) -> str:
    output_dir = cfg["project"]["output_dir"]
    audit_path = _find_latest_audit(output_dir)
    log.info("[dep_map] Using audit: %s", audit_path)

    groups = defaultdict(lambda: {
        "workspace_name": "", "dataset_name": "",
        "total": 0, "unmapped": 0, "mapped": 0, "no_gateway": 0,
    })

    with open(audit_path) as f:
        for row in csv.DictReader(f):
            key = (row["workspace_id"], row["dataset_id"])
            g = groups[key]
            g["workspace_name"] = row["workspace_name"]
            g["dataset_name"] = row["dataset_name"]
            g["total"] += 1
            status = row.get("gateway_status", "")
            if status == "UNMAPPED":
                g["unmapped"] += 1
            elif status == "MAPPED":
                g["mapped"] += 1
            elif status == "NO_GATEWAY":
                g["no_gateway"] += 1

    rows = []
    for (ws_id, ds_id), g in groups.items():
        if g["unmapped"] > 0:
            risk = "HIGH"
        elif g["total"] > 5:
            risk = "MEDIUM"
        else:
            risk = "LOW"
        rows.append({
            "workspace_id": ws_id,
            "workspace_name": g["workspace_name"],
            "dataset_id": ds_id,
            "dataset_name": g["dataset_name"],
            "total_connections": g["total"],
            "unmapped_gateways": g["unmapped"],
            "mapped_gateways": g["mapped"],
            "no_gateway": g["no_gateway"],
            "risk_level": risk,
        })

    out_path = _write_dep_csv(rows, output_dir)
    log.info("[dep_map] Dependency map complete: %d dataset entries → %s", len(rows), out_path)
    return out_path


if __name__ == "__main__":
    from src.config import load_yaml, apply_defaults, validate_config
    cfg = load_yaml("config/config.yaml")
    apply_defaults(cfg)
    validate_config(cfg)
    out = run_dependency_map(cfg)
    print(f"Dependency map saved to: {out}")
```

### `get_headers` — Correct Signature (Breaking Change from Story 1.3)

```python
# CORRECT (Story 1.3 onward)
headers = get_headers(cfg, tenant_key="source")

# WRONG — old signature, raises TypeError/AuthError
headers = get_headers(cfg["source"])
```

Every helper in `connection_audit.py` must use the correct signature.

### Inventory CSV Format (from Story 2.1)

The inventory CSV has these columns (no individual dataset/report IDs):
```
workspace_id, workspace_name, type, is_personal_workspace, status, report_count, dataset_count, connection_count
```
Rows with `status=EXCLUDED` (PersonalGroup) or `status=FETCH_FAILED` must be skipped in `_load_workspace_ids()`. The connection audit re-fetches datasets from the API using `workspace_id`.

### `gateway_mapping.csv` — New Stub File

Create `mappings/gateway_mapping.csv` with:
```csv
source_gateway_id,source_gateway_name,target_gateway_id,target_gateway_name
FILL_SOURCE_GATEWAY_ID,FILL_SOURCE_GATEWAY_NAME,FILL_TARGET_GATEWAY_ID,FILL_TARGET_GATEWAY_NAME
```
The `_load_gateway_mapping("mappings")` helper reads this file keyed by `source_gateway_id`. FILL_ sentinel rows will not match any real gateway_id, so real gateways will be UNMAPPED until operators populate the file. This is expected behaviour.

### Test Fixture Pattern

```python
import csv, os, pytest
from unittest.mock import patch

def _cfg(tmp_path):
    return {
        "source": {
            "tenant_id": "src-tid", "client_id": "src-cid", "client_secret": "src-sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
            "base_url": "https://api.powerbi.com/v1.0/myorg",
        },
        "auth": {"method": "service_principal"},
        "api": {
            "retry_max": 1, "retry_backoff_seconds": 0,
            "rate_limit_pause_seconds": 0, "request_timeout_seconds": 5,
            "dry_run": True, "skip_discovery": False,
        },
        "project": {"name": "test", "log_dir": str(tmp_path), "output_dir": str(tmp_path)},
    }


def _write_inventory(tmp_path, rows):
    """Write a minimal inventory CSV for testing."""
    path = tmp_path / "inventory_20260512_000000.csv"
    cols = ["workspace_id", "workspace_name", "type", "is_personal_workspace",
            "status", "report_count", "dataset_count", "connection_count"]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)
    return str(path)
```

Mock targets:
- `fase1_discovery.connection_audit.get_headers` → return `{"Authorization": "Bearer tok"}`
- `fase1_discovery.connection_audit.api_get` → side_effect dispatching on URL

### `api_get` Signature Reminder

```python
# From src/utils/retry.py
def api_get(url: str, headers: dict, cfg: dict, params: dict = None) -> dict:
```
Always pass `cfg=cfg["api"]` — not `cfg` directly.

### Output File Locations

```
output/
  inventory_{ts}.csv          # Story 2.1 — input for this story
  connection_audit_{ts}.csv   # Story 2.2 — produced by run_connection_audit()
  dependency_map_{ts}.csv     # Story 2.2 — produced by run_dependency_map()
```
Both files use `datetime.now().strftime("%Y%m%d_%H%M%S")` timestamp — same pattern as all other outputs.

### Regression Baseline

Before starting, run:
```
.venv/bin/python -m pytest tests/ -v --ignore=.venv
```
Expected: **107 tests passing** (96 original + 11 from Story 2.1).

After implementation, total should be `107 + new Story 2.2 tests`.

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

None

### Completion Notes List

- Removed module-level config load, pandas, openpyxl, argparse from both `connection_audit.py` and `dependency_map.py` — zero import-time side effects
- All `get_headers` calls use correct Story 1.3 signature: `get_headers(cfg, tenant_key="source")`
- Old `audit_connections(inventory_path)`, `classify_connection()` (Excel+pandas), `build_dependency_map(inventory_path)` functions removed
- `connection_audit.py`: new flow — find latest inventory CSV → load gateway mapping → load non-excluded workspaces → fetch datasets+datasources per workspace → tag MAPPED/UNMAPPED/NO_GATEWAY → write CSV
- `dependency_map.py`: new flow — find latest connection_audit CSV → group by (workspace_id, dataset_id) → compute risk_level → write CSV
- `mappings/gateway_mapping.csv` stub created with FILL_ sentinel row
- 12 tests written across 7 test classes; regression baseline 107 → 119 (all passing)
- `_load_gateway_mapping` returns empty dict (not error) when file absent — tested explicitly
- Excluded (EXCLUDED/FETCH_FAILED) workspace rows are filtered from audit — tested explicitly

### File List

- `fase1_discovery/connection_audit.py` — fully rewritten
- `fase1_discovery/dependency_map.py` — fully rewritten
- `mappings/gateway_mapping.csv` — created (stub)
- `tests/fase1_discovery/test_connection_audit.py` — created (12 tests)

### Review Findings

- [x] [Review][Patch] `_load_gateway_mapping("mappings")` is CWD-relative — changed to `cfg["project"].get("mappings_dir", "mappings")` [connection_audit.py]
- [x] [Review][Patch] Empty `dataset_id` fallback produces malformed URL — added guard `if not dataset_id: log.warning(...); continue` [connection_audit.py]
- [x] [Review][Patch] `test_no_crash_when_gateway_mapping_absent` hit real project file — added `"mappings_dir": str(tmp_path)` to `_cfg()` [test_connection_audit.py]
- [x] [Review][Patch] `run_dependency_map` had zero test coverage — added `TestDependencyMap` (5 tests: ConfigError, columns, HIGH/MEDIUM/LOW) [test_connection_audit.py]
- [x] [Review][Defer] `connection_string` may contain embedded SQL Server credentials — no scrubbing or warning — deferred to hardening phase; operator tool, not network-exposed
- [x] [Review][Defer] All file opens missing `encoding="utf-8"` — Linux operator tool; UTF-8 is default; deferred
- [x] [Review][Defer] `_load_workspace_ids` bare key access `r["workspace_id"]` — own-generated CSV; schema controlled by Story 2.1; deferred
