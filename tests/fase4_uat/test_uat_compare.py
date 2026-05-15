"""
tests/fase4_uat/test_uat_compare.py — Unit tests for Stories 6.1 and 6.2.

Tests cover:
    - _fetch_row_count: returns count, returns 0 on exception
    - _fetch_last_refresh: returns endTime, returns UNKNOWN on empty/exception
    - _lookup_connection_env: returns UNKNOWN when no env column, returns value when present
    - run_uat: exact match pass, tolerance pass, tolerance fail,
               zero-tolerance exact-match required, missing-in-target,
               diagnostic fields (last_refresh_source/target, connection_env, rls_email_flag)
"""

from unittest.mock import patch, MagicMock
import csv as _csv_mod
import pytest

from fase4_uat.uat_compare import (
    _fetch_row_count,
    _fetch_last_refresh,
    _lookup_connection_env,
    run_uat,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(tolerance_pct=0):
    return {
        "source": {
            "base_url": "https://api.powerbi.com/v1.0/myorg",
            "tenant_id": "s-tid",
            "client_id": "s-cid",
            "client_secret": "s-sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
        },
        "target": {
            "base_url": "https://api.powerbi.com/v1.0/myorg",
            "tenant_id": "t-tid",
            "client_id": "t-cid",
            "client_secret": "t-sec",
            "scope": "https://analysis.windows.net/powerbi/api/.default",
        },
        "auth": {"method": "service_principal"},
        "api": {
            "retry_max": 1,
            "retry_backoff_seconds": 0,
            "rate_limit_pause_seconds": 0,
            "request_timeout_seconds": 5,
            "dry_run": True,
        },
        "uat": {"tolerance_pct": tolerance_pct},
    }


def _state(dataset_id_map):
    return {
        "wave": "wave1",
        "workspaces": {
            "ws-src": {
                "status": "complete",
                "dataset_id_map": dataset_id_map,
            }
        },
    }


def _datasets_api_get(src_count, tgt_count):
    """
    Return an api_get side_effect:
      - /datasets endpoint → list of datasets
      - /refreshes endpoint → list of refresh stubs (length = src or tgt count)
    """
    call_count = {"n": 0}

    def _api_get(url, **kwargs):
        if url.endswith("/datasets"):
            return {"value": [{"id": "ds-1", "name": "Sales DS"}]}
        if "/refreshes" in url:
            # First refreshes call = source, second = target
            call_count["n"] += 1
            n = src_count if call_count["n"] == 1 else tgt_count
            return {"value": [{}] * n}
        return {"value": []}

    return _api_get


# ---------------------------------------------------------------------------
# TestFetchRowCount
# ---------------------------------------------------------------------------

class TestFetchRowCount:
    def test_returns_refresh_count(self):
        with patch("fase4_uat.uat_compare.api_get",
                   return_value={"value": [{}, {}, {}]}):
            result = _fetch_row_count(
                "https://api.powerbi.com/v1.0/myorg",
                "ws-1", "ds-1", {}, {}
            )
        assert result == 3

    def test_returns_zero_on_api_exception(self):
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=Exception("network error")):
            result = _fetch_row_count(
                "https://api.powerbi.com/v1.0/myorg",
                "ws-1", "ds-1", {}, {}
            )
        assert result == 0


# ---------------------------------------------------------------------------
# TestRunUat
# ---------------------------------------------------------------------------

class TestRunUat:
    def test_exact_match_pass(self):
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=_datasets_api_get(src_count=5, tgt_count=5)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}):
            rows = run_uat(_cfg(tolerance_pct=0), "ws-src", _state({"ds-1": "tgt-ds-1"}),
                           target_workspace_id="ws-tgt")

        assert len(rows) == 1
        assert rows[0]["result"] == "PASS"
        assert rows[0]["source_value"] == 5
        assert rows[0]["target_value"] == 5

    def test_tolerance_pass(self):
        # src=10, tgt=9 → diff=1/10=10% → within 15% tolerance
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=_datasets_api_get(src_count=10, tgt_count=9)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}), \
             patch("fase4_uat.uat_compare._fetch_last_refresh", return_value="UNKNOWN"):
            rows = run_uat(_cfg(tolerance_pct=0.15), "ws-src", _state({"ds-1": "tgt-ds-1"}),
                           target_workspace_id="ws-tgt")

        assert rows[0]["result"] == "PASS (within tolerance)"
        assert rows[0]["tolerance_applied"] == 0.15

    def test_tolerance_fail_beyond_tolerance(self):
        # src=10, tgt=5 → diff=5/10=50% → beyond 15% tolerance
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=_datasets_api_get(src_count=10, tgt_count=5)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}), \
             patch("fase4_uat.uat_compare._fetch_last_refresh", return_value="UNKNOWN"):
            rows = run_uat(_cfg(tolerance_pct=0.15), "ws-src", _state({"ds-1": "tgt-ds-1"}),
                           target_workspace_id="ws-tgt")

        assert rows[0]["result"] == "FAIL"

    def test_zero_tolerance_requires_exact_match(self):
        # src=10, tgt=9 → any diff → FAIL when tolerance_pct=0
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=_datasets_api_get(src_count=10, tgt_count=9)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}), \
             patch("fase4_uat.uat_compare._fetch_last_refresh", return_value="UNKNOWN"):
            rows = run_uat(_cfg(tolerance_pct=0), "ws-src", _state({"ds-1": "tgt-ds-1"}),
                           target_workspace_id="ws-tgt")

        assert rows[0]["result"] == "FAIL"

    def test_missing_in_target(self):
        # ds-1 not in dataset_id_map → FAIL (MISSING_IN_TARGET)
        with patch("fase4_uat.uat_compare.api_get",
                   return_value={"value": [{"id": "ds-1", "name": "Sales DS"}]}), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}):
            rows = run_uat(_cfg(), "ws-src", _state({}),
                           target_workspace_id="ws-tgt")

        assert len(rows) == 1
        assert rows[0]["result"] == "FAIL (MISSING_IN_TARGET)"
        assert rows[0]["source_value"] is None
        assert rows[0]["target_value"] is None


# ---------------------------------------------------------------------------
# TestFetchLastRefresh
# ---------------------------------------------------------------------------

class TestFetchLastRefresh:
    def test_returns_end_time(self):
        with patch("fase4_uat.uat_compare.api_get",
                   return_value={"value": [{"endTime": "2026-05-13T10:00:00Z"}]}):
            result = _fetch_last_refresh(
                "https://api.powerbi.com/v1.0/myorg", "ws-1", "ds-1", {}, {}
            )
        assert result == "2026-05-13T10:00:00Z"

    def test_returns_unknown_on_empty_list(self):
        with patch("fase4_uat.uat_compare.api_get", return_value={"value": []}):
            result = _fetch_last_refresh(
                "https://api.powerbi.com/v1.0/myorg", "ws-1", "ds-1", {}, {}
            )
        assert result == "UNKNOWN"

    def test_returns_unknown_on_exception(self):
        with patch("fase4_uat.uat_compare.api_get", side_effect=Exception("timeout")):
            result = _fetch_last_refresh(
                "https://api.powerbi.com/v1.0/myorg", "ws-1", "ds-1", {}, {}
            )
        assert result == "UNKNOWN"


# ---------------------------------------------------------------------------
# TestLookupConnectionEnv
# ---------------------------------------------------------------------------

class TestLookupConnectionEnv:
    def test_returns_unknown_when_no_env_column(self, tmp_path):
        csv_path = tmp_path / "connection_mapping.csv"
        csv_path.write_text("dataset_id,datasource_type\nds-1,Sql\n", encoding="utf-8")

        result = _lookup_connection_env("ds-1", str(csv_path))
        assert result == "UNKNOWN"

    def test_returns_env_value_when_column_present(self, tmp_path):
        csv_path = tmp_path / "connection_mapping.csv"
        csv_path.write_text(
            "dataset_id,datasource_type,environment\nds-1,Sql,production\n",
            encoding="utf-8",
        )

        result = _lookup_connection_env("ds-1", str(csv_path))
        assert result == "production"


# ---------------------------------------------------------------------------
# TestRunUatDiagnostics
# ---------------------------------------------------------------------------

def _diag_api_get(src_count, tgt_count, src_ts="2026-05-01T08:00:00Z", tgt_ts="2026-05-02T08:00:00Z"):
    """
    api_get side_effect that handles datasets, row-count refreshes ($top=100),
    and last-refresh refreshes ($top=1) for both source and target.
    """
    call_seq = {"n": 0}

    def _api_get(url, **kwargs):
        params = kwargs.get("params", {})
        if url.endswith("/datasets"):
            return {"value": [{"id": "ds-1", "name": "Sales DS"}]}
        if "/refreshes" in url:
            top = params.get("$top", 100)
            if top == 1:
                # last-refresh calls — source first, then target
                call_seq["n"] += 1
                ts = src_ts if call_seq["n"] % 2 == 1 else tgt_ts
                return {"value": [{"endTime": ts}]}
            # row-count calls ($top=100) — alternate src/tgt
            call_seq["n"] += 1
            n = src_count if call_seq["n"] % 2 == 1 else tgt_count
            return {"value": [{}] * n}
        return {"value": []}

    return _api_get


class TestRunUatDiagnostics:
    """Diagnostic fields attached to every row (Story 6.2)."""

    def _run(self, rls_flags=None, ds_map=None):
        if ds_map is None:
            ds_map = {"ds-1": "tgt-ds-1"}
        with patch("fase4_uat.uat_compare.api_get", side_effect=_diag_api_get(5, 5)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}):
            return run_uat(
                _cfg(), "ws-src", _state(ds_map),
                target_workspace_id="ws-tgt",
                rls_flags=rls_flags,
            )

    def test_last_refresh_source_populated(self):
        rows = self._run()
        assert rows[0]["last_refresh_source"] != ""
        assert rows[0]["last_refresh_source"] is not None

    def test_last_refresh_target_populated(self):
        rows = self._run()
        assert rows[0]["last_refresh_target"] != ""
        assert rows[0]["last_refresh_target"] is not None

    def test_connection_env_unknown_when_no_column(self):
        # No mappings/connection_mapping.csv in test env → UNKNOWN
        rows = self._run()
        assert rows[0]["connection_env"] == "UNKNOWN"

    def test_rls_email_flag_yes_when_in_rls_flags(self):
        rows = self._run(rls_flags={"ds-1": True})
        assert rows[0]["rls_email_flag"] == "YES"

    def test_rls_email_flag_no_when_empty_dict(self):
        rows = self._run(rls_flags={})
        assert rows[0]["rls_email_flag"] == "NO"

    def test_rls_email_flag_unknown_when_none(self):
        rows = self._run(rls_flags=None)
        assert rows[0]["rls_email_flag"] == "UNKNOWN"

    def test_missing_in_target_last_refresh_target_unknown(self):
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=_diag_api_get(5, 5)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}):
            rows = run_uat(
                _cfg(), "ws-src", _state({}),
                target_workspace_id="ws-tgt",
                rls_flags={},
            )
        assert rows[0]["result"] == "FAIL (MISSING_IN_TARGET)"
        assert rows[0]["last_refresh_target"] == "UNKNOWN"


# ---------------------------------------------------------------------------
# TestFetchLastRefresh
# ---------------------------------------------------------------------------

class TestFetchLastRefresh:
    def test_returns_end_time(self):
        with patch("fase4_uat.uat_compare.api_get",
                   return_value={"value": [{"endTime": "2026-05-13T10:00:00Z"}]}):
            result = _fetch_last_refresh(
                "https://api.powerbi.com/v1.0/myorg", "ws-1", "ds-1", {}, {}
            )
        assert result == "2026-05-13T10:00:00Z"

    def test_returns_unknown_on_empty_list(self):
        with patch("fase4_uat.uat_compare.api_get", return_value={"value": []}):
            result = _fetch_last_refresh(
                "https://api.powerbi.com/v1.0/myorg", "ws-1", "ds-1", {}, {}
            )
        assert result == "UNKNOWN"

    def test_returns_unknown_on_exception(self):
        with patch("fase4_uat.uat_compare.api_get", side_effect=Exception("timeout")):
            result = _fetch_last_refresh(
                "https://api.powerbi.com/v1.0/myorg", "ws-1", "ds-1", {}, {}
            )
        assert result == "UNKNOWN"


# ---------------------------------------------------------------------------
# TestLookupConnectionEnv
# ---------------------------------------------------------------------------

class TestLookupConnectionEnv:
    def test_returns_unknown_when_no_env_column(self, tmp_path):
        csv_path = tmp_path / "connection_mapping.csv"
        csv_path.write_text("dataset_id,datasource_type\nds-1,Sql\n", encoding="utf-8")

        result = _lookup_connection_env("ds-1", str(csv_path))
        assert result == "UNKNOWN"

    def test_returns_env_value_when_column_present(self, tmp_path):
        csv_path = tmp_path / "connection_mapping.csv"
        csv_path.write_text(
            "dataset_id,datasource_type,environment\nds-1,Sql,production\n",
            encoding="utf-8",
        )

        result = _lookup_connection_env("ds-1", str(csv_path))
        assert result == "production"


# ---------------------------------------------------------------------------
# TestRunUatDiagnostics
# ---------------------------------------------------------------------------

def _diag_api_get(src_count, tgt_count, src_ts="2026-05-01T08:00:00Z", tgt_ts="2026-05-02T08:00:00Z"):
    """
    api_get side_effect that handles datasets, row-count refreshes ($top=100),
    and last-refresh refreshes ($top=1) for both source and target.
    """
    call_seq = {"n": 0}

    def _api_get(url, **kwargs):
        params = kwargs.get("params", {})
        if url.endswith("/datasets"):
            return {"value": [{"id": "ds-1", "name": "Sales DS"}]}
        if "/refreshes" in url:
            top = params.get("$top", 100)
            if top == 1:
                # last-refresh calls — source first, then target
                call_seq["n"] += 1
                ts = src_ts if call_seq["n"] % 2 == 1 else tgt_ts
                return {"value": [{"endTime": ts}]}
            # row-count calls ($top=100) — alternate src/tgt
            call_seq["n"] += 1
            n = src_count if call_seq["n"] % 2 == 1 else tgt_count
            return {"value": [{}] * n}
        return {"value": []}

    return _api_get


class TestRunUatDiagnostics:
    """Diagnostic fields attached to every row (Story 6.2)."""

    def _run(self, rls_flags=None, ds_map=None):
        if ds_map is None:
            ds_map = {"ds-1": "tgt-ds-1"}
        with patch("fase4_uat.uat_compare.api_get", side_effect=_diag_api_get(5, 5)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}):
            return run_uat(
                _cfg(), "ws-src", _state(ds_map),
                target_workspace_id="ws-tgt",
                rls_flags=rls_flags,
            )

    def test_last_refresh_source_populated(self):
        rows = self._run()
        assert rows[0]["last_refresh_source"] != ""
        assert rows[0]["last_refresh_source"] is not None

    def test_last_refresh_target_populated(self):
        rows = self._run()
        assert rows[0]["last_refresh_target"] != ""
        assert rows[0]["last_refresh_target"] is not None

    def test_connection_env_unknown_when_no_column(self):
        # No mappings/connection_mapping.csv in test env → UNKNOWN
        rows = self._run()
        assert rows[0]["connection_env"] == "UNKNOWN"

    def test_rls_email_flag_yes_when_in_rls_flags(self):
        rows = self._run(rls_flags={"ds-1": True})
        assert rows[0]["rls_email_flag"] == "YES"

    def test_rls_email_flag_no_when_empty_dict(self):
        rows = self._run(rls_flags={})
        assert rows[0]["rls_email_flag"] == "NO"

    def test_rls_email_flag_unknown_when_none(self):
        rows = self._run(rls_flags=None)
        assert rows[0]["rls_email_flag"] == "UNKNOWN"

    def test_missing_in_target_last_refresh_target_unknown(self):
        with patch("fase4_uat.uat_compare.api_get",
                   side_effect=_diag_api_get(5, 5)), \
             patch("fase4_uat.uat_compare.get_headers", return_value={}):
            rows = run_uat(
                _cfg(), "ws-src", _state({}),
                target_workspace_id="ws-tgt",
                rls_flags={},
            )
        assert rows[0]["result"] == "FAIL (MISSING_IN_TARGET)"
        assert rows[0]["last_refresh_target"] == "UNKNOWN"
