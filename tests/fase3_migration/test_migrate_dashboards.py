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

_CREATE_DASHBOARD_RESPONSE = {"id": "dash-tgt-1", "displayName": "SalesDashboard"}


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


def _post_side_effect(url, headers, cfg, payload=None):
    """Default api_post side_effect: returns create-dashboard response for dashboard
    creation calls; returns empty dict for tile clone calls."""
    if "/tiles/" in url:
        return {}
    return _CREATE_DASHBOARD_RESPONSE


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationHappyPath
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationHappyPath:
    """Empty target dashboard created; tiles cloned with targetModelId from dataset_id_map."""

    def _run(self, cfg, state, tiles_response=None):
        tiles = tiles_response or _TILES_WITH_DATASET

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return tiles

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=_post_side_effect) as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)
        return mpost

    def test_dashboard_create_post_called(self):
        """First api_post hits POST .../dashboards (Add Dashboard), not .../Clone."""
        mpost = self._run(_cfg(), _state())
        first_url = mpost.call_args_list[0].args[0]
        assert first_url.endswith("/dashboards")
        assert "Clone" not in first_url

    def test_create_payload_contains_dashboard_name(self):
        """Create-dashboard payload contains the correct display name."""
        mpost = self._run(_cfg(), _state())
        payload = mpost.call_args_list[0].kwargs["payload"]
        assert payload["name"] == "SalesDashboard"

    def test_tile_clone_post_called_with_target_model_id(self):
        """Second api_post hits .../tiles/tile-1/Clone with targetModelId set."""
        mpost = self._run(_cfg(), _state())
        assert mpost.call_count == 2
        tile_url = mpost.call_args_list[1].args[0]
        assert "/tiles/tile-1/Clone" in tile_url
        tile_payload = mpost.call_args_list[1].kwargs["payload"]
        assert tile_payload["targetModelId"] == "ds-tgt-1"

    def test_tile_clone_payload_has_target_dashboard_id(self):
        """Tile clone payload references the target dashboard ID from create response."""
        mpost = self._run(_cfg(), _state())
        tile_payload = mpost.call_args_list[1].kwargs["payload"]
        assert tile_payload["targetDashboardId"] == "dash-tgt-1"


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationTileNoDataset
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationTileNoDataset:
    """Tiles without datasetId (image, web tiles) are cloned without targetModelId."""

    def test_no_dataset_tile_cloned_without_model_id(self):
        """Image/web tile with datasetId=None is cloned without targetModelId key."""
        cfg = _cfg()
        state = _state(dataset_id_map={})  # empty map — would fail if tile were looked up

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return _TILES_NO_DATASET

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=_post_side_effect) as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        # Two calls: create dashboard + clone tile
        assert mpost.call_count == 2
        tile_payload = mpost.call_args_list[1].kwargs["payload"]
        assert "targetModelId" not in tile_payload

    def test_no_dataset_tile_no_exception(self):
        """Image/web tile with datasetId=None does not raise, even with empty map."""
        cfg = _cfg()
        state = _state(dataset_id_map={})

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return _TILES_NO_DATASET

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=_post_side_effect), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationMissingDatasetId
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationMissingDatasetId:
    """Tile's source dataset not in dataset_id_map → ApiError raised before Clone call."""

    def test_missing_tile_dataset_raises_api_error(self):
        cfg = _cfg()
        state = _state(dataset_id_map={})  # empty — tile's ds-src-1 has no entry

        def _api_get_side(url, headers, cfg):
            if "/dashboards" in url and "/tiles" not in url:
                return _DASHBOARDS_RESPONSE
            return _TILES_WITH_DATASET

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=_post_side_effect), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):

            with pytest.raises(ApiError, match="No target dataset ID found for source dataset ds-src-1"):
                md.run_dashboard_migration(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationDryRun
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationDryRun:
    """dry_run=True → no api_post calls at all, no exception."""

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
    """Two dashboards in the same workspace — each gets its own create + tile-clone calls."""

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

    def _post_side(self, url, headers, cfg, payload=None):
        """Returns a unique target ID per dashboard creation call."""
        if "/tiles/" in url:
            return {}
        name = (payload or {}).get("name", "unknown")
        return {"id": f"dash-tgt-{name}", "displayName": name}

    def test_api_post_called_once_per_dashboard(self):
        """api_post called N times for N dashboards (one create each, no tiles)."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=self._post_side) as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        assert mpost.call_count == 2

    def test_each_create_url_hits_dashboards_endpoint(self):
        """Each api_post URL targets the Add Dashboard endpoint (not a Clone path)."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=self._post_side) as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        urls = [c.args[0] for c in mpost.call_args_list]
        assert all(u.endswith("/dashboards") for u in urls)
        assert all("Clone" not in u for u in urls)


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationMixedTiles
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationMixedTiles:
    """Dashboard with bound + unbound tiles — bound tile rebinds, image tile clones without."""

    def test_bound_tile_has_target_model_id_image_tile_does_not(self):
        """Bound tile clone includes targetModelId; image tile clone does not."""
        cfg = _cfg()
        state = _state()  # has ds-src-1 → ds-tgt-1

        call_payloads = []

        def _post_side(url, headers, cfg, payload=None):
            call_payloads.append((url, payload))
            if "/tiles/" in url:
                return {}
            return _CREATE_DASHBOARD_RESPONSE

        def _api_get_side(url, headers, cfg):
            if "/tiles" in url:
                return _TILES_MIXED
            return _DASHBOARDS_RESPONSE

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post", side_effect=_post_side), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        tile_calls = [(u, p) for u, p in call_payloads if "/tiles/" in u]
        assert len(tile_calls) == 2

        bound_payloads = [p for u, p in tile_calls if "tile-1" in u]
        unbound_payloads = [p for u, p in tile_calls if "tile-img" in u]

        assert len(bound_payloads) == 1
        assert bound_payloads[0]["targetModelId"] == "ds-tgt-1"

        assert len(unbound_payloads) == 1
        assert "targetModelId" not in unbound_payloads[0]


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
        """Create-dashboard URL (not payload) embeds the resolved target workspace ID."""
        cfg = _cfg()
        state = _state()

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=self._api_get_side), \
             patch("fase3_migration.migrate_dashboards._resolve_target_workspace", return_value="ws-tgt"), \
             patch("fase3_migration.migrate_dashboards.api_post",
                   side_effect=_post_side_effect) as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        # In the new approach target workspace is in the URL, not the create-dashboard payload
        url = mpost.call_args_list[0].args[0]
        assert "/groups/ws-tgt/dashboards" in url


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


# ---------------------------------------------------------------------------
# TestRunDashboardMigrationResumeRecovery
# ---------------------------------------------------------------------------

class TestRunDashboardMigrationResumeRecovery:
    """Checkpoint state drives dashboard resume without duplicate creates/clones."""

    def test_resume_reuses_target_dashboard_and_skips_completed_tiles(self):
        cfg = _cfg()
        state = _state()
        state["workspaces"]["ws-src"]["dashboard_recovery"] = {
            "dash-1": {
                "target_dashboard_id": "dash-tgt-existing",
                "completed_tile_ids": ["tile-1"],
            }
        }

        def _api_get_side(url, headers, cfg):
            if url.endswith("/groups/ws-src/dashboards"):
                return _DASHBOARDS_RESPONSE
            if url.endswith("/groups/ws-src/dashboards/dash-1/tiles"):
                return {"value": [
                    {"id": "tile-1", "datasetId": "ds-src-1"},
                    {"id": "tile-2", "datasetId": None},
                ]}
            if url.endswith("/groups/ws-src/dashboards/dash-tgt-existing"):
                return {"id": "dash-tgt-existing", "displayName": "SalesDashboard"}
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post") as mpost, \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            md.run_dashboard_migration(cfg, "ws-src", state)

        assert mpost.call_count == 1
        tile_url = mpost.call_args.args[0]
        assert "/tiles/tile-2/Clone" in tile_url

    def test_missing_checkpointed_target_dashboard_raises_api_error(self):
        cfg = _cfg()
        state = _state()
        state["workspaces"]["ws-src"]["dashboard_recovery"] = {
            "dash-1": {
                "target_dashboard_id": "dash-tgt-missing",
                "completed_tile_ids": [],
            }
        }

        def _api_get_side(url, headers, cfg):
            if url.endswith("/groups/ws-src/dashboards"):
                return _DASHBOARDS_RESPONSE
            if url.endswith("/groups/ws-tgt/dashboards/dash-tgt-missing"):
                raise ApiError("target dashboard not found")
            if url.endswith("/groups/ws-src/dashboards/dash-1/tiles"):
                return _TILES_WITH_DATASET
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("fase3_migration.migrate_dashboards.get_headers", return_value=_HEADERS), \
             patch("fase3_migration.migrate_dashboards._resolve_target_workspace", return_value="ws-tgt"), \
             patch("fase3_migration.migrate_dashboards.api_get", side_effect=_api_get_side), \
             patch("fase3_migration.migrate_dashboards.api_post"), \
             patch("fase3_migration.migrate_dashboards.os.path.exists", return_value=False):
            with pytest.raises(ApiError, match="Checkpoint state is inconsistent|target dashboard not found"):
                md.run_dashboard_migration(cfg, "ws-src", state)
