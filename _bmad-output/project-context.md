---
project_name: 'powerbi_migration_toolkit'
user_name: 'Indrap'
date: '2026-05-12'
sections_completed:
  - technology_stack
  - python_rules
  - api_http_rules
  - migration_sequencing
  - testing_output_quality
existing_patterns_found: 12
---

# Project Context for AI Agents

_Critical rules and patterns AI agents must follow when implementing code in this project.
Focus on unobvious details that agents might otherwise miss._

---

## Technology Stack & Versions

- **Python** 3.11 (conda env: `pbi-migration`, defined in `environment.yml`)
- **requests** ≥ 2.31.0 — all HTTP calls go through `src/utils/retry.py` wrappers, never raw
- **pyyaml** ≥ 6.0 — config loaded via `yaml.safe_load()`
- **pandas** ≥ 2.0.0 — Excel I/O with `openpyxl` engine
- **openpyxl** ≥ 3.1.0 — required by pandas for `.xlsx` read/write
- **msal** ≥ 1.24.0 — installed but NOT used; auth is implemented via raw OAuth2 in `src/auth.py`

> Do NOT use `msal` in new code — use `src.auth.get_headers(tenant_cfg)` instead.

---

## Critical Implementation Rules

### Python-Specific Rules

- **Always run from project root** — every script does `open("config/config.yaml")` with a relative
  path. Running from a subdirectory will crash with `FileNotFoundError`.
- **Always execute as module** — `python -m fase1_discovery.inventory`, never
  `python fase1_discovery/inventory.py`. The `sys.path.insert` at the top of each file depends on this.
- **Config loaded at module level** — do not lazy-load config inside functions. Pattern:
  ```python
  with open("config/config.yaml") as f:
      cfg = yaml.safe_load(f)
  ```
- **Logger initialized immediately after config** — `logger = setup_logger("script_name", cfg["project"]["log_dir"])`
- **Output dir created at startup** — `os.makedirs(cfg["project"]["output_dir"], exist_ok=True)`
- **Output filenames are timestamped** — use `datetime.now().strftime("%Y%m%d_%H%M%S")` suffix on all output files.
- **`fase2_setup/` is intentionally empty** — do not add logic there without a runbook step to back it up.

### API & HTTP Rules

- **Never use raw `requests`** — always use wrappers from `src.utils.retry`:
  ```python
  from src.utils.retry import api_get, api_post, api_patch
  data = api_get(url, headers=headers, cfg=cfg["api"])
  ```
- **Always pass `cfg["api"]`** to retry wrappers — controls `retry_max`, `backoff`, `rate_limit_pause`, `timeout`.
- **Auth via `get_headers()`** — returns `{"Authorization": "Bearer <token>"}` with automatic token caching:
  ```python
  from src.auth import get_headers
  headers = get_headers(cfg, tenant_key="source")   # or tenant_key="target"
  ```
  **Breaking change (Story 1.3):** old `get_headers(cfg["source"])` signature is gone. Always pass the full `cfg` dict and `tenant_key`.
- **Power BI paginates at `$top=100`** — loop until `len(batch) < 100`:
  ```python
  while True:
      batch = api_get(url, ..., params={"$top": 100, "$skip": skip})["value"]
      results.extend(batch)
      if len(batch) < 100:
          break
      skip += 100
  ```
- **Dry-run default is `True`** — always read `DRY_RUN = cfg["api"].get("dry_run", True)` and gate all
  mutating calls behind it. Never skip this check in new scripts.
- **Secret resolution** — if `client_secret` starts with `YOUR_`, it resolves from env var
  (`PBI_SOURCE_SECRET` / `PBI_TARGET_SECRET`). The target tenant's secret in `config.yaml` is currently
  a real value, so the env-var fallback will NOT trigger for it — do not assume env-var resolution always runs.
- **Missing `uat:` config section** — `uat_compare.py` reads `cfg["uat"]["numeric_tolerance_pct"]` but
  `config.yaml` has no `uat:` block. Add it before running Fase 4, or the script crashes at import time.

### Migration Sequencing Rules

- **Critical order — never deviate:**
  ```
  Datasets → Reports → Dashboards → Connection re-pointing → Access assignment
  ```
  `migrate_datasets.py` must complete and refresh cleanly before `repoint_connections.py` runs on the same workspace.
- **Never run `assign_access.py` before datasets are refreshing** — runbook prohibition. Access before
  data = users can open broken reports.
- **Wave orchestration is the authoritative runner** — use `pipelines/run_wave.py` to execute a full
  wave. Do not run individual fase scripts ad hoc on live tenants without understanding the sequence.
- **`--skip-discovery` flag** — pass when Fase 1 outputs already exist for the wave. Do not re-run
  inventory against source tenant unnecessarily (rate-limit risk on 1,078 connections).
- **Shared dataset risk threshold** — datasets with **5+ dependent reports** are HIGH risk per runbook.
  Always migrate and validate these first within a wave. Flag is in `output/dependency_map_*.xlsx` → sheet `RiskFlags`.
- **Wave workspace IDs must be filled** — `config.yaml` `waves.wave1/2/3.workspace_ids` are empty `[]`.
  Leaving them empty does not mean "all workspaces" — populate from inventory output before running a wave.
- **Mapping CSVs are placeholders** — `connection_mapping.csv`, `workspace_mapping.csv`, and
  `user_access_matrix.csv` all contain `FILL_*` sentinel values. Always validate CSVs before a live run.

### Testing Rules

- **`tests/` is empty** — no test framework is configured yet. When adding tests, use `pytest`.
  Do not assume `unittest` conventions.
- **All fase modules import `src.*`** — tests must run from project root or set `sys.path` the same
  way each module does (`sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))`).
- **Dry-run mode is the safe test harness** — set `api.dry_run: true` in `config.yaml` to exercise
  pipeline logic without live API calls. Integration tests should enforce this.

### Output & Logging Rules

- **Log format is fixed** — `setup_logger()` writes `%(asctime)s | %(levelname)-8s | %(name)s | %(message)s`.
  Do not configure a different format in individual scripts; call `setup_logger()` and use its return value.
- **Console = INFO, file = DEBUG** — detailed trace goes to `logs/<script>_<timestamp>.log` only.
  Do not elevate noisy debug lines to INFO.
- **Excel output uses named sheets** — all `.xlsx` outputs use `pandas.ExcelWriter` with explicit
  `sheet_name=` arguments. Match existing sheet names if extending a script (e.g., `Workspaces`,
  `Reports`, `Datasets`, `Summary`).
- **CSV audit logs use `csv.DictWriter`** — one row per operation, with a `timestamp` field in ISO format.

### Critical Anti-Patterns

- **Do NOT import from `msal`** — it is installed but unused. Auth is in `src/auth.py`.
- **Do NOT hardcode tenant IDs, client IDs, or secrets** — always read from `cfg["source"]` /
  `cfg["target"]`. The target secret in `config.yaml` is currently a real credential — treat it as sensitive.
- **Do NOT call `requests.*` directly** — use `api_get`, `api_post`, `api_patch` from `src.utils.retry`.
- **Do NOT run scripts from a subdirectory** — relative path `config/config.yaml` will break.
- **Do NOT accept "looks close enough" in UAT** — `uat_compare.py` enforces a 1% tolerance threshold.
  Never lower this without explicit runbook approval.
