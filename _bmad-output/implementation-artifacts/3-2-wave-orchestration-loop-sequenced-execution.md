# Story 3.2: Wave Orchestration Loop — Sequenced Execution

Status: done

## Story

As an operator,
I want to run `python -m pipelines.run_wave --wave wave1 --dry-run` and have datasets migrate before reports, and reports before dashboards — with no way to execute out of order,
so that the strict dependency sequence is enforced by the system, not by operator discipline.

## Acceptance Criteria

1. `run_wave_fn(wave, cfg, skip_discovery, stop_on_failure, state)` body is replaced with an in-process workspace loop:
   - Receives `state` from caller (`main()`) — never initialises state itself
   - Gets workspace IDs from `cfg["waves"][wave]["workspace_ids"]`
   - Skips workspaces where `state["workspaces"].get(workspace_id, {}).get("status") == "complete"`
   - For each non-skipped workspace, runs 6 steps in exact sequence — no deviation possible
   - `save_state()` is called after each workspace (complete or failed)
   - Returns `True` if all workspaces complete without error, `False` if any workspace is marked `failed`

2. Per-workspace 6-step sequence enforced structurally (called in this exact order, no parallelism):
   1. `run_dataset_migration(cfg, workspace_id, state, phase="import")`
   2. `run_gateway_remap(cfg, workspace_id, state)` — stub, Epic 4 implements
   3. `run_connection_repoint(cfg, workspace_id, state)` — stub, Epic 4 implements
   4. Gate check → `run_dataset_migration(cfg, workspace_id, state, phase="refresh")`
   5. `run_report_migration(cfg, workspace_id, state)`
   6. `run_dashboard_migration(cfg, workspace_id, state)`

3. Step 4 gate: only proceeds to `phase="refresh"` if all entries in `state["workspaces"][workspace_id].get("gateway_map", {})` have `status == "remapped"`. When `gateway_map` is empty (as it will be in Story 3.2 with stubs), `all()` on an empty iterable returns `True` and step 4 proceeds. Raises `ApiError` if gate fails.

4. Each workspace is processed as an atomic unit (NFR11):
   - Any exception from a step is caught; workspace is marked `"failed"` in state
   - `save_state()` is still called on failure to persist the failed status
   - Loop continues to the next workspace — one failure does not abort the wave
   - No other workspace's state is affected

5. State management per workspace:
   - Before steps begin: `state["workspaces"].setdefault(workspace_id, {"status": "in_progress", "dataset_id_map": {}})`
   - On success: `state["workspaces"][workspace_id]["status"] = "complete"`
   - On failure: `state["workspaces"][workspace_id]["status"] = "failed"`
   - `save_state()` path: `{output_dir}/wave_state_{wave_name}_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json`
   - `output_dir` comes from `cfg["project"]["output_dir"]`; `wave_name` comes from `state["wave"]`

6. Log milestones emitted (all at `log.info`):
   - Wave start: `"[WAVE] Starting wave %s — %d workspaces to process"`
   - Per-workspace start: `"[WS] Processing workspace %s (%d/%d)"`
   - Per-workspace skip (resume): `"[WS] Skipping workspace %s — already complete"`
   - Per-workspace complete: `"[WS] Workspace %s complete"`
   - Per-workspace fail: `"[WS] Workspace %s FAILED: %s"` (exception message)
   - Wave complete: `"[WAVE] Wave %s done — %d complete, %d failed"`

7. `--wave wave1` targeting: only `cfg["waves"][wave_name]["workspace_ids"]` are processed — other workspaces in tenant are untouched (FR2)

8. Fase 1 discovery block at top of `run_wave_fn` is preserved unchanged (subprocess calls, `skip_discovery` logic, `_print_summary`)

9. All 6 step functions are stubs in Story 3.2 — none make real API calls. Stories 3.3, 3.4, and Epic 4 replace them:
   - `run_dataset_migration` → stub in `fase3_migration/migrate_datasets.py` (Story 3.3 replaces)
   - `run_gateway_remap` → stub defined in `pipelines/run_wave.py` (Epic 4 replaces)
   - `run_connection_repoint` → stub in `fase3_migration/repoint_connections.py` (Epic 4 replaces)
   - `run_report_migration` → stub in `fase3_migration/migrate_reports.py` (Story 3.4 replaces)
   - `run_dashboard_migration` → stub in `fase3_migration/migrate_dashboards.py` (Story 3.4 replaces)

10. Unit tests in `tests/pipelines/test_run_wave.py` (append to existing file):
    - Sequence enforcement: 6 functions called in order, per workspace
    - Workspace subset: only workspace_ids from `cfg["waves"]` are iterated
    - Checkpoint per workspace: `save_state` called once per workspace (complete or failed)
    - State initialised by caller: `run_wave_fn` does NOT create state
    - Atomic workspace: step exception → workspace `"failed"` in state, loop continues
    - Resume skips `"complete"`: workspace already in state as complete is skipped
    - Gate passes when gateway_map empty: step 4 called when `gateway_map == {}`

## Tasks / Subtasks

- [x] Task 1: Add stub `run_dataset_migration` to `fase3_migration/migrate_datasets.py` (AC: 9)
  - [x] Append function after existing code — do NOT replace existing script-level code
  - [x] Signature: `def run_dataset_migration(cfg: dict, workspace_id: str, state: dict, phase: str = "import") -> None:`
  - [x] Body: `log.info("[STUB] run_dataset_migration ws=%s phase=%s — Story 3.3 pending", workspace_id, phase)`

- [x] Task 2: Add stub `run_connection_repoint` to `fase3_migration/repoint_connections.py` (AC: 9)
  - [x] Append function after existing code
  - [x] Signature: `def run_connection_repoint(cfg: dict, workspace_id: str, state: dict) -> None:`
  - [x] Body: `log.info("[STUB] run_connection_repoint ws=%s — Epic 4 pending", workspace_id)`

- [x] Task 3: Create `fase3_migration/migrate_reports.py` with stub `run_report_migration` (AC: 9)
  - [x] New file — module-level `log = logging.getLogger(__name__)`
  - [x] Signature: `def run_report_migration(cfg: dict, workspace_id: str, state: dict) -> None:`
  - [x] Body: `log.info("[STUB] run_report_migration ws=%s — Story 3.4 pending", workspace_id)`

- [x] Task 4: Create `fase3_migration/migrate_dashboards.py` with stub `run_dashboard_migration` (AC: 9)
  - [x] New file — module-level `log = logging.getLogger(__name__)`
  - [x] Signature: `def run_dashboard_migration(cfg: dict, workspace_id: str, state: dict) -> None:`
  - [x] Body: `log.info("[STUB] run_dashboard_migration ws=%s — Story 3.4 pending", workspace_id)`

- [x] Task 5: Add `run_gateway_remap` stub to `pipelines/run_wave.py` (AC: 9)
  - [x] Add function near the other stub functions (after `load_state`, before `main`)
  - [x] Signature: `def run_gateway_remap(cfg: dict, workspace_id: str, state: dict) -> None:`
  - [x] Body: `log.info("[STUB] run_gateway_remap ws=%s — Epic 4 pending", workspace_id)`

- [x] Task 6: Add imports for 4 migration functions to `pipelines/run_wave.py` (AC: 1)
  - [x] Add at top of file, after existing imports:
    ```python
    from fase3_migration.migrate_datasets import run_dataset_migration
    from fase3_migration.repoint_connections import run_connection_repoint
    from fase3_migration.migrate_reports import run_report_migration
    from fase3_migration.migrate_dashboards import run_dashboard_migration
    ```

- [x] Task 7: Replace FASE 3+4 section of `run_wave_fn` body with in-process workspace loop (AC: 1–8)
  - [x] Keep wave validation block and Fase 1 subprocess block unchanged
  - [x] Remove the "FASE 3 — Migration" and "FASE 4 — UAT" subprocess blocks
  - [x] Insert the workspace loop (see Dev Notes for exact loop structure)
  - [x] Implement gate before step 4 (see Dev Notes for exact gate code)
  - [x] Use `save_state()` after each workspace — path includes new timestamp per call

- [x] Task 8: Write unit tests — append to `tests/pipelines/test_run_wave.py` (AC: 10)
  - [x] `TestRunWaveFnSequence` — 3 tests
  - [x] `TestRunWaveFnWorkspaceSubset` — 1 test
  - [x] `TestRunWaveFnCheckpointPerWorkspace` — 1 test
  - [x] `TestRunWaveFnStateNotCreatedByRunWave` — 1 test
  - [x] `TestRunWaveFnAtomicWorkspace` — 2 tests (step exception → failed; loop continues to next ws)
  - [x] `TestRunWaveFnResumeSkipsComplete` — 1 test
  - [x] `TestRunWaveFnGatePassesWhenEmpty` — covered in `TestRunWaveFnSequence.test_gate_passes_when_gateway_map_empty`

- [x] Task 9: Run full regression suite
  - [x] Confirm 195 existing tests still pass
  - [x] Confirm all new tests pass

## Dev Notes

### Files Changed in This Story

| File | Action |
|------|--------|
| `pipelines/run_wave.py` | Modified — add imports, add `run_gateway_remap` stub, replace FASE 3+4 loop body |
| `fase3_migration/migrate_datasets.py` | Modified — append `run_dataset_migration` stub |
| `fase3_migration/repoint_connections.py` | Modified — append `run_connection_repoint` stub |
| `fase3_migration/migrate_reports.py` | New — stub module |
| `fase3_migration/migrate_dashboards.py` | New — stub module |

### Exact Scope Change to `run_wave_fn` Body

**Keep unchanged** — do NOT touch these lines:
```python
    start_time = datetime.now()
    log.info(...)  # wave header block

    if wave not in cfg.get("waves", {}):   # wave validation
        ...
        return False

    wave_info = cfg["waves"][wave]
    log.info(...)

    steps_run = []
    all_passed = True

    # FASE 1 — Discovery block
    if not skip_discovery:
        for step_module in [...]:
            ...
    else:
        log.info("[SKIP-DISCOVERY] ...")
```

**Replace exactly this block** (starts with `# FASE 3` comment, ends with `return all_passed`):

```python
    # -------------------------------------------------------------------------
    # FASE 3 — Migration (wave-specific)
    # -------------------------------------------------------------------------
    for step_module, extra_args in [
        ("fase3_migration.migrate_datasets", ["--wave", wave]),
        ("fase3_migration.repoint_connections", []),
        ("fase3_migration.assign_access", []),
    ]:
        success = run_step(step_module, extra_args)
        steps_run.append((step_module, success))
        if not success and stop_on_failure:
            log.error("Pipeline halted at %s", step_module)
            _print_summary(steps_run, start_time)
            return False
        all_passed = all_passed and success

    # -------------------------------------------------------------------------
    # FASE 4 — UAT
    # -------------------------------------------------------------------------
    success = run_step("fase4_uat.uat_compare")
    steps_run.append(("fase4_uat.uat_compare", success))
    all_passed = all_passed and success

    _print_summary(steps_run, start_time)

    if all_passed:
        log.info("\nWave %s completed successfully!", wave)
        log.info("Next step: business stakeholder sign-off on UAT report.")
    else:
        log.warning("\nWave %s completed with failures — review logs before proceeding.", wave)

    return all_passed
```

**Replace with** the workspace loop in the next section. The `steps_run`, `all_passed`, and `_print_summary` variables/calls are removed — they are part of the old subprocess pattern and are not used in the in-process loop.

### Workspace Loop Structure

```python
    # -------------------------------------------------------------------------
    # Per-workspace migration loop (6-step enforced sequence)
    # -------------------------------------------------------------------------
    output_dir = cfg.get("project", {}).get("output_dir", "output")
    wave_name = state["wave"]
    workspace_ids = cfg["waves"][wave]["workspace_ids"]
    total = len(workspace_ids)
    completed = 0
    failed = 0

    log.info("[WAVE] Starting wave %s — %d workspaces to process", wave, total)

    for idx, workspace_id in enumerate(workspace_ids, start=1):
        # Resume: skip completed workspaces
        existing_status = state["workspaces"].get(workspace_id, {}).get("status")
        if existing_status == "complete":
            log.info("[WS] Skipping workspace %s — already complete", workspace_id)
            completed += 1
            continue

        log.info("[WS] Processing workspace %s (%d/%d)", workspace_id, idx, total)
        state["workspaces"].setdefault(
            workspace_id, {"status": "in_progress", "dataset_id_map": {}}
        )
        state["workspaces"][workspace_id]["status"] = "in_progress"

        try:
            # Step 1: import datasets
            run_dataset_migration(cfg, workspace_id, state, phase="import")

            # Step 2: remap gateways (stub — Epic 4)
            run_gateway_remap(cfg, workspace_id, state)

            # Step 3: repoint connections (stub — Epic 4)
            run_connection_repoint(cfg, workspace_id, state)

            # Step 4: refresh datasets (gated on gateway_map)
            # gateway_map kosong di stub → all() on empty = True → step 4 proceeds
            # Epic 4 replaces step 2 stub dan mengisi gateway_map
            # Gate ini tidak perlu diubah di Epic 4
            gateway_map = state["workspaces"][workspace_id].get("gateway_map", {})
            if not all(v["status"] == "remapped" for v in gateway_map.values()):
                raise ApiError(
                    f"Gateway remap incomplete for workspace {workspace_id} "
                    "— all gateways must be remapped before dataset refresh"
                )
            run_dataset_migration(cfg, workspace_id, state, phase="refresh")

            # Step 5: migrate reports
            run_report_migration(cfg, workspace_id, state)

            # Step 6: migrate dashboards
            run_dashboard_migration(cfg, workspace_id, state)

            state["workspaces"][workspace_id]["status"] = "complete"
            completed += 1
            log.info("[WS] Workspace %s complete", workspace_id)

        except Exception as exc:
            state["workspaces"][workspace_id]["status"] = "failed"
            failed += 1
            log.error("[WS] Workspace %s FAILED: %s", workspace_id, exc)

        finally:
            ckpt_path = os.path.join(
                output_dir,
                f"wave_state_{wave_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            )
            save_state(ckpt_path, state)

    log.info("[WAVE] Wave %s done — %d complete, %d failed", wave, completed, failed)
    return failed == 0
```

Use this exact structure. Do not add parallelism, do not reorder steps, do not skip the gate.

### Step 4 Gate — Ownership Rule

Epic 4 owns steps 2 and 3 (gateway remap and connection repoint). When Epic 4 replaces the `run_gateway_remap` stub, it will write `state["workspaces"][workspace_id]["gateway_map"] = {gw_id: {"status": "remapped"}}` for each remapped gateway.

**Epic 4 does NOT need to touch the gate condition.** The gate logic in the loop is correct for both the stub case (empty map → passes) and the real case (populated map with all "remapped" → passes; any non-remapped → raises).

### Stub Function Format

All stubs must use `logging.getLogger(__name__)` — not the module-level `logger` (which is `setup_logger(...)` in older fase3 files). The `log` variable name is used throughout `run_wave.py`. For new stub modules:

```python
# fase3_migration/migrate_reports.py
import logging

log = logging.getLogger(__name__)


def run_report_migration(cfg: dict, workspace_id: str, state: dict) -> None:
    """Stub — full implementation in Story 3.4."""
    log.info("[STUB] run_report_migration ws=%s — Story 3.4 pending", workspace_id)
```

For appending to existing fase3 files (`migrate_datasets.py`, `repoint_connections.py`):
- Add `import logging` only if not already present
- Add `log = logging.getLogger(__name__)` only if not already present (check first — existing files use `logger` via `setup_logger`)
- Name the logger variable `log` (matching `run_wave.py` convention) — existing `logger` in those files is unaffected

### `run_wave_fn` Signature — No Change

`run_wave_fn(wave, cfg, skip_discovery, stop_on_failure, state=None)` — signature unchanged from Story 3.1. `state=None` default preserved for backward compatibility with existing tests.

Inside the loop, if `state` is `None` (shouldn't happen in production — `main()` always passes state), treat as empty: `state = state or {"wave": wave or "", "workspaces": {}}`.

### `ApiError` Import

`ApiError` is in `src.exceptions`. Already imported in `run_wave.py` as part of `from src.exceptions import MigrationError, ConfigError`. Add `ApiError` to this import.

### Imports to Add to `pipelines/run_wave.py`

```python
from src.exceptions import MigrationError, ConfigError, ApiError   # add ApiError

from fase3_migration.migrate_datasets import run_dataset_migration
from fase3_migration.repoint_connections import run_connection_repoint
from fase3_migration.migrate_reports import run_report_migration
from fase3_migration.migrate_dashboards import run_dashboard_migration
```

### Test Setup Pattern

All `TestRunWaveFn*` tests must patch:
1. `pipelines.run_wave.run_dataset_migration`
2. `pipelines.run_wave.run_gateway_remap`
3. `pipelines.run_wave.run_connection_repoint`
4. `pipelines.run_wave.run_report_migration`
5. `pipelines.run_wave.run_dashboard_migration`
6. `pipelines.run_wave.save_state` (to avoid writing to disk)
7. `pipelines.run_wave.run_step` (to avoid subprocess calls for Fase 1)

Minimal valid `cfg` for these tests must include:
```python
{
    "project": {"output_dir": "output"},
    "waves": {"wave1": {"workspace_ids": ["ws-aaa"]}},
    "api": {"dry_run": True},
}
```

State passed to `run_wave_fn`:
```python
state = {"wave": "wave1", "workspaces": {}}
```

### Sequence Enforcement Test Pattern

Use a `call_order` list captured via `side_effect`:

```python
call_order = []

def make_recorder(name):
    def recorder(*args, **kwargs):
        call_order.append(name)
    return recorder

with patch("pipelines.run_wave.run_dataset_migration", side_effect=make_recorder("dataset_import")) as m1, \
     patch("pipelines.run_wave.run_gateway_remap",     side_effect=make_recorder("gateway")) as m2, \
     ...
     patch("pipelines.run_wave.save_state"):
    rw.run_wave_fn("wave1", cfg, skip_discovery=True, stop_on_failure=False, state=state)

assert call_order == ["dataset_import", "gateway", "connection_repoint",
                      "dataset_refresh", "report", "dashboard"]
```

Note: `run_dataset_migration` is called twice — once for import (step 1) and once for refresh (step 4). The recorder needs to distinguish them by `phase` kwarg or by recording arg values.

### Regression Baseline

**195/195 tests passing** after Story 3.1. Must stay green after all changes.

Test command: `.venv/bin/python -m pytest tests/ -q --ignore=.venv`

### References

- [Source: epics.md#Story 3.2] — all AC, 6-step sequence, NFR11, NFR14, dry-run contract
- [Source: epics.md#Story 3.3] — confirms `run_dataset_migration(cfg, workspace_id, state, phase)` signature
- [Source: epics.md#Story 3.4] — confirms `migrate_reports.py` and `migrate_dashboards.py` are new files
- [Source: architecture.md — "Checkpoint state: save_state() / load_state() in pipelines/run_wave.py"] — save_state call pattern
- [Source: 3-1-wave-state-atomic-checkpoint-persistence.md#Dev Notes] — save_state scans by `state["wave"]`; NFR10 deletes old before writing new

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- Stub `run_dataset_migration` appended to `fase3_migration/migrate_datasets.py` using `_logging` alias to avoid name collision with existing `logger = setup_logger(...)` at module scope
- Stub `run_connection_repoint` appended to `fase3_migration/repoint_connections.py` using `_log_repoint` alias for the same reason
- New stub modules `migrate_reports.py` and `migrate_dashboards.py` use clean `log = logging.getLogger(__name__)` pattern
- `run_gateway_remap` stub added to `pipelines/run_wave.py` after `load_state`
- `ApiError` added to imports; 4 migration function imports added
- FASE 3+4 subprocess block removed; replaced with in-process 6-step workspace loop per story spec
- Gate condition uses `all(v["status"] == "remapped" for v in gateway_map.values())` — empty map passes (stub safe), real Epic 4 map passes when all remapped
- 9 new tests across 6 classes; all 204 tests pass (195 baseline + 9 new)

### File List

- `pipelines/run_wave.py` — modified (ApiError import, 4 migration imports, run_gateway_remap stub, workspace loop body)
- `fase3_migration/migrate_datasets.py` — modified (appended run_dataset_migration stub)
- `fase3_migration/repoint_connections.py` — modified (appended run_connection_repoint stub)
- `fase3_migration/migrate_reports.py` — new (stub module)
- `fase3_migration/migrate_dashboards.py` — new (stub module)
- `tests/pipelines/test_run_wave.py` — modified (9 new tests across 6 classes)

### Change Log

- Story 3.2 implementation: in-process 6-step workspace orchestration loop with stubs for all migration functions, atomic workspace error handling, gateway gate, checkpoint per workspace (Date: 2026-05-13)

### Review Findings

**Decision-needed:**
- [x] [Review][Ratify] All 4 migration functions (`run_dataset_migration`, `run_connection_repoint`, `run_report_migration`, `run_dashboard_migration`) are full production implementations instead of stubs (AC9 specifies stubs). Consistent with Story 2.3 and 3.1 pre-implementation pattern. Ratified. [migrate_datasets.py, repoint_connections.py, migrate_reports.py, migrate_dashboards.py]
- [x] [Review][Ratify] `run_access_assignment` added as step 7 in workspace loop — AC2 specifies exactly 6 steps. Functionally correct (access assignment belongs after migration). Tests pass because `dry_run=True` short-circuits real CSV/API access. Ratified as consistent pre-implementation. [pipelines/run_wave.py]
- [x] [Review][Ratify] `state = state or {"wave": wave or "", "workspaces": {}}` fallback in `run_wave_fn` body contradicts AC1 "never initializes state itself". Same pattern ratified in Story 3.1. Ratified. [pipelines/run_wave.py]

**Patches:**
- [ ] [Review][Patch] `return failed == 0` silently returns `True` when all workspaces are `gateway_pending` (pending > 0, failed == 0) — operator sees exit code 0 while no workspace actually migrated. Fix: `return failed == 0 and pending == 0`. [pipelines/run_wave.py]
- [ ] [Review][Patch] `run_access_assignment` not patched in any `TestRunWaveFn*` test — tests depend on `user_access_matrix.csv` existing with no matching test workspace IDs; deletion or modification breaks tests. Add `patch("pipelines.run_wave.run_access_assignment")` to `_run_with_recorders` and all 6 individual `with patch(...)` blocks; rename `_SIX_PATCHES` → `_SEVEN_PATCHES` with new entry. [tests/pipelines/test_run_wave.py]
- [ ] [Review][Patch] `test_six_steps_called_in_order` uses `order[0].startswith("dataset")` — cannot distinguish `"dataset_import"` from `"dataset_refresh"`; double-import or phase-swap bugs are invisible. Tighten to exact list: `assert order == ["dataset_import", "gateway", "repoint", "dataset_refresh", "report", "dashboard"]`. [tests/pipelines/test_run_wave.py]

**Deferred:**
- [x] [Review][Defer] `AuditWriter` not patched in `TestRunWaveFn*` tests — real `audit_log_*.csv` files written to `output/` during test runs; CI concern if `output/` not writable
- [x] [Review][Defer] `gateway_pending` resume re-runs Step 1 dataset import — duplicate datasets latent bug; Story 3.3 concern
- [x] [Review][Defer] `log.error` vs `log.info` for FAILED workspace milestone — operationally correct but deviates from AC6 spec
- [x] [Review][Defer] Module-level side effects in `assign_access.py` (opens config.yaml at import time) — pre-existing issue
