"""
tests/fase1_discovery/test_check_rls.py — Unit tests for check_rls_roles (Story 5.2).

Tests cover:
    - Wave-scoped scan: only wave's workspace_ids queried
    - Full-tenant scan on --validate-only (no wave): all waves' workspace_ids queried
    - Email pattern match: passed=False, severity="error", message has dataset + role name
    - No email match: passed=True
    - Email not logged (NFR5)
"""

import logging
import pytest
from unittest.mock import patch, call

from fase1_discovery.validators import ValidationResult
from fase1_discovery.validators.check_rls import (
    _scan_rls_violations,
    check_rls_roles,
    generate_rls_remediation_csv,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(wave=None):
    cfg = {
        "source": {
            "base_url": "https://api.powerbi.com/v1.0/myorg",
            "tenant_id": "s-tid",
            "client_id": "s-cid",
            "client_secret": "s-sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
        },
        "auth": {"method": "service_principal"},
        "api": {
            "retry_max": 1,
            "retry_backoff_seconds": 0,
            "rate_limit_pause_seconds": 0,
            "request_timeout_seconds": 5,
            "dry_run": True,
        },
        "waves": {
            "wave1": {"workspace_ids": ["ws-1"]},
            "wave2": {"workspace_ids": ["ws-2"]},
        },
    }
    if wave is not None:
        cfg["api"]["wave"] = wave
    return cfg


def _make_api_get(ds_list, roles_by_ds):
    """Return an api_get side_effect routing by URL."""
    def _api_get(url, **kwargs):
        if "/roles" in url:
            ds_id = url.split("/datasets/")[1].split("/")[0]
            return {"value": roles_by_ds.get(ds_id, [])}
        # datasets endpoint
        return {"value": ds_list}
    return _api_get


# ---------------------------------------------------------------------------
# TestWaveScopedScan
# ---------------------------------------------------------------------------

class TestWaveScopedScan:
    """wave set → only that wave's workspace_ids are queried."""

    def test_only_wave1_workspace_queried(self):
        called_urls = []

        def _track(url, **kwargs):
            called_urls.append(url)
            return {"value": []}

        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_track), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            check_rls_roles(_cfg(wave="wave1"))

        dataset_urls = [u for u in called_urls if "/datasets" in u and "/roles" not in u]
        assert all("ws-1" in u for u in dataset_urls)
        assert not any("ws-2" in u for u in dataset_urls)

    def test_duplicate_workspace_ids_in_wave_are_deduplicated(self):
        """Duplicate IDs in wave workspace_ids must not cause duplicate API calls."""
        called_urls = []

        def _track(url, **kwargs):
            called_urls.append(url)
            return {"value": []}

        cfg = _cfg(wave="wave1")
        cfg["waves"]["wave1"]["workspace_ids"] = ["ws-1", "ws-1", "ws-1"]

        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_track), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            check_rls_roles(cfg)

        dataset_urls = [u for u in called_urls if "/datasets" in u and "/roles" not in u]
        assert len(dataset_urls) == 1


# ---------------------------------------------------------------------------
# TestFullTenantScanOnValidateOnly
# ---------------------------------------------------------------------------

class TestFullTenantScanOnValidateOnly:
    """No wave set → all waves' workspace_ids are queried."""

    def test_both_workspaces_queried(self):
        called_urls = []

        def _track(url, **kwargs):
            called_urls.append(url)
            return {"value": []}

        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_track), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            check_rls_roles(_cfg(wave=None))

        dataset_urls = [u for u in called_urls if "/datasets" in u and "/roles" not in u]
        ws_hit = {u.split("/groups/")[1].split("/")[0] for u in dataset_urls}
        assert "ws-1" in ws_hit
        assert "ws-2" in ws_hit


# ---------------------------------------------------------------------------
# TestEmailPatternMatch
# ---------------------------------------------------------------------------

class TestEmailPatternMatch:
    """Role filterExpression contains email → passed=False, severity=error, message safe."""

    def test_email_in_dax_returns_error(self):
        api_get_mock = _make_api_get(
            ds_list=[{"id": "ds-1", "name": "Sales Report"}],
            roles_by_ds={"ds-1": [
                {"name": "RegionManagers", "tablePermissions": [
                    {"filterExpression": "[UserEmail] = \"boss@corp.example.com\"",
                     "name": "Employees"},
                ]},
            ]},
        )
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=api_get_mock), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg(wave="wave1"))

        assert r.passed is False
        assert r.severity == "error"
        assert "Sales Report" in r.message
        assert "RegionManagers" in r.message
        # Email must NOT appear in message (NFR5)
        assert "boss@corp.example.com" not in r.message


# ---------------------------------------------------------------------------
# TestNoMatchPass
# ---------------------------------------------------------------------------

class TestNoMatchPass:
    """filterExpression has no email → passed=True."""

    def test_no_email_returns_pass(self):
        api_get_mock = _make_api_get(
            ds_list=[{"id": "ds-1", "name": "Sales Report"}],
            roles_by_ds={"ds-1": [
                {"name": "RegionManagers", "tablePermissions": [
                    {"filterExpression": "[Region] = \"APAC\"", "name": "Employees"},
                ]},
            ]},
        )
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=api_get_mock), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg(wave="wave1"))

        assert r.passed is True
        assert r.severity == "warning"


# ---------------------------------------------------------------------------
# TestEmailNotLogged
# ---------------------------------------------------------------------------

class TestEmailNotLogged:
    """Email-containing DAX scanned → email string must not appear in any log record (NFR5)."""

    def test_email_never_in_log(self, caplog):
        email_addr = "secret@example.com"
        api_get_mock = _make_api_get(
            ds_list=[{"id": "ds-1", "name": "DS"}],
            roles_by_ds={"ds-1": [
                {"name": "Role1", "tablePermissions": [
                    {"filterExpression": f"[Email] = \"{email_addr}\"", "name": "T"},
                ]},
            ]},
        )
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=api_get_mock), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}), \
             caplog.at_level(logging.DEBUG, logger="fase1_discovery.validators.check_rls"):
            check_rls_roles(_cfg(wave="wave1"))

        for record in caplog.records:
            assert email_addr not in record.getMessage(), (
                f"Email address leaked into log record: {record.getMessage()}"
            )


# ---------------------------------------------------------------------------
# TestScanRlsViolations
# ---------------------------------------------------------------------------

class TestScanRlsViolations:
    """_scan_rls_violations collects ALL violations (collect-all, not early-return)."""

    def test_collects_all_violations_across_datasets(self):
        api_get_mock = _make_api_get(
            ds_list=[
                {"id": "ds-1", "name": "Dataset One"},
                {"id": "ds-2", "name": "Dataset Two"},
            ],
            roles_by_ds={
                "ds-1": [{"name": "Role A", "tablePermissions": [
                    {"filterExpression": '[Email] = "a@corp.com"', "name": "T"},
                ]}],
                "ds-2": [{"name": "Role B", "tablePermissions": [
                    {"filterExpression": '[Email] = "b@corp.com"', "name": "T"},
                ]}],
            },
        )
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=api_get_mock), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            violations = _scan_rls_violations(_cfg(wave="wave1"))

        assert len(violations) == 2
        names = {v["dataset_name"] for v in violations}
        assert "Dataset One" in names
        assert "Dataset Two" in names

    def test_returns_empty_when_no_violations(self):
        with patch("fase1_discovery.validators.check_rls.api_get", return_value={"value": []}), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            violations = _scan_rls_violations(_cfg(wave="wave1"))

        assert violations == []


# ---------------------------------------------------------------------------
# TestGenerateRlsRemediationCsv
# ---------------------------------------------------------------------------

def _violations_api_get():
    """api_get mock returning one dataset with one email-based role."""
    return _make_api_get(
        ds_list=[{"id": "ds-1", "name": "Sales Report"}],
        roles_by_ds={"ds-1": [
            {"name": "Managers", "tablePermissions": [
                {"filterExpression": '[Email] = "boss@corp.com"', "name": "Employees"},
            ]},
        ]},
    )


class TestGenerateRlsRemediationCsv:
    """generate_rls_remediation_csv — CSV output, email redaction, return value."""

    def test_returns_none_when_no_violations(self, tmp_path):
        with patch("fase1_discovery.validators.check_rls.api_get", return_value={"value": []}), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            csv_path, rls_flags = generate_rls_remediation_csv(_cfg(wave="wave1"), output_dir=str(tmp_path))

        assert csv_path is None
        assert rls_flags == {}

    def test_csv_written_when_violations_found(self, tmp_path):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_violations_api_get()), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            csv_path, rls_flags = generate_rls_remediation_csv(_cfg(wave="wave1"), output_dir=str(tmp_path))

        assert csv_path is not None
        assert csv_path.exists()
        assert rls_flags == {"ds-1": True}

    def test_csv_filename_starts_with_rls_remediation(self, tmp_path):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_violations_api_get()), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            csv_path, _ = generate_rls_remediation_csv(_cfg(wave="wave1"), output_dir=str(tmp_path))

        assert csv_path.name.startswith("rls_remediation_")
        assert csv_path.suffix == ".csv"

    def test_csv_has_correct_columns(self, tmp_path):
        import csv as _csv
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_violations_api_get()), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            csv_path, _ = generate_rls_remediation_csv(_cfg(wave="wave1"), output_dir=str(tmp_path))

        with csv_path.open(newline="", encoding="utf-8") as f:
            fieldnames = _csv.DictReader(f).fieldnames
        assert set(fieldnames) == {"workspace_id", "dataset_id", "dataset_name", "role_name", "dax_expression", "recommendation"}

    def test_email_redacted_in_dax_expression(self, tmp_path):
        import csv as _csv
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_violations_api_get()), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            csv_path, _ = generate_rls_remediation_csv(_cfg(wave="wave1"), output_dir=str(tmp_path))

        with csv_path.open(newline="", encoding="utf-8") as f:
            row = next(_csv.DictReader(f))
        assert "boss@corp.com" not in row["dax_expression"]
        assert "[REDACTED_EMAIL]" in row["dax_expression"]

    def test_recommendation_has_ad_group_placeholder(self, tmp_path):
        import csv as _csv
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_violations_api_get()), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            csv_path, _ = generate_rls_remediation_csv(_cfg(wave="wave1"), output_dir=str(tmp_path))

        with csv_path.open(newline="", encoding="utf-8") as f:
            row = next(_csv.DictReader(f))
        assert "{ad_group_name}" in row["recommendation"]
