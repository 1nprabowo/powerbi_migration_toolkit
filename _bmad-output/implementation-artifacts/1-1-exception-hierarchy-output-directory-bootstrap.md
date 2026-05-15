# Story 1.1: Exception Hierarchy & Output Directory Bootstrap

Status: done

## Story

As an operator,
I want the toolkit to raise typed, descriptive exceptions for all domain errors (config, auth, API),
so that failures are immediately actionable and never appear as bare Python tracebacks.

## Acceptance Criteria

1. `src/exceptions.py` is created defining `MigrationError`, `ConfigError`, `AuthError`, `ApiError` — all inheriting from `MigrationError`
2. `output/` directory is confirmed in `.gitignore` — runtime artifacts must not be committed
3. All four exception types can be imported cleanly from `src.exceptions`
4. No existing module has a bare `raise Exception(...)` or `raise ValueError(...)` for domain errors

## Tasks / Subtasks

- [x] Task 1: Create `src/exceptions.py` (AC: 1, 3)
  - [x] Define `MigrationError(Exception)` as base
  - [x] Define `ConfigError(MigrationError)`
  - [x] Define `AuthError(MigrationError)`
  - [x] Define `ApiError(MigrationError)`
  - [x] Add module-level docstring and a brief comment per class explaining when to raise it
- [x] Task 2: Verify `.gitignore` contains `output/` (AC: 2)
  - [x] Open `.gitignore` and confirm `output/` line is present (it already is — just verify, no edit needed)
- [x] Task 3: Audit existing modules for bare `raise Exception` / `raise ValueError` (AC: 4)
  - [x] `grep -rn "raise Exception\|raise ValueError" --include="*.py"` from project root
  - [x] If any found, replace with the appropriate `MigrationError` subclass
  - [x] Note: `raise RuntimeError` instances in `src/auth.py` and `fase3_migration/migrate_datasets.py` are out of scope for this story — they will be replaced in Stories 1.3 and 3.3 respectively
- [x] Task 4: Write unit test `tests/test_exceptions.py` (AC: 1, 3)
  - [x] Test that each class can be instantiated with a message
  - [x] Test that all four are subclasses of `MigrationError`
  - [x] Test that `MigrationError` is a subclass of `Exception`
  - [x] Test import path: `from src.exceptions import MigrationError, ConfigError, AuthError, ApiError`

## Dev Notes

### What to Create

**`src/exceptions.py`** — new file. This is the single exception definition module for the entire toolkit. Pattern from architecture:

```python
class MigrationError(Exception):
    """Base for all toolkit exceptions. Never raise this directly — use a subclass."""

class ConfigError(MigrationError):
    """Raised by validate_config() and load_yaml() on missing/invalid config keys.
    Message must identify the exact missing key and what to do."""

class AuthError(MigrationError):
    """Raised by get_token() on HTTP 4xx/5xx from the token endpoint, or missing env var.
    Message must never contain credentials, tokens, or client_secret values."""

class ApiError(MigrationError):
    """Raised by api_get/api_post/api_patch on non-retryable HTTP errors (4xx except 429).
    Message should include status_code, endpoint, and truncated response body."""
```

No additional logic needed in `src/exceptions.py` — pure class definitions only. Downstream stories wire these into each module.

### What NOT to Do

- Do NOT add a `details` dict parameter to any exception class. Plain string messages only for MVP. If structured details are needed in future, `details: dict = None` can be added backward-compatibly then — all downstream stories (1.2, 2.4, etc.) must use plain string raises: `raise ConfigError("Missing key 'source.tenant_id'. Add to config/config.yaml.")`.
- Do NOT modify `src/auth.py` in this story. Its `RuntimeError` raises are replaced in Story 1.3 which completely rewrites `get_token()` with a new signature `get_token(cfg, tenant_key=)`.
- Do NOT modify `fase3_migration/migrate_datasets.py`. Its `RuntimeError` is replaced in Story 3.3.
- Do NOT remove or change `output/` from `.gitignore` — it's already there and correct.
- Do NOT add `__all__` or `__version__` unless you have a reason.

### Project Structure Notes

- New file: `src/exceptions.py` — lives in `src/` root (shared infrastructure, not a utility)
- New test file: `tests/test_exceptions.py`
- `.gitignore` already contains `output/` on line 8 — verify only, no edit needed

### Existing Code State (What This Story Touches)

**`.gitignore` (verify only):**
```
output/      ← already present on line 8
logs/        ← already present
```

**`src/auth.py` (READ ONLY in this story — do not modify):**
- Currently uses `raise RuntimeError(...)` at lines 58 and 75
- The signature is `get_token(tenant_cfg: dict)` — Story 1.3 changes this to `get_token(cfg, tenant_key=)`
- Do not touch auth.py here; the RuntimeError → AuthError migration happens in Story 1.3

**`fase3_migration/migrate_datasets.py` (READ ONLY in this story):**
- Has `raise RuntimeError(...)` at ~line 111 inside `export_pbix()`
- Story 3.3 will replace this with `ApiError`
- Do not touch it here

**`src/utils/retry.py` (READ ONLY):**
- Raises `requests.HTTPError` on exhausted retries — this is intentional, not a domain error
- No change needed in this story or any other story

**Bare `raise Exception` / `raise ValueError` audit result:**
- Pre-audited: none found in the current codebase. The grep in Task 3 will confirm this. If found, replace with the appropriate subclass.

### Architecture Compliance

- Module-level logger: `log = logging.getLogger(__name__)` — **not needed** in `src/exceptions.py` (no runtime logic)
- Exception hierarchy mirrors architecture section "Format Patterns → Error Handling" exactly
- All downstream stories (1.2, 1.3, 2.x, 3.x etc.) will import from `src.exceptions` — this file is a pure prerequisite

### Testing Standards

- Framework: pytest (assumed from existing `tests/` structure)
- File location: `tests/test_exceptions.py`
- No mocking needed — pure unit test
- All four exception imports must work in a single `from src.exceptions import ...` statement
- Inheritance chain must be verifiable via `issubclass()`

### References

- Exception hierarchy definition: [architecture.md](../../planning-artifacts/architecture.md) — "Format Patterns → Error Handling" section
- Story dependencies downstream: Story 1.2 imports `ConfigError`, Story 1.3 imports `AuthError`, Stories 3.x import `ApiError`
- `.gitignore` current state: [.gitignore](../../../../.gitignore) — `output/` already present

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- Created `src/exceptions.py` with 4-class hierarchy: `MigrationError`, `ConfigError`, `AuthError`, `ApiError`. Pure class definitions, no runtime logic, no `details` dict (MVP decision locked).
- Verified `.gitignore` already contains `output/` on line 7 — no edit needed.
- Bare raise audit (`raise Exception`, `raise ValueError`) found zero hits in project source files. Only `RuntimeError` in `src/auth.py` and `fase3_migration/migrate_datasets.py` — both scoped to Stories 1.3 and 3.3 respectively.
- 15 pytest tests written and passing: hierarchy, instantiation, raisability, catch-as-parent coverage.
- Full regression suite: 15/15 passed, 0 failures.
- Test environment: `.venv` (Python 3.12.3, pytest 9.0.3) created at project root.

### File List

- src/exceptions.py (new)
- tests/test_exceptions.py (new)

### Review Findings

- [x] [Review][Patch] test_all_caught_as_exception uses bare for loop — replace with @pytest.mark.parametrize for independent test IDs [tests/test_exceptions.py:56]
- [x] [Review][Defer] AuthError credential-leakage protection is documentation-only — no runtime enforcement [src/exceptions.py:26] — deferred, pre-existing; spec mandates pure class definitions; address via downstream code discipline or a future linting story
- [x] [Review][Defer] MigrationError is directly instantiable — "never raise this directly" contract unenforced [src/exceptions.py:18] — deferred, pre-existing; making abstract would require logic beyond pure class defs; MVP convention-only acceptable
- [x] [Review][Defer] ApiError truncation is unenforced — unbounded message size possible [src/exceptions.py:31] — deferred, pre-existing; truncation logic contradicts pure class definitions; downstream caller responsibility
- [x] [Review][Defer] ApiError excludes 429 in docstring but no RateLimitError class exists to enforce it [src/exceptions.py:30] — deferred, pre-existing; separate class out of scope for this story
- [x] [Review][Defer] No exception chaining test coverage (raise X from Y) — tests/test_exceptions.py — deferred, pre-existing; not in AC scope for this story
