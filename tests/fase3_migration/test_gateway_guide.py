"""
tests/fase3_migration/test_gateway_guide.py — Unit tests for gateway_pending logic in run_wave_fn.

Tests cover:
    - _generate_gateway_guide: CSV written with correct columns and action_required
    - gateway_pending status set when unmapped connections exist
    - Wave continues past gateway_pending workspace to next workspace
    - Resume retries gateway_pending workspaces (does not skip)
    - [RESUME] log emitted for gateway_pending on resume
"""

import os
import csv
import pytest
from unittest.mock import patch, MagicMock, call

import pipelines.run_wave as rw
from pipelines.run_wave import _generate_gateway_guide


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(workspace_ids=None):
    return {
        "project": {"name": "test", "log_dir": "logs/", "output_dir": "output/"},
        "source": {"base_url": "https://api.powerbi.com/v1.0/myorg",
                   "tenant_id": "s-tid", "client_id": "s-cid", "client_secret": "s-sec"},
        "target": {"base_url": "https://api.powerbi.com/v1.0/myorg",
                   "tenant_id": "t-tid", "client_id": "t-cid", "client_secret": "t-sec"},
        "auth": {"method": "service_principal"},
        "api": {"dry_run": True, "skip_discovery": False, "retry_max": 1,
                "retry_backoff_seconds": 0, "rate_limit_pause_seconds": 0,
                "request_timeout_seconds": 30},
        "uat": {"tolerance_pct": 0},
        "mappings": {"gateway_csv": "mappings/gateway_mapping.csv",
                     "workspace_csv": "mappings/workspace_mapping.csv"},
        "waves": {"wave1": {"label": "test", "workspace_ids": workspace_ids or ["ws-1"]}},
    }


def _state_with_unmapped(workspace_id="ws-1"):
    return {
        "wave": "wave1",
        "workspaces": {
            workspace_id: {
                "status": "in_progress",
                "dataset_id_map": {},
                "gateway_map": {
                    "conn-1": {
                        "status": "unmapped",
                        "source_gateway_name": "OnPremGW",
                        "target_gateway_id": None,
                    }
                },
            }
        },
    }


def _state_with_remapped(workspace_id="ws-1"):
    return {
        "wave": "wave1",
        "workspaces": {
            workspace_id: {
                "status": "in_progress",
                "dataset_id_map": {},
                "gateway_map": {
                    "conn-1": {
                        "status": "remapped",
                        "source_gateway_name": "OnPremGW",
                        "target_gateway_id": "gw-tgt-1",
                    }
                },
            }
        },
    }


# ---------------------------------------------------------------------------
# TestGatewayGuideGenerated
# ---------------------------------------------------------------------------

class TestGatewayGuideGenerated:
    """_generate_gateway_guide writes CSV with correct content."""

    def test_csv_written_to_output_dir(self, tmp_path):
        state = _state_with_unmapped()
        cfg = _cfg()
        cfg["project"]["output_dir"] = str(tmp_path)

        path = _generate_gateway_guide(cfg, "ws-1", state, str(tmp_path))

        assert os.path.exists(path)
        assert "gateway_manual_remap_ws-1_" in os.path.basename(path)

    def test_csv_columns_and_action_required(self, tmp_path):
        state = _state_with_unmapped()
        cfg = _cfg()

        path = _generate_gateway_guide(cfg, "ws-1", state, str(tmp_path))

        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

        assert len(rows) == 1
        row = rows[0]
        assert row["connection_id"] == "conn-1"
        assert row["source_gateway_name"] == "OnPremGW"
        assert "Register gateway 'OnPremGW' in target tenant" in row["action_required"]
        assert "mappings/gateway_mapping.csv" in row["action_required"]


# ---------------------------------------------------------------------------
# TestGatewayPendingStatusSet
# ---------------------------------------------------------------------------

class TestGatewayPendingStatusSet:
    """When unmapped connection exists, workspace status is set to gateway_pending."""

    def test_status_set_to_gateway_pending(self, tmp_path):
        cfg = _cfg()
        cfg["project"]["output_dir"] = str(tmp_path)
        state = _state_with_unmapped()

        # run_wave_fn calls run_gateway_remap which sets gateway_map;
        # here we test the loop's post-step-2 gate by pre-populating gateway_map
        # and patching run_gateway_remap to be a no-op (gateway_map already set)
        noop = MagicMock()

        with patch.object(rw, "run_gateway_remap", noop), \
             patch.object(rw, "run_dataset_migration", MagicMock()), \
             patch.object(rw, "save_state", MagicMock()):
            rw.run_wave_fn("wave1", cfg, state=state, skip_discovery=True)

        assert state["workspaces"]["ws-1"]["status"] == "gateway_pending"


# ---------------------------------------------------------------------------
# TestGatewayWaveContinues
# ---------------------------------------------------------------------------

class TestGatewayWaveContinues:
    """Wave continues to next workspace after gateway_pending is set."""

    def test_second_workspace_still_processed(self, tmp_path):
        cfg = _cfg(workspace_ids=["ws-pending", "ws-ok"])
        cfg["project"]["output_dir"] = str(tmp_path)

        state = {
            "wave": "wave1",
            "workspaces": {
                "ws-pending": {
                    "status": "in_progress",
                    "dataset_id_map": {},
                    "gateway_map": {
                        "conn-1": {
                            "status": "unmapped",
                            "source_gateway_name": "GW1",
                            "target_gateway_id": None,
                        }
                    },
                },
                "ws-ok": {
                    "status": "in_progress",
                    "dataset_id_map": {},
                    "gateway_map": {},
                },
            },
        }

        migrate_mock = MagicMock()

        with patch.object(rw, "run_gateway_remap", MagicMock()), \
             patch.object(rw, "run_dataset_migration", migrate_mock), \
             patch.object(rw, "run_connection_repoint", MagicMock()), \
             patch.object(rw, "run_report_migration", MagicMock()), \
             patch.object(rw, "run_dashboard_migration", MagicMock()), \
             patch.object(rw, "run_access_assignment", MagicMock()), \
             patch.object(rw, "save_state", MagicMock()):
            rw.run_wave_fn("wave1", cfg, state=state, skip_discovery=True)

        # ws-pending gets gateway_pending
        assert state["workspaces"]["ws-pending"]["status"] == "gateway_pending"

        # ws-ok still gets processed (run_dataset_migration called for ws-ok)
        called_workspaces = [
            c.args[1] for c in migrate_mock.call_args_list
        ]
        assert "ws-ok" in called_workspaces


# ---------------------------------------------------------------------------
# TestGatewayPendingRetried
# ---------------------------------------------------------------------------

class TestGatewayPendingRetried:
    """On resume, gateway_pending workspaces are retried (not skipped)."""

    def test_gateway_pending_workspace_loop_body_entered(self, tmp_path):
        cfg = _cfg()
        cfg["project"]["output_dir"] = str(tmp_path)

        # Pre-existing state from a previous run: ws-1 is gateway_pending
        # gateway_map now has remapped (operator fixed it)
        state = {
            "wave": "wave1",
            "workspaces": {
                "ws-1": {
                    "status": "gateway_pending",
                    "dataset_id_map": {},
                    "gateway_map": {
                        "conn-1": {
                            "status": "remapped",
                            "source_gateway_name": "OnPremGW",
                            "target_gateway_id": "gw-tgt-1",
                        }
                    },
                }
            },
        }

        migrate_mock = MagicMock()

        with patch.object(rw, "run_gateway_remap", MagicMock()), \
             patch.object(rw, "run_dataset_migration", migrate_mock), \
             patch.object(rw, "run_connection_repoint", MagicMock()), \
             patch.object(rw, "run_report_migration", MagicMock()), \
             patch.object(rw, "run_dashboard_migration", MagicMock()), \
             patch.object(rw, "run_access_assignment", MagicMock()), \
             patch.object(rw, "save_state", MagicMock()):
            rw.run_wave_fn("wave1", cfg, state=state, skip_discovery=True)

        # Loop body was entered — dataset_migration was called for ws-1
        called_workspaces = [c.args[1] for c in migrate_mock.call_args_list]
        assert "ws-1" in called_workspaces


# ---------------------------------------------------------------------------
# TestGatewayPendingResumeLog
# ---------------------------------------------------------------------------

class TestGatewayPendingResumeLog:
    """[RESUME] log emitted for gateway_pending workspace on resume."""

    def test_resume_log_emitted_for_gateway_pending(self, tmp_path, caplog):
        import logging
        cfg = _cfg()
        cfg["project"]["output_dir"] = str(tmp_path)

        state = {
            "wave": "wave1",
            "workspaces": {
                "ws-1": {
                    "status": "gateway_pending",
                    "dataset_id_map": {},
                    "gateway_map": {},
                }
            },
        }

        with patch.object(rw, "run_gateway_remap", MagicMock()), \
             patch.object(rw, "run_dataset_migration", MagicMock()), \
             patch.object(rw, "run_connection_repoint", MagicMock()), \
             patch.object(rw, "run_report_migration", MagicMock()), \
             patch.object(rw, "run_dashboard_migration", MagicMock()), \
             patch.object(rw, "run_access_assignment", MagicMock()), \
             patch.object(rw, "save_state", MagicMock()), \
             caplog.at_level(logging.INFO, logger="pipelines.run_wave"):
            rw.run_wave_fn("wave1", cfg, state=state, skip_discovery=True)

        assert any(
            "[RESUME] Retrying workspace ws-1" in r.message
            for r in caplog.records
        )
