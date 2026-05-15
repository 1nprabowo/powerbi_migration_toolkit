"""
tests/fase1_discovery/test_inventory.py — Unit tests for fase1_discovery/inventory.py
"""
import csv
import os
import pytest
from unittest.mock import patch, MagicMock, call

from fase1_discovery.inventory import run_inventory


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _cfg(tmp_path):
    return {
        "source": {
            "tenant_id": "src-tid",
            "client_id": "src-cid",
            "client_secret": "src-sec",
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
        "project": {
            "name": "test",
            "log_dir": str(tmp_path),
            "output_dir": str(tmp_path),
        },
    }


def _make_workspace(ws_id="ws-1", name="WS One", ws_type="Workspace"):
    return {"id": ws_id, "name": name, "type": ws_type}


def _api_get_side_effect(responses: dict):
    """
    Returns a side_effect function that dispatches based on URL substring.
    responses: {url_substring: return_value}
    """
    def _side_effect(url, **kwargs):
        for pattern, value in responses.items():
            if pattern in url:
                if isinstance(value, Exception):
                    raise value
                return value
        return {"value": []}
    return _side_effect


# ---------------------------------------------------------------------------
# AC1: run_inventory(cfg) accepts dict — no config file on disk
# ---------------------------------------------------------------------------

class TestAcceptsConfigDict:
    def test_no_config_file_needed(self, tmp_path):
        """run_inventory(cfg) must not try to open config/config.yaml."""
        ws = _make_workspace()
        responses = {
            "/groups": {"value": [ws]},
            "/reports": {"value": []},
            "/datasets": {"value": []},
            "/datasources": {"value": []},
        }
        with patch("fase1_discovery.inventory.get_headers", return_value={"Authorization": "Bearer tok"}), \
             patch("fase1_discovery.inventory.api_get", side_effect=_api_get_side_effect(responses)):
            result = run_inventory(_cfg(tmp_path))
        assert result.endswith(".csv")


# ---------------------------------------------------------------------------
# AC2: Pagination — $top=100, loop until batch < 100
# ---------------------------------------------------------------------------

class TestPagination:
    def test_fetches_all_pages(self, tmp_path):
        """Two full pages (100 each) + one partial (1) = 201 workspaces total."""
        page1 = [_make_workspace(f"ws-{i}", f"WS {i}") for i in range(100)]
        page2 = [_make_workspace(f"ws-{i}", f"WS {i}") for i in range(100, 200)]
        page3 = [_make_workspace("ws-200", "WS 200")]

        call_count = {"n": 0}

        def paged_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                n = call_count["n"]
                call_count["n"] += 1
                if n == 0:
                    return {"value": page1}
                elif n == 1:
                    return {"value": page2}
                else:
                    return {"value": page3}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=paged_api_get):
            run_inventory(_cfg(tmp_path))

        assert call_count["n"] == 3  # 3 workspace-list API calls

    def test_all_201_workspaces_in_csv(self, tmp_path):
        page1 = [_make_workspace(f"ws-p1-{i}", f"WS {i}") for i in range(100)]
        page2 = [_make_workspace(f"ws-p2-{i}", f"WS {i}") for i in range(100)]
        page3 = [_make_workspace("ws-last", "WS Last")]

        call_count = {"n": 0}

        def paged_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                n = call_count["n"]
                call_count["n"] += 1
                pages = [page1, page2, page3]
                return {"value": pages[n] if n < 3 else []}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=paged_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 201


# ---------------------------------------------------------------------------
# AC4: My Workspace detection
# ---------------------------------------------------------------------------

class TestMyWorkspaceDetection:
    def test_personal_workspace_flagged_in_csv(self, tmp_path):
        ws_personal = _make_workspace("ws-personal", "My Workspace", "PersonalGroup")
        ws_normal = _make_workspace("ws-normal", "Normal WS", "Workspace")

        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws_personal, ws_normal]}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            rows = {r["workspace_id"]: r for r in csv.DictReader(f)}

        assert rows["ws-personal"]["is_personal_workspace"] == "True"
        assert rows["ws-personal"]["status"] == "EXCLUDED"

    def test_personal_workspace_not_in_migratable_list(self, tmp_path):
        """Personal workspace must be EXCLUDED — no reports/datasets fetched for it."""
        ws_personal = _make_workspace("ws-personal", "My WS", "PersonalGroup")

        api_get_calls = []

        def tracking_api_get(url, **kwargs):
            api_get_calls.append(url)
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws_personal]}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=tracking_api_get):
            run_inventory(_cfg(tmp_path))

        # No per-workspace reports/datasets/datasources calls for personal workspace
        per_ws_calls = [u for u in api_get_calls if "ws-personal" in u]
        assert per_ws_calls == [], f"Expected no per-workspace calls, got: {per_ws_calls}"

    def test_normal_workspace_is_ok_status(self, tmp_path):
        ws_normal = _make_workspace("ws-1", "Normal WS", "Workspace")

        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws_normal]}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["status"] == "OK"
        assert rows[0]["is_personal_workspace"] == "False"


# ---------------------------------------------------------------------------
# AC7/8: 403 skip behaviour
# ---------------------------------------------------------------------------

class TestFetchFailedSkip:
    def test_403_workspace_marked_fetch_failed(self, tmp_path):
        ws_good = _make_workspace("ws-good", "Good WS")
        ws_bad = _make_workspace("ws-bad", "Bad WS")

        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws_good, ws_bad]}
            if "ws-bad" in url:
                from requests import HTTPError
                resp = MagicMock()
                resp.status_code = 403
                raise HTTPError("403 Forbidden", response=resp)
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            rows = {r["workspace_id"]: r for r in csv.DictReader(f)}

        assert rows["ws-bad"]["status"] == "FETCH_FAILED"
        assert rows["ws-good"]["status"] == "OK"

    def test_run_continues_after_403(self, tmp_path):
        """Inventory must not abort when one workspace fails."""
        ws1 = _make_workspace("ws-1", "WS 1")
        ws2 = _make_workspace("ws-fail", "WS Fail")
        ws3 = _make_workspace("ws-3", "WS 3")

        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws1, ws2, ws3]}
            if "ws-fail" in url:
                raise Exception("timeout")
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 3
        statuses = {r["workspace_id"]: r["status"] for r in rows}
        assert statuses["ws-1"] == "OK"
        assert statuses["ws-fail"] == "FETCH_FAILED"
        assert statuses["ws-3"] == "OK"


# ---------------------------------------------------------------------------
# AC5: CSV output schema
# ---------------------------------------------------------------------------

class TestCsvOutput:
    EXPECTED_COLUMNS = {
        "workspace_id", "workspace_name", "type",
        "is_personal_workspace", "status",
        "report_count", "dataset_count", "connection_count",
    }

    def test_csv_has_correct_columns(self, tmp_path):
        ws = _make_workspace()

        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws]}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            reader = csv.DictReader(f)
            cols = set(reader.fieldnames)
        assert self.EXPECTED_COLUMNS == cols

    def test_csv_path_contains_timestamp(self, tmp_path):
        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": []}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        assert "inventory_" in os.path.basename(out_path)
        assert out_path.endswith(".csv")

    def test_counts_are_correct(self, tmp_path):
        ws = _make_workspace("ws-1", "WS 1")

        def fake_api_get(url, **kwargs):
            if "/groups" in url and "/datasets" not in url and "/reports" not in url:
                return {"value": [ws]}
            if "/reports" in url:
                return {"value": [{"id": "r1"}, {"id": "r2"}]}
            if "/datasets" in url and "/datasources" not in url:
                return {"value": [{"id": "ds1"}]}
            if "/datasources" in url:
                return {"value": [{"id": "conn1"}, {"id": "conn2"}, {"id": "conn3"}]}
            return {"value": []}

        with patch("fase1_discovery.inventory.get_headers", return_value={}), \
             patch("fase1_discovery.inventory.api_get", side_effect=fake_api_get):
            out_path = run_inventory(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["report_count"] == "2"
        assert rows[0]["dataset_count"] == "1"
        assert rows[0]["connection_count"] == "3"
