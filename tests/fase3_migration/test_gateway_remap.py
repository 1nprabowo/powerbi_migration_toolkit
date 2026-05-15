"""
tests/fase3_migration/test_gateway_remap.py — Unit tests for run_gateway_remap()

run_gateway_remap lives in pipelines/run_wave.py (not a separate module).
"""

import os
import csv
import pytest
from unittest.mock import patch, MagicMock, mock_open

from pipelines.run_wave import run_gateway_remap
from src.exceptions import ConfigError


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
        "mappings": {
            "gateway_csv": "mappings/gateway_mapping.csv",
            "workspace_csv": "mappings/workspace_mapping.csv",
        },
    }


def _state():
    return {
        "workspaces": {
            "ws-src": {
                "status": "in_progress",
                "dataset_id_map": {"ds-src-1": "ds-tgt-1"},
            }
        }
    }


# CSV content helpers
_GATEWAY_CSV = "source_gateway_name,target_gateway_id\nOnPremGW,gw-tgt-1\n"
_DATASETS_RESP = {"value": [{"id": "ds-src-1", "name": "SalesDS"}]}
_DATASOURCES_RESP = {
    "value": [
        {
            "datasourceId": "conn-1",
            "gatewayId": "gw-src-1",
            "connectionDetails": {"gateway": "OnPremGW"},
        }
    ]
}
_DATASOURCES_NO_MATCH = {
    "value": [
        {
            "datasourceId": "conn-2",
            "gatewayId": "gw-src-2",
            "connectionDetails": {"gateway": "UnknownGW"},
        }
    ]
}
_DATASOURCES_EMPTY = {"value": []}


def _api_get_side(datasets_resp=None, datasources_resp=None):
    """Return side_effect function for api_get that dispatches by URL."""
    datasets_resp = datasets_resp or _DATASETS_RESP
    datasources_resp = datasources_resp or _DATASOURCES_RESP

    def _side(url, headers, cfg, params=None):
        if "/datasources" in url:
            return datasources_resp
        return datasets_resp

    return _side


# ---------------------------------------------------------------------------
# TestRunGatewayRemapMissingCSV
# ---------------------------------------------------------------------------

class TestRunGatewayRemapMissingCSV:
    """CSV absent → ConfigError raised immediately."""

    def test_missing_csv_raises_config_error(self):
        cfg = _cfg()
        state = _state()

        with patch("pipelines.run_wave.os.path.exists", return_value=False):
            with pytest.raises(ConfigError, match="gateway_mapping.csv not found"):
                run_gateway_remap(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestRunGatewayRemapAutoRemap
# ---------------------------------------------------------------------------

class TestRunGatewayRemapAutoRemap:
    """CSV match found → api_post called, gateway_map written as 'remapped'."""

    def _run(self, cfg, state):
        mock_post = MagicMock(return_value=MagicMock(ok=True))
        mo = mock_open(read_data=_GATEWAY_CSV)

        def _exists(path):
            return True  # gateway CSV and workspace CSV both "exist"

        with patch("pipelines.run_wave.os.path.exists", side_effect=_exists), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get", side_effect=_api_get_side()), \
             patch("pipelines.run_wave.api_post", mock_post):
            run_gateway_remap(cfg, "ws-src", state)

        return mock_post, state

    def test_api_post_called_for_bind_to_gateway(self):
        """api_post called with BindToGateway URL when CSV match found."""
        mpost, _ = self._run(_cfg(), _state())
        mpost.assert_called_once()
        url = mpost.call_args.args[0]
        assert "BindToGateway" in url

    def test_gateway_map_status_is_remapped(self):
        """gateway_map entry written with status='remapped' and correct target_gateway_id."""
        _, state = self._run(_cfg(), _state())
        gmap = state["workspaces"]["ws-src"]["gateway_map"]
        assert len(gmap) == 1
        entry = list(gmap.values())[0]
        assert entry["status"] == "remapped"
        assert entry["target_gateway_id"] == "gw-tgt-1"
        assert entry["source_gateway_name"] == "OnPremGW"


# ---------------------------------------------------------------------------
# TestRunGatewayRemapUnmapped
# ---------------------------------------------------------------------------

class TestRunGatewayRemapUnmapped:
    """No CSV match → no api_post, gateway_map written as 'unmapped'."""

    def _run(self, cfg, state):
        mock_post = MagicMock()
        mo = mock_open(read_data=_GATEWAY_CSV)

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get",
                   side_effect=_api_get_side(datasources_resp=_DATASOURCES_NO_MATCH)), \
             patch("pipelines.run_wave.api_post", mock_post):
            run_gateway_remap(cfg, "ws-src", state)

        return mock_post, state

    def test_no_api_post_on_unmapped(self):
        """api_post is NOT called when no CSV match exists."""
        mpost, _ = self._run(_cfg(), _state())
        mpost.assert_not_called()

    def test_gateway_map_status_is_unmapped(self):
        """gateway_map entry written with status='unmapped' and target_gateway_id=None."""
        _, state = self._run(_cfg(), _state())
        gmap = state["workspaces"]["ws-src"]["gateway_map"]
        assert len(gmap) == 1
        entry = list(gmap.values())[0]
        assert entry["status"] == "unmapped"
        assert entry["target_gateway_id"] is None
        assert entry["source_gateway_name"] == "UnknownGW"


# ---------------------------------------------------------------------------
# TestRunGatewayRemapDryRun
# ---------------------------------------------------------------------------

class TestRunGatewayRemapDryRun:
    """dry_run=True → no api_post, gateway_map written with status='remapped'."""

    def test_dry_run_no_post_and_simulates_remapped(self):
        cfg = _cfg(dry_run=True)
        state = _state()
        mock_post = MagicMock()
        mo = mock_open(read_data=_GATEWAY_CSV)

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get", side_effect=_api_get_side()), \
             patch("pipelines.run_wave.api_post", mock_post):
            run_gateway_remap(cfg, "ws-src", state)

        mock_post.assert_not_called()
        gmap = state["workspaces"]["ws-src"]["gateway_map"]
        assert len(gmap) == 1
        entry = list(gmap.values())[0]
        assert entry["status"] == "remapped"
        assert entry["source_gateway_name"] == "OnPremGW"


# ---------------------------------------------------------------------------
# TestRunGatewayRemapEmptyDatasources
# ---------------------------------------------------------------------------

class TestRunGatewayRemapEmptyDatasources:
    """Dataset with no datasources — gateway_map initialised but left empty; no error."""

    def test_no_datasources_gateway_map_is_empty(self):
        cfg = _cfg()
        state = _state()
        mo = mock_open(read_data=_GATEWAY_CSV)

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get",
                   side_effect=_api_get_side(datasources_resp=_DATASOURCES_EMPTY)), \
             patch("pipelines.run_wave.api_post") as mpost:
            run_gateway_remap(cfg, "ws-src", state)

        mpost.assert_not_called()
        assert state["workspaces"]["ws-src"]["gateway_map"] == {}


# ---------------------------------------------------------------------------
# TestRunGatewayRemapBindToGatewayPayload
# ---------------------------------------------------------------------------

class TestRunGatewayRemapBindToGatewayPayload:
    """BindToGateway POST payload contains correct gatewayObjectId and datasourceObjectIds."""

    def _run(self, cfg, state):
        mo = mock_open(read_data=_GATEWAY_CSV)
        mock_post = MagicMock()

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get", side_effect=_api_get_side()), \
             patch("pipelines.run_wave.api_post", mock_post):
            run_gateway_remap(cfg, "ws-src", state)

        return mock_post

    def test_payload_gateway_object_id_matches_csv_target(self):
        """gatewayObjectId in payload equals target_gateway_id from CSV (gw-tgt-1)."""
        mpost = self._run(_cfg(), _state())
        payload = mpost.call_args.kwargs["payload"]
        assert payload["gatewayObjectId"] == "gw-tgt-1"

    def test_payload_datasource_object_ids_contains_connection_id(self):
        """datasourceObjectIds list contains the connection/datasource ID."""
        mpost = self._run(_cfg(), _state())
        payload = mpost.call_args.kwargs["payload"]
        assert "conn-1" in payload["datasourceObjectIds"]


# ---------------------------------------------------------------------------
# TestRunGatewayRemapUsesTargetDatasetId
# ---------------------------------------------------------------------------

class TestRunGatewayRemapUsesTargetDatasetId:
    """BindToGateway URL uses target dataset ID from dataset_id_map, not source dataset ID."""

    def test_bind_url_contains_target_dataset_id(self):
        cfg = _cfg()
        # dataset_id_map: ds-src-1 → ds-tgt-1
        state = _state()
        mo = mock_open(read_data=_GATEWAY_CSV)
        mock_post = MagicMock()

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get", side_effect=_api_get_side()), \
             patch("pipelines.run_wave.api_post", mock_post):
            run_gateway_remap(cfg, "ws-src", state)

        url = mock_post.call_args.args[0]
        assert "/datasets/ds-tgt-1/" in url
        assert "/datasets/ds-src-1/" not in url


# ---------------------------------------------------------------------------
# TestRunGatewayRemapMixedDatasources
# ---------------------------------------------------------------------------

class TestRunGatewayRemapMixedDatasources:
    """One dataset with two datasources: one matches CSV (remapped), one doesn't (unmapped)."""

    _TWO_SOURCES = {
        "value": [
            {
                "datasourceId": "conn-1",
                "gatewayId": "gw-src-1",
                "connectionDetails": {"gateway": "OnPremGW"},   # matches CSV
            },
            {
                "datasourceId": "conn-2",
                "gatewayId": "gw-src-2",
                "connectionDetails": {"gateway": "UnknownGW"},  # no match
            },
        ]
    }

    def test_gateway_map_has_remapped_and_unmapped_entries(self):
        cfg = _cfg()
        state = _state()
        mo = mock_open(read_data=_GATEWAY_CSV)

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get",
                   side_effect=_api_get_side(datasources_resp=self._TWO_SOURCES)), \
             patch("pipelines.run_wave.api_post"):
            run_gateway_remap(cfg, "ws-src", state)

        gmap = state["workspaces"]["ws-src"]["gateway_map"]
        assert gmap["conn-1"]["status"] == "remapped"
        assert gmap["conn-2"]["status"] == "unmapped"

    def test_api_post_called_only_for_matched_entry(self):
        """api_post called once (for conn-1 match), not twice."""
        cfg = _cfg()
        state = _state()
        mo = mock_open(read_data=_GATEWAY_CSV)

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get",
                   side_effect=_api_get_side(datasources_resp=self._TWO_SOURCES)), \
             patch("pipelines.run_wave.api_post") as mpost:
            run_gateway_remap(cfg, "ws-src", state)

        assert mpost.call_count == 1


# ---------------------------------------------------------------------------
# TestRunGatewayRemapAudit
# ---------------------------------------------------------------------------

class TestRunGatewayRemapAudit:
    """When audit is provided, run_gateway_remap emits exactly one audit entry."""

    def test_audit_log_called_when_audit_provided(self):
        """Passing audit triggers one audit.log() call."""
        cfg = _cfg()
        state = _state()
        mock_audit = MagicMock()
        mo = mock_open(read_data=_GATEWAY_CSV)

        with patch("pipelines.run_wave.os.path.exists", return_value=True), \
             patch("builtins.open", mo), \
             patch("pipelines.run_wave.get_headers", return_value=_HEADERS), \
             patch("pipelines.run_wave.api_get", side_effect=_api_get_side()), \
             patch("pipelines.run_wave.api_post"):
            run_gateway_remap(cfg, "ws-src", state, audit=mock_audit)

        mock_audit.log.assert_called_once()
