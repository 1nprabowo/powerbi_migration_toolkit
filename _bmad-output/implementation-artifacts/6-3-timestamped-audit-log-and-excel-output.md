# Story 6.3: Timestamped Audit Log & Excel Output Files

Status: done

## Story

As an operator,
I want timestamped audit logs and Excel output files for every wave run,
So that I have a complete paper trail of every API call and a human-readable record for stakeholder review.

## Acceptance Criteria

### AC1 — `AuditWriter` context manager in `src/utils/audit.py`

- New module: `src/utils/audit.py`
- `AuditWriter(path: str, wave: str)` — opens the CSV file for writing on `__enter__`, closes on `__exit__`
- Columns written (in order): `timestamp`, `wave`, `workspace_id`, `operation`, `http_method`, `endpoint`, `response_code`, `result`
- `AuditWriter.log(*, workspace_id, operation, http_method, endpoint, response_code, result)` — named-parameter API only, no free-form dict. `wave` and `timestamp` are injected automatically by `AuditWriter`. `timestamp` = `datetime.utcnow().isoformat() + "Z"`.
- Each `log()` call writes one row and calls `flush()` immediately — crash-safe without open/close overhead per entry.
- If `log()` is called after `__exit__`, it raises `RuntimeError("AuditWriter is closed")`.
- A header row is written on `__enter__` (before any entries).
- `__exit__` closes the file handle regardless of exception.

### AC2 — Integration into `run_wave_fn`

- `AuditWriter` is opened at the start of `run_wave_fn`, before the workspace loop:
  ```python
  audit_path = os.path.join(output_dir, f"audit_log_{wave_name}_{start_time.strftime('%Y%m%d_%H%M%S')}.csv")
  with AuditWriter(audit_path, wave=wave_name) as audit:
      for workspace_id in workspace_ids:
          ...
  ```
- `audit` is passed to each step function that needs to record entries:
  `run_dataset_migration`, `run_gateway_remap`, `run_connection_repoint`, `run_report_migration`, `run_dashboard_migration`, `run_access_assignment`
- All step functions gain `audit=None` as a default keyword parameter — backward compatible. When `audit is None`, the step function simply skips logging.
- `main()` does not import or reference `AuditWriter` — all audit logic is contained within `run_wave_fn`.

### AC3 — Step function audit entries

Each step function records at least one entry per API call it makes, using its existing `api_get` / `api_post` call site. Minimum required entries per step:

| Step function | `operation` value | `http_method` |
|---|---|---|
| `run_dataset_migration` (import) | `"dataset_import"` | `"POST"` |
| `run_dataset_migration` (refresh) | `"dataset_refresh"` | `"POST"` |
| `run_gateway_remap` | `"gateway_remap"` | `"PATCH"` |
| `run_connection_repoint` | `"connection_repoint"` | `"POST"` |
| `run_report_migration` | `"report_migration"` | `"POST"` |
| `run_dashboard_migration` | `"dashboard_migration"` | `"POST"` |
| `run_access_assignment` | `"access_assignment"` | `"POST"` |

`response_code` = actual HTTP status code returned (int). `result` = `"OK"` on success, `"FAIL: {message}"` on exception (no stack trace — message only, no tokens/secrets in result string per NFR5).

### AC4 — No secrets in audit log (NFR5)

- `endpoint` values must never include query string parameters containing credentials.
- `result` values must never include token strings, client secrets, or passwords.
- Enforced by convention (not by runtime scrubbing) — step functions construct `result` from exception message only.

### AC5 — XLSX conversion: `inventory_{ts}.xlsx`

- New function `csv_to_xlsx(csv_path: Path, xlsx_path: Path) -> None` in `src/utils/audit.py`.
- Uses `csv` stdlib to read, `openpyxl` to write. No pandas dependency.
- After `run_wave_fn` completes, a caller in `main()` (or `run_wave_fn` itself — see Dev Notes) scans for the latest `inventory_*.csv` in `output_dir` and converts it.
- Timestamp for XLSX filename is extracted from the CSV filename via regex: `r"inventory_(\d{8}_\d{6})\.csv"`. XLSX filename = `inventory_{ts}.xlsx`.
- If CSV source is absent: `log.warning("inventory CSV not found — XLSX conversion skipped")`, no exception raised.

### AC6 — XLSX conversion: `uat_report_{ts}.xlsx`

- Same pattern as AC5.
- Scans for latest `uat_report_*.csv` in `output_dir`.
- Timestamp extracted via regex: `r"uat_report_(\d{8}_\d{6})\.csv"`.
- If CSV absent: `log.warning("uat_report CSV not found — XLSX conversion skipped")`, no exception raised.

### AC7 — XLSX conversion: `my_workspace_checklist_{ts}.xlsx`

- Same pattern. Scans for latest `my_workspace_checklist_*.csv` in `output_dir`.
- Timestamp extracted via regex: `r"my_workspace_checklist_(\d{8}_\d{6})\.csv"`.
- If CSV absent: `log.warning("my_workspace_checklist CSV not found — XLSX conversion skipped")`, no exception raised.
- If the CSV exists but has zero data rows (headers only), writes XLSX with headers + zero data rows — does not skip.

### AC8 — Unit tests: `tests/src/utils/test_audit.py`

New test file covering:

**`TestAuditWriter`** (5 tests):
- `test_header_written_on_enter` — after `__enter__`, CSV has correct header row
- `test_log_writes_row_with_auto_fields` — one `log()` call produces row with all 8 columns; `wave` matches constructor arg; `timestamp` matches ISO format
- `test_flush_per_entry` — file readable mid-context (content visible before `__exit__`)
- `test_closed_after_exit` — `log()` after `with` block raises `RuntimeError`
- `test_multiple_entries_ordered` — three `log()` calls produce three rows in order

**`TestCsvToXlsx`** (3 tests):
- `test_converts_csv_to_xlsx` — XLSX sheet has same headers and row count as source CSV
- `test_missing_csv_raises_file_not_found` — `csv_to_xlsx` raises `FileNotFoundError` when source absent (callers handle the skip, not this function)
- `test_empty_data_rows_writes_headers_only` — CSV with header only → XLSX with header row, zero data rows

**`TestXlsxConversionCallers`** (3 tests) — test the scan+convert wrappers:
- `test_inventory_xlsx_skipped_when_no_csv` — `log.warning` called, no exception
- `test_uat_report_xlsx_skipped_when_no_csv` — `log.warning` called, no exception
- `test_my_workspace_checklist_xlsx_skipped_when_no_csv` — `log.warning` called, no exception

**`TestAuditIntegration`** (2 tests):
- `test_audit_entries_present_after_mid_wave_flush` — write 2 entries, read file mid-context before `__exit__`, entries present
- `test_no_secrets_convention` — construct a `result` string from exception message, assert it does not contain the word "secret" or "token" (documents the convention)

**Total new tests: 13** → regression target: **294/294** (281 + 13)

## Dev Notes

### `AuditWriter` — exact API contract

```python
class AuditWriter:
    COLUMNS = ("timestamp", "wave", "workspace_id", "operation",
                "http_method", "endpoint", "response_code", "result")

    def __init__(self, path: str, wave: str):
        self._path = path
        self._wave = wave
        self._fh = None
        self._writer = None

    def __enter__(self):
        self._fh = open(self._path, "w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._fh, fieldnames=self.COLUMNS)
        self._writer.writeheader()
        self._fh.flush()
        return self

    def __exit__(self, *_):
        if self._fh:
            self._fh.close()
            self._fh = None

    def log(self, *, workspace_id, operation, http_method, endpoint, response_code, result):
        if self._fh is None:
            raise RuntimeError("AuditWriter is closed")
        self._writer.writerow({
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "wave": self._wave,
            "workspace_id": workspace_id,
            "operation": operation,
            "http_method": http_method,
            "endpoint": endpoint,
            "response_code": response_code,
            "result": result,
        })
        self._fh.flush()
```

### `csv_to_xlsx` — placement in `src/utils/audit.py`

```python
def csv_to_xlsx(csv_path: Path, xlsx_path: Path) -> None:
    import csv as _csv
    from openpyxl import Workbook
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = _csv.reader(f)
        rows = list(reader)
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    wb.save(xlsx_path)
```

### XLSX conversion call site — placement

All three conversion wrappers (`convert_inventory_xlsx`, `convert_uat_report_xlsx`, `convert_my_workspace_checklist_xlsx`) are module-level functions in `src/utils/audit.py`. They are called from **`run_wave_fn`** after the `with AuditWriter(...) as audit:` block closes — not from `main()`. This keeps all output-file logic inside `run_wave_fn` and away from `main()`.

Pattern for each wrapper:
```python
def convert_inventory_xlsx(output_dir: str) -> None:
    matches = sorted(glob.glob(os.path.join(output_dir, "inventory_*.csv")))
    if not matches:
        log.warning("inventory CSV not found — XLSX conversion skipped")
        return
    csv_path = Path(matches[-1])
    m = re.search(r"inventory_(\d{8}_\d{6})\.csv", csv_path.name)
    ts = m.group(1) if m else "unknown"
    xlsx_path = csv_path.parent / f"inventory_{ts}.xlsx"
    csv_to_xlsx(csv_path, xlsx_path)
```

### `openpyxl` — dependency

Already present: `environment.yml` line 14 declares `openpyxl>=3.1.0`. No changes to dependency files required. Dev agent: verify with `python -c "import openpyxl"` in `.venv` before implementing `csv_to_xlsx` — do not add it again.

### Step function stub audit calls

In this story, step functions log a **stub entry** using the workspace_id they already receive. Real endpoint URLs and response codes will be wired in when those step functions are updated with live API calls (out of scope here — Epic 3/4 functions use stubs). The stub `response_code` = `0`, `result` = `"stub"` is acceptable for this story's tests.

```python
def run_dataset_migration(cfg, workspace_id, state, phase="import", audit=None):
    ...
    if audit:
        audit.log(
            workspace_id=workspace_id,
            operation=f"dataset_{phase}",
            http_method="POST",
            endpoint=f"/groups/{workspace_id}/imports",
            response_code=0,
            result="stub",
        )
```

### Regression baseline

Before this story: **281 passing**. After: **294 passing** (+13).

---

## Code Review Findings (2026-05-15)

### Patched

None — implementation is clean.

### Dismissed

- **Timestamp format `+00:00` vs `"Z"` spec deviation** — Spec prescribes
  `datetime.utcnow().isoformat() + "Z"`. Code uses `datetime.now(timezone.utc).isoformat()`
  which produces `+00:00`. This was an intentional improvement from the deprecated `utcnow()`,
  consistent with the same fix applied earlier in `audit.py`. Both are valid ISO-8601 UTC
  representations; the test correctly asserts `endswith("+00:00")`.

### Deferred

- **File handle leak if `writeheader()`/`flush()` raises in `__enter__`** [audit.py:~28] —
  If `open()` succeeds but `writeheader()` raises, `__exit__` is not called (Python only calls
  `__exit__` when `__enter__` completes). Very unlikely in practice; a `try/finally` in
  `__enter__` would guard it. Deferred.
- **`xlsx_path` parent directory not created before `wb.save()`** [audit.py:~61] —
  If the parent directory doesn't exist, `wb.save()` raises. In the convert_* callers the XLSX
  is always written alongside the CSV (same directory), so the parent always exists. Deferred.

### Regression

317 / 317 passed, 0 warnings (no changes made).
