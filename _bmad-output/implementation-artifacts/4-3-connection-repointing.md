# Story 4.3: Connection Repointing to Target Data Sources

Status: done

## Story

As an operator,
I want dataset connections re-pointed to target-tenant data sources after gateway remap is confirmed,
so that refreshes run against the correct target environment rather than the source tenant's data sources.

## Acceptance Criteria

1. When `run_connection_repoint(cfg, workspace_id, state)` is called and any entry in
   `state["workspaces"][workspace_id]["gateway_map"]` has `"status": "unmapped"`,
   the function raises:
   `ApiError("Gateway remap incomplete — cannot repoint connections until all gateways are remapped")`
   - **Defense-in-depth**: the orchestration loop is the primary gate (FR23). The function enforces the
     same invariant as a secondary gate for operators who call it directly outside the loop.
   - `any()` on an **empty** `gateway_map` evaluates to `False` — the gate does NOT trigger.
     An empty `gateway_map` means no gateway dependencies; the function proceeds normally.
     This is consistent with `all()` on empty = `True` in the orchestration loop's step-4 gate.
   - **Do NOT remove this gate** on the grounds that "the loop already checks this." It is intentional
     defense-in-depth — the same rationale as `ConfigError` on missing CSV in `run_gateway_remap`.

2. When `cfg["mappings"]["connection_csv"]` does not exist, raises:
   `ApiError(f"Connection mapping CSV not found: {path} — add rows to connection_mapping.csv")`

3. For each dataset in `state["workspaces"][workspace_id]["dataset_id_map"]` (keyed by source dataset ID,
   value is target dataset ID):
   - Look up a matching row in `connection_mapping.csv` where `dataset_id == source_dataset_id`
   - If no row found: raise `ApiError(f"No target connection found for source dataset {src_ds_id} — add row to connection_mapping.csv")`
   - If row found: `api_patch` to `{target_base_url}/groups/{target_workspace_id}/datasets/{target_ds_id}/Default.UpdateDatasources`
     with payload built from CSV columns (`old_server`, `new_server`, `old_database`, `new_database`, `new_gateway_id`, `new_datasource_id`)
   - In dry-run mode: `log.info("[DRY-RUN] Would repoint dataset %s: %s → %s", src_ds_id, old_server, new_server)` — no `api_patch` call

4. `target_workspace_id` is resolved from `mappings/workspace_mapping.csv` using the same
   `_resolve_target_workspace` helper pattern from `migrate_datasets.py`. If no mapping found, use
   `workspace_id` as fallback (consistent with other steps).

5. `run_connection_repoint` uses:
   - `get_headers(cfg, tenant_key="target")` from `src.auth`
   - `api_patch` from `src.utils.retry`
   - `ApiError` from `src.exceptions`
   - No raw `requests` calls — all HTTP goes through the retry wrappers

6. Unit tests in `tests/fase3_migration/test_repoint_connections.py`:
   - `TestResuccessfulRepoint`: valid CSV + all gateways remapped → `api_patch` called with correct URL and payload
   - `TestDryRunGates`: dry_run=True → `api_patch` NOT called, DRY-RUN log emitted
   - `TestMissingCsvRaisesApiError`: missing `connection_mapping.csv` → `ApiError`
   - `TestMissingRowRaisesApiError`: dataset in `dataset_id_map` with no matching CSV row → `ApiError`
   - `TestGatewayIncompleteBlocks`: any `"unmapped"` in `gateway_map` → `ApiError` (FR23 self-enforcement)
   - `TestEmptyGatewayMapProceeds`: empty `gateway_map` → gate does NOT trigger, repoint proceeds

## Tasks / Subtasks

- [x] Task 1: Add imports to `fase3_migration/repoint_connections.py` (AC: 5)
  - [x] Add `from src.exceptions import ApiError as _ApiError` to the orchestration section
  - [x] Add `from src.auth import get_headers as _get_headers` and `from src.utils.retry import api_patch as _api_patch` as section-level aliases (patchable by tests)

- [x] Task 2: Replace stub `run_connection_repoint` with full implementation (AC: 1–5)
  - [x] FR23 self-enforcement gate (AC: 1)
  - [x] Missing CSV gate (AC: 2)
  - [x] Per-dataset loop over `dataset_id_map` (AC: 3)
  - [x] `_resolve_target_ws` helper added in same section (AC: 4)
  - [x] Dry-run gate per dataset (AC: 3)

- [x] Task 3: Write tests (AC: 6)
  - [x] Create `tests/fase3_migration/test_repoint_connections.py`
  - [x] 6 test cases (see AC: 6)

- [x] Task 4: Run full regression suite
  - [x] 237 existing tests still pass (243/243 — 6 new tests added)
  - [x] All new tests pass

### Review Findings

- [ ] [Review][Patch] Audit stub fires before FR23 gate, has wrong http_method and wrong endpoint [repoint_connections.py:~228-238] — `audit.log()` executes unconditionally before the gateway gate and CSV gate; if either raises, a corrupt `result="stub"` record is already written. Additionally `http_method="POST"` is wrong (operation is PATCH), and `endpoint` uses the source `workspace_id` with an incomplete path instead of the target workspace and full UpdateDatasources path.
- [ ] [Review][Patch] `v["status"]` unguarded in gateway gate → KeyError on malformed state [repoint_connections.py:~243] — `any(v["status"] == "unmapped" ...)` raises `KeyError` if any gateway entry is missing the `"status"` key. Use `v.get("status")`.
- [ ] [Review][Patch] `row["target_workspace_id"]` unguarded in `_resolve_target_ws`; blank value not validated [repoint_connections.py:~219] — Direct dict access raises `KeyError` if column is absent from CSV header. A blank value silently builds a malformed URL `"/groups//datasets/..."`. Use `.get()` with fallback and validate non-empty before returning.
- [ ] [Review][Patch] CSV `dataset_id` whitespace not stripped — silent lookup failure [repoint_connections.py:~258] — `conn_rows.get(src_ds_id)` returns `None` for rows with leading/trailing spaces around `dataset_id`, raising `ApiError("No target connection found...")` even when the row exists. Strip keys in the dict comprehension.
- [ ] [Review][Patch] CSV missing `dataset_id` column header → unhandled `KeyError` [repoint_connections.py:~258] — A CSV with a missing or misnamed `dataset_id` column crashes the dict comprehension with an opaque `KeyError` and no diagnostic. Validate the header before building `conn_rows`.
- [ ] [Review][Patch] Empty `new_server`/`new_database` sent to API without validation [repoint_connections.py:~279-292] — Blank CSV values are built into the UpdateDatasources payload and shipped to the API, which may accept them silently and leave the dataset pointing at an invalid connection. Guard with a non-empty check before constructing the payload.
- [ ] [Review][Patch] `resp.text[:200]` leaks API response content in raised `ApiError` [repoint_connections.py:~316-319] — Power BI error responses can contain OAuth details, server traces, or connection strings. Including raw response text in exception messages is a sensitive data leak path. Log the full text at DEBUG and omit from the raised exception, or sanitise before inclusion.
- [ ] [Review][Patch] Test class named `TestSuccessfulRepoint` deviates from spec-required `TestResuccessfulRepoint` [test_repoint_connections.py:~70] — AC6 explicitly names the class `TestResuccessfulRepoint`. Rename.
- [ ] [Review][Patch] Helper named `_resolve_target_ws` deviates from spec-required `_resolve_target_workspace` [repoint_connections.py:~210] — AC4 states "uses the same `_resolve_target_workspace` helper pattern". Rename and update call site.
- [ ] [Review][Patch] Test isolation: `workspace_csv` relative path in dry-run test may read the live repo file [test_repoint_connections.py:~110-117] — `test_no_patch_in_dry_run` uses `_cfg()` which defaults `workspace_csv` to `"mappings/workspace_mapping.csv"`. `os.path.exists()` resolves against cwd, which in local/CI runs resolves to the real mapping file. Override `workspace_csv` to `tmp_path` in this test.
- [x] [Review][Defer] Partial repoint state after mid-loop network exception [repoint_connections.py:~300-319] — deferred, pre-existing — If `_api_patch` raises a network exception mid-loop, earlier repoints are not rolled back. Rollback/saga pattern is out of scope; future work to log partial completion index.
- [x] [Review][Defer] Duplicate `dataset_id` rows in CSV silently dropped [repoint_connections.py:~258] — deferred, pre-existing — Last-write-wins during dict comprehension; earlier rows lost with no warning. Low real-world probability (operator-prepared CSV), but worth a future warning.
- [x] [Review][Defer] `workspace_id` missing from `state["workspaces"]` → unhandled `KeyError` [repoint_connections.py:~243] — deferred, pre-existing — Orchestration loop populates state before calling this function; a missing key is a caller bug. Guard belongs in the orchestration layer.

## Dev Notes

### Exact oldString — Verbatim Block to Replace in `repoint_connections.py`

The stub lives at the bottom of the file (lines 207–219). Replace the entire block below — from the
comment header through the stub body:

```python
# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# Epic 4 replaces this stub with real implementation.
# ---------------------------------------------------------------------------

import logging as _logging
_log_repoint = _logging.getLogger(__name__)


def run_connection_repoint(cfg: dict, workspace_id: str, state: dict) -> None:
    """Stub — full implementation in Epic 4."""
    _log_repoint.info("[STUB] run_connection_repoint ws=%s — Epic 4 pending", workspace_id)
```

The replacement should be the full function (see skeleton below). Re-use the `_log_repoint` alias and
`_logging` pattern — it avoids collision with the module-level `logger` used by `run_repoint()`.
Add `ApiError` import inline in this block (not at module-top — keeps the orchestration section self-contained):

```python
# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# ---------------------------------------------------------------------------

import logging as _logging
from src.exceptions import ApiError as _ApiError

_log_repoint = _logging.getLogger(__name__)


def _resolve_target_ws(cfg: dict, workspace_id: str) -> str:
    """Return target workspace ID from workspace_mapping.csv, or workspace_id if not found."""
    mapping_path = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    if not os.path.exists(mapping_path):
        return workspace_id
    with open(mapping_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("source_workspace_id") == workspace_id:
                return row["target_workspace_id"]
    return workspace_id


def run_connection_repoint(cfg: dict, workspace_id: str, state: dict) -> None:
    """
    Repoint dataset connections to target-tenant data sources for a single workspace.

    Gate: raises ApiError if any gateway is still unmapped (FR23 defense-in-depth).
    Gate: raises ApiError if connection_mapping.csv is missing.
    Gate: raises ApiError if a dataset in dataset_id_map has no CSV row.
    Dry-run: logs [DRY-RUN] lines, skips api_patch calls.
    """
    # FR23 self-enforcement gate (defense-in-depth — orchestration loop is primary gate)
    gateway_map = state["workspaces"][workspace_id].get("gateway_map", {})
    if any(v["status"] == "unmapped" for v in gateway_map.values()):
        raise _ApiError(
            "Gateway remap incomplete — cannot repoint connections until all gateways are remapped"
        )

    # Missing CSV gate
    csv_path = cfg.get("mappings", {}).get("connection_csv", "mappings/connection_mapping.csv")
    if not os.path.exists(csv_path):
        raise _ApiError(
            f"Connection mapping CSV not found: {csv_path} — add rows to connection_mapping.csv"
        )

    # Load CSV — index by source dataset_id for O(1) lookup
    with open(csv_path, newline="", encoding="utf-8") as f:
        conn_rows = {row["dataset_id"]: row for row in csv.DictReader(f)}

    dry_run = cfg.get("api", {}).get("dry_run", True)
    target_base_url = cfg["target"]["base_url"]
    target_workspace_id = _resolve_target_ws(cfg, workspace_id)
    dataset_id_map = state["workspaces"][workspace_id].get("dataset_id_map", {})

    for src_ds_id, tgt_ds_id in dataset_id_map.items():
        row = conn_rows.get(src_ds_id)
        if row is None:
            raise _ApiError(
                f"No target connection found for source dataset {src_ds_id}"
                f" — add row to connection_mapping.csv"
            )

        old_server = row.get("old_server", "")
        new_server = row.get("new_server", "")

        if dry_run:
            _log_repoint.info(
                "[DRY-RUN] Would repoint dataset %s: %s → %s",
                src_ds_id, old_server, new_server,
            )
            continue

        # Build UpdateDatasources payload
        update_detail = {
            "datasourceSelector": {
                "datasourceType": row.get("datasource_type", "Sql"),
                "connectionDetails": {
                    "server": old_server,
                    "database": row.get("old_database", ""),
                },
            },
            "connectionDetails": {
                "server": new_server,
                "database": row.get("new_database", ""),
            },
        }
        new_gw_id = row.get("new_gateway_id", "").strip()
        new_ds_id = row.get("new_datasource_id", "").strip()
        if new_gw_id:
            update_detail["datasourceSelector"]["gatewayObjectId"] = row.get("old_gateway_id", "")
            update_detail["gatewayObjectId"] = new_gw_id
            if new_ds_id:
                update_detail["datasourceObjectId"] = new_ds_id

        url = (
            f"{target_base_url}/groups/{target_workspace_id}/datasets/"
            f"{tgt_ds_id}/Default.UpdateDatasources"
        )
        from src.auth import get_headers as _get_headers
        from src.utils.retry import api_patch as _api_patch
        headers = _get_headers(cfg, tenant_key="target")
        resp = _api_patch(url, headers=headers, cfg=cfg.get("api", {}), payload={"updateDetails": [update_detail]})
        if resp.status_code not in (200, 202):
            raise _ApiError(
                f"Repoint failed for dataset {src_ds_id} [{resp.status_code}]: {resp.text[:200]}"
            )
        _log_repoint.info(
            "[repoint] Repointed dataset %s: %s → %s", src_ds_id, old_server, new_server
        )
```

> **Note on imports inside function body:** `get_headers` and `api_patch` are imported inside the
> `for` loop body to avoid polluting the module-level namespace (which already has its own
> `get_headers` / `api_patch` from `run_repoint()`). An alternative is aliased imports at the
> section level (alongside `_ApiError`). Either pattern is acceptable; choose whichever is clearer.
> The lazy-import pattern is safe because Python caches module imports.

### FR23 Gate Logic — Why `any()` on empty is correct

```python
gateway_map = state["workspaces"][workspace_id].get("gateway_map", {})
if any(v["status"] == "unmapped" for v in gateway_map.values()):
    raise _ApiError(...)
```

- `gateway_map = {}` → `gateway_map.values()` is empty → `any(...)` = `False` → gate does NOT trigger.
  This is correct: a workspace with no gateway dependencies should proceed to repoint without error.
- `gateway_map = {"conn-1": {"status": "unmapped", ...}}` → `any(...)` = `True` → raises.
- `gateway_map = {"conn-1": {"status": "remapped", ...}}` → `any(...)` = `False` → proceeds.

Contrast with the orchestration loop step-4 gate:
```python
if not all(v["status"] == "remapped" for v in gateway_map.values()):
    raise ApiError(...)
```
`all()` on empty = `True` → same semantics: empty gateway_map passes both gates.

### `api_patch` Return Type

`api_patch` returns `requests.Response` (not a dict). Check `resp.status_code in (200, 202)` — not
`resp.get(...)`. Pattern confirmed in Story 4.1 implementation notes.

### Regression Baseline

**237/237 tests passing** after Story 4.2. Must stay green.

Test command: `.venv/bin/python -m pytest tests/ -q --ignore=.venv`

### Test Setup Pattern

```python
import csv, io, os
import pytest
from unittest.mock import patch, MagicMock, mock_open
from src.exceptions import ApiError
from fase3_migration.repoint_connections import run_connection_repoint

def _cfg(dry_run=True):
    return {
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg"},
        "api": {"dry_run": dry_run, "retry_max": 1, "retry_backoff_seconds": 0,
                "rate_limit_pause_seconds": 0, "request_timeout_seconds": 30},
        "mappings": {
            "connection_csv": "mappings/connection_mapping.csv",
            "workspace_csv": "mappings/workspace_mapping.csv",
        },
    }

def _state(gateway_status="remapped"):
    return {
        "workspaces": {
            "ws-src": {
                "status": "in_progress",
                "dataset_id_map": {"ds-src-1": "ds-tgt-1"},
                "gateway_map": {
                    "conn-1": {"status": gateway_status, "source_gateway_name": "GW", "target_gateway_id": "gw-t"},
                } if gateway_status is not None else {},
            }
        }
    }

CSV_CONTENT = (
    "dataset_id,workspace_id,datasource_type,old_server,old_database,"
    "new_server,new_database,old_gateway_id,new_gateway_id,new_datasource_id\n"
    "ds-src-1,ws-tgt,Sql,old-sql.example.com,OldDB,new-sql.example.com,NewDB,,,\n"
)
```

For CSV mocking, write a real temp file in `tmp_path` — more reliable than `mock_open` with `csv.DictReader`:
```python
def _write_conn_csv(tmp_path, content=CSV_CONTENT):
    p = tmp_path / "connection_mapping.csv"
    p.write_text(content)
    return str(p)
```

### References

- [epics.md#Story 4.3] — AC, FR23, api_patch, ApiError
- [fase3_migration/repoint_connections.py lines 207–219] — exact stub oldString
- [fase3_migration/migrate_datasets.py#_resolve_target_workspace] — workspace mapping pattern
- [src/exceptions.py] — ApiError class

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- `run_connection_repoint` implemented in `fase3_migration/repoint_connections.py` — stub replaced in-place.
- `_get_headers` and `_api_patch` declared as section-level aliases (not lazy-imported inside function body) so tests can patch them via `fase3_migration.repoint_connections._get_headers` etc.
- FR23 gate: `any(v["status"] == "unmapped" ...)` — empty `gateway_map` evaluates to `False`, proceeds normally.
- `_resolve_target_ws` helper added in same section — reads `workspace_mapping.csv`, falls back to `workspace_id` if no match.
- Dry-run: logs `[DRY-RUN]` and `continue`s — no `api_patch` call.
- `api_patch` returns `requests.Response` — checked `resp.status_code in (200, 202)`.
- Regression baseline: **243/243 passing** (237 existing + 6 new).

### File List

- `fase3_migration/repoint_connections.py` — stub replaced with full `run_connection_repoint`; `_resolve_target_ws` helper added; section-level aliased imports added
- `tests/fase3_migration/test_repoint_connections.py` — new test file (6 tests)
