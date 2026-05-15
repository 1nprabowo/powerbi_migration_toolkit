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


# ---------------------------------------------------------------------------
# TestRunReportMigrationMultipleReports
# ---------------------------------------------------------------------------

class TestRunReportMigrationMultipleReports:
    """Two reports in the same workspace — both must be cloned via separate api_post calls."""

    _TWO_REPORTS = {
        "value": [
            {"id": "rpt-1", "name": "SalesReport", "datasetId": "ds-src-1"},
            {"id": "rpt-2", "name": "MarketingReport", "datasetId": "ds-src-1"},
        ]
    }

    def test_api_post_called_once_per_report(self):
        """api_post is called exactly N times for N reports."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=self._TWO_REPORTS), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)

        assert mpost.call_count == 2

    def test_each_clone_url_contains_correct_report_id(self):
        """Each api_post call URL references its own report ID in the Clone path."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=self._TWO_REPORTS), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)

        urls = [c.args[0] for c in mpost.call_args_list]
        assert any("/rpt-1/Clone" in u for u in urls)
        assert any("/rpt-2/Clone" in u for u in urls)


# ---------------------------------------------------------------------------
# TestRunReportMigrationMixedReports
# ---------------------------------------------------------------------------

class TestRunReportMigrationMixedReports:
    """One bound + one unbound (paginated) report — only the bound report is cloned."""

    _MIXED_REPORTS = {
        "value": [
            {"id": "rpt-1", "name": "SalesReport", "datasetId": "ds-src-1"},
            {"id": "rpt-pg", "name": "PagedReport", "datasetId": None},
        ]
    }

    def test_only_bound_report_is_cloned(self):
        """api_post called once (for bound report); unbound report produces no POST."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=self._MIXED_REPORTS), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)

        assert mpost.call_count == 1
        assert "/rpt-1/Clone" in mpost.call_args.args[0]


# ---------------------------------------------------------------------------
# TestRunReportMigrationEmptyWorkspace
# ---------------------------------------------------------------------------

class TestRunReportMigrationEmptyWorkspace:
    """No reports in workspace — no error, no api_post calls."""

    def test_empty_reports_no_exception_no_post(self):
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value={"value": []}), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)

        mpost.assert_not_called()


# ---------------------------------------------------------------------------
# TestRunReportMigrationWorkspaceMapping
# ---------------------------------------------------------------------------

class TestRunReportMigrationWorkspaceMapping:
    """Workspace mapping CSV determines the target workspace in clone URLs and payloads."""

    def test_clone_url_uses_mapped_target_workspace_id(self):
        """When mapping resolves ws-src → ws-tgt, clone POST URL targets ws-tgt groups path."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports._resolve_target_workspace", return_value="ws-tgt"), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)

        url = mpost.call_args.args[0]
        assert "/groups/ws-tgt/" in url
        assert "/groups/ws-src/" not in url

    def test_clone_payload_target_workspace_id_matches_mapping(self):
        """Clone payload['targetWorkspaceId'] == resolved target workspace ID."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports._resolve_target_workspace", return_value="ws-tgt"), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state)

        payload = mpost.call_args.kwargs["payload"]
        assert payload["targetWorkspaceId"] == "ws-tgt"

    def test_no_matching_csv_row_falls_back_to_source_workspace_id(self):
        """When mapping CSV has no row for ws-src, clone URL and payload keep source workspace ID."""
        import io
        cfg = _cfg()
        state = _state()
        # CSV has a row for a different workspace — no match for ws-src
        csv_content = (
            "source_workspace_id,target_workspace_id,workspace_name\n"
            "ws-other,ws-other-tgt,Other\n"
        )

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports.api_post") as mpost, \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=True), \
             patch("builtins.open", side_effect=lambda *a, **kw: io.StringIO(csv_content)):
            mr.run_report_migration(cfg, "ws-src", state)

        url = mpost.call_args.args[0]
        assert "/groups/ws-src/" in url


# ---------------------------------------------------------------------------
# TestRunReportMigrationApiPostFailure
# ---------------------------------------------------------------------------

class TestRunReportMigrationApiPostFailure:
    """api_post raising ApiError propagates out of run_report_migration."""

    def test_api_post_error_propagates(self):
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports.api_post", side_effect=ApiError("clone failed")), \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            with pytest.raises(ApiError, match="clone failed"):
                mr.run_report_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunReportMigrationAudit
# ---------------------------------------------------------------------------

class TestRunReportMigrationAudit:
    """When audit param is provided, audit.log is called exactly once."""

    def test_audit_log_called_when_audit_provided(self):
        from unittest.mock import MagicMock
        cfg = _cfg()
        state = _state()
        mock_audit = MagicMock()

        with patch("fase3_migration.migrate_reports.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_reports.api_get", return_value=_REPORTS_RESPONSE), \
             patch("fase3_migration.migrate_reports.api_post"), \
             patch("fase3_migration.migrate_reports.os.path.exists", return_value=False):
            mr.run_report_migration(cfg, "ws-src", state, audit=mock_audit)

        mock_audit.log.assert_called_once()
