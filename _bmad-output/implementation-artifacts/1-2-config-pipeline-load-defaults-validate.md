# Story 1.2: Config Pipeline — Load, Defaults, Validate

Status: done

## Story

As an operator,
I want the toolkit to load `config/config.yaml`, apply safe defaults for optional keys, and validate all required sections at startup,
so that misconfiguration raises a clear `ConfigError` at the entry point — not a `KeyError` buried in a fase module.

## Acceptance Criteria

1. `src/config.py` is created with `load_yaml`, `apply_defaults`, `validate_config` (and `apply_cli_overrides` — see Dev Notes)
2. `validate_config(cfg)` raises `ConfigError` with a message identifying the exact missing key when any required key is absent
3. `apply_defaults(cfg)` sets `api.dry_run=True`, `api.skip_discovery=False`, `auth.method="service_principal"` when those keys are absent
4. `config/config.yaml` is updated: duplicate `uat:` section removed, `uat.tolerance_pct` key added, `auth:` section added with `method` key
5. `validate_config` checks all required keys: `source.tenant_id`, `source.client_id`, `source.client_secret`, `target.tenant_id`, `target.client_id`, `target.client_secret`, `auth.method`, `uat.tolerance_pct` — **ratified deviation from original spec**: credentials validated at source/target (where `get_token()` reads them at runtime); `auth.client_id/secret` were dead keys never consumed by any code.
6. Unit tests in `tests/test_config.py` cover: valid config, each missing required key raises `ConfigError`, defaults applied correctly when keys absent

## Tasks / Subtasks

- [x] Task 1: Create `src/config.py` (AC: 1, 2, 3, 5)
  - [x] Implement `load_yaml(path: str) -> dict` — loads YAML with `yaml.safe_load`
  - [x] Implement `apply_defaults(cfg: dict) -> dict` — sets 3 defaults via dotted-path helper
  - [x] Implement `apply_cli_overrides(cfg: dict, overrides: dict) -> dict` — merges a plain dict of `{"dotted.key": value}` pairs into cfg; Story 1.4 calls this with `vars(args)`, but this function must have zero dependency on argparse
  - [x] Implement `validate_config(cfg: dict) -> None` — checks 6 required keys, raises `ConfigError` on first missing
- [x] Task 2: Fix `config/config.yaml` (AC: 4)
  - [x] Remove duplicate `uat:` section (currently two `uat:` keys — last one wins in YAML, first is silently ignored)
  - [x] Rename `uat.numeric_tolerance_pct` → `uat.tolerance_pct` (required key name per AC5 and Story 1.3+)
  - [x] Add `auth:` section with `method: "service_principal"` and placeholder `client_id`/`client_secret`
- [x] Task 3: Write unit tests `tests/test_config.py` (AC: 6)
  - [x] Test `load_yaml` loads a valid YAML file
  - [x] Test `validate_config` passes on valid config
  - [x] Test `validate_config` raises `ConfigError` for each of the 6 required keys individually
  - [x] Test `apply_defaults` sets `api.dry_run=True` when absent
  - [x] Test `apply_defaults` sets `api.skip_discovery=False` when absent
  - [x] Test `apply_defaults` sets `auth.method="service_principal"` when absent
  - [x] Test `apply_defaults` does NOT override values already present

## Dev Notes

### What to Create

**`src/config.py`** — new file. This is the canonical config pipeline for the entire toolkit.

```python
import yaml
import logging
from src.exceptions import ConfigError

log = logging.getLogger(__name__)

# Required keys — validate_config() checks these in order
REQUIRED_KEYS = [
    "source.tenant_id",
    "target.tenant_id",
    "auth.method",
    "auth.client_id",
    "auth.client_secret",
    "uat.tolerance_pct",
]

# Safe defaults for optional keys — apply_defaults() sets these when absent
DEFAULTS = {
    "api.dry_run": True,
    "api.skip_discovery": False,
    "auth.method": "service_principal",
}
```

**Dotted-path helper (internal, not exported):** Both `apply_defaults` and `validate_config` need to read/write nested dict keys via dotted paths like `"api.dry_run"`. Implement a small `_get(cfg, path)` and `_set(cfg, path, value)`:

```python
def _get(cfg: dict, dotted_path: str):
    """Return value at dotted path, or None if any key is missing."""
    keys = dotted_path.split(".")
    node = cfg
    for k in keys:
        if not isinstance(node, dict) or k not in node:
            return None
        node = node[k]
    return node

def _set(cfg: dict, dotted_path: str, value) -> None:
    """Set value at dotted path, creating intermediate dicts as needed."""
    keys = dotted_path.split(".")
    node = cfg
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    node[keys[-1]] = value
```

**`load_yaml(path: str) -> dict`:**
```python
def load_yaml(path: str) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)
```

**`apply_defaults(cfg: dict) -> dict`:**
- Iterates `DEFAULTS` — only sets a key if `_get(cfg, path)` returns `None`
- Returns the same `cfg` dict (mutates in-place, also returns for chaining)
- Does NOT override existing values

**`validate_config(cfg: dict) -> None`:**
- Iterates `REQUIRED_KEYS` in order
- For each key, calls `_get(cfg, key)` — if result is `None`, raises:
  ```python
  raise ConfigError(
      f"Missing required config key '{key}'. "
      f"Add it to config/config.yaml."
  )
  ```
- Stops on first missing key (fail-fast)
- On success: returns None, no side effects

**`apply_cli_overrides(cfg: dict, overrides: dict) -> dict`:**
- Takes a plain `dict` of `{"dotted.key": value}` pairs — **no argparse dependency**
- Story 1.4 will call this as `apply_cli_overrides(cfg, vars(args))` after filtering out `None` values
- Only sets a key when value is not `None` (allows caller to skip unset flags):
  ```python
  def apply_cli_overrides(cfg: dict, overrides: dict) -> dict:
      # CLI flags always win — documented explicitly
      for key_path, value in overrides.items():
          if value is not None:
              _set(cfg, key_path, value)
      return cfg
  ```
- Example call from Story 1.4: `apply_cli_overrides(cfg, {"api.dry_run": True, "api.wave": "wave1"})`
- This function is pure dict merge — it has no knowledge of argparse, flag names, or CLI semantics

### What to Fix in `config/config.yaml`

**Problem 1 — Duplicate `uat:` section (lines ~74 and ~86):**
YAML silently ignores the first key when a top-level key appears twice. The first `uat:` block is dead code. Fix: delete the first `uat:` block entirely, keep only one.

**Problem 2 — Wrong key name `numeric_tolerance_pct` → `tolerance_pct`:**
`validate_config` checks for `uat.tolerance_pct`. The current config has `uat.numeric_tolerance_pct`. This mismatch will cause `validate_config` to raise `ConfigError` on a valid config. Fix: rename the key.

**Problem 3 — Missing `auth:` section:**
`validate_config` checks `auth.method`, `auth.client_id`, `auth.client_secret`. None of these exist in the current config. Fix: add the section below `target:`.

**Resulting `auth:` section to add:**
```yaml
# -----------------------------------------------------------------------------
# AUTHENTICATION
# -----------------------------------------------------------------------------
auth:
  method: "service_principal"    # "service_principal" or "oauth2"
  # For service_principal: use per-tenant client_id/client_secret in source/target above.
  # These fields satisfy validate_config; actual credentials are read from source/target
  # by get_token(cfg, tenant_key=) in Story 1.3.
  client_id: "YOUR_SP_CLIENT_ID"      # Use env var or fill from source/target
  client_secret: "YOUR_SP_SECRET"     # Use env var: PBI_SOURCE_SECRET / PBI_TARGET_SECRET
```

**Note on `auth.client_id` vs `source.client_id`:** The AC specifies that `validate_config` checks `auth.client_id` and `auth.client_secret`. Story 1.3 will read credentials from `cfg[tenant_key]["client_id"]` (i.e., `cfg["source"]["client_id"]`). The `auth.client_id` field in config is a presence check, not the actual credential used for API calls. Add a comment making this explicit.

### What NOT to Do

- Do NOT modify `pipelines/run_wave.py` — that happens in Story 1.4. `src/config.py` is purely the module; wiring into the entry point is Story 1.4's job.
- Do NOT call `load_yaml` at module level in `src/config.py` — it's a function, not executed on import.
- Do NOT add a `validate_config` call inside `load_yaml` — they are intentionally separate steps so Story 1.4 can insert `apply_defaults` and `apply_cli_overrides` between them.
- Do NOT change the `numeric_tolerance_pct` key name anywhere except `config.yaml` — the existing `fase4_uat/uat_compare.py` reads `cfg["uat"].get("numeric_tolerance_pct", 0.01)`. When you rename the key in config.yaml, add a comment there noting that `uat_compare.py` will be updated in Story 6.1 to read `tolerance_pct`.
- Do NOT add `migration.refresh_timeout_minutes` or `migration.pbix_backup` to DEFAULTS — those are added in Story 3.3.

### Existing Code — What This Story Must Not Break

**`fase4_uat/uat_compare.py` line ~45:**
```python
TOLERANCE = cfg["uat"].get("numeric_tolerance_pct", 0.01)
```
This reads `numeric_tolerance_pct` at module load time from the global `cfg`. When you rename the key in `config.yaml`, this line will use the `.get()` fallback `0.01` — behavior preserved. Mark a TODO comment in `config.yaml` that `uat_compare.py` must be updated in Story 6.1.

**`fase1_discovery/inventory.py`, `fase3_migration/migrate_datasets.py`, others:**
These all do `with open("config/config.yaml") as f: cfg = yaml.safe_load(f)` at module load. This pattern is unchanged in Story 1.2. Only Story 1.4 replaces the global cfg load in `run_wave.py`.

**`src/utils/retry.py`** — no changes, no dependency on config module.

**`.venv/`** — the project now has a `.venv` directory at root (created during Story 1.1 implementation). It should be added to `.gitignore`. Check if it's already there; if not, add it.

### Project Structure Notes

- New file: `src/config.py` — shared infrastructure, `src/` root (same level as `auth.py`)
- New test file: `tests/test_config.py`
- Modified: `config/config.yaml` — fix duplicate uat, rename key, add auth section
- Modified: `.gitignore` — add `.venv/` if not already present

### Testing Standards

- Framework: pytest, run via `.venv/bin/python -m pytest`
- Use `tmp_path` pytest fixture to write temporary YAML files for `test_load_yaml`
- For `validate_config` tests: build minimal valid cfg dict in the test, then `del cfg["source"]["tenant_id"]` per test case — don't read from disk
- For `apply_defaults` tests: build a cfg dict with keys missing, call `apply_defaults`, assert values set
- All 6 required keys must each have their own test case — do not loop over them

### References

- Story 1.1 output: [src/exceptions.py](../../../src/exceptions.py) — `ConfigError` used here
- Architecture — "Decision: CLI Flags → Config Merge": [architecture.md](../../planning-artifacts/architecture.md)
- Architecture — DEFAULTS pattern and `apply_cli_overrides` order: same section
- Current `config.yaml` bug: duplicate `uat:` at lines ~74 and ~88
- Story 1.4 will import: `load_yaml`, `apply_defaults`, `apply_cli_overrides`, `validate_config` from `src.config`

## Dev Agent Record

### Agent Model Used

Claude Sonnet 4.6

### Debug Log References

### Completion Notes List

- Created `src/config.py` with `load_yaml`, `apply_defaults`, `apply_cli_overrides`, `validate_config`, and internal `_get`/`_set` dotted-path helpers. `apply_cli_overrides` takes a plain `dict` — no argparse dependency.
- Fixed `config/config.yaml`: removed first (dead) `uat:` block, renamed `numeric_tolerance_pct` → `tolerance_pct`, added `auth:` section with `method`/`client_id`/`client_secret`.
- Added `.venv/` to `.gitignore` (venv created during Story 1.1 implementation was untracked).
- Installed `pyyaml` in `.venv` (required by `src/config.py` and tests).
- 26 new tests in `tests/test_config.py` — all passing. Full regression: 41/41.
- `uat_compare.py` compatibility preserved: it uses `.get("numeric_tolerance_pct", 0.01)` fallback, unaffected by rename. TODO comment added in `config.yaml` for Story 6.1 update.

### File List

- src/config.py (new)
- tests/test_config.py (new)
- config/config.yaml (modified — duplicate uat removed, tolerance_pct renamed, auth section added)
- .gitignore (modified — added .venv/)

### Review Findings

- [x] [Review][Decision] REQUIRED_KEYS checks source/target credentials instead of spec-mandated auth.client_id and auth.client_secret — **ratified**: source/target keys are what get_token() actually reads; auth.client_id/secret were dead keys. AC5 updated to match. [src/config.py:22]
- [x] [Review][Patch] SECURITY: Real client_secret values hardcoded in config/config.yaml — replaced with YOUR_SOURCE/TARGET_CLIENT_SECRET placeholders [config/config.yaml:8,17]
- [x] [Review][Patch] DEFAULTS contains migration.* and mappings.* keys explicitly banned for this story — removed [src/config.py:35]
- [x] [Review][Patch] load_yaml returns None for empty YAML causing AttributeError in apply_defaults — added isinstance guard raising ConfigError [src/config.py:62]
- [x] [Review][Patch] yaml.YAMLError not caught in load_yaml — wrapped in ConfigError with from exc chaining [src/config.py:62]
- [x] [Review][Patch] _set crashes with TypeError when intermediate config node is a non-dict value — added isinstance guard raising ConfigError [src/config.py:54]
- [x] [Review][Defer] _get cannot distinguish explicit null from absent key — design decision for MVP; null == absent is acceptable convention [src/config.py:47] — deferred, pre-existing
- [x] [Review][Defer] Empty-string secrets pass validate_config — out of AC scope for this story; caller discipline [src/config.py:87] — deferred, pre-existing
