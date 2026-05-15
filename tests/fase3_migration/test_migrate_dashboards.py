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


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationMultipleDashboards
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationMultipleDashboards:
    """Two dashboards in the same workspace — each gets a separate Clone POST call."""

    _TWO_DASHBOARDS = {
        "value": [
            {"id": "dash-1", "displayName": "SalesDashboard"},
            {"id": "dash-2", "displayName": "MarketingDashboard"},
        ]
    }

    def _api_get_side(self, url, headers, cfg):
        if "/tiles" in url:
            return {"value": []}
        return self._TWO_DASHBOARDS

    def test_api_post_called_once_per_dashboard(self):
        """api_post called N times for N dashboards."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        assert mpost.call_count == 2

    def test_each_clone_url_contains_correct_dashboard_id(self):
        """Each api_post URL references its own dashboard ID in the Clone path."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        urls = [c.args[0] for c in mpost.call_args_list]
        assert any("/dash-1/Clone" in u for u in urls)
        assert any("/dash-2/Clone" in u for u in urls)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationMixedTiles
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationMixedTiles:
    """Dashboard with bound + unbound tiles — only bound tile is looked up; no error."""

    def test_bound_tile_validated_image_tile_skipped(self):
        """No exception when dataset_id_map has entry for bound tile; image tile ignored."""
        cfg = _cfg()
        state = _state()  # has ds-src-1 → ds-tgt-1

        def _api_get_side(url, headers, cfg):
            if "/tiles" in url:
                return _TILES_MIXED
            return _DASHBOARDS_RESPONSE

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post"), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationEmptyWorkspace
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationEmptyWorkspace:
    """No dashboards in workspace — no error, no api_post calls."""

    def test_empty_dashboards_no_exception_no_post(self):
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", return_value={"value": []}), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        mpost.assert_not_called()


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationWorkspaceMapping
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationWorkspaceMapping:
    """Workspace mapping CSV determines target workspace in clone URLs and payloads."""

    def _api_get_side(self, url, headers, cfg):
        if "/tiles" in url:
            return {"value": []}
        return _DASHBOARDS_RESPONSE

    def test_clone_url_uses_mapped_target_workspace_id(self):
        """When mapping resolves ws-src → ws-tgt, clone POST URL targets ws-tgt groups path."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards._resolve_target_workspace", return_value="ws-tgt"), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        url = mpost.call_args.args[0]
        assert "/groups/ws-tgt/" in url
        assert "/groups/ws-src/" not in url

    def test_clone_payload_target_workspace_id_matches_mapping(self):
        """Clone payload['targetWorkspaceId'] == resolved target workspace ID."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards._resolve_target_workspace", return_value="ws-tgt"), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        payload = mpost.call_args.kwargs["payload"]
        assert payload["targetWorkspaceId"] == "ws-tgt"


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationDryRunTileValidation
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationDryRunTileValidation:
    """Even in dry_run mode, a tile's missing dataset mapping still raises ApiError."""

    def test_dry_run_missing_tile_dataset_raises_api_error(self):
        """Tile validation runs before the dry_run log — missing entry → ApiError even in dry_run."""
        cfg = _cfg(dry_run=True)
        state = _state(dataset_id_map={})  # empty — tile's ds-src-1 has no entry

        def _api_get_side(url, headers, cfg):
            if "/tiles" in url:
                return _TILES_WITH_DATASET
            return _DASHBOARDS_RESPONSE

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            with pytest.raises(ApiError, match="No target dataset ID found"):
                md.run_dashboard_migration(cfg, "ws-src", state)

        # Dashboard clone must NOT have been called (dry_run=True skips the POST)
        mpost.assert_not_called()


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationApiPostFailure
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationApiPostFailure:
    """api_post raising ApiError propagates out of run_dashboard_migration."""

    def test_api_post_error_propagates(self):
        cfg = _cfg()
        state = _state()

        def _api_get_side(url, headers, cfg):
            if "/tiles" in url:
                return {"value": []}
            return _DASHBOARDS_RESPONSE

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post", side_effect=ApiError("clone failed")), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            with pytest.raises(ApiError, match="clone failed"):
                md.run_dashboard_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationAudit
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationAudit:
    """When audit param is provided, audit.log is called exactly once."""

    def test_audit_log_called_when_audit_provided(self):
        from unittest.mock import MagicMock as _MagicMock
        cfg = _cfg()
        state = _state()
        mock_audit = _MagicMock()

        def _api_get_side(url, headers, cfg):
            if "/tiles" in url:
                return {"value": []}
            return _DASHBOARDS_RESPONSE

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post"), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state, audit=mock_audit)

        mock_audit.log.assert_called_once()
