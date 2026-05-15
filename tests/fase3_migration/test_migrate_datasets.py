"""
tests/fase3_migration/test_migrate_datasets.py — Unit tests for run_dataset_migration()

Tests cover:
    - phase="import": happy path, dry-run, HTTP-400 skip, PBIX backup opt-in/out
    - phase="refresh": happy path, timeout, failed status, dry-run
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock, call

import fase3_migration.migrate_datasets as md
from src.exceptions import ApiError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(dry_run=False, pbix_backup=False, refresh_timeout=60, import_timeout=10, output_dir="/tmp/test_ds_output"):
    """Minimal valid cfg dict for run_dataset_migration tests."""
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
        "migration": {
            "pbix_backup": pbix_backup,
            "refresh_timeout_minutes": refresh_timeout,
            "pbix_import_timeout_minutes": import_timeout,
        },
        "project": {"output_dir": output_dir},
        "mappings": {"workspace_csv": "mappings/workspace_mapping.csv"},
    }


def _state(workspace_id="ws-src"):
    """Initial state dict as created by the orchestration loop (Story 3.2)."""
    return {
        "wave": "wave1",
        "workspaces": {
            workspace_id: {"status": "in_progress", "dataset_id_map": {}},
        },
    }


_HEADERS = {"Authorization": "Bearer fake-token"}

# Mock responses
_DATASETS_RESPONSE = {"value": [{"id": "ds-src-1", "name": "SalesDS"}]}
_EXPORT_CONTENT = b"PBIX-BINARY-DATA"
_IMPORT_RESPONSE = {"id": "import-42"}
_IMPORT_STATUS_SUCCEEDED = {
    "importState": "Succeeded",
    "datasets": [{"id": "ds-tgt-1"}],
}
_REFRESH_COMPLETED = {"value": [{"status": "Completed"}]}


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationImport
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationImport:
    """phase='import' happy path."""

    def _run(self, cfg, state, ws="ws-src"):
        """Run with standard mocks — no real network, no real filesystem."""
        export_resp = MagicMock()
        export_resp.status_code = 200
        export_resp.content = _EXPORT_CONTENT
        export_resp.raise_for_status = MagicMock()

        import_resp = MagicMock()
        import_resp.status_code = 200
        import_resp.json.return_value = _IMPORT_RESPONSE
        import_resp.raise_for_status = MagicMock()

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS) as mgh, \
             patch("fase3_migration.migrate_datasets.api_get") as mget, \
             patch("fase3_migration.migrate_datasets.requests.post") as mpost, \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            # api_get: first call fetches datasets, second polls import status
            mget.side_effect = [_DATASETS_RESPONSE, _IMPORT_STATUS_SUCCEEDED]
            # requests.post: first call = export, second = import
            mpost.side_effect = [export_resp, import_resp]

            md.run_dataset_migration(cfg, ws, state, phase="import")

        return mget, mpost, mgh

    def test_dataset_id_map_written_to_state_in_place(self):
        """After import, state['workspaces'][ws]['dataset_id_map'] contains the mapping."""
        cfg = _cfg()
        state = _state()
        self._run(cfg, state)
        assert state["workspaces"]["ws-src"]["dataset_id_map"]["ds-src-1"] == "ds-tgt-1"

    def test_export_post_called_for_each_dataset(self):
        """requests.post called with correct export URL."""
        cfg = _cfg()
        state = _state()
        _, mpost, _ = self._run(cfg, state)
        export_call = mpost.call_args_list[0]
        assert "/groups/ws-src/datasets/ds-src-1/Export" in export_call.args[0]

    def test_import_post_called_with_dataset_name(self):
        """requests.post called with import URL containing dataset display name."""
        cfg = _cfg()
        state = _state()
        _, mpost, _ = self._run(cfg, state)
        import_call = mpost.call_args_list[1]
        assert "datasetDisplayName=SalesDS" in import_call.args[0]

    def test_no_refresh_triggered_in_import_phase(self):
        """api_post (refresh) is NOT called during phase='import'."""
        cfg = _cfg()
        state = _state()
        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get") as mget, \
             patch("fase3_migration.migrate_datasets.requests.post"), \
             patch("fase3_migration.migrate_datasets.api_post") as mapi_post, \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            export_resp = MagicMock(status_code=200, content=_EXPORT_CONTENT)
            export_resp.raise_for_status = MagicMock()
            import_resp = MagicMock(status_code=200)
            import_resp.raise_for_status = MagicMock()
            import_resp.json.return_value = _IMPORT_RESPONSE

            with patch("fase3_migration.migrate_datasets.requests.post",
                       side_effect=[export_resp, import_resp]):
                mget.side_effect = [_DATASETS_RESPONSE, _IMPORT_STATUS_SUCCEEDED]
                md.run_dataset_migration(cfg, "ws-src", state, phase="import")

        mapi_post.assert_not_called()


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationImportDryRun
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationImportDryRun:
    """phase='import' with dry_run=True."""

    def test_no_post_calls_and_map_stays_empty(self):
        """Export POST called (read-only), import POST skipped, dataset_id_map stays empty (AC1+AC3)."""
        cfg = _cfg(dry_run=True)
        state = _state()

        export_resp = MagicMock(status_code=200, content=_EXPORT_CONTENT)
        export_resp.raise_for_status = MagicMock()

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get", return_value=_DATASETS_RESPONSE), \
             patch("fase3_migration.migrate_datasets.requests.post", return_value=export_resp) as mpost, \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            md.run_dataset_migration(cfg, "ws-src", state, phase="import")

        # Export POST called once (read-only), import POST NOT called
        assert mpost.call_count == 1
        assert "/Export" in mpost.call_args.args[0]
        assert state["workspaces"]["ws-src"]["dataset_id_map"] == {}


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationImportSkip400
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationImportSkip400:
    """Export returns HTTP 400 → dataset skipped, no exception, loop continues."""

    def test_skip_400_dataset_no_exception(self):
        """HTTP 400 on Export is handled gracefully — skips the dataset."""
        cfg = _cfg()
        state = _state()

        # Two datasets: first returns 400 (skip), second returns 200 (process)
        two_datasets = {
            "value": [
                {"id": "ds-no-export", "name": "LiveConn"},
                {"id": "ds-src-1", "name": "SalesDS"},
            ]
        }

        skip_resp = MagicMock()
        skip_resp.status_code = 400

        export_ok = MagicMock()
        export_ok.status_code = 200
        export_ok.content = _EXPORT_CONTENT
        export_ok.raise_for_status = MagicMock()

        import_resp = MagicMock()
        import_resp.status_code = 200
        import_resp.json.return_value = _IMPORT_RESPONSE
        import_resp.raise_for_status = MagicMock()

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get") as mget, \
             patch("fase3_migration.migrate_datasets.requests.post") as mpost, \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            mget.side_effect = [two_datasets, _IMPORT_STATUS_SUCCEEDED]
            # requests.post: first = 400 (skip), second = export ok, third = import
            mpost.side_effect = [skip_resp, export_ok, import_resp]

            # Should not raise
            md.run_dataset_migration(cfg, "ws-src", state, phase="import")

        # Only the second dataset (ds-src-1) should appear in the map
        assert "ds-no-export" not in state["workspaces"]["ws-src"]["dataset_id_map"]
        assert state["workspaces"]["ws-src"]["dataset_id_map"]["ds-src-1"] == "ds-tgt-1"


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationImportPbixBackup
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationImportPbixBackup:
    """PBIX backup opt-in/out."""

    def _run_with_backup_setting(self, pbix_backup: bool, tmp_path):
        """Run import phase with given backup setting, return call args."""
        cfg = _cfg(pbix_backup=pbix_backup, output_dir=str(tmp_path))
        state = _state()

        export_resp = MagicMock(status_code=200, content=_EXPORT_CONTENT)
        export_resp.raise_for_status = MagicMock()
        import_resp = MagicMock(status_code=200)
        import_resp.raise_for_status = MagicMock()
        import_resp.json.return_value = _IMPORT_RESPONSE

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get") as mget, \
             patch("fase3_migration.migrate_datasets.requests.post",
                   side_effect=[export_resp, import_resp]), \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            mget.side_effect = [_DATASETS_RESPONSE, _IMPORT_STATUS_SUCCEEDED]
            md.run_dataset_migration(cfg, "ws-src", state, phase="import")

        return str(tmp_path)

    def test_backup_written_when_enabled(self, tmp_path):
        """With pbix_backup=True, backup file written to {output_dir}/pbix/{ds_id}.pbix."""
        output_dir = self._run_with_backup_setting(True, tmp_path)
        backup_file = os.path.join(output_dir, "pbix", "ds-src-1.pbix")
        assert os.path.exists(backup_file)
        with open(backup_file, "rb") as f:
            assert f.read() == _EXPORT_CONTENT

    def test_no_backup_when_disabled(self, tmp_path):
        """With pbix_backup=False, no backup file written."""
        output_dir = self._run_with_backup_setting(False, tmp_path)
        backup_file = os.path.join(output_dir, "pbix", "ds-src-1.pbix")
        assert not os.path.exists(backup_file)

    def test_backup_written_in_dry_run_when_enabled(self, tmp_path):
        """dry_run=True + pbix_backup=True → backup still written (export is read-only, AC3)."""
        cfg = _cfg(dry_run=True, pbix_backup=True, output_dir=str(tmp_path))
        state = _state()

        export_resp = MagicMock(status_code=200, content=_EXPORT_CONTENT)
        export_resp.raise_for_status = MagicMock()

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get", return_value=_DATASETS_RESPONSE), \
             patch("fase3_migration.migrate_datasets.requests.post", return_value=export_resp), \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            md.run_dataset_migration(cfg, "ws-src", state, phase="import")

        backup_file = os.path.join(str(tmp_path), "pbix", "ds-src-1.pbix")
        assert os.path.exists(backup_file)
        with open(backup_file, "rb") as f:
            assert f.read() == _EXPORT_CONTENT
        # dry-run: import NOT called → map stays empty
        assert state["workspaces"]["ws-src"]["dataset_id_map"] == {}


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationRefresh
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationRefresh:
    """phase='refresh' happy path."""

    def test_refresh_triggered_and_polled_to_completed(self):
        """Refresh triggered for each dataset_id_map entry, no exception raised."""
        cfg = _cfg()
        state = _state()
        state["workspaces"]["ws-src"]["dataset_id_map"] = {"ds-src-1": "ds-tgt-1"}

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get", return_value=_REFRESH_COMPLETED), \
             patch("fase3_migration.migrate_datasets.api_post") as mapi_post, \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            # Should not raise
            md.run_dataset_migration(cfg, "ws-src", state, phase="refresh")

        # api_post called for the refresh trigger
        mapi_post.assert_called_once()
        refresh_url = mapi_post.call_args.args[0]
        assert "/datasets/ds-tgt-1/refreshes" in refresh_url


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationRefreshTimeout
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationRefreshTimeout:
    """phase='refresh' with poll exhausting timeout → ApiError raised."""

    def test_timeout_raises_api_error(self):
        """When poll never returns Completed within timeout, ApiError is raised."""
        cfg = _cfg(refresh_timeout=0)
        state = _state()
        state["workspaces"]["ws-src"]["dataset_id_map"] = {"ds-src-1": "ds-tgt-1"}

        # time.time always returns same value; deadline = value + 0*60 = value
        # while t < t → False immediately → else → raise
        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_post"), \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=1000.0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            with pytest.raises(ApiError, match="timed out"):
                md.run_dataset_migration(cfg, "ws-src", state, phase="refresh")


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationRefreshFailed
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationRefreshFailed:
    """phase='refresh' when poll returns status='Failed' → ApiError raised."""

    def test_failed_status_raises_api_error(self):
        """When refresh poll returns 'Failed', ApiError is raised."""
        cfg = _cfg()
        state = _state()
        state["workspaces"]["ws-src"]["dataset_id_map"] = {"ds-src-1": "ds-tgt-1"}

        failed_response = {"value": [{"status": "Failed"}]}

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get", return_value=failed_response), \
             patch("fase3_migration.migrate_datasets.api_post"), \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            with pytest.raises(ApiError, match="refresh failed"):
                md.run_dataset_migration(cfg, "ws-src", state, phase="refresh")


# ---------------------------------------------------------------------------
# TestRunDatasetMigrationRefreshDryRun
# ---------------------------------------------------------------------------

class TestRunDatasetMigrationRefreshDryRun:
    """phase='refresh' with dry_run=True → no API calls made."""

    def test_no_api_calls_in_dry_run(self):
        """In dry-run mode, api_post and api_get are not called for refresh."""
        cfg = _cfg(dry_run=True)
        state = _state()
        state["workspaces"]["ws-src"]["dataset_id_map"] = {"ds-src-1": "ds-tgt-1"}

        with patch("fase3_migration.migrate_datasets.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_datasets.api_get") as mget, \
             patch("fase3_migration.migrate_datasets.api_post") as mpost, \
             patch("fase3_migration.migrate_datasets.os.path.exists", return_value=False), \
             patch("fase3_migration.migrate_datasets._time.time", return_value=0), \
             patch("fase3_migration.migrate_datasets._time.sleep"):

            # Should not raise
            md.run_dataset_migration(cfg, "ws-src", state, phase="refresh")

        mpost.assert_not_called()
        mget.assert_not_called()
