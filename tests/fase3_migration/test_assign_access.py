"""
tests/fase3_migration/test_assign_access.py — Unit tests for run_access_assignment.

Tests cover:
    - Successful assignment: api_post called with correct URL and payload
    - Skipped group (HTTP 404): log.warning emitted + skipped CSV written
    - Dry-run: api_post NOT called, DRY-RUN log emitted
    - Idempotent re-run: calling twice succeeds (api_post called twice)
    - Missing user_access_matrix.csv → FileNotFoundError
    - No rows for workspace → api_post NOT called (no-op)
"""

import os
import csv
import pytest
import requests
from unittest.mock import patch, MagicMock, call

from fase3_migration.assign_access import run_access_assignment


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

CSV_CONTENT = (
    "target_workspace_id,group_object_id,group_display_name,role\n"
    "ws-tgt,grp-obj-1,SG-PBI-Admin,Admin\n"
)


def _cfg(tmp_path, dry_run=True, user_csv=None):
    return {
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg",
                   "tenant_id": "t-tid", "client_id": "t-cid", "client_secret": "t-sec"},
        "api": {"dry_run": dry_run, "retry_max": 1, "retry_backoff_seconds": 0,
                "rate_limit_pause_seconds": 0, "request_timeout_seconds": 30},
        "mappings": {
            "user_access_csv": user_csv or str(tmp_path / "user_access_matrix.csv"),
            "workspace_csv": str(tmp_path / "workspace_mapping.csv"),
        },
        "project": {"output_dir": str(tmp_path)},
    }


def _write_user_csv(tmp_path, content=CSV_CONTENT):
    p = tmp_path / "user_access_matrix.csv"
    p.write_text(content)
    return str(p)


def _write_ws_csv(tmp_path, src="ws-src", tgt="ws-tgt"):
    p = tmp_path / "workspace_mapping.csv"
    p.write_text(f"source_workspace_id,target_workspace_id\n{src},{tgt}\n")
    return str(p)


# ---------------------------------------------------------------------------
# TestSuccessfulAssignment
# ---------------------------------------------------------------------------

class TestSuccessfulAssignment:
    """api_post called with correct URL and payload in live mode."""

    def test_post_called_with_correct_url_and_payload(self, tmp_path):
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=False)

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post",
                   return_value={"status": "ok"}) as mock_post:
            run_access_assignment(cfg, "ws-src")

        mock_post.assert_called_once()
        url = mock_post.call_args.args[0]
        assert "ws-tgt" in url
        assert "/users" in url

        payload = mock_post.call_args.kwargs["payload"]
        assert payload["identifier"] == "grp-obj-1"
        assert payload["groupUserAccessRight"] == "Admin"
        assert payload["principalType"] == "Group"


# ---------------------------------------------------------------------------
# TestSkippedGroupLogAndCsv
# ---------------------------------------------------------------------------

class TestSkippedGroupLogAndCsv:
    """HTTP 404 and HTTP 400 → log.warning emitted and skipped CSV written."""

    def test_404_logs_warning_and_writes_skipped_csv(self, tmp_path, caplog):
        import logging
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=False)

        mock_exc = requests.HTTPError(response=MagicMock(status_code=404))

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post", side_effect=mock_exc), \
             caplog.at_level(logging.WARNING, logger="fase3_migration.assign_access"):
            run_access_assignment(cfg, "ws-src")

        # Warning logged
        assert any("SG-PBI-Admin" in r.message and "skipped" in r.message
                   for r in caplog.records)

        # Skipped CSV written
        skipped_files = [
            f for f in os.listdir(tmp_path)
            if f.startswith("access_skipped_ws-src_")
        ]
        assert len(skipped_files) == 1

        with open(os.path.join(tmp_path, skipped_files[0]), newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1
        assert rows[0]["group_object_id"] == "grp-obj-1"
        assert "404" in rows[0]["reason"]

    def test_400_logs_warning_and_writes_skipped_csv(self, tmp_path, caplog):
        import logging
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=False)

        mock_exc = requests.HTTPError(response=MagicMock(status_code=400))

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post", side_effect=mock_exc), \
             caplog.at_level(logging.WARNING, logger="fase3_migration.assign_access"):
            run_access_assignment(cfg, "ws-src")

        assert any("SG-PBI-Admin" in r.message for r in caplog.records)

        skipped_files = [
            f for f in os.listdir(tmp_path)
            if f.startswith("access_skipped_ws-src_")
        ]
        assert len(skipped_files) == 1

        with open(os.path.join(tmp_path, skipped_files[0]), newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1
        assert "400" in rows[0]["reason"]


# ---------------------------------------------------------------------------
# TestDryRunGates
# ---------------------------------------------------------------------------

class TestDryRunGates:
    """dry_run=True → api_post NOT called, DRY-RUN log emitted."""

    def test_no_post_in_dry_run(self, tmp_path, caplog):
        import logging
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=True)

        with patch("fase3_migration.assign_access._api_post") as mock_post, \
             caplog.at_level(logging.INFO, logger="fase3_migration.assign_access"):
            run_access_assignment(cfg, "ws-src")

        mock_post.assert_not_called()
        assert any("[DRY-RUN]" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# TestIdempotentRerun
# ---------------------------------------------------------------------------

class TestIdempotentRerun:
    """Calling function twice with same workspace succeeds — api_post called twice."""

    def test_second_call_succeeds(self, tmp_path):
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=False)

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post",
                   return_value={"status": "ok"}) as mock_post:
            run_access_assignment(cfg, "ws-src")
            run_access_assignment(cfg, "ws-src")

        assert mock_post.call_count == 2


# ---------------------------------------------------------------------------
# TestMissingCsvRaisesError
# ---------------------------------------------------------------------------

class TestMissingCsvRaisesError:
    """Missing user_access_matrix.csv → FileNotFoundError."""

    def test_missing_csv_raises(self, tmp_path):
        cfg = _cfg(tmp_path, user_csv="/nonexistent/user_access_matrix.csv")

        with pytest.raises(FileNotFoundError, match="User access matrix not found"):
            run_access_assignment(cfg, "ws-src")


# ---------------------------------------------------------------------------
# TestNoRowsForWorkspace
# ---------------------------------------------------------------------------

class TestNoRowsForWorkspace:
    """CSV has rows for a different workspace → api_post NOT called."""

    def test_no_rows_is_noop(self, tmp_path):
        # CSV has rows for ws-other, not ws-src
        content = (
            "target_workspace_id,group_object_id,group_display_name,role\n"
            "ws-other,grp-obj-1,SG-PBI-Admin,Admin\n"
        )
        _write_user_csv(tmp_path, content)
        _write_ws_csv(tmp_path)  # ws-src → ws-tgt (not ws-other)
        cfg = _cfg(tmp_path, dry_run=False)

        with patch("fase3_migration.assign_access._api_post") as mock_post:
            run_access_assignment(cfg, "ws-src")

        mock_post.assert_not_called()


# ---------------------------------------------------------------------------
# TestNon404HttpErrorReraises
# ---------------------------------------------------------------------------

class TestNon404HttpErrorReraises:
    """Non-400/404 HTTPError (e.g. 500) is re-raised — else:raise covered."""

    def test_500_http_error_propagates(self, tmp_path):
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=False)

        mock_exc = requests.HTTPError(response=MagicMock(status_code=500))

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post", side_effect=mock_exc):
            with pytest.raises(requests.HTTPError):
                run_access_assignment(cfg, "ws-src")


# ---------------------------------------------------------------------------
# TestMultipleGroupsInWorkspace
# ---------------------------------------------------------------------------

class TestMultipleGroupsInWorkspace:
    """CSV with 2 rows for the same target workspace → api_post called twice."""

    def test_api_post_called_once_per_group(self, tmp_path):
        content = (
            "target_workspace_id,group_object_id,group_display_name,role\n"
            "ws-tgt,grp-obj-1,SG-PBI-Admin,Admin\n"
            "ws-tgt,grp-obj-2,SG-PBI-Member,Member\n"
        )
        _write_user_csv(tmp_path, content)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=False)

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post",
                   return_value={"status": "ok"}) as mock_post:
            run_access_assignment(cfg, "ws-src")

        assert mock_post.call_count == 2


# ---------------------------------------------------------------------------
# TestMissingRequiredColumns
# ---------------------------------------------------------------------------

class TestMissingRequiredColumns:
    """CSV missing required columns → FileNotFoundError with descriptive message."""

    def test_missing_required_column_raises(self, tmp_path):
        bad_csv = tmp_path / "user_access_matrix.csv"
        bad_csv.write_text(
            "group_object_id,group_display_name\ngrp-obj-1,SG-PBI-Admin\n",
            encoding="utf-8",
        )
        cfg = _cfg(tmp_path, user_csv=str(bad_csv))

        with pytest.raises(FileNotFoundError, match="missing required column"):
            run_access_assignment(cfg, "ws-src")


# ---------------------------------------------------------------------------
# TestWorkspaceMappingAbsent
# ---------------------------------------------------------------------------

class TestWorkspaceMappingAbsent:
    """workspace_mapping.csv absent → workspace_id used directly to filter rows."""

    def test_no_mapping_csv_uses_source_id_as_target(self, tmp_path):
        # CSV rows keyed to "ws-src" (no mapping file → source ID used as target)
        content = (
            "target_workspace_id,group_object_id,group_display_name,role\n"
            "ws-src,grp-obj-1,SG-PBI-Admin,Admin\n"
        )
        _write_user_csv(tmp_path, content)
        # Do NOT write workspace_mapping.csv
        cfg = _cfg(tmp_path, dry_run=False)

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post",
                   return_value={"status": "ok"}) as mock_post:
            run_access_assignment(cfg, "ws-src")

        mock_post.assert_called_once()


# ---------------------------------------------------------------------------
# TestMultipleWorkspacesInCsv
# ---------------------------------------------------------------------------

class TestMultipleWorkspacesInCsv:
    """CSV has rows for two workspaces → only the rows matching the resolved target are posted."""

    def test_only_target_workspace_rows_processed(self, tmp_path):
        content = (
            "target_workspace_id,group_object_id,group_display_name,role\n"
            "ws-tgt,grp-obj-1,SG-PBI-Admin,Admin\n"
            "ws-other,grp-obj-2,SG-Other,Member\n"
        )
        _write_user_csv(tmp_path, content)
        _write_ws_csv(tmp_path, src="ws-src", tgt="ws-tgt")
        cfg = _cfg(tmp_path, dry_run=False)

        with patch("fase3_migration.assign_access._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.assign_access._api_post",
                   return_value={"status": "ok"}) as mock_post:
            run_access_assignment(cfg, "ws-src")

        # Only the ws-tgt row should be posted
        assert mock_post.call_count == 1
        payload = mock_post.call_args.kwargs["payload"]
        assert payload["identifier"] == "grp-obj-1"


# ---------------------------------------------------------------------------
# TestAssignAccessAudit
# ---------------------------------------------------------------------------

class TestAssignAccessAudit:
    """When audit param is provided, audit.log is called exactly once."""

    def test_audit_log_called_when_audit_provided(self, tmp_path):
        _write_user_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(tmp_path, dry_run=True)
        mock_audit = MagicMock()

        run_access_assignment(cfg, "ws-src", audit=mock_audit)

        mock_audit.log.assert_called_once()
