"""
tests/fase3_migration/test_repoint_connections.py — Unit tests for run_connection_repoint.

Tests cover:
    - Successful repoint: api_patch called with correct URL and payload
    - Dry-run: api_patch NOT called, DRY-RUN log emitted
    - Missing connection_mapping.csv → ApiError
    - Dataset in dataset_id_map with no CSV row → ApiError
    - Any "unmapped" in gateway_map → ApiError (FR23 self-enforcement)
    - Empty gateway_map → gate does NOT trigger, repoint proceeds
"""

import os
import csv
import pytest
from unittest.mock import patch, MagicMock

from src.exceptions import ApiError
from fase3_migration.repoint_connections import run_connection_repoint


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

CSV_CONTENT = (
    "dataset_id,workspace_id,datasource_type,old_server,old_database,"
    "new_server,new_database,old_gateway_id,new_gateway_id,new_datasource_id\n"
    "ds-src-1,ws-tgt,Sql,old-sql.example.com,OldDB,new-sql.example.com,NewDB,,,\n"
)


def _cfg(dry_run=True, conn_csv="mappings/connection_mapping.csv"):
    return {
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg",
                   "tenant_id": "t-tid", "client_id": "t-cid", "client_secret": "t-sec"},
        "api": {"dry_run": dry_run, "retry_max": 1, "retry_backoff_seconds": 0,
                "rate_limit_pause_seconds": 0, "request_timeout_seconds": 30},
        "mappings": {
            "connection_csv": conn_csv,
            "workspace_csv": "mappings/workspace_mapping.csv",
        },
    }


def _state(gateway_status="remapped", dataset_id_map=None):
    gw_map = (
        {"conn-1": {"status": gateway_status, "source_gateway_name": "GW", "target_gateway_id": "gw-t"}}
        if gateway_status is not None
        else {}
    )
    return {
        "workspaces": {
            "ws-src": {
                "status": "in_progress",
                "dataset_id_map": dataset_id_map if dataset_id_map is not None else {"ds-src-1": "ds-tgt-1"},
                "gateway_map": gw_map,
            }
        }
    }


def _write_conn_csv(tmp_path, content=CSV_CONTENT):
    p = tmp_path / "connection_mapping.csv"
    p.write_text(content)
    return str(p)


def _write_ws_csv(tmp_path):
    p = tmp_path / "workspace_mapping.csv"
    p.write_text("source_workspace_id,target_workspace_id\nws-src,ws-tgt\n")
    return str(p)


# ---------------------------------------------------------------------------
# TestResuccessfulRepoint
# ---------------------------------------------------------------------------

class TestResuccessfulRepoint:
    """api_patch called with correct URL and payload in live mode."""

    def test_patch_called_with_correct_url_and_payload(self, tmp_path):
        conn_csv = _write_conn_csv(tmp_path)
        _write_ws_csv(tmp_path)
        cfg = _cfg(dry_run=False, conn_csv=conn_csv)
        cfg["mappings"]["workspace_csv"] = str(tmp_path / "workspace_mapping.csv")
        state = _state()

        mock_resp = MagicMock()
        mock_resp.status_code = 200

        with patch("fase3_migration.repoint_connections._get_headers",
                   return_value={"Authorization": "Bearer tok"}), \
             patch("fase3_migration.repoint_connections._api_patch",
                   return_value=mock_resp) as mock_patch:
            run_connection_repoint(cfg, "ws-src", state)

        mock_patch.assert_called_once()
        call_kwargs = mock_patch.call_args
        url = call_kwargs.args[0]
        assert "ws-tgt" in url
        assert "ds-tgt-1" in url
        assert "Default.UpdateDatasources" in url

        payload = call_kwargs.kwargs["payload"]
        details = payload["updateDetails"][0]
        assert details["connectionDetails"]["server"] == "new-sql.example.com"
        assert details["datasourceSelector"]["connectionDetails"]["server"] == "old-sql.example.com"


# ---------------------------------------------------------------------------
# TestDryRunGates
# ---------------------------------------------------------------------------

class TestDryRunGates:
    """dry_run=True → api_patch NOT called, DRY-RUN log emitted."""

    def test_no_patch_in_dry_run(self, tmp_path, caplog):
        import logging
        conn_csv = _write_conn_csv(tmp_path)
        cfg = _cfg(dry_run=True, conn_csv=conn_csv)
        cfg["mappings"]["workspace_csv"] = str(tmp_path / "workspace_mapping.csv")  # isolated — no live file
        state = _state()

        with patch("fase3_migration.repoint_connections._api_patch") as mock_patch, \
             caplog.at_level(logging.INFO, logger="fase3_migration.repoint_connections"):
            run_connection_repoint(cfg, "ws-src", state)

        mock_patch.assert_not_called()
        assert any("[DRY-RUN]" in r.message for r in caplog.records)


# ---------------------------------------------------------------------------
# TestMissingCsvRaisesApiError
# ---------------------------------------------------------------------------

class TestMissingCsvRaisesApiError:
    """Missing connection_mapping.csv → ApiError."""

    def test_missing_csv_raises(self, tmp_path):
        cfg = _cfg(conn_csv="/nonexistent/path/connection_mapping.csv")
        state = _state()

        with pytest.raises(ApiError, match="Connection mapping CSV not found"):
            run_connection_repoint(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestMissingRowRaisesApiError
# ---------------------------------------------------------------------------

class TestMissingRowRaisesApiError:
    """Dataset in dataset_id_map with no CSV row → ApiError."""

    def test_missing_row_raises(self, tmp_path):
        conn_csv = _write_conn_csv(tmp_path)  # only has ds-src-1
        cfg = _cfg(dry_run=True, conn_csv=conn_csv)
        # dataset_id_map has a dataset not in CSV
        state = _state(dataset_id_map={"ds-unknown": "ds-tgt-99"})

        with pytest.raises(ApiError, match="No target connection found for source dataset ds-unknown"):
            run_connection_repoint(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestGatewayIncompleteBlocks
# ---------------------------------------------------------------------------

class TestGatewayIncompleteBlocks:
    """Any 'unmapped' entry in gateway_map → ApiError (FR23 self-enforcement)."""

    def test_unmapped_gateway_raises(self, tmp_path):
        conn_csv = _write_conn_csv(tmp_path)
        cfg = _cfg(dry_run=True, conn_csv=conn_csv)
        state = _state(gateway_status="unmapped")

        with pytest.raises(ApiError, match="Gateway remap incomplete"):
            run_connection_repoint(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestEmptyGatewayMapProceeds
# ---------------------------------------------------------------------------

class TestEmptyGatewayMapProceeds:
    """Empty gateway_map → gate does NOT trigger, repoint proceeds normally."""

    def test_empty_gateway_map_does_not_raise(self, tmp_path):
        conn_csv = _write_conn_csv(tmp_path)
        cfg = _cfg(dry_run=True, conn_csv=conn_csv)
        state = _state(gateway_status=None)  # empty gateway_map

        # Should not raise — any() on empty = False
        run_connection_repoint(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestMissingWorkspaceInStateRaisesApiError
# ---------------------------------------------------------------------------

class TestMissingWorkspaceInStateRaisesApiError:
    """workspace_id absent from state['workspaces'] → ApiError (orchestration bug guard)."""

    def test_missing_workspace_key_raises(self, tmp_path):
        conn_csv = _write_conn_csv(tmp_path)
        cfg = _cfg(dry_run=True, conn_csv=conn_csv)
        state = {"workspaces": {}}  # workspace_id not present

        with pytest.raises(ApiError, match="not found in state"):
            run_connection_repoint(cfg, "ws-src", state)


# ---------------------------------------------------------------------------
# TestDuplicateDatasetIdWarning
# ---------------------------------------------------------------------------

class TestDuplicateDatasetIdWarning:
    """Duplicate dataset_id rows in CSV → warning logged, last row wins (no crash)."""

    def test_duplicate_row_logs_warning(self, tmp_path, caplog):
        import logging
        # Write CSV with two rows for the same dataset_id
        dup_csv = tmp_path / "dup_connection_mapping.csv"
        dup_csv.write_text(
            "dataset_id,workspace_id,datasource_type,old_server,old_database,"
            "new_server,new_database,old_gateway_id,new_gateway_id,new_datasource_id\n"
            "ds-src-1,ws-tgt,Sql,old-sql.example.com,OldDB,new-sql.example.com,NewDB,,,\n"
            "ds-src-1,ws-tgt,Sql,old-sql.example.com,OldDB,other-new.example.com,OtherDB,,,\n",
            encoding="utf-8",
        )
        cfg = _cfg(dry_run=True, conn_csv=str(dup_csv))

        with caplog.at_level(logging.WARNING, logger="fase3_migration.repoint_connections"):
            run_connection_repoint(cfg, "ws-src", _state())

        assert any("Duplicate dataset_id" in r.message for r in caplog.records)
