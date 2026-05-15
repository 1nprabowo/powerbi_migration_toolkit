# Story 5.2: RLS DAX Audit — Email-Based Rule Detection

Status: done

## Story

As an operator,
I want RLS DAX expressions audited for email-based rules scoped to the wave's workspaces,
so that I can fix hardcoded email references before they break in the target tenant.

## Acceptance Criteria

1. `check_rls_roles(cfg: dict) -> ValidationResult` in `fase1_discovery/validators/check_rls.py`
   is upgraded from stub to full implementation — same signature, same return type.

2. **Wave scoping:**
   - When `cfg.get("api", {}).get("wave")` is set (i.e. `--wave wave1` was passed),
     only datasets belonging to workspaces in `cfg["waves"][wave_name]["workspace_ids"]` are audited
   - When `cfg.get("api", {}).get("wave")` is `None` (i.e. `--validate-only` without `--wave`),
     all workspaces across all configured waves are audited — union of all `workspace_ids` in `cfg["waves"]`

3. **Per-dataset scan:**
   - `GET /groups/{workspace_id}/datasets` → list datasets for the workspace
   - For each dataset: `GET /groups/{workspace_id}/datasets/{dataset_id}/roles` → list RLS roles
   - Response structure: `{"value": [{"name": "RoleName", "tablePermissions": [{"filterExpression": "DAX_EXPR", "name": "TableName"}]}]}`
   - Navigate both levels: `role["name"]` and `role.get("tablePermissions", [])` → each entry's `filterExpression`
   - `log.info("RLS audit: %s — %d roles checked", dataset_id, n_roles)` emitted per dataset
   - **Email addresses must NEVER appear in any log output at any level (NFR5)**

4. **Email detection regex:** `[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}`
   Apply `re.search(EMAIL_PATTERN, filter_expression)` per `filterExpression`

5. **Return contract:**
   - If **any** email-based DAX rule found:
     `ValidationResult(name="check_rls_roles", passed=False, severity="error",
     message="Email-based RLS rules found in dataset '{dataset_name}', role '{role_name}'. Replace with AD group membership checks.")`
     — message lists dataset name and role name, **NOT** the email address itself
   - If **no** email-based rules found:
     `ValidationResult(name="check_rls_roles", passed=True, severity="warning",
     message="RLS audit complete — no email-based rules found")`

6. Uses `api_get` from `src.utils.retry` and `get_headers(cfg, tenant_key="source")` from `src.auth`.
   No raw `requests` calls.

7. **Existing tests in `tests/fase1_discovery/test_validators.py` must be updated** (not deleted):
   - Rename class `TestCheckRlsRolesStub` → `TestCheckRlsRoles`
   - All 6 tests in the class now need `api_get` mocked (full implementation calls the API)
   - **Rewrite** (not delete) two tests:
     - `test_message_is_exact_deferred_text` → `test_returns_error_when_email_found`
       Mock `api_get` to return a dataset + role with email in `filterExpression` → assert `passed=False, severity="error"`
     - `test_always_passes_regardless_of_cfg` → `test_returns_pass_when_no_email_found`
       Mock `api_get` to return a dataset + role with no email in `filterExpression` → assert `passed=True`
   - **Update** remaining four tests to mock `api_get` returning no datasets (empty scan) so assertions hold:
     - `test_returns_validation_result` — mock empty datasets → still returns `ValidationResult`
     - `test_name_is_check_rls_roles` — mock empty → `r.name == "check_rls_roles"` still passes
     - `test_passed_is_true` — mock empty scan (no datasets → no emails) → `r.passed is True`
     - `test_severity_is_warning` — mock empty scan → `r.severity == "warning"` (pass case)

8. **New tests in `tests/fase1_discovery/test_check_rls.py`** (5 tests, one per AC scenario):
   - `TestWaveScopedScan`: `cfg["api"]["wave"] = "wave1"` → only `wave1` workspace_ids scanned
   - `TestFullTenantScanOnValidateOnly`: `cfg.get("api", {}).get("wave")` is `None` → all wave workspace_ids scanned
   - `TestEmailPatternMatch`: role with `filterExpression` containing email → `passed=False, severity="error"`, message has dataset name + role name
   - `TestNoMatchPass`: role with no email in `filterExpression` → `passed=True`
   - `TestEmailNotLogged`: email-containing DAX scanned → `caplog` confirms email string not present in any log record

## Tasks / Subtasks

- [x] Task 1: Replace stub in `fase1_discovery/validators/check_rls.py` (AC: 1–6)
  - [x] Wave scoping via `_collect_workspace_ids` helper
  - [x] Per-dataset, per-role loop with nested `tablePermissions[].filterExpression` navigation
  - [x] `EMAIL_PATTERN` regex — NFR5: expr never passed to log.*
  - [x] `api_get` + `get_headers` imports at module level

- [x] Task 2: Update existing tests in `tests/fase1_discovery/test_validators.py` (AC: 7)
  - [x] Renamed class `TestCheckRlsRolesStub` → `TestCheckRlsRoles`
  - [x] Rewrote `test_message_is_exact_deferred_text` → `test_returns_error_when_email_found`
  - [x] Rewrote `test_always_passes_regardless_of_cfg` → `test_returns_pass_when_no_email_found`
  - [x] Updated remaining 4 tests with `_no_datasets` mock + `get_headers` patch

- [x] Task 3: Write new tests in `tests/fase1_discovery/test_check_rls.py` (AC: 8)
  - [x] 5 test cases

- [x] Task 4: Run full regression suite
  - [x] 249 existing tests still pass (254/254 — 5 new tests added)
  - [x] All new/updated tests pass

## Dev Notes

### Exact oldString — Entire `check_rls.py` File to Replace

Replace the **entire contents** of `fase1_discovery/validators/check_rls.py`:

```python
"""
fase1_discovery/validators/check_rls.py
Permanent stub for RLS audit — full implementation deferred to Epic 5.
"""
from fase1_discovery.validators import ValidationResult


def check_rls_roles(cfg: dict) -> ValidationResult:
    return ValidationResult(
        name="check_rls_roles",
        passed=True,
        message="RLS audit deferred — run Epic 5 for full RLS analysis",
        severity="warning",
    )
```

Replace with the full implementation (skeleton):

```python
"""
fase1_discovery/validators/check_rls.py
RLS DAX Audit — Email-Based Rule Detection (Story 5.2).

Scans RLS role DAX filter expressions for hardcoded email addresses.
Email addresses are NEVER logged at any level (NFR5).
"""
import re
import logging

from fase1_discovery.validators import ValidationResult
from src.auth import get_headers
from src.utils.retry import api_get

log = logging.getLogger(__name__)

EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def _collect_workspace_ids(cfg: dict) -> list[str]:
    """Return workspace IDs to scan: wave-scoped or all waves."""
    wave_name = cfg.get("api", {}).get("wave")
    waves = cfg.get("waves", {})
    if wave_name:
        return list(cfg["waves"][wave_name].get("workspace_ids", []))
    # --validate-only without --wave: union of all waves
    ids = []
    for wave_info in waves.values():
        ids.extend(wave_info.get("workspace_ids", []))
    return list(dict.fromkeys(ids))  # deduplicate, preserve order


def check_rls_roles(cfg: dict) -> ValidationResult:
    """
    Audit RLS DAX filter expressions for email-based rules.

    Wave-scoped when cfg["api"]["wave"] is set; full-tenant otherwise.
    NFR5: email addresses must never appear in any log output.
    """
    source_url = cfg.get("source", {}).get("base_url", "https://api.powerbi.com/v1.0/myorg")
    workspace_ids = _collect_workspace_ids(cfg)
    headers = get_headers(cfg, tenant_key="source")
    api_cfg = cfg.get("api", {})

    for workspace_id in workspace_ids:
        ds_data = api_get(
            f"{source_url}/groups/{workspace_id}/datasets",
            headers=headers,
            cfg=api_cfg,
        )
        for dataset in ds_data.get("value", []):
            ds_id = dataset["id"]
            ds_name = dataset.get("name", ds_id)

            roles_data = api_get(
                f"{source_url}/groups/{workspace_id}/datasets/{ds_id}/roles",
                headers=headers,
                cfg=api_cfg,
            )
            roles = roles_data.get("value", [])
            log.info("RLS audit: %s — %d roles checked", ds_id, len(roles))

            for role in roles:
                role_name = role.get("name", "")
                for perm in role.get("tablePermissions", []):
                    expr = perm.get("filterExpression", "")
                    if EMAIL_PATTERN.search(expr):
                        # NFR5: do NOT log expr or the matched email
                        return ValidationResult(
                            name="check_rls_roles",
                            passed=False,
                            severity="error",
                            message=(
                                f"Email-based RLS rules found in dataset '{ds_name}',"
                                f" role '{role_name}'. Replace with AD group membership checks."
                            ),
                        )

    return ValidationResult(
        name="check_rls_roles",
        passed=True,
        severity="warning",
        message="RLS audit complete — no email-based rules found",
    )
```

### Updating `test_validators.py` — Exact Blocks to Replace

**Block 1: Class rename + rewrite two tests + update four tests.**

Replace this exact block in `test_validators.py`:

```python
# ---------------------------------------------------------------------------
# TestCheckRlsRolesStub
# ---------------------------------------------------------------------------

class TestCheckRlsRolesStub:
    def test_returns_validation_result(self):
        r = check_rls_roles(_cfg())
        assert isinstance(r, ValidationResult)

    def test_name_is_check_rls_roles(self):
        r = check_rls_roles(_cfg())
        assert r.name == "check_rls_roles"

    def test_passed_is_true(self):
        r = check_rls_roles(_cfg())
        assert r.passed is True

    def test_severity_is_warning(self):
        r = check_rls_roles(_cfg())
        assert r.severity == "warning"

    def test_message_is_exact_deferred_text(self):
        r = check_rls_roles(_cfg())
        assert r.message == "RLS audit deferred — run Epic 5 for full RLS analysis"

    def test_always_passes_regardless_of_cfg(self):
        for cfg in [{}, _cfg(), {"source": {}}]:
            r = check_rls_roles(cfg)
            assert r.passed is True
```

With (mock helper `_no_datasets` returns empty dataset list):

```python
# ---------------------------------------------------------------------------
# TestCheckRlsRoles
# ---------------------------------------------------------------------------

def _no_datasets(*args, **kwargs):
    """api_get mock that returns no datasets — clean scan."""
    return {"value": []}


class TestCheckRlsRoles:
    def test_returns_validation_result(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert isinstance(r, ValidationResult)

    def test_name_is_check_rls_roles(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.name == "check_rls_roles"

    def test_passed_is_true(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.passed is True

    def test_severity_is_warning(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.severity == "warning"

    def test_returns_error_when_email_found(self):
        """Rewrite of test_message_is_exact_deferred_text."""
        def _email_role(*args, **kwargs):
            url = args[0]
            if "/datasets" in url and "/roles" not in url:
                return {"value": [{"id": "ds-1", "name": "Sales DS"}]}
            return {"value": [{"name": "Managers", "tablePermissions": [
                {"filterExpression": "[Email] = \"user@example.com\"", "name": "Sales"}
            ]}]}
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_email_role), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "Sales DS" in r.message
        assert "Managers" in r.message

    def test_returns_pass_when_no_email_found(self):
        """Rewrite of test_always_passes_regardless_of_cfg."""
        def _clean_role(*args, **kwargs):
            url = args[0]
            if "/datasets" in url and "/roles" not in url:
                return {"value": [{"id": "ds-1", "name": "Sales DS"}]}
            return {"value": [{"name": "Managers", "tablePermissions": [
                {"filterExpression": "[Region] = \"APAC\"", "name": "Sales"}
            ]}]}
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_clean_role), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.passed is True
```

### NFR5 Enforcement — Where Emails Must NOT Appear

The `filterExpression` string containing the email is scanned via `EMAIL_PATTERN.search(expr)`.
This must NEVER be passed to any `log.*` call. Only safe identifiers go to logs:
- `log.info("RLS audit: %s — %d roles checked", ds_id, len(roles))` — safe
- `message` in `ValidationResult` uses `ds_name` and `role_name` — safe

Explicitly **forbidden** patterns:
```python
log.debug("filterExpression: %s", expr)       # FORBIDDEN — may contain email
log.info("Email match: %s", m.group(0))       # FORBIDDEN — logs actual email
log.warning("Found: %s in %s", expr, role)   # FORBIDDEN
```

### API Response Navigation — Two Levels Deep

```python
roles_data = api_get(f"{source_url}/groups/{ws_id}/datasets/{ds_id}/roles", ...)
for role in roles_data.get("value", []):
    role_name = role.get("name", "")                      # level 1
    for perm in role.get("tablePermissions", []):          # level 2
        expr = perm.get("filterExpression", "")
        if EMAIL_PATTERN.search(expr):
            ...
```

`tablePermissions` can be missing or empty list — `role.get("tablePermissions", [])` handles both.
`filterExpression` can be missing — `perm.get("filterExpression", "")` handles that.

### New Test File Setup Pattern

```python
# tests/fase1_discovery/test_check_rls.py
import logging, pytest
from unittest.mock import patch
from fase1_discovery.validators import ValidationResult
from fase1_discovery.validators.check_rls import check_rls_roles

def _cfg(wave=None):
    cfg = {
        "source": {"base_url": "https://api.powerbi.com/v1.0/myorg",
                   "tenant_id": "s-tid", "client_id": "s-cid", "client_secret": "s-sec",
                   "scope": "https://analysis.windows.net/powerbi/api/.default"},
        "auth": {"method": "service_principal"},
        "api": {"retry_max": 1, "retry_backoff_seconds": 0, "rate_limit_pause_seconds": 0,
                "request_timeout_seconds": 5, "dry_run": True},
        "waves": {
            "wave1": {"workspace_ids": ["ws-1"]},
            "wave2": {"workspace_ids": ["ws-2"]},
        },
    }
    if wave:
        cfg["api"]["wave"] = wave
    return cfg

# api_get mock factory
def _make_api_get(ds_list, roles_by_ds):
    """Returns an api_get side_effect that routes by URL."""
    def _api_get(url, **kwargs):
        if "/roles" in url:
            ds_id = url.split("/datasets/")[1].split("/")[0]
            return {"value": roles_by_ds.get(ds_id, [])}
        # datasets endpoint
        return {"value": ds_list}
    return _api_get
```

### Wave Scoping — `_collect_workspace_ids` Logic

```
cfg["api"]["wave"] = "wave1"  → returns cfg["waves"]["wave1"]["workspace_ids"] = ["ws-1"]
cfg["api"]["wave"] = None     → returns union: ["ws-1", "ws-2"] (all waves)
cfg["waves"] = {}             → returns []
```

`dict.fromkeys(ids)` deduplicates while preserving order (workspace_id appearing in multiple waves is scanned once).

### `_cfg()` in `test_validators.py` Already Has `waves` Key

The existing `_cfg()` helper in `test_validators.py` already has:
```python
"waves": {"wave1": {"workspace_ids": ["ws-1"]}},
```
And no `cfg["api"]["wave"]` set → full-tenant path → scans `ws-1`. All 6 updated tests use `_no_datasets` mock → no HTTP calls → safe.

### Regression Baseline

**249/249 tests passing** after Story 5.1. Must stay green.

The 6 tests in `TestCheckRlsRolesStub` will FAIL if not updated (stub behavior is gone).
Task 2 must be done before Task 4 (regression run).

Test command: `.venv/bin/python -m pytest tests/ -q --ignore=.venv`

### References

- [fase1_discovery/validators/check_rls.py] — entire file replaced (exact oldString above)
- [tests/fase1_discovery/test_validators.py lines 274–301] — exact block to replace
- [epics.md#Story 5.2] — AC, email regex, NFR5, wave scoping
- [src/utils/retry.py#api_get] — returns dict
- [pipelines/run_wave.py#_build_overrides] — `cfg["api"]["wave"]` set by `--wave`

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- Entire `check_rls.py` replaced; `_collect_workspace_ids` helper handles wave-scoped vs full-tenant union.
- `EMAIL_PATTERN` compiled at module level for efficiency.
- `filterExpression` scanned but never passed to any log call (NFR5 enforced).
- `get_headers` + `api_get` imported at module level so tests can patch via `fase1_discovery.validators.check_rls.*`.
- `TestCheckRlsRolesStub` → `TestCheckRlsRoles` — all 6 tests updated; `_no_datasets` mock avoids real auth.
- `_email_role`/`_clean_role` mocks in updated tests use `**kwargs` (not positional) for URL routing.
- `_make_api_get` factory in new test file routes by `/roles` substring in URL.
- Regression baseline: **254/254 passing** (249 existing + 5 new).

### File List

- `fase1_discovery/validators/check_rls.py` — stub replaced with full implementation
- `tests/fase1_discovery/test_validators.py` — class renamed, 2 tests rewritten, 4 tests updated
- `tests/fase1_discovery/test_check_rls.py` — new test file (5 tests)

---

## Code Review Findings (2026-05-15)

### Patched

1. **Timezone-naive timestamp in `generate_rls_remediation_csv`** [check_rls.py:~158] —
   `datetime.now()` → `datetime.now(timezone.utc)`; added `timezone` to import. Consistent with
   the same fix applied in `audit.py` and `assign_access.py`.

2. **`tablePermissions: null` → `TypeError`** [check_rls.py:~88] —
   `role.get("tablePermissions", [])` returns `None` when the key is explicitly `null` in the API
   response, causing `TypeError: 'NoneType' object is not iterable`. Fixed with `role.get("tablePermissions") or []`.

3. **`filterExpression: null` → `TypeError`** [check_rls.py:~89] —
   Same pattern: `perm.get("filterExpression", "")` returns `None` if the value is explicit null.
   `EMAIL_PATTERN.search(None)` raises `TypeError`. Fixed with `perm.get("filterExpression") or ""`.

4. **Silent empty scan on unknown wave name** [check_rls.py:~35] —
   `_collect_workspace_ids` returned `[]` with no diagnostic when `wave_name` is set but absent
   from `cfg["waves"]`, causing the audit to silently report "no violations" on a misconfigured run.
   Added `log.warning("RLS audit: unknown wave %r — no workspaces to scan", wave_name)`.

### Deferred

- **Double API scan** — `check_rls_roles` and `generate_rls_remediation_csv` each invoke
  `_scan_rls_violations` independently, doubling all API calls when both run in the same pipeline
  pass. Caching/memoisation would require refactoring the call graph; deferred.
- **Duplicate workspace IDs in wave-scoped path** — `dict.fromkeys` dedup is applied only in the
  all-waves else-branch; the wave-scoped path skips it. Operator-prepared configs make duplicates
  unlikely. Deferred.

### Regression

316 / 316 passed, 0 warnings after all patches.
