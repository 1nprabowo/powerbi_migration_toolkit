# Story 4.2: Gateway Manual Re-Map Guide on Auto-Remap Failure

Status: done

## Story

As an operator,
I want a structured manual re-map guide generated when auto-remap fails and the wave to continue to the next workspace,
so that I know exactly what to fix — and a resumed wave can retry the workspace after I've done so.

## Acceptance Criteria

1. After `run_gateway_remap` runs and `gateway_map` contains one or more entries with `"status": "unmapped"`:
   - `output/gateway_manual_remap_{workspace_id}_{ts}.csv` is generated with columns: `connection_id`, `source_gateway_name`, `dataset_id`, `action_required`
   - `action_required` value: `"Register gateway '{source_gateway_name}' in target tenant, then add row to mappings/gateway_mapping.csv"`
   - `log.warning("Gateway manual remap required for workspace {workspace_id} — see output/gateway_manual_remap_{workspace_id}_{ts}.csv")` emitted
   - The workspace status is set to `"gateway_pending"` in state — distinct from `"failed"` and `"complete"`
   - The wave does NOT abort — continues to next workspace (FR22)
   - Steps 3-6 (connection repoint, dataset refresh, report migration, dashboard migration) are skipped for this workspace

2. `gateway_pending` on resume:
   - When `--resume-wave` is passed and a workspace has `"status": "gateway_pending"`, it is retried — NOT skipped
   - `log.info("[RESUME] Retrying workspace {workspace_id} — previous status: gateway_pending")` emitted before the workspace loop body executes
   - `"complete"` workspaces continue to be skipped — that behaviour is unchanged

3. All-remapped path unchanged:
   - When `gateway_map` has no unmapped entries (or is empty), the wave proceeds to step 3 exactly as before — no behaviour change for the happy path

4. Unit tests in `tests/pipelines/test_run_wave.py` (extend existing file) or `tests/fase3_migration/test_gateway_guide.py` (new):
   - `TestGatewayGuideGenerated`: unmapped connection → CSV written with correct columns and `action_required` value
   - `TestGatewayPendingStatusSet`: unmapped connection → `state[ws]["status"] == "gateway_pending"`
   - `TestGatewayWaveContinues`: unmapped on ws-1, ws-2 follows — ws-2 still processed
   - `TestGatewayPendingRetried`: resume with `gateway_pending` workspace → workspace loop body entered (not skipped)
   - `TestGatewayPendingResumeLog`: `[RESUME] Retrying workspace` log emitted for `gateway_pending` on resume

## Tasks / Subtasks

- [x] Task 1: Add `_generate_gateway_guide(cfg, workspace_id, state, output_dir)` to `pipelines/run_wave.py` (AC: 1)
  - [x] Write CSV to `{output_dir}/gateway_manual_remap_{workspace_id}_{ts}.csv`
  - [x] Columns: `connection_id`, `source_gateway_name`, `dataset_id`, `action_required`
  - [x] Iterate only the `"unmapped"` entries in `state["workspaces"][workspace_id]["gateway_map"]`
  - [x] `dataset_id` column: use `connection_id` as fallback if dataset can't be reverse-mapped from state
  - [x] Emit `log.warning(...)` with the CSV path

- [x] Task 2: Modify orchestration loop in `run_wave_fn` to call `_generate_gateway_guide` and `continue` (AC: 1, 3)
  - [x] Insert post-step-2 check (see Dev Notes — Exact Insertion Point)
  - [x] If any unmapped: call `_generate_gateway_guide(...)`, set `status = "gateway_pending"`, `continue`
  - [x] `continue` inside `try/finally` — `finally` still runs (checkpoint saved with `gateway_pending` status)
  - [x] All-remapped path (including empty `gateway_map`) must proceed to step 3 unchanged

- [x] Task 3: Modify resume skip logic in `run_wave_fn` for `gateway_pending` retry (AC: 2)
  - [x] Change skip condition from `if existing_status == "complete"` to also emit resume log for `gateway_pending`
  - [x] See Dev Notes — Exact Resume oldString for the verbatim block to replace

- [x] Task 4: Write tests (AC: 4)
  - [x] Create `tests/fase3_migration/test_gateway_guide.py`
  - [x] `TestGatewayGuideGenerated` — 2 tests (CSV written, columns correct)
  - [x] `TestGatewayPendingStatusSet` — 1 test
  - [x] `TestGatewayWaveContinues` — 1 test
  - [x] `TestGatewayPendingRetried` — 1 test (resume with gateway_pending → loop body entered)
  - [x] `TestGatewayPendingResumeLog` — 1 test

- [x] Task 5: Run full regression suite
  - [x] Confirm 231 existing tests still pass (237/237 — 6 new tests added)
  - [x] Confirm all new tests pass

## Dev Notes

### Architectural Decision — Guide Generation Ownership

`_generate_gateway_guide` is a **private helper in `pipelines/run_wave.py`**, called from the orchestration loop (not from inside `run_gateway_remap`). This keeps guide generation testable in isolation and the loop remains readable.

The flow after step 2:
```python
# Step 2: remap gateways
run_gateway_remap(cfg, workspace_id, state)

# Post-step-2 gate: check for unmapped gateways
gw_map = state["workspaces"][workspace_id].get("gateway_map", {})
unmapped = [cid for cid, v in gw_map.items() if v["status"] == "unmapped"]
if unmapped:
    _generate_gateway_guide(cfg, workspace_id, state, output_dir)
    state["workspaces"][workspace_id]["status"] = "gateway_pending"
    log.warning(
        "Gateway manual remap required for workspace %s — see output/gateway_manual_remap_%s_*.csv",
        workspace_id, workspace_id,
    )
    continue  # finally still runs → checkpoint saved → loop moves to next workspace
```

`continue` inside `try/finally` is correct Python: `finally` executes, then the `for` loop continues. The checkpoint written in `finally` will contain `status: "gateway_pending"` for this workspace.

### Exact Insertion Point — oldString for Task 2

Replace this exact block in `run_wave_fn` (lines ~215-219):

```
            # Step 2: remap gateways (stub — Epic 4)
            run_gateway_remap(cfg, workspace_id, state)

            # Step 3: repoint connections (stub — Epic 4)
            run_connection_repoint(cfg, workspace_id, state)
```

Replace with:

```python
            # Step 2: remap gateways
            run_gateway_remap(cfg, workspace_id, state)

            # Post-step-2: generate guide and defer workspace if any gateways unmapped
            _gw_map = state["workspaces"][workspace_id].get("gateway_map", {})
            _unmapped = [cid for cid, v in _gw_map.items() if v["status"] == "unmapped"]
            if _unmapped:
                _generate_gateway_guide(cfg, workspace_id, state, output_dir)
                state["workspaces"][workspace_id]["status"] = "gateway_pending"
                log.warning(
                    "Gateway manual remap required for workspace %s"
                    " — see output/gateway_manual_remap_%s_*.csv",
                    workspace_id, workspace_id,
                )
                continue

            # Step 3: repoint connections (stub — Epic 4)
            run_connection_repoint(cfg, workspace_id, state)
```

### Exact Resume oldString for Task 3

Current resume skip block (verbatim):

```
        # Resume: skip completed workspaces
        existing_status = state["workspaces"].get(workspace_id, {}).get("status")
        if existing_status == "complete":
            log.info("[WS] Skipping workspace %s — already complete", workspace_id)
            completed += 1
            continue
```

Replace with:

```python
        # Resume: skip completed workspaces; retry gateway_pending workspaces
        existing_status = state["workspaces"].get(workspace_id, {}).get("status")
        if existing_status == "complete":
            log.info("[WS] Skipping workspace %s — already complete", workspace_id)
            completed += 1
            continue
        if existing_status == "gateway_pending":
            log.info(
                "[RESUME] Retrying workspace %s — previous status: gateway_pending",
                workspace_id,
            )
            # fall through — do not skip, do not continue
```

### `_generate_gateway_guide` Signature and Implementation Pattern

```python
def _generate_gateway_guide(cfg: dict, workspace_id: str, state: dict, output_dir: str) -> str:
    """
    Write gateway_manual_remap CSV for unmapped connections.
    Returns the path written.
    """
    import csv as _csv
    from datetime import datetime as _dt

    gw_map = state["workspaces"][workspace_id].get("gateway_map", {})
    ts = _dt.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(output_dir, f"gateway_manual_remap_{workspace_id}_{ts}.csv")
    os.makedirs(output_dir, exist_ok=True)

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = _csv.DictWriter(
            f, fieldnames=["connection_id", "source_gateway_name", "dataset_id", "action_required"]
        )
        writer.writeheader()
        for connection_id, entry in gw_map.items():
            if entry["status"] != "unmapped":
                continue
            src_gw_name = entry.get("source_gateway_name", "")
            writer.writerow({
                "connection_id": connection_id,
                "source_gateway_name": src_gw_name,
                "dataset_id": connection_id,  # best proxy without reverse-lookup
                "action_required": (
                    f"Register gateway '{src_gw_name}' in target tenant,"
                    " then add row to mappings/gateway_mapping.csv"
                ),
            })
    return path
```

Return value (path) is used in the `log.warning` call from the loop — pass it or re-construct the glob pattern. Simplest: return the path and use it in the warning.

### `gateway_pending` and `failed` Counter

`gateway_pending` workspaces are NOT counted as `failed` — they get their own implied "deferred" state. The summary log at the end of `run_wave_fn` currently logs `completed` and `failed`. Story 4.2 should add a `pending` counter:

```python
pending = 0
# ... in the if unmapped block:
pending += 1
# ... end of loop:
log.info("[WAVE] Wave %s done — %d complete, %d failed, %d gateway_pending",
         wave, completed, failed, pending)
```

And `run_wave_fn` should return `failed == 0 and pending == 0` (or just `failed == 0` if gateway_pending is considered a warning, not a failure). Follow the AC: "wave does NOT abort" — so return value should remain `failed == 0`.

### Test Pattern for `continue` in Loop

Testing that the wave continues past a `gateway_pending` workspace requires two workspaces in the config:

```python
cfg["waves"]["wave1"]["workspace_ids"] = ["ws-pending", "ws-ok"]
state = {
    "workspaces": {
        "ws-pending": {"status": "in_progress", "dataset_id_map": {}, "gateway_map": {
            "conn-1": {"status": "unmapped", "source_gateway_name": "GW1", "target_gateway_id": None}
        }},
        "ws-ok": {"status": "in_progress", "dataset_id_map": {}},
    }
}
# run_gateway_remap for ws-pending returns state with unmapped conn
# verify ws-ok is still processed (e.g., run_dataset_migration called for ws-ok)
```

### Cross-Story Modification — Files Modified in Earlier Stories

Story 4.2 modifies `pipelines/run_wave.py` which was established in Stories 3.1 and 3.2. Specifically:
- Task 2 modifies the workspace loop body (Stories 3.1/3.2 code)
- Task 3 modifies the resume skip logic (Story 3.1 code)

These are intentional Story 4.2 modifications — not regressions. Run full regression suite after each task.

### Regression Baseline

**231/231 tests passing** after Story 4.1. Must stay green.

Test command: `.venv/bin/python -m pytest tests/ -q --ignore=.venv`

### References

- [epics.md#Story 4.2] — AC, gateway_pending, resume retry, FR22
- [run_wave.py#run_wave_fn] — exact insertion point, resume logic, finally block
- [4-1-gateway-mapping-auto-remap.md#Dev Notes] — gateway_map state structure written by Story 4.1

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

### File List

- `pipelines/run_wave.py` — `_generate_gateway_guide` helper + post-step-2 gate + resume log
- `tests/fase3_migration/test_gateway_guide.py` — new, 6 tests

### Review Findings

**Patches:**
- [x] [Review][Patch] `return failed == 0 and pending == 0` → `return failed == 0`. Dev Notes explicitly say “return value should remain `failed == 0`”. Current code causes `main()` to exit with code 2 for a normal `gateway_pending` run, breaking CI pipelines treating a partial-success wave as failure. [pipelines/run_wave.py]
- [x] [Review][Patch] Add `TestRunWaveFnGatewayPendingReturnsSuccess` test asserting `run_wave_fn` returns `True` when `pending > 0, failed == 0`. [tests/pipelines/test_run_wave.py]
- [x] [Review][Patch] Three tests (`TestGatewayWaveContinues`, `TestGatewayPendingRetried`, `TestGatewayPendingResumeLog`) missing `patch.object(rw, "run_access_assignment", MagicMock())` — Step 7 calls real `run_access_assignment` which reads `user_access_matrix.csv` from CWD. Tests pass today by coincidence; change to CSV or CWD will break them silently. [tests/fase3_migration/test_gateway_guide.py]

**Deferred:**
- [x] [Review][Defer] `dataset_id` column in guide CSV uses `connection_id` as proxy (no reverse-lookup) — misleading for operators; no test asserts the column value
- [x] [Review][Defer] `log.warning` logs absolute path; spec says relative `output/...` path — low operator impact
- [x] [Review][Defer] `TestGatewayPendingRetried` only asserts `run_dataset_migration` called; doesn't verify steps 3–6 all ran
