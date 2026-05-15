# Story 6.4: Handoff Pack — Cold-Handoff Ready Deliverable

Status: done

## Story

As an operator,
I want a single handoff pack ZIP generated at wave completion that contains all output artefacts,
So that a data engineer with no prior knowledge of the toolkit can execute a follow-up wave from the runbook alone.

## Acceptance Criteria

### AC1 — `write_handoff_pack` function in `pipelines/run_wave.py`

- New module-level function: `write_handoff_pack(output_dir: str, wave_name: str) -> None`
- Scans `output_dir` using per-type filename glob patterns — does NOT accept an explicit file list from the caller. Does NOT use an exclusion list approach.
- Glob patterns (in order):
  - `audit_log_{wave_name}_*.csv` — wave-scoped; only this pattern uses `wave_name`
  - `inventory_*.csv`
  - `inventory_*.xlsx`
  - `uat_report_*.csv`
  - `uat_report_*.xlsx`
  - `my_workspace_checklist_*.xlsx`
  - `rls_remediation_*.csv` — included if present; omitted if absent
  - `gateway_remap_*.csv` — included if present; omitted if absent
  - `access_skipped_*.csv` — included if present; omitted if absent
- Deduplication: if a file matches more than one pattern, include it only once in the ZIP.

### AC2 — ZIP creation

- Output path: `{output_dir}/handoff_pack_{wave_name}_{ts}.zip` where `ts = datetime.now().strftime("%Y%m%d_%H%M%S")`
- ZIP contains all matched files as flat entries (no directory nesting) — `arcname=os.path.basename(path)` for each file.
- `log.info("Handoff pack written: %s (%d files)", zip_path, n)` emitted on success.

### AC3 — Security exclusions (NFR5)

- The ZIP must NOT contain `config/config.yaml` or any file from `mappings/`.
- Enforced structurally: glob patterns never match those paths — no runtime check needed. Dev agent must not add catch-all patterns.

### AC4 — No output files → warning, no ZIP

- If no files match any pattern: `log.warning("No output files found for wave %s — handoff pack not created", wave_name)` emitted and the function returns without creating a ZIP file.

### AC5 — Integration into `run_wave_fn`

- `write_handoff_pack` is called at the end of `run_wave_fn`, after the XLSX conversion calls:
  ```python
  convert_inventory_xlsx(output_dir)
  convert_uat_report_xlsx(output_dir)
  convert_my_workspace_checklist_xlsx(output_dir)
  write_handoff_pack(output_dir, wave_name)
  ```
- `write_handoff_pack` is NOT called from `main()`.

### AC6 — Unit tests in `tests/pipelines/test_run_wave.py`

New test class `TestWriteHandoffPack` (5 tests):

- `test_zip_contains_matched_files` — create fake output files matching several patterns; assert ZIP contains all of them
- `test_config_yaml_excluded` — even if `config.yaml` exists in output_dir, it must not appear in ZIP (it won't match any pattern — test documents this invariant)
- `test_mappings_dir_excluded` — files in `mappings/` subdirectory inside output_dir not matched by any pattern
- `test_no_matching_files_emits_warning_no_zip` — empty output_dir → `log.warning` called, no ZIP created
- `test_file_count_in_log_message` — log message contains correct file count

**Total new tests: 5** → regression target: **299/299** (294 + 5)

## Dev Notes

### `write_handoff_pack` — exact implementation pattern

```python
def write_handoff_pack(output_dir: str, wave_name: str) -> None:
    patterns = [
        f"audit_log_{wave_name}_*.csv",
        "inventory_*.csv",
        "inventory_*.xlsx",
        "uat_report_*.csv",
        "uat_report_*.xlsx",
        "my_workspace_checklist_*.xlsx",
        "rls_remediation_*.csv",
        "gateway_remap_*.csv",
        "access_skipped_*.csv",
    ]
    seen = set()
    matched = []
    for pat in patterns:
        for path in sorted(glob.glob(os.path.join(output_dir, pat))):
            if path not in seen:
                seen.add(path)
                matched.append(path)

    if not matched:
        log.warning(
            "No output files found for wave %s — handoff pack not created", wave_name
        )
        return

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = os.path.join(output_dir, f"handoff_pack_{wave_name}_{ts}.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in matched:
            zf.write(path, arcname=os.path.basename(path))
    log.info("Handoff pack written: %s (%d files)", zip_path, len(matched))
```

Add `import zipfile` to the existing imports in `pipelines/run_wave.py`.

### Known behavior — cross-wave artifact contamination

Non-wave-scoped artifacts (inventory, UAT report, XLSX files) are matched by type only — operators should use a clean output directory per wave to avoid cross-wave contamination in the handoff pack. Only `audit_log_{wave_name}_*.csv` is wave-scoped and will correctly exclude audit logs from other waves.

### Regression baseline

Before this story: **294 passing**. After: **299 passing** (+5).

---

## Code Review Findings (2026-05-15)

### Patched

None — implementation is clean.

### Dismissed

- **`zipfile` missing module-level import in test file** — Subagent flagged `NameError` in
  `test_config_yaml_excluded` and `test_mappings_dir_excluded`. Verified: all three methods that
  use `zipfile.ZipFile` each have a local `import zipfile` inline. Tests pass.

### Deferred

- **Timezone-naive timestamp in ZIP filename** [run_wave.py:~352] — `datetime.now()` vs
  `datetime.now(timezone.utc)`. Same pattern as prior deferred items; low impact since filenames
  are only for human reference.
- **Flat `arcname` collision** [run_wave.py:~356] — Two files with the same basename from
  different paths would silently overwrite each other in the ZIP. Operator-managed output
  directories make this extremely unlikely; deferred.
- **Glob metacharacter injection via `wave_name`** — `wave_name` comes from
  `config/config.yaml` written by operators, not untrusted external input. Deferred.

### Regression

317 / 317 passed, 0 warnings (no changes made).
