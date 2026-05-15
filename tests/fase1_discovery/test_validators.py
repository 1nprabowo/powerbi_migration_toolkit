"""
tests/fase1_discovery/test_validators.py
Unit tests for Story 2.3: ValidationResult, VALIDATORS registry,
run_preflight, print_preflight_report.
"""
import pytest
from unittest.mock import patch, MagicMock

from fase1_discovery.validators import (
    VALIDATORS,
    ValidationResult,
    run_preflight,
    print_preflight_report,
)
from fase1_discovery.validators.check_rls import check_rls_roles


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg():
    return {
        "source": {
            "tenant_id": "src-tid",
            "client_id": "src-cid",
            "client_secret": "src-sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
            "base_url": "https://api.powerbi.com/v1.0/myorg",
        },
        "target": {
            "tenant_id": "tgt-tid",
            "client_id": "tgt-cid",
            "client_secret": "tgt-sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
            "base_url": "https://api.powerbi.com/v1.0/myorg",
        },
        "auth": {"method": "service_principal"},
        "api": {
            "retry_max": 1,
            "retry_backoff_seconds": 0,
            "rate_limit_pause_seconds": 0,
            "request_timeout_seconds": 5,
            "dry_run": True,
            "skip_discovery": False,
        },
        "project": {"name": "test", "log_dir": "/tmp", "output_dir": "/tmp"},
        "waves": {"wave1": {"workspace_ids": ["ws-1"]}},
        "uat": {"tolerance_pct": 0.01},
    }


def _passing(name="v_pass"):
    return ValidationResult(name=name, passed=True, message="OK", severity="warning")


def _error(name="v_err"):
    return ValidationResult(name=name, passed=False, message="FAIL", severity="error")


def _warning_fail(name="v_warn"):
    return ValidationResult(name=name, passed=False, message="WARN", severity="warning")


# ---------------------------------------------------------------------------
# TestValidationResult
# ---------------------------------------------------------------------------

class TestValidationResult:
    def test_instantiation(self):
        r = ValidationResult(name="x", passed=True, message="ok", severity="warning")
        assert r.name == "x"
        assert r.passed is True
        assert r.message == "ok"
        assert r.severity == "warning"

    def test_fields_accessible_by_name(self):
        r = ValidationResult(name="y", passed=False, message="nope", severity="error")
        assert r.name == "y"
        assert r.passed is False
        assert r.severity == "error"

    def test_error_severity(self):
        r = ValidationResult(name="e", passed=False, message="err", severity="error")
        assert r.severity == "error"

    def test_warning_severity(self):
        r = ValidationResult(name="w", passed=True, message="warn", severity="warning")
        assert r.severity == "warning"


# ---------------------------------------------------------------------------
# TestValidatorsList
# ---------------------------------------------------------------------------

EXPECTED_NAMES = [
    "check_wave_config",
    "check_source_connectivity",
    "check_target_connectivity",
    "check_gateway_mapping",
    "check_license_capacity",
    "check_my_workspace_exclusion",
    "check_rls_roles",
]


class TestValidatorsList:
    def test_exactly_seven_validators(self):
        assert len(VALIDATORS) == 7

    def test_all_are_callable(self):
        for v in VALIDATORS:
            assert callable(v)

    def test_names_in_order(self):
        for i, expected in enumerate(EXPECTED_NAMES):
            assert VALIDATORS[i].__name__ == expected, (
                f"Position {i}: expected {expected!r}, got {VALIDATORS[i].__name__!r}"
            )


# ---------------------------------------------------------------------------
# TestRunPreflightAllPass
# ---------------------------------------------------------------------------

class TestRunPreflightAllPass:
    """Tests run_preflight orchestration — validators mocked so no real HTTP calls."""

    @staticmethod
    def _seven_passing():
        return [lambda cfg, i=i: _passing(f"v{i}") for i in range(7)]

    def test_returns_seven_results(self):
        with patch("fase1_discovery.validators.VALIDATORS", self._seven_passing()):
            results = run_preflight(_cfg())
        assert len(results) == 7

    def test_all_results_are_validation_result(self):
        with patch("fase1_discovery.validators.VALIDATORS", self._seven_passing()):
            results = run_preflight(_cfg())
        for r in results:
            assert isinstance(r, ValidationResult)

    def test_all_stub_validators_pass(self):
        with patch("fase1_discovery.validators.VALIDATORS", self._seven_passing()):
            results = run_preflight(_cfg())
        for r in results:
            assert r.passed is True, f"{r.name} returned passed=False"

    def test_all_stub_validators_warning_severity(self):
        with patch("fase1_discovery.validators.VALIDATORS", self._seven_passing()):
            results = run_preflight(_cfg())
        for r in results:
            assert r.severity == "warning", f"{r.name} had severity={r.severity!r}"


# ---------------------------------------------------------------------------
# TestRunPreflightFailFastOnError
# ---------------------------------------------------------------------------

class TestRunPreflightFailFastOnError:
    def test_stops_after_first_error_with_fail_fast(self):
        err_result = _error("check_wave_config")
        pass_result = _passing("check_source_connectivity")
        second_called = []

        def v1(cfg):
            return err_result

        def v2(cfg):
            second_called.append(True)
            return pass_result

        with patch("fase1_discovery.validators.VALIDATORS", [v1, v2]):
            results = run_preflight(_cfg(), fail_fast=True)

        assert len(results) == 1
        assert results[0] is err_result
        assert second_called == [], "Second validator should not have been called"

    def test_fail_fast_result_is_the_error(self):
        err_result = _error()

        def v1(cfg):
            return err_result

        def v2(cfg):
            return _passing()

        with patch("fase1_discovery.validators.VALIDATORS", [v1, v2]):
            results = run_preflight(_cfg(), fail_fast=True)

        assert results[0].passed is False
        assert results[0].severity == "error"


# ---------------------------------------------------------------------------
# TestRunPreflightWarningNeverStops
# ---------------------------------------------------------------------------

class TestRunPreflightWarningNeverStops:
    def test_warning_failure_does_not_stop_with_fail_fast(self):
        warn_result = _warning_fail("check_wave_config")
        pass_result = _passing("check_source_connectivity")
        second_called = []

        def v1(cfg):
            return warn_result

        def v2(cfg):
            second_called.append(True)
            return pass_result

        with patch("fase1_discovery.validators.VALIDATORS", [v1, v2]):
            results = run_preflight(_cfg(), fail_fast=True)

        assert len(results) == 2
        assert second_called == [True], "Second validator must be called despite warning failure"

    def test_warning_failure_both_results_returned(self):
        def v1(cfg):
            return _warning_fail("v1")

        def v2(cfg):
            return _passing("v2")

        with patch("fase1_discovery.validators.VALIDATORS", [v1, v2]):
            results = run_preflight(_cfg(), fail_fast=True)

        assert results[0].severity == "warning"
        assert results[1].passed is True


# ---------------------------------------------------------------------------
# TestRunPreflightFailFastFalse
# ---------------------------------------------------------------------------

class TestRunPreflightFailFastFalse:
    def test_all_validators_run_with_errors_when_fail_fast_false(self):
        calls = []

        def make_v(name):
            def v(cfg):
                calls.append(name)
                return _error(name)
            v.__name__ = name
            return v

        validators = [make_v(f"v{i}") for i in range(3)]
        with patch("fase1_discovery.validators.VALIDATORS", validators):
            results = run_preflight(_cfg(), fail_fast=False)

        assert len(results) == 3
        assert calls == ["v0", "v1", "v2"]

    def test_default_fail_fast_is_false(self):
        """run_preflight with no fail_fast arg runs all validators even with errors."""
        calls = []

        def make_v(name):
            def v(cfg):
                calls.append(name)
                return _error(name)
            v.__name__ = name
            return v

        validators = [make_v(f"v{i}") for i in range(2)]
        with patch("fase1_discovery.validators.VALIDATORS", validators):
            results = run_preflight(_cfg())  # no fail_fast arg

        assert len(results) == 2


# ---------------------------------------------------------------------------
# TestCheckRlsRoles
# ---------------------------------------------------------------------------

def _no_datasets(*args, **kwargs):
    """api_get mock that returns no datasets — clean scan, no HTTP calls."""
    return {"value": []}


class TestCheckRlsRoles:
    def test_returns_validation_result(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert isinstance(r, ValidationResult)

    def test_name_is_check_rls_roles(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.name == "check_rls_roles"

    def test_passed_is_true(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.passed is True

    def test_severity_is_warning(self):
        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_no_datasets), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.severity == "warning"

    def test_returns_error_when_email_found(self):
        """Rewrite of test_message_is_exact_deferred_text."""
        def _email_role(url, **kwargs):
            if "/roles" in url:
                return {"value": [{"name": "Managers", "tablePermissions": [
                    {"filterExpression": "[Email] = \"user@example.com\"", "name": "Sales"}
                ]}]}
            return {"value": [{"id": "ds-1", "name": "Sales DS"}]}

        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_email_role), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "Sales DS" in r.message
        assert "Managers" in r.message

    def test_returns_pass_when_no_email_found(self):
        """Rewrite of test_always_passes_regardless_of_cfg."""
        def _clean_role(url, **kwargs):
            if "/roles" in url:
                return {"value": [{"name": "Managers", "tablePermissions": [
                    {"filterExpression": "[Region] = \"APAC\"", "name": "Sales"}
                ]}]}
            return {"value": [{"id": "ds-1", "name": "Sales DS"}]}

        with patch("fase1_discovery.validators.check_rls.api_get", side_effect=_clean_role), \
             patch("fase1_discovery.validators.check_rls.get_headers", return_value={}):
            r = check_rls_roles(_cfg())
        assert r.passed is True


# ---------------------------------------------------------------------------
# TestPrintPreflightReport
# ---------------------------------------------------------------------------

class TestPrintPreflightReport:
    def test_passed_uses_checkmark(self, capsys):
        results = [ValidationResult("chk", True, "all good", "warning")]
        print_preflight_report(results)
        out = capsys.readouterr().out
        assert "✅ chk: all good" in out

    def test_failed_uses_cross(self, capsys):
        results = [ValidationResult("chk", False, "bad thing", "error")]
        print_preflight_report(results)
        out = capsys.readouterr().out
        assert "❌ chk: bad thing" in out

    def test_error_summary_line_present(self, capsys):
        results = [
            ValidationResult("c1", False, "err1", "error"),
            ValidationResult("c2", False, "err2", "error"),
        ]
        print_preflight_report(results)
        out = capsys.readouterr().out
        assert "2 check(s) failed. Migration blocked." in out

    def test_no_summary_when_all_pass(self, capsys):
        results = [ValidationResult("c1", True, "ok", "warning")]
        print_preflight_report(results)
        out = capsys.readouterr().out
        assert "Migration blocked" not in out

    def test_no_summary_on_warning_only_failure(self, capsys):
        results = [ValidationResult("c1", False, "warn", "warning")]
        print_preflight_report(results)
        out = capsys.readouterr().out
        assert "Migration blocked" not in out

    def test_one_error_summary_is_singular(self, capsys):
        results = [ValidationResult("c1", False, "err", "error")]
        print_preflight_report(results)
        out = capsys.readouterr().out
        assert "1 check(s) failed. Migration blocked." in out

    def test_returns_none(self, capsys):
        results = [ValidationResult("c1", False, "err", "error")]
        retval = print_preflight_report(results)
        assert retval is None

    def test_does_not_call_sys_exit(self, capsys):
        """print_preflight_report must never call sys.exit()."""
        import sys
        results = [ValidationResult("c1", False, "err", "error")]
        with patch.object(sys, "exit") as mock_exit:
            print_preflight_report(results)
            mock_exit.assert_not_called()

    def test_mixed_results_order_preserved(self, capsys):
        results = [
            ValidationResult("a", True, "ok", "warning"),
            ValidationResult("b", False, "bad", "error"),
        ]
        print_preflight_report(results)
        out = capsys.readouterr().out
        lines = out.strip().splitlines()
        assert "✅ a: ok" in lines[0]
        assert "❌ b: bad" in lines[1]


# ---------------------------------------------------------------------------
# TestValidateOnlyExitCode
# ---------------------------------------------------------------------------

def _run_wave_cfg():
    """Minimal valid cfg dict that satisfies validate_config — same shape as test_run_wave.py."""
    return {
        "project": {"name": "test", "log_dir": "logs/", "output_dir": "output/"},
        "source": {"tenant_id": "src-tid", "client_id": "src-cid", "client_secret": "src-sec"},
        "target": {"tenant_id": "tgt-tid", "client_id": "tgt-cid", "client_secret": "tgt-sec"},
        "auth": {"method": "service_principal"},
        "api": {
            "dry_run": True, "skip_discovery": False,
            "retry_max": 1, "retry_backoff_seconds": 0,
            "rate_limit_pause_seconds": 0, "request_timeout_seconds": 5,
        },
        "uat": {"tolerance_pct": 0.01},
        "waves": {"wave1": {"label": "Low-risk", "workspace_ids": ["ws-1"]}},
    }


class TestValidateOnlyExitCode:
    def test_exit_0_when_all_stubs_pass(self, capsys):
        """--validate-only returns 0 when all validators pass."""
        all_pass = [ValidationResult(f"v{i}", True, "ok", "warning") for i in range(7)]
        from pipelines.run_wave import main
        with patch("pipelines.run_wave.load_yaml", return_value=_run_wave_cfg()), \
             patch("pipelines.run_wave.run_preflight", return_value=all_pass), \
             patch("pipelines.run_wave.generate_rls_remediation_csv", return_value=(None, {})):
            result = main(["--validate-only", "--wave", "wave1"])
        assert result == 0

    def test_exit_1_when_error_check_fails(self, capsys):
        """--validate-only returns 1 when any error-severity check fails."""
        failing = ValidationResult("check_wave_config", False, "No workspaces", "error")

        from pipelines.run_wave import main
        with patch("pipelines.run_wave.load_yaml", return_value=_run_wave_cfg()), \
             patch("pipelines.run_wave.run_preflight", return_value=[failing]), \
             patch("pipelines.run_wave.generate_rls_remediation_csv", return_value=(None, {})):
            result = main(["--validate-only", "--wave", "wave1"])
        assert result == 1


# ===========================================================================
# Story 2.4 — Real validator implementations
# ===========================================================================

from fase1_discovery.validators.check_wave_config import check_wave_config
from fase1_discovery.validators.check_source import check_source_connectivity
from fase1_discovery.validators.check_target import check_target_connectivity
from fase1_discovery.validators.check_gateway import check_gateway_mapping
from fase1_discovery.validators.check_license import check_license_capacity
from fase1_discovery.validators.check_my_workspace import check_my_workspace_exclusion


def _cfg_with_wave(wave="wave1"):
    """_cfg() extended with api.wave so check_wave_config passes."""
    c = _cfg()
    c["api"]["wave"] = wave
    return c


# ---------------------------------------------------------------------------
# TestCheckWaveConfig
# ---------------------------------------------------------------------------

class TestCheckWaveConfig:
    def test_pass_when_wave_and_ids_present(self):
        r = check_wave_config(_cfg_with_wave("wave1"))
        assert r.passed is True
        assert r.name == "check_wave_config"

    def test_fail_when_no_wave_in_api(self):
        r = check_wave_config(_cfg())  # no api.wave set
        assert r.passed is False
        assert r.severity == "error"
        assert "Pass --wave" in r.message

    def test_fail_when_wave_not_in_waves_section(self):
        c = _cfg_with_wave("wave99")
        r = check_wave_config(c)
        assert r.passed is False
        assert r.severity == "error"
        assert "wave99" in r.message

    def test_fail_when_workspace_ids_empty(self):
        c = _cfg_with_wave("wave1")
        c["waves"]["wave1"]["workspace_ids"] = []
        r = check_wave_config(c)
        assert r.passed is False
        assert r.severity == "error"
        assert "workspace_ids for wave 'wave1'" in r.message

    def test_fail_when_workspace_ids_missing(self):
        c = _cfg_with_wave("wave1")
        del c["waves"]["wave1"]["workspace_ids"]
        r = check_wave_config(c)
        assert r.passed is False
        assert r.severity == "error"

    def test_pass_message(self):
        r = check_wave_config(_cfg_with_wave("wave1"))
        assert r.message == "Wave config OK"


# ---------------------------------------------------------------------------
# TestCheckSourceConnectivity
# ---------------------------------------------------------------------------

class TestCheckSourceConnectivity:
    def test_pass_on_200(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("requests.get", return_value=mock_resp), \
             patch("fase1_discovery.validators.check_source.get_headers", return_value={}):
            r = check_source_connectivity(_cfg())
        assert r.passed is True
        assert r.name == "check_source_connectivity"

    def test_fail_on_401(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        with patch("requests.get", return_value=mock_resp), \
             patch("fase1_discovery.validators.check_source.get_headers", return_value={}):
            r = check_source_connectivity(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "401" in r.message

    def test_fail_on_timeout(self):
        import requests as req
        with patch("requests.get", side_effect=req.exceptions.Timeout()), \
             patch("fase1_discovery.validators.check_source.get_headers", return_value={}):
            r = check_source_connectivity(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "timeout" in r.message

    def test_fail_on_connection_error(self):
        import requests as req
        with patch("requests.get", side_effect=req.exceptions.ConnectionError()), \
             patch("fase1_discovery.validators.check_source.get_headers", return_value={}):
            r = check_source_connectivity(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "connection error" in r.message

    def test_message_includes_tenant_hint(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 403
        with patch("requests.get", return_value=mock_resp), \
             patch("fase1_discovery.validators.check_source.get_headers", return_value={}):
            r = check_source_connectivity(_cfg())
        assert "source.tenant_id" in r.message


# ---------------------------------------------------------------------------
# TestCheckTargetConnectivity
# ---------------------------------------------------------------------------

class TestCheckTargetConnectivity:
    def test_pass_on_200(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("requests.get", return_value=mock_resp), \
             patch("fase1_discovery.validators.check_target.get_headers", return_value={}):
            r = check_target_connectivity(_cfg())
        assert r.passed is True
        assert r.name == "check_target_connectivity"

    def test_fail_on_401(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        with patch("requests.get", return_value=mock_resp), \
             patch("fase1_discovery.validators.check_target.get_headers", return_value={}):
            r = check_target_connectivity(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "401" in r.message

    def test_fail_on_timeout(self):
        import requests as req
        with patch("requests.get", side_effect=req.exceptions.Timeout()), \
             patch("fase1_discovery.validators.check_target.get_headers", return_value={}):
            r = check_target_connectivity(_cfg())
        assert r.passed is False
        assert "timeout" in r.message

    def test_fail_on_connection_error(self):
        import requests as req
        with patch("requests.get", side_effect=req.exceptions.ConnectionError()), \
             patch("fase1_discovery.validators.check_target.get_headers", return_value={}):
            r = check_target_connectivity(_cfg())
        assert r.passed is False
        assert r.severity == "error"
        assert "connection error" in r.message

    def test_message_includes_target_hint(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        with patch("requests.get", return_value=mock_resp), \
             patch("fase1_discovery.validators.check_target.get_headers", return_value={}):
            r = check_target_connectivity(_cfg())
        assert "target.tenant_id" in r.message


# ---------------------------------------------------------------------------
# TestCheckGatewayMapping
# ---------------------------------------------------------------------------

class TestCheckGatewayMapping:
    def _cfg_with_mappings(self, tmp_path):
        c = _cfg()
        c["project"]["mappings_dir"] = str(tmp_path)
        return c

    def test_fail_when_gateway_mapping_absent(self, tmp_path):
        # tmp_path is empty — no gateway_mapping.csv
        r = check_gateway_mapping(self._cfg_with_mappings(tmp_path))
        assert r.passed is False
        assert r.severity == "error"
        assert "not found" in r.message

    def test_fail_on_fill_in_gateway_mapping(self, tmp_path):
        gw = tmp_path / "gateway_mapping.csv"
        gw.write_text("source_gateway_id,target_gateway_id\nFILL_SRC,tgt-gw-1\n")
        r = check_gateway_mapping(self._cfg_with_mappings(tmp_path))
        assert r.passed is False
        assert r.severity == "error"
        assert "FILL_SRC" in r.message
        assert "gateway_mapping.csv" in r.message

    def test_fail_on_fill_in_optional_csv(self, tmp_path):
        gw = tmp_path / "gateway_mapping.csv"
        gw.write_text("source_gateway_id,target_gateway_id\nreal-src,real-tgt\n")
        ws = tmp_path / "workspace_mapping.csv"
        ws.write_text("source_ws_id,target_ws_id\nFILL_WS,tgt-ws\n")
        r = check_gateway_mapping(self._cfg_with_mappings(tmp_path))
        assert r.passed is False
        assert "FILL_WS" in r.message

    def test_pass_when_no_sentinels(self, tmp_path):
        gw = tmp_path / "gateway_mapping.csv"
        gw.write_text("source_gateway_id,target_gateway_id\nreal-src,real-tgt\n")
        r = check_gateway_mapping(self._cfg_with_mappings(tmp_path))
        assert r.passed is True

    def test_pass_when_optional_csv_absent(self, tmp_path):
        gw = tmp_path / "gateway_mapping.csv"
        gw.write_text("source_gateway_id,target_gateway_id\nreal-src,real-tgt\n")
        # workspace_mapping.csv not created — should be silently skipped
        r = check_gateway_mapping(self._cfg_with_mappings(tmp_path))
        assert r.passed is True


# ---------------------------------------------------------------------------
# TestCheckLicenseCapacity
# ---------------------------------------------------------------------------

class TestCheckLicenseCapacity:
    def _cfg_with_mappings(self, tmp_path):
        c = _cfg()
        c["project"]["mappings_dir"] = str(tmp_path)
        return c

    def test_pass_when_file_missing(self, tmp_path):
        # tmp_path has no user_access_matrix.csv
        r = check_license_capacity(self._cfg_with_mappings(tmp_path))
        assert r.passed is True
        assert "skipped" in r.message.lower()

    def test_pass_when_fill_only_rows(self, tmp_path):
        matrix = tmp_path / "user_access_matrix.csv"
        matrix.write_text(
            "target_workspace_id,group_object_id,group_display_name,role\n"
            "FILL_WS,FILL_GROUP,SG-Admin,Admin\n"
        )
        r = check_license_capacity(self._cfg_with_mappings(tmp_path))
        assert r.passed is True
        assert "skipped" in r.message.lower()

    def test_pass_when_non_sentinel_rows_present(self, tmp_path):
        matrix = tmp_path / "user_access_matrix.csv"
        matrix.write_text(
            "target_workspace_id,group_object_id,group_display_name,role\n"
            "ws-real,grp-real,SG-Admin,Admin\n"
        )
        r = check_license_capacity(self._cfg_with_mappings(tmp_path))
        assert r.passed is True


# ---------------------------------------------------------------------------
# TestCheckMyWorkspaceExclusion
# ---------------------------------------------------------------------------

class TestCheckMyWorkspaceExclusion:
    def _inventory_csv(self, tmp_path, rows):
        """Write an inventory_*.csv to tmp_path and return the path."""
        p = tmp_path / "inventory_20260101_000000.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            import csv as _csv
            fieldnames = ["workspace_id", "workspace_name", "type",
                          "is_personal_workspace", "status",
                          "report_count", "dataset_count", "connection_count"]
            w = _csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            for row in rows:
                w.writerow(row)
        return p

    def _row(self, ws_id, personal=False):
        return {
            "workspace_id": ws_id,
            "workspace_name": f"WS-{ws_id}",
            "type": "PersonalGroup" if personal else "Workspace",
            "is_personal_workspace": str(personal),
            "status": "Active",
            "report_count": "0",
            "dataset_count": "0",
            "connection_count": "0",
        }

    def test_pass_warning_when_no_inventory(self, tmp_path):
        c = _cfg()
        c["project"]["output_dir"] = str(tmp_path)
        r = check_my_workspace_exclusion(c)
        assert r.passed is True
        assert r.severity == "warning"
        assert "No inventory found" in r.message

    def test_pass_when_no_personal_workspaces(self, tmp_path):
        self._inventory_csv(tmp_path, [self._row("ws-1"), self._row("ws-2")])
        c = _cfg()
        c["project"]["output_dir"] = str(tmp_path)
        r = check_my_workspace_exclusion(c)
        assert r.passed is True
        assert "No My Workspace" in r.message

    def test_pass_warning_with_personal_workspaces(self, tmp_path):
        self._inventory_csv(tmp_path, [
            self._row("ws-1"),
            self._row("personal-1", personal=True),
            self._row("personal-2", personal=True),
        ])
        c = _cfg()
        c["project"]["output_dir"] = str(tmp_path)
        r = check_my_workspace_exclusion(c)
        assert r.passed is True
        assert r.severity == "warning"
        assert "2" in r.message

    def test_checklist_csv_written(self, tmp_path):
        self._inventory_csv(tmp_path, [
            self._row("personal-1", personal=True),
        ])
        c = _cfg()
        c["project"]["output_dir"] = str(tmp_path)
        check_my_workspace_exclusion(c)
        checklists = list(tmp_path.glob("my_workspace_checklist_*.csv"))
        assert len(checklists) == 1

    def test_checklist_contains_personal_rows(self, tmp_path):
        self._inventory_csv(tmp_path, [
            self._row("ws-reg"),
            self._row("ws-personal", personal=True),
        ])
        c = _cfg()
        c["project"]["output_dir"] = str(tmp_path)
        check_my_workspace_exclusion(c)
        import csv as _csv
        checklists = list(tmp_path.glob("my_workspace_checklist_*.csv"))
        with open(checklists[0], newline="") as f:
            rows = list(_csv.DictReader(f))
        assert len(rows) == 1
        assert rows[0]["workspace_id"] == "ws-personal"

