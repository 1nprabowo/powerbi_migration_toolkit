# Story 5.3: RLS Remediation Recommendations

Status: done

## Story

As an operator,
I want a remediation recommendation for each email-based RLS rule with a clear fix template,
so that I know exactly how to fix the rule — not just that it's broken.

## Acceptance Criteria

1. **Given** `check_rls_roles(cfg)` found one or more email-based DAX rules
   **When** the pre-flight report is printed
   **Then** for each flagged rule, a remediation line is appended:
   `"[dataset_name / role_name] Email-based RLS detected. Replace with AD group membership check — see remediation CSV"`

2. `output/rls_remediation_{ts}.csv` is generated with columns:
   - `dataset_id`, `dataset_name`, `role_name`
   - `dax_expression`: original expression with email replaced by `[REDACTED_EMAIL]`
     e.g. `USERPRINCIPALNAME() = "[REDACTED_EMAIL]"` — NFR5 compliant, no raw email in output files
   - `recommendation`: actionable fix template with explicit placeholder:
     `Replace with: USERNAME() IN GROUPMEMBERS("{ad_group_name}") — ask your AD admin for the security group that includes the redacted email address`

3. `{ad_group_name}` is a literal placeholder in the CSV — the system cannot determine the correct
   AD group automatically; the operator fills it in after consulting their AD admin.

4. Unit tests cover: recommendation generated per flagged rule, CSV columns correct, email redacted
   in `dax_expression`, `recommendation` contains literal `{ad_group_name}` placeholder.

## Implementation Notes

Story 5.3 was implemented co-located with Story 5.2 inside
`fase1_discovery/validators/check_rls.py`. Key additions:

- **`_scan_rls_violations(cfg)`** — shared internal helper that collects ALL email-based violations
  across all scanned workspaces (full list, not early-return), returning a list of dicts with
  `workspace_id`, `dataset_id`, `dataset_name`, `role_name`, `dax_expression`.
- **`generate_rls_remediation_csv(cfg, output_dir)`** — writes
  `output/rls_remediation_{ts}.csv` with `[REDACTED_EMAIL]` redaction (NFR5), returns
  `(csv_path, rls_flags)` where `rls_flags = {dataset_id: True}` for each violating dataset.
- **`check_rls_roles(cfg)`** — refactored to call `_scan_rls_violations()` and report the count
  and first violation in the `ValidationResult.message`.
- `generate_rls_remediation_csv` is called from `pipelines/run_wave.py` after the pre-flight
  validation step; its `rls_flags` output is passed to `run_uat` in Epic 6.

CSV columns: `workspace_id`, `dataset_id`, `dataset_name`, `role_name`, `dax_expression`, `recommendation`

`_RECOMMENDATION_TEMPLATE` constant:
```
Replace with: USERNAME() IN GROUPMEMBERS("{ad_group_name}") — ask your AD admin for the security group that includes the redacted email address
```

## Tasks / Subtasks

- [x] Task 1: Implement `generate_rls_remediation_csv(cfg, output_dir)` in
      `fase1_discovery/validators/check_rls.py` (AC: 1–3)
  - [x] `_scan_rls_violations` helper — collects full violation list, no early-return
  - [x] CSV written to `output/rls_remediation_{ts}.csv` with all 6 required columns
  - [x] Email redacted to `[REDACTED_EMAIL]` in `dax_expression` (NFR5)
  - [x] Literal `{ad_group_name}` placeholder in `recommendation` column
  - [x] Returns `(csv_path, rls_flags)` — `rls_flags` consumed by `run_uat` in Epic 6

- [x] Task 2: Refactor `check_rls_roles` to use `_scan_rls_violations` (no behaviour change)
  - [x] Reports violation count + first dataset/role name in message

- [x] Task 3: Write unit tests in `tests/fase1_discovery/test_check_rls.py` (AC: 4)
  - [x] `TestGenerateRlsRemediationCsv::test_returns_none_when_no_violations`
  - [x] `TestGenerateRlsRemediationCsv::test_csv_written_when_violations_found`
  - [x] `TestGenerateRlsRemediationCsv::test_csv_filename_starts_with_rls_remediation`
  - [x] `TestGenerateRlsRemediationCsv::test_csv_has_correct_columns`
  - [x] `TestGenerateRlsRemediationCsv::test_email_redacted_in_dax_expression`
  - [x] `TestGenerateRlsRemediationCsv::test_recommendation_has_ad_group_placeholder`
  - [x] `TestScanRlsViolations::test_collects_all_violations_across_datasets`
  - [x] `TestScanRlsViolations::test_returns_empty_when_no_violations`

- [x] Task 4: Wire `generate_rls_remediation_csv` into `pipelines/run_wave.py`
  - [x] Called after pre-flight; `rls_flags` threaded to `run_uat`

- [x] Task 5: Run full regression suite
  - [x] 314 tests pass (13 RLS-specific tests, all passing)
