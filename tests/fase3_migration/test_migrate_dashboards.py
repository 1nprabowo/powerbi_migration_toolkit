"""
tests/fase3_migration/test_migrate_dashboards.py — Unit tests for run_dashboard_migration()
"""

import pytest
from unittest.mock import patch, MagicMock, call

import fase3_migration.migrate_dashboards as md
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


_DASHBOARDS_RESPONSE = {
    "value": [{"id": "dash-1", "displayName": "SalesDashboard"}]
}

_TILES_WITH_DATASET = {
    "value": [{"id": "tile-1", "datasetId": "ds-src-1"}]
}

_TILES_NO_DATASET = {
    "value": [{"id": "tile-img", "datasetId": None}]
}

_TILES_MIXED = {
    "value": [
        {"id": "tile-1", "datasetId": "ds-src-1"},
        {"id": "tile-img", "datasetId": None},
    ]
}


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationHappyPath
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationHappyPath:
    """Dashboard cloned; tiles with datasetId looked up from map."""

    def _run(self, cfg, state, tiles_response=None):
        tiles = tiles_response or _TILES_WITH_DATASET

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return tiles

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)
        return mpost

    def test_dashboard_clone_post_called(self):
        """api_post called with the dashboard clone URL."""
        mpost = self._run(_cfg(), _state())
        mpost.assert_called_once()
        url = mpost.call_args.args[0]
        assert "/dashboards/dash-1/Clone" in url

    def test_clone_payload_contains_dashboard_name(self):
        """Clone payload contains correct display name."""
        mpost = self._run(_cfg(), _state())
        payload = mpost.call_args.kwargs["payload"]
        assert payload["name"] == "SalesDashboard"


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationTileNoDataset
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationTileNoDataset:
    """Tiles without datasetId (image, web tiles) are processed without error."""

    def test_no_dataset_tile_no_exception(self):
        """Image/web tile with datasetId=None does not raise."""
        cfg = _cfg()
        state = _state(dataset_id_map={})  # empty map — would fail if tile were looked up

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return _TILES_NO_DATASET

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post"), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):

            # Should not raise even though dataset_id_map is empty
            md.run_dashboard_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationMissingDatasetId
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationMissingDatasetId:
    """Tile's source dataset not in dataset_id_map → ApiError raised, not skipped."""

    def test_missing_tile_dataset_raises_api_error(self):
        cfg = _cfg()
        state = _state(dataset_id_map={})  # empty — tile's ds-src-1 has no entry

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return _TILES_WITH_DATASET

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post"), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):

            with pytest.raises(ApiError, match="No target dataset ID found for source dataset ds-src-1"):
                md.run_dashboard_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationDryRun
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationDryRun:
    """dry_run=True → no api_post calls, no exception."""

    def test_no_post_calls_in_dry_run(self):
        cfg = _cfg(dry_run=True)
        state = _state()

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return _TILES_WITH_DATASET

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):

            md.run_dashboard_migration(cfg, "ws-src", state)

        mpost.assert_not_called()
