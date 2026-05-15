"""
tests/pipelines/test_run_wave.py — Unit tests for pipelines/run_wave.py main() and CLI
"""
import json
import os
import sys
import pytest
from unittest.mock import patch, MagicMock

import pipelines.run_wave as rw
from src.exceptions import ConfigError, MigrationError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _valid_cfg():
    """Minimal valid config dict for patching load_yaml."""
    return {
        "project": {"name": "test", "log_dir": "logs/", "output_dir": "output/"},
        "source": {"tenant_id": "src-tid", "client_id": "src-cid", "client_secret": "src-sec"},
        "target": {"tenant_id": "tgt-tid", "client_id": "tgt-cid", "client_secret": "tgt-sec"},
        "auth": {"method": "service_principal"},
        "api": {"dry_run": True, "skip_discovery": False, "retry_max": 5,
                "retry_backoff_seconds": 2, "rate_limit_pause_seconds": 60,
                "request_timeout_seconds": 30},
        "uat": {"tolerance_pct": 0.01},
        "waves": {"wave1": {"label": "Low-risk", "workspace_ids": []}},
    }


# ---------------------------------------------------------------------------
# Arg parsing
# ---------------------------------------------------------------------------

class TestArgParsing:
    def test_all_six_flags_accepted(self):
        parser = rw._build_parser()
        parsed = parser.parse_args([
            "--wave", "wave1",
            "--dry-run",
            "--skip-discovery",
            "--resume-wave",
            "--validate-only",
        ])
        assert parsed.wave == "wave1"
        assert parsed.dry_run is True
        assert parsed.skip_discovery is True
        assert parsed.resume_wave is True
        assert parsed.validate_only is True

    def test_wave_flag_parsed(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--wave", "wave2"])
        assert parsed.wave == "wave2"

    def test_dry_run_flag_parsed(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--dry-run"])
        assert parsed.dry_run is True

    def test_live_flag_parsed(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--live"])
        assert parsed.live is True

    def test_dry_run_and_live_mutually_exclusive(self):
        parser = rw._build_parser()
        with pytest.raises(SystemExit):
            parser.parse_args(["--wave", "wave1", "--dry-run", "--live"])

    def test_no_flags_produces_no_error(self):
        parser = rw._build_parser()
        parsed = parser.parse_args([])
        assert parsed.dry_run is False
        assert parsed.live is False
        assert parsed.wave is None


# ---------------------------------------------------------------------------
# _build_overrides — argparse namespace → dotted cfg keys
# ---------------------------------------------------------------------------

class TestBuildOverrides:
    def test_dry_run_maps_to_api_dry_run_true(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--dry-run"])
        overrides = rw._build_overrides(parsed)
        assert overrides["api.dry_run"] is True

    def test_live_maps_to_api_dry_run_false(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--live"])
        overrides = rw._build_overrides(parsed)
        assert overrides["api.dry_run"] is False

    def test_skip_discovery_maps_to_api_skip_discovery(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--skip-discovery"])
        overrides = rw._build_overrides(parsed)
        assert overrides["api.skip_discovery"] is True

    def test_no_flags_produces_empty_overrides(self):
        parser = rw._build_parser()
        parsed = parser.parse_args([])
        overrides = rw._build_overrides(parsed)
        assert "api.dry_run" not in overrides

    def test_validate_only_not_in_overrides(self):
        parser = rw._build_parser()
        parsed = parser.parse_args(["--validate-only"])
        overrides = rw._build_overrides(parsed)
        # validate_only is flow control — must NOT become a cfg key
        assert "validate_only" not in overrides
        assert "api.validate_only" not in overrides


# ---------------------------------------------------------------------------
# Config merge order
# ---------------------------------------------------------------------------

class TestMergeOrder:
    def test_defaults_applied_when_absent_from_yaml(self):
        """apply_defaults sets api.dry_run=True when not in yaml."""
        bare_cfg = {
            "source": {"tenant_id": "s", "client_id": "c", "client_secret": "x"},
            "target": {"tenant_id": "t", "client_id": "c", "client_secret": "x"},
            "auth": {"method": "service_principal"},
            "uat": {"tolerance_pct": 0},
        }
        with patch("pipelines.run_wave.load_yaml", return_value=bare_cfg), \
             patch("pipelines.run_wave.run_wave_fn") as mock_wave:
            mock_wave.return_value = True
            result = rw.main(["--wave", "wave1"])
        # dry_run default True was applied — wave ran without error
        assert result == 0

    def test_cli_live_overrides_yaml_dry_run_true(self):
        """--live sets api.dry_run=False even though apply_defaults set it True."""
        cfg = _valid_cfg()
        cfg["api"]["dry_run"] = True  # yaml says dry_run
        captured = {}

        def fake_run_wave(wave, cfg, **kw):
            captured["dry_run"] = cfg["api"]["dry_run"]
            return True

        with patch("pipelines.run_wave.load_yaml", return_value=cfg), \
             patch("pipelines.run_wave.run_wave_fn", side_effect=fake_run_wave):
            rw.main(["--wave", "wave1", "--live"])

        assert captured["dry_run"] is False

    def test_validate_config_called_before_wave(self):
        """validate_config raises → main returns 1 without calling run_wave."""
        with patch("pipelines.run_wave.load_yaml", return_value={}), \
             patch("pipelines.run_wave.run_wave_fn") as mock_wave:
            result = rw.main(["--wave", "wave1"])
        assert result == 1
        mock_wave.assert_not_called()


# ---------------------------------------------------------------------------
# --validate-only
# ---------------------------------------------------------------------------

class TestValidateOnly:
    _all_pass = [MagicMock(passed=True, severity="warning", name=f"v{i}",
                           message="ok") for i in range(7)]

    def test_validate_only_exits_0_on_valid_config(self, capsys):
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_preflight", return_value=self._all_pass), \
             patch("pipelines.run_wave.generate_rls_remediation_csv", return_value=(None, {})):
            result = rw.main(["--validate-only"])
        assert result == 0
        out = capsys.readouterr().out
        assert "✅" in out  # print_preflight_report produces check lines

    def test_validate_only_exits_1_on_invalid_config(self, capsys):
        bad_cfg = _valid_cfg()
        del bad_cfg["source"]["tenant_id"]
        with patch("pipelines.run_wave.load_yaml", return_value=bad_cfg):
            result = rw.main(["--validate-only"])
        assert result == 1

    def test_validate_only_does_not_call_run_wave(self):
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_preflight", return_value=self._all_pass), \
             patch("pipelines.run_wave.generate_rls_remediation_csv", return_value=(None, {})), \
             patch("pipelines.run_wave.run_wave_fn") as mock_wave:
            rw.main(["--validate-only"])
        mock_wave.assert_not_called()

    def test_validate_only_without_wave_flag(self, capsys):
        """--validate-only works without --wave — no wave-existence check triggered."""
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_preflight", return_value=self._all_pass), \
             patch("pipelines.run_wave.generate_rls_remediation_csv", return_value=(None, {})):
            result = rw.main(["--validate-only"])
        assert result == 0


# ---------------------------------------------------------------------------
# Exit codes
# ---------------------------------------------------------------------------

class TestExitCodes:
    def test_returns_0_on_successful_wave(self):
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_wave_fn", return_value=True):
            result = rw.main(["--wave", "wave1"])
        assert result == 0

    def test_returns_1_on_config_error(self):
        with patch("pipelines.run_wave.load_yaml", side_effect=FileNotFoundError("no file")):
            result = rw.main(["--wave", "wave1"])
        assert result == 1

    def test_returns_1_on_migration_error(self):
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_wave_fn",
                   side_effect=MigrationError("something failed")):
            result = rw.main(["--wave", "wave1"])
        assert result == 1

    def test_returns_2_on_unexpected_exception(self):
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_wave_fn",
                   side_effect=RuntimeError("unexpected")):
            result = rw.main(["--wave", "wave1"])
        assert result == 2

    def test_returns_2_when_wave_returns_false(self):
        """run_wave_fn returning False (step failure) maps to exit code 2."""
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_wave_fn", return_value=False):
            result = rw.main(["--wave", "wave1"])
        assert result == 2


# ---------------------------------------------------------------------------
# save_state — atomic write, NFR10 old-checkpoint deletion
# ---------------------------------------------------------------------------

class TestSaveState:
    def test_atomic_write_creates_correct_json(self, tmp_path):
        state = {"wave": "wave1", "workspaces": {}}
        path = str(tmp_path / "wave_state_wave1_20260513_000000.json")
        rw.save_state(path, state)
        assert os.path.isfile(path)
        with open(path) as f:
            assert json.load(f) == state

    def test_atomic_write_uses_os_replace(self, tmp_path):
        state = {"wave": "wave1", "workspaces": {}}
        path = str(tmp_path / "wave_state_wave1_20260513_000002.json")
        real_replace = os.replace
        calls = []

        def spy_replace(src, dst):
            calls.append((src, dst))
            real_replace(src, dst)

        with patch("pipelines.run_wave.os.replace", side_effect=spy_replace):
            rw.save_state(path, state)

        assert len(calls) == 1
        src, dst = calls[0]
        assert src.endswith(".tmp")
        assert dst == path

    def test_no_tmp_file_remains_after_write(self, tmp_path):
        state = {"wave": "wave1", "workspaces": {}}
        path = str(tmp_path / "wave_state_wave1_20260513_000001.json")
        rw.save_state(path, state)
        assert list(tmp_path.glob("*.tmp")) == []

    def test_old_checkpoint_deleted_before_new_write(self, tmp_path):
        old = tmp_path / "wave_state_wave1_20260512_000000.json"
        old.write_text('{"wave":"wave1","workspaces":{}}')
        state = {"wave": "wave1", "workspaces": {"ws-x": {"status": "complete", "dataset_id_map": {}}}}
        new_path = str(tmp_path / "wave_state_wave1_20260513_000000.json")
        rw.save_state(new_path, state)
        assert not old.exists()
        assert os.path.isfile(new_path)


# ---------------------------------------------------------------------------
# load_state — valid JSON, missing file, invalid JSON
# ---------------------------------------------------------------------------

class TestLoadState:
    def test_loads_valid_json(self, tmp_path):
        state = {"wave": "wave1", "workspaces": {"ws-a": {"status": "complete", "dataset_id_map": {}}}}
        p = tmp_path / "checkpoint.json"
        p.write_text(json.dumps(state))
        assert rw.load_state(str(p)) == state

    def test_missing_file_raises_migration_error(self, tmp_path):
        with pytest.raises(MigrationError, match="Checkpoint file not found"):
            rw.load_state(str(tmp_path / "nonexistent.json"))

    def test_invalid_json_raises_migration_error(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text("not valid json {{{")
        with pytest.raises(MigrationError, match="not valid JSON"):
            rw.load_state(str(p))


# ---------------------------------------------------------------------------
# _find_checkpoint — no file, one file, two files (latest returned)
# ---------------------------------------------------------------------------

class TestFindCheckpoint:
    def test_no_file_returns_none(self, tmp_path):
        assert rw._find_checkpoint("wave1", str(tmp_path)) is None

    def test_one_file_returns_path(self, tmp_path):
        f = tmp_path / "wave_state_wave1_20260513_120000.json"
        f.write_text("{}")
        assert rw._find_checkpoint("wave1", str(tmp_path)) == str(f)

    def test_two_files_returns_lexicographically_latest(self, tmp_path):
        f1 = tmp_path / "wave_state_wave1_20260513_100000.json"
        f2 = tmp_path / "wave_state_wave1_20260513_120000.json"
        f1.write_text("{}")
        f2.write_text("{}")
        assert rw._find_checkpoint("wave1", str(tmp_path)) == str(f2)


# ---------------------------------------------------------------------------
# main() — fresh run passes empty state to run_wave_fn
# ---------------------------------------------------------------------------

class TestMainFreshRunState:
    def test_fresh_run_passes_empty_state(self):
        captured = {}

        def fake_run(wave, cfg, skip_discovery, stop_on_failure, state):
            captured["state"] = state
            return True

        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave.run_wave_fn", side_effect=fake_run):
            rw.main(["--wave", "wave1"])

        assert captured["state"]["wave"] == "wave1"
        assert captured["state"]["workspaces"] == {}


# ---------------------------------------------------------------------------
# main() — --resume-wave: skip complete, retry failed/gateway_pending, no checkpoint
# ---------------------------------------------------------------------------

class TestMainResumeWave:
    _ckpt_state = {
        "wave": "wave1",
        "workspaces": {
            "ws-aaa": {"status": "complete", "dataset_id_map": {}},
            "ws-bbb": {"status": "failed", "dataset_id_map": {}},
            "ws-ccc": {"status": "gateway_pending", "dataset_id_map": {}},
        },
    }

    def test_resume_logs_skip_for_complete(self, caplog):
        import logging
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave._find_checkpoint", return_value="/fake/ckpt.json"), \
             patch("pipelines.run_wave.load_state", return_value=self._ckpt_state), \
             patch("pipelines.run_wave.run_wave_fn", return_value=True), \
             caplog.at_level(logging.INFO, logger="pipelines.run_wave"):
            rw.main(["--wave", "wave1", "--resume-wave"])
        assert any("[RESUME] Skipping workspace ws-aaa" in r.message for r in caplog.records)

    def test_resume_logs_retry_for_failed(self, caplog):
        import logging
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave._find_checkpoint", return_value="/fake/ckpt.json"), \
             patch("pipelines.run_wave.load_state", return_value=self._ckpt_state), \
             patch("pipelines.run_wave.run_wave_fn", return_value=True), \
             caplog.at_level(logging.INFO, logger="pipelines.run_wave"):
            rw.main(["--wave", "wave1", "--resume-wave"])
        assert any("[RESUME] Retrying workspace ws-bbb" in r.message for r in caplog.records)

    def test_resume_logs_retry_for_gateway_pending(self, caplog):
        import logging
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave._find_checkpoint", return_value="/fake/ckpt.json"), \
             patch("pipelines.run_wave.load_state", return_value=self._ckpt_state), \
             patch("pipelines.run_wave.run_wave_fn", return_value=True), \
             caplog.at_level(logging.INFO, logger="pipelines.run_wave"):
            rw.main(["--wave", "wave1", "--resume-wave"])
        assert any("[RESUME] Retrying workspace ws-ccc" in r.message for r in caplog.records)

    def test_resume_logs_retry_for_in_progress(self, caplog):
        import logging
        state_with_in_progress = {
            "wave": "wave1",
            "workspaces": {
                "ws-ddd": {"status": "in_progress", "dataset_id_map": {}},
            },
        }
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave._find_checkpoint", return_value="/fake/ckpt.json"), \
             patch("pipelines.run_wave.load_state", return_value=state_with_in_progress), \
             patch("pipelines.run_wave.run_wave_fn", return_value=True), \
             caplog.at_level(logging.INFO, logger="pipelines.run_wave"):
            rw.main(["--wave", "wave1", "--resume-wave"])
        assert any("[RESUME] Retrying workspace ws-ddd" in r.message for r in caplog.records)

    def test_resume_forwards_loaded_state_to_run_wave_fn(self):
        captured = {}

        def fake_run(wave, cfg, skip_discovery, stop_on_failure, state):
            captured["state"] = state
            return True

        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave._find_checkpoint", return_value="/fake/ckpt.json"), \
             patch("pipelines.run_wave.load_state", return_value=self._ckpt_state), \
             patch("pipelines.run_wave.run_wave_fn", side_effect=fake_run):
            rw.main(["--wave", "wave1", "--resume-wave"])

        assert captured["state"] is self._ckpt_state

    def test_resume_no_checkpoint_returns_1(self):
        with patch("pipelines.run_wave.load_yaml", return_value=_valid_cfg()), \
             patch("pipelines.run_wave._find_checkpoint", return_value=None):
            result = rw.main(["--wave", "wave1", "--resume-wave"])
        assert result == 1


# ---------------------------------------------------------------------------
# Helpers shared across run_wave_fn tests
# ---------------------------------------------------------------------------

def _wave_cfg(workspace_ids=None):
    """Minimal cfg for run_wave_fn tests."""
    return {
        "project": {"name": "test", "output_dir": "output"},
        "waves": {"wave1": {"label": "L", "workspace_ids": workspace_ids or ["ws-aaa"]}},
        "api": {"dry_run": True},
    }


_SEVEN_PATCHES = [
    "pipelines.run_wave.run_dataset_migration",
    "pipelines.run_wave.run_gateway_remap",
    "pipelines.run_wave.run_connection_repoint",
    "pipelines.run_wave.run_report_migration",
    "pipelines.run_wave.run_dashboard_migration",
    "pipelines.run_wave.run_access_assignment",
    "pipelines.run_wave.save_state",
]


# ---------------------------------------------------------------------------
# Sequence enforcement
# ---------------------------------------------------------------------------

class TestRunWaveFnSequence:
    def _run_with_recorders(self, cfg, state):
        """Run run_wave_fn with call-order recorders for all 6 step functions."""
        call_order = []

        def make_recorder(name, phase_key=None):
            def recorder(*args, **kwargs):
                label = name
                if phase_key and kwargs.get("phase"):
                    label = f"{name}_{kwargs['phase']}"
                elif phase_key and len(args) > 3:
                    label = f"{name}_{args[3]}"
                call_order.append(label)
            return recorder

        with patch("pipelines.run_wave.run_dataset_migration",
                   side_effect=make_recorder("dataset", phase_key=True)), \
             patch("pipelines.run_wave.run_gateway_remap",
                   side_effect=make_recorder("gateway")), \
             patch("pipelines.run_wave.run_connection_repoint",
                   side_effect=make_recorder("repoint")), \
             patch("pipelines.run_wave.run_report_migration",
                   side_effect=make_recorder("report")), \
             patch("pipelines.run_wave.run_dashboard_migration",
                   side_effect=make_recorder("dashboard")), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        return call_order

    def test_six_steps_called_in_order(self):
        cfg = _wave_cfg()
        state = {"wave": "wave1", "workspaces": {}}
        order = self._run_with_recorders(cfg, state)
        assert order == [
            "dataset_import", "gateway", "repoint",
            "dataset_refresh", "report", "dashboard",
        ]

    def test_dataset_migration_called_twice(self):
        cfg = _wave_cfg()
        state = {"wave": "wave1", "workspaces": {}}
        with patch("pipelines.run_wave.run_dataset_migration") as m, \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        assert m.call_count == 2
        calls = m.call_args_list
        assert calls[0].kwargs.get("phase") == "import" or calls[0].args[3] == "import"
        assert calls[1].kwargs.get("phase") == "refresh" or calls[1].args[3] == "refresh"

    def test_gate_passes_when_gateway_map_empty(self):
        """Empty gateway_map → all() returns True → refresh step is called."""
        cfg = _wave_cfg()
        state = {"wave": "wave1", "workspaces": {}}
        refresh_called = []

        def dataset_side_effect(c, ws, s, phase="import", **kwargs):
            if phase == "refresh":
                refresh_called.append(ws)

        with patch("pipelines.run_wave.run_dataset_migration",
                   side_effect=dataset_side_effect), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        assert "ws-aaa" in refresh_called


# ---------------------------------------------------------------------------
# Workspace subset targeting
# ---------------------------------------------------------------------------

class TestRunWaveFnWorkspaceSubset:
    def test_only_configured_workspace_ids_processed(self):
        cfg = _wave_cfg(workspace_ids=["ws-111", "ws-222"])
        state = {"wave": "wave1", "workspaces": {}}
        processed = []

        def capture(c, ws, s, phase="import", **kwargs):
            processed.append(ws)

        with patch("pipelines.run_wave.run_dataset_migration", side_effect=capture), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        # phase="import" called for each ws; phase="refresh" also called → 4 total
        assert set(processed) == {"ws-111", "ws-222"}
        assert "ws-999" not in processed


# ---------------------------------------------------------------------------
# Checkpoint saved per workspace
# ---------------------------------------------------------------------------

class TestRunWaveFnCheckpointPerWorkspace:
    def test_save_state_called_once_per_workspace(self):
        cfg = _wave_cfg(workspace_ids=["ws-aaa", "ws-bbb", "ws-ccc"])
        state = {"wave": "wave1", "workspaces": {}}
        with patch("pipelines.run_wave.run_dataset_migration"), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state") as mock_save:
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        assert mock_save.call_count == 3


# ---------------------------------------------------------------------------
# State not created by run_wave_fn
# ---------------------------------------------------------------------------

class TestRunWaveFnStateNotCreatedByRunWave:
    def test_state_passed_in_is_used_not_replaced(self):
        cfg = _wave_cfg()
        state = {"wave": "wave1", "workspaces": {"ws-existing": {"status": "complete", "dataset_id_map": {}}}}
        captured_state = {}

        def capture_save(path, s):
            captured_state.update(s)

        with patch("pipelines.run_wave.run_dataset_migration"), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state", side_effect=capture_save):
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        # Pre-existing workspace should still be in state
        assert "ws-existing" in captured_state["workspaces"]


# ---------------------------------------------------------------------------
# Atomic workspace — failure marks failed, loop continues
# ---------------------------------------------------------------------------

class TestRunWaveFnAtomicWorkspace:
    def test_step_exception_marks_workspace_failed(self):
        cfg = _wave_cfg()
        state = {"wave": "wave1", "workspaces": {}}

        with patch("pipelines.run_wave.run_dataset_migration",
                   side_effect=RuntimeError("API down")), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)
        assert state["workspaces"]["ws-aaa"]["status"] == "failed"
        assert result is False

    def test_one_failure_does_not_abort_remaining_workspaces(self):
        cfg = _wave_cfg(workspace_ids=["ws-fail", "ws-ok"])
        state = {"wave": "wave1", "workspaces": {}}
        call_count = {"n": 0}

        def dataset_side_effect(c, ws, s, phase="import", **kwargs):
            call_count["n"] += 1
            if ws == "ws-fail" and phase == "import":
                raise RuntimeError("boom")

        with patch("pipelines.run_wave.run_dataset_migration",
                   side_effect=dataset_side_effect), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                           stop_on_failure=False, state=state)
        assert state["workspaces"]["ws-fail"]["status"] == "failed"
        assert state["workspaces"]["ws-ok"]["status"] == "complete"


# ---------------------------------------------------------------------------
# Resume skips complete workspaces
# ---------------------------------------------------------------------------

class TestRunWaveFnResumeSkipsComplete:
    def test_complete_workspace_is_skipped(self):
        cfg = _wave_cfg()
        state = {
            "wave": "wave1",
            "workspaces": {"ws-aaa": {"status": "complete", "dataset_id_map": {}}},
        }
        with patch("pipelines.run_wave.run_dataset_migration") as mock_ds, \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)
        # No steps should run for already-complete workspace
        mock_ds.assert_not_called()
        assert result is True


class TestRunWaveFnGatewayPendingReturnsSuccess:
    """run_wave_fn returns True when pending > 0 but failed == 0 (AC1: wave does not abort)."""

    def test_returns_true_when_only_gateway_pending(self, tmp_path):
        cfg = _wave_cfg()
        cfg["project"]["output_dir"] = str(tmp_path)
        # Pre-populate state with unmapped gateway_map so post-step-2 gate fires
        state = {
            "wave": "wave1",
            "workspaces": {
                "ws-aaa": {
                    "status": "in_progress",
                    "dataset_id_map": {},
                    "gateway_map": {
                        "conn-1": {
                            "status": "unmapped",
                            "source_gateway_name": "GW1",
                            "target_gateway_id": None,
                        }
                    },
                }
            },
        }
        with patch("pipelines.run_wave.run_dataset_migration"), \
             patch("pipelines.run_wave.run_gateway_remap"), \
             patch("pipelines.run_wave.run_connection_repoint"), \
             patch("pipelines.run_wave.run_report_migration"), \
             patch("pipelines.run_wave.run_dashboard_migration"), \
             patch("pipelines.run_wave.run_access_assignment"), \
             patch("pipelines.run_wave.save_state"):
            result = rw.run_wave_fn("wave1", cfg, skip_discovery=True,
                                    stop_on_failure=False, state=state)
        # gateway_pending is not a failure — return True
        assert result is True
        assert state["workspaces"]["ws-aaa"]["status"] == "gateway_pending"


# ---------------------------------------------------------------------------
# Handoff pack
# ---------------------------------------------------------------------------

class TestWriteHandoffPack:
    def test_zip_contains_matched_files(self, tmp_path):
        # Create files matching known patterns
        (tmp_path / "audit_log_wave1_20260513_120000.csv").write_text("a")
        (tmp_path / "inventory_20260513_110000.csv").write_text("b")
        (tmp_path / "inventory_20260513_110000.xlsx").write_text("c")
        (tmp_path / "uat_report_20260513_115900.csv").write_text("d")
        (tmp_path / "rls_remediation_wave1.csv").write_text("e")

        rw.write_handoff_pack(str(tmp_path), "wave1")

        zips = list(tmp_path.glob("handoff_pack_wave1_*.zip"))
        assert len(zips) == 1
        import zipfile
        with zipfile.ZipFile(zips[0]) as zf:
            names = set(zf.namelist())
        assert "audit_log_wave1_20260513_120000.csv" in names
        assert "inventory_20260513_110000.csv" in names
        assert "inventory_20260513_110000.xlsx" in names
        assert "uat_report_20260513_115900.csv" in names
        assert "rls_remediation_wave1.csv" in names

    def test_config_yaml_excluded(self, tmp_path):
        # config.yaml does not match any glob pattern — documents invariant
        (tmp_path / "config.yaml").write_text("secret: abc")
        (tmp_path / "audit_log_wave1_20260513_120000.csv").write_text("a")

        rw.write_handoff_pack(str(tmp_path), "wave1")

        zips = list(tmp_path.glob("handoff_pack_wave1_*.zip"))
        assert len(zips) == 1
        import zipfile
        with zipfile.ZipFile(zips[0]) as zf:
            assert "config.yaml" not in zf.namelist()

    def test_mappings_dir_excluded(self, tmp_path):
        # Files in mappings/ subdir don't match any pattern — documents invariant
        mappings_dir = tmp_path / "mappings"
        mappings_dir.mkdir()
        (mappings_dir / "gateway_mapping.csv").write_text("sensitive")
        (tmp_path / "audit_log_wave1_20260513_120000.csv").write_text("a")

        rw.write_handoff_pack(str(tmp_path), "wave1")

        zips = list(tmp_path.glob("handoff_pack_wave1_*.zip"))
        assert len(zips) == 1
        import zipfile
        with zipfile.ZipFile(zips[0]) as zf:
            assert "gateway_mapping.csv" not in zf.namelist()

    def test_no_matching_files_emits_warning_no_zip(self, tmp_path, caplog):
        import logging
        with caplog.at_level(logging.WARNING, logger="pipelines.run_wave"):
            rw.write_handoff_pack(str(tmp_path), "wave1")
        assert "handoff pack not created" in caplog.text
        assert not list(tmp_path.glob("handoff_pack_*.zip"))

    def test_file_count_in_log_message(self, tmp_path, caplog):
        import logging
        (tmp_path / "audit_log_wave1_20260513_120000.csv").write_text("a")
        (tmp_path / "inventory_20260513_110000.csv").write_text("b")
        (tmp_path / "inventory_20260513_110000.xlsx").write_text("c")

        with caplog.at_level(logging.INFO, logger="pipelines.run_wave"):
            rw.write_handoff_pack(str(tmp_path), "wave1")
        assert "3 files" in caplog.text
