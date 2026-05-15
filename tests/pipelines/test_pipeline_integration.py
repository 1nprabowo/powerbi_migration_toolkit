"""
tests/pipelines/test_pipeline_integration.py — Integration tests for the
dataset_import → gateway_remap → connection_repoint → refresh pipeline sequence.

These tests exercise the coordination layer in run_wave_fn with step-function
side_effects that mutate state, verifying that cross-step state hand-offs work
correctly and the gateway gate triggers at the right moments.
"""

import pytest
from contextlib import ExitStack
from unittest.mock import patch, MagicMock, call

import pipelines.run_wave as rw


def _xlsx_patches():
    """ExitStack that patches all XLSX / handoff no-ops."""
    stack = ExitStack()
    for p in _XLSX_PATCHES:
        stack.enter_context(patch(p))
    return stack


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(workspace_ids=None):
    """Minimal config for pipeline integration tests."""
    return {
        "project": {"name": "test", "output_dir": "output"},
        "waves": {"wave1": {"label": "Test", "workspace_ids": workspace_ids or ["ws-a"]}},
        "api": {"dry_run": True},
    }


def _fresh_state():
    return {"wave": "wave1", "workspaces": {}}


# Default step side_effects that simulate real state mutations.

def _import_side_effect(cfg, ws, state, phase="import", audit=None):
    """Simulates run_dataset_migration writing dataset_id_map on import."""
    state["workspaces"].setdefault(ws, {"status": "in_progress", "dataset_id_map": {}})
    if phase == "import":
        state["workspaces"][ws]["dataset_id_map"]["ds-src-1"] = "ds-tgt-1"


def _gateway_remapped_side_effect(cfg, ws, state, audit=None):
    """Simulates run_gateway_remap writing a fully-remapped gateway_map."""
    state["workspaces"][ws]["gateway_map"] = {
        "conn-1": {"status": "remapped", "target_gateway_id": "gw-tgt", "source_gateway_name": "GW"}
    }


def _gateway_unmapped_side_effect(cfg, ws, state, audit=None):
    """Simulates run_gateway_remap writing an unmapped entry — triggers gateway_pending."""
    state["workspaces"][ws]["gateway_map"] = {
        "conn-1": {"status": "unmapped", "target_gateway_id": None, "source_gateway_name": "GW"}
    }


# Standard patcher context for XLSX / handoff no-ops
_XLSX_PATCHES = [
    "pipelines.run_wave.convert_inventory_xlsx",
    "pipelines.run_wave.convert_uat_report_xlsx",
    "pipelines.run_wave.convert_my_workspace_checklist_xlsx",
    "pipelines.run_wave.write_handoff_pack",
]


# ---------------------------------------------------------------------------
# TestHappyPathSequence
# ---------------------------------------------------------------------------

class TestHappyPathSequence:
    """
    dataset_import → gateway_remap (remapped) → repoint → refresh sequence.
    Verifies step call ordering and final workspace status.
    """

    def _run(self, cfg, state):
        call_log = []

        def dataset_recorder(c, ws, s, phase="import", audit=None):
            call_log.append(f"dataset_{phase}")
            _import_side_effect(c, ws, s, phase=phase)

        def gateway_recorder(c, ws, s, audit=None):
            call_log.append("gateway")
            _gateway_remapped_side_effect(c, ws, s)

        def repoint_recorder(c, ws, s, audit=None):
            call_log.append("repoint")

        def report_recorder(c, ws, s, audit=None):
            call_log.append("report")

        def dashboard_recorder(c, ws, s, audit=None):
            call_log.append("dashboard")

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=dataset_recorder), \
             patch("pipelines.run_wave.run_gateway_remap", side_effect=gateway_recorder), \
             patch("pipelines.run_wave.run_connection_repoint", side_effect=repoint_recorder), \
             patch("pipelines.run_wave.run_report_migration", side_effect=report_recorder), \
             patch("pipelines.run_wave.run_dashboard_migration", side_effect=dashboard_recorder), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"), \
             _xlsx_patches():
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)
        return result, call_log, state

    def test_steps_called_in_correct_sequence(self):
        """import → gateway → repoint → refresh → report → dashboard."""
        result, call_log, _ = self._run(_cfg(), _fresh_state())
        assert call_log == ["dataset_import", "gateway", "repoint",
                            "dataset_refresh", "report", "dashboard"]

    def test_workspace_status_is_complete_after_all_steps(self):
        """Status must be 'complete' — not 'in_progress' or 'failed'."""
        _, _, state = self._run(_cfg(), _fresh_state())
        assert state["workspaces"]["ws-a"]["status"] == "complete"

    def test_run_wave_fn_returns_true_on_success(self):
        result, _, _ = self._run(_cfg(), _fresh_state())
        assert result is True


# ---------------------------------------------------------------------------
# TestGatewayPendingGate
# ---------------------------------------------------------------------------

class TestGatewayPendingGate:
    """
    When run_gateway_remap writes an unmapped entry, the orchestrator must:
      - set workspace status to 'gateway_pending'
      - skip repoint, refresh, report, dashboard, access (continue to next WS)
    """

    def _run(self, cfg, state):
        repoint_called = []
        refresh_called = []

        def dataset_recorder(c, ws, s, phase="import", audit=None):
            _import_side_effect(c, ws, s, phase=phase)
            if phase == "refresh":
                refresh_called.append(ws)

        def repoint_recorder(c, ws, s, audit=None):
            repoint_called.append(ws)

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=dataset_recorder), \
             patch("pipelines.run_wave.run_gateway_remap",
                   side_effect=_gateway_unmapped_side_effect), \
             patch("pipelines.run_wave.run_connection_repoint", side_effect=repoint_recorder), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"), \
             patch("pipelines.run_wave._generate_gateway_guide", return_value="/fake/guide.csv"), \
             _xlsx_patches():
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)
        return result, repoint_called, refresh_called, state

    def test_workspace_status_is_gateway_pending(self):
        """Unmapped gateway → workspace status must be 'gateway_pending'."""
        _, _, _, state = self._run(_cfg(), _fresh_state())
        assert state["workspaces"]["ws-a"]["status"] == "gateway_pending"

    def test_repoint_step_not_called_when_gateway_pending(self):
        """run_connection_repoint must NOT be called when gateway is unmapped."""
        _, repoint_called, _, _ = self._run(_cfg(), _fresh_state())
        assert "ws-a" not in repoint_called

    def test_refresh_step_not_called_when_gateway_pending(self):
        """run_dataset_migration(phase='refresh') must NOT be called when gateway is unmapped."""
        _, _, refresh_called, _ = self._run(_cfg(), _fresh_state())
        assert "ws-a" not in refresh_called

    def test_run_wave_fn_returns_true_when_only_gateway_pending(self):
        """gateway_pending workspaces don't count as failures — run returns True."""
        result, _, _, _ = self._run(_cfg(), _fresh_state())
        assert result is True


# ---------------------------------------------------------------------------
# TestPerWorkspaceFailureIsolation
# ---------------------------------------------------------------------------

class TestPerWorkspaceFailureIsolation:
    """
    Failure in ws-a does not prevent ws-b from being processed.
    """

    def test_ws_b_processed_after_ws_a_fails(self):
        """ws-a import raises ApiError → ws-b still runs all steps."""
        from src.exceptions import ApiError

        cfg = _cfg(workspace_ids=["ws-a", "ws-b"])
        state = _fresh_state()
        processed = []

        def dataset_side(c, ws, s, phase="import", audit=None):
            if ws == "ws-a" and phase == "import":
                raise ApiError("import failed for ws-a")
            if phase == "import":
                s["workspaces"][ws]["dataset_id_map"]["ds-src-1"] = "ds-tgt-1"
            processed.append(f"{ws}_{phase}")

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=dataset_side), \
             patch("pipelines.run_wave.run_gateway_remap",
                   side_effect=_gateway_remapped_side_effect), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"), \
             _xlsx_patches():
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)

        assert state["workspaces"]["ws-a"]["status"] == "failed"
        assert state["workspaces"]["ws-b"]["status"] == "complete"
        assert "ws-b_import" in processed
        assert "ws-b_refresh" in processed

    def test_run_wave_fn_returns_false_when_any_workspace_fails(self):
        """Any workspace failure → run returns False (even if ws-b succeeds)."""
        from src.exceptions import ApiError

        cfg = _cfg(workspace_ids=["ws-a", "ws-b"])
        state = _fresh_state()

        def dataset_side(c, ws, s, phase="import", audit=None):
            if ws == "ws-a" and phase == "import":
                raise ApiError("fail")
            if phase == "import":
                s["workspaces"][ws]["dataset_id_map"]["ds-src-1"] = "ds-tgt-1"

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=dataset_side), \
             patch("pipelines.run_wave.run_gateway_remap",
                   side_effect=_gateway_remapped_side_effect), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"), \
             _xlsx_patches():
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)

        assert result is False


# ---------------------------------------------------------------------------
# TestStateMutationVisibilityAcrossSteps
# ---------------------------------------------------------------------------

class TestStateMutationVisibilityAcrossSteps:
    """
    State mutations by import step (dataset_id_map) are visible to gateway
    and repoint steps — verifies the state object is passed by reference.
    """

    def test_dataset_id_map_written_by_import_visible_in_gateway(self):
        """run_gateway_remap receives state with dataset_id_map already populated."""
        gateway_saw = {}

        def dataset_side(c, ws, s, phase="import", audit=None):
            if phase == "import":
                s["workspaces"][ws]["dataset_id_map"]["ds-src-1"] = "ds-tgt-1"

        def gateway_side(c, ws, s, audit=None):
            gateway_saw["dataset_id_map"] = dict(s["workspaces"][ws]["dataset_id_map"])
            _gateway_remapped_side_effect(c, ws, s)

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=dataset_side), \
             patch("pipelines.run_wave.run_gateway_remap", side_effect=gateway_side), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"), \
             _xlsx_patches():
            rw.run_wave_fn("wave1", _cfg(), skip_discovery=True,
                           stop_on_failure=False, state=_fresh_state())

        assert gateway_saw["dataset_id_map"] == {"ds-src-1": "ds-tgt-1"}

    def test_gateway_map_written_by_gateway_visible_in_repoint(self):
        """run_connection_repoint receives state with gateway_map already set."""
        repoint_saw = {}

        def repoint_side(c, ws, s, audit=None):
            repoint_saw["gateway_map"] = dict(s["workspaces"][ws].get("gateway_map", {}))

        def dataset_side(c, ws, s, phase="import", audit=None):
            if phase == "import":
                s["workspaces"][ws]["dataset_id_map"]["ds-src-1"] = "ds-tgt-1"

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=dataset_side), \
             patch("pipelines.run_wave.run_gateway_remap",
                   side_effect=_gateway_remapped_side_effect), \
             patch("pipelines.run_wave.run_connection_repoint", side_effect=repoint_side), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"), \
             _xlsx_patches():
            rw.run_wave_fn("wave1", _cfg(), skip_discovery=True,
                           stop_on_failure=False, state=_fresh_state())

        assert "conn-1" in repoint_saw["gateway_map"]
        assert repoint_saw["gateway_map"]["conn-1"]["status"] == "remapped"
