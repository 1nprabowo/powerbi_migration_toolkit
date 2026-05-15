"""
tests/fase3_migration/test_migrate_reports.py — Unit tests for run_report_migration()
"""

import pytest
from unittest.mock import patch, MagicMock

import fase3_migration.migrate_reports as mr
from src.exceptions import ApiError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_HEADERS = {"Authorization": "Bearer fake-token"}


def _cfg(dry_run=False):
    return {
        "source": {"base_url": "https://api.powerbi.com/v1.0/myorg"},
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg"},
        "api": {
            "dry_run": dry_run,
            "retry_max": 1,
            "retry_backoff_seconds": 0,
            "rate_limit_pause_seconds": 0,
            "request_timeout_seconds": 30,
        },
        "mappings": {"workspace_csv": "mappings/workspace_mapping.csv"},
    }


def _state(dataset_id_map=None):
    return {
        "workspaces": {
            "ws-src": {
                "status": "in_progress",
                "dataset_id_map": dataset_id_map if dataset_id_map is not None
                                  else {"ds-src-1": "ds-tgt-1"},
            }
        }
    }


_REPORTS_RESPONSE = {
    "value": [{"id": "rpt-1", "name": "SalesReport", "datasetId": "ds-src-1"}]
}


# ---------------------------------------------------------------------------
# TestRunReportMigrationHappyPath
# ---------------------------------------------------------------------------

class TestRunReportMigrationHappyPath:
    """phase=import happy path — report fetched, dataset_id_map looked up, clone POST called."""

    def _run(self, cfg, state):
        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)
        return mpost

    def test_clone_post_called_with_correct_url(self):
        """api_post called with clone URL containing source report ID."""
        mpost = self._run(_cfg(), _state())
        mpost.assert_called_once()
        url = mpost.call_args.args[0]
        assert "/reports/rpt-1/Clone" in url

    def test_clone_post_payload_contains_target_dataset_id(self):
        """Clone payload contains targetModelId mapped from dataset_id_map."""
        mpost = self._run(_cfg(), _state())
        payload = mpost.call_args.kwargs["payload"]
        assert payload["targetModelId"] == "ds-tgt-1"
        assert payload["name"] == "SalesReport"


# ---------------------------------------------------------------------------
# TestRunReportMigrationMissingDatasetId
# ---------------------------------------------------------------------------

class TestRunReportMigrationMissingDatasetId:
    """Report references a source dataset not in dataset_id_map → ApiError, not skip."""

    def test_missing_dataset_raises_api_error(self):
        cfg = _cfg()
        # Empty dataset_id_map — report's ds-src-1 has no entry
        state = _state(dataset_id_map={})

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):

            with pytest.raises(ApiError, match="No target dataset ID found for source dataset ds-src-1"):
                mr.run_report_migration(cfg, "ws-src", state)

        # Clone must NOT have been called before the error
        mpost.assert_not_called()


# ---------------------------------------------------------------------------
# TestRunReportMigrationDryRun
# ---------------------------------------------------------------------------

class TestRunReportMigrationDryRun:
    """dry_run=True → no api_post calls, no exception."""

    def test_no_post_calls_in_dry_run(self):
        cfg = _cfg(dry_run=True)
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):

            mr.run_report_migration(cfg, "ws-src", state)

        mpost.assert_not_called()


# ---------------------------------------------------------------------------
# TestRunReportMigrationNoDatasetId
# ---------------------------------------------------------------------------

class TestRunReportMigrationNoDatasetId:
    """Report with datasetId=None (paginated/unbound) is skipped without error (AC1 edge case)."""

    def test_report_without_dataset_id_is_skipped(self):
        """Report with no datasetId is silently skipped — no ApiError, no clone call."""
        cfg = _cfg()
        # dataset_id_map is empty; if None went through the lookup it would raise
        state = _state(dataset_id_map={})
        reports_no_dataset = {
            "value": [{"id": "rpt-pg", "name": "PagedReport", "datasetId": None}]
        }

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=reports_no_dataset), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):

            # Should not raise even with empty dataset_id_map
            mr.run_report_migration(cfg, "ws-src", state)

        mpost.assert_not_called()
