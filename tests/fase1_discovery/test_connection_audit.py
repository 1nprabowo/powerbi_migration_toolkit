"""
tests/fase1_discovery/test_connection_audit.py — Unit tests for Story 2.2
"""
import csv
import os
import pytest
from unittest.mock import patch

from src.exceptions import ConfigError


# ---------------------------------------------------------------------------
# Fixtures & helpers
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
            "mappings_dir": str(tmp_path),
        },
    }


_INV_COLS = [
    "workspace_id", "workspace_name", "type", "is_personal_workspace",
    "status", "report_count", "dataset_count", "connection_count",
]

_AUDIT_COLS = [
    "workspace_id", "workspace_name", "dataset_id", "dataset_name",
    "datasource_id", "gateway_id", "gateway_name", "connection_string",
    "datasource_type", "gateway_status",
]


def _write_inventory(tmp_path, rows):
    path = tmp_path / "inventory_20260512_000000.csv"
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_INV_COLS)
        writer.writeheader()
        for row in rows:
            full = {c: row.get(c, "") for c in _INV_COLS}
            writer.writerow(full)
    return str(path)


def _write_gateway_mapping(tmp_path, rows):
    mappings_dir = tmp_path / "mappings"
    mappings_dir.mkdir(exist_ok=True)
    path = mappings_dir / "gateway_mapping.csv"
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["source_gateway_id", "source_gateway_name",
                           "target_gateway_id", "target_gateway_name"])
        writer.writeheader()
        writer.writerows(rows)
    return str(mappings_dir)


def _ds_api(datasets, datasources_by_ds_id):
    """Build an api_get side_effect for dataset + datasource calls."""
    def _side_effect(url, **kwargs):
        if "/datasets" in url and "/datasources" not in url:
            return {"value": datasets}
        for ds_id, srcs in datasources_by_ds_id.items():
            if f"/datasets/{ds_id}/datasources" in url:
                return {"value": srcs}
        return {"value": []}
    return _side_effect


# ---------------------------------------------------------------------------
# AC 2: No inventory file → ConfigError
# ---------------------------------------------------------------------------

class TestInventoryNotFound:
    def test_raises_config_error_when_no_inventory(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit
        with pytest.raises(ConfigError, match="Run Fase 1 inventory first"):
            run_connection_audit(_cfg(tmp_path))

    def test_error_message_is_actionable(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit
        with pytest.raises(ConfigError) as exc_info:
            run_connection_audit(_cfg(tmp_path))
        assert "inventory" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# AC 1 / no disk config needed
# ---------------------------------------------------------------------------

class TestNoDiskConfig:
    def test_accepts_config_dict_without_yaml_file(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit
        _write_inventory(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "status": "OK"},
        ])

        def fake_api_get(url, **kwargs):
            if "/datasets" in url and "/datasources" not in url:
                return {"value": []}
            return {"value": []}

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get", side_effect=fake_api_get):
            result = run_connection_audit(_cfg(tmp_path))

        assert result.endswith(".csv")


# ---------------------------------------------------------------------------
# AC 4: Gateway status — MAPPED
# ---------------------------------------------------------------------------

class TestGatewayMapped:
    def test_gateway_id_in_mapping_is_mapped(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "status": "OK"},
        ])
        mappings_dir = _write_gateway_mapping(tmp_path, [
            {"source_gateway_id": "gw-001", "source_gateway_name": "Gateway 1",
             "target_gateway_id": "gw-tgt-001", "target_gateway_name": "Target GW"},
        ])

        datasets = [{"id": "ds-1", "name": "Dataset 1"}]
        datasources = [{"datasourceId": "src-1", "gatewayId": "gw-001",
                        "gatewayName": "Gateway 1", "datasourceType": "Sql",
                        "connectionDetails": {"server": "sql.example.com"}}]

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get",
                   side_effect=_ds_api(datasets, {"ds-1": datasources})), \
             patch("fase1_discovery.connection_audit._load_gateway_mapping",
                   return_value={"gw-001": {"source_gateway_id": "gw-001"}}):
            out_path = run_connection_audit(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["gateway_status"] == "MAPPED"


# ---------------------------------------------------------------------------
# AC 4: Gateway status — UNMAPPED
# ---------------------------------------------------------------------------

class TestGatewayUnmapped:
    def test_gateway_id_not_in_mapping_is_unmapped(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "status": "OK"},
        ])
        _write_gateway_mapping(tmp_path, [])  # empty mapping

        datasets = [{"id": "ds-1", "name": "Dataset 1"}]
        datasources = [{"datasourceId": "src-1", "gatewayId": "gw-999",
                        "gatewayName": "Unknown GW", "datasourceType": "Sql",
                        "connectionDetails": {}}]

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get",
                   side_effect=_ds_api(datasets, {"ds-1": datasources})), \
             patch("fase1_discovery.connection_audit._load_gateway_mapping",
                   return_value={}):
            out_path = run_connection_audit(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["gateway_status"] == "UNMAPPED"


# ---------------------------------------------------------------------------
# AC 4: Gateway status — NO_GATEWAY
# ---------------------------------------------------------------------------

class TestNoGateway:
    def test_datasource_with_no_gateway_id_is_no_gateway(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "status": "OK"},
        ])

        datasets = [{"id": "ds-1", "name": "Dataset 1"}]
        datasources = [{"datasourceId": "src-1", "gatewayId": None,
                        "datasourceType": "Web", "connectionDetails": {"url": "http://x"}}]

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get",
                   side_effect=_ds_api(datasets, {"ds-1": datasources})), \
             patch("fase1_discovery.connection_audit._load_gateway_mapping",
                   return_value={}):
            out_path = run_connection_audit(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["gateway_status"] == "NO_GATEWAY"


# ---------------------------------------------------------------------------
# AC 5: Missing gateway_mapping.csv → no crash, gateways treated as UNMAPPED
# ---------------------------------------------------------------------------

class TestMissingGatewayMappingFile:
    def test_no_crash_when_gateway_mapping_absent(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "status": "OK"},
        ])
        # NO gateway_mapping.csv written — mappings/ dir not created

        datasets = [{"id": "ds-1", "name": "Dataset 1"}]
        datasources = [{"datasourceId": "src-1", "gatewayId": "gw-001",
                        "datasourceType": "Sql", "connectionDetails": {}}]

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get",
                   side_effect=_ds_api(datasets, {"ds-1": datasources})):
            out_path = run_connection_audit(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        # gateway_id present but not in (empty) mapping → UNMAPPED
        assert rows[0]["gateway_status"] == "UNMAPPED"

    def test_no_gateway_mapping_file_returns_empty_dict(self, tmp_path):
        from fase1_discovery.connection_audit import _load_gateway_mapping
        # Point to a dir with no gateway_mapping.csv
        result = _load_gateway_mapping(str(tmp_path))
        assert result == {}


# ---------------------------------------------------------------------------
# AC 6: CSV output columns
# ---------------------------------------------------------------------------

class TestCsvOutputColumns:
    def test_output_has_all_10_columns(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "status": "OK"},
        ])

        def fake_api_get(url, **kwargs):
            if "/datasets" in url and "/datasources" not in url:
                return {"value": []}
            return {"value": []}

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get", side_effect=fake_api_get):
            out_path = run_connection_audit(_cfg(tmp_path))

        with open(out_path) as f:
            reader = csv.DictReader(f)
            assert set(reader.fieldnames) == set(_AUDIT_COLS)

    def test_output_filename_contains_connection_audit(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [])

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get", return_value={"value": []}):
            out_path = run_connection_audit(_cfg(tmp_path))

        assert "connection_audit_" in os.path.basename(out_path)
        assert out_path.endswith(".csv")


# ---------------------------------------------------------------------------
# AC 3 / 7: Workspace fetch failure — skip, do not abort
# ---------------------------------------------------------------------------

class TestWorkspaceFetchFailureSkipped:
    def test_workspace_exception_does_not_abort(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-good", "workspace_name": "Good WS", "status": "OK"},
            {"workspace_id": "ws-bad", "workspace_name": "Bad WS", "status": "OK"},
        ])

        good_datasets = [{"id": "ds-1", "name": "Good Dataset"}]
        good_datasources = [{"datasourceId": "src-1", "gatewayId": None,
                             "datasourceType": "Web", "connectionDetails": {}}]

        call_order = []

        def fake_api_get(url, **kwargs):
            if "ws-bad/datasets" in url:
                raise Exception("403 Forbidden")
            if "ws-good/datasets" in url and "/datasources" not in url:
                call_order.append("ws-good-datasets")
                return {"value": good_datasets}
            if "ds-1/datasources" in url:
                return {"value": good_datasources}
            return {"value": []}

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get", side_effect=fake_api_get):
            out_path = run_connection_audit(_cfg(tmp_path))

        with open(out_path) as f:
            rows = list(csv.DictReader(f))

        # Only ws-good's datasource appears — ws-bad was skipped
        assert len(rows) == 1
        assert rows[0]["workspace_id"] == "ws-good"

    def test_excluded_workspaces_not_audited(self, tmp_path):
        from fase1_discovery.connection_audit import run_connection_audit

        _write_inventory(tmp_path, [
            {"workspace_id": "ws-personal", "workspace_name": "My WS",
             "status": "EXCLUDED"},
            {"workspace_id": "ws-failed", "workspace_name": "Failed WS",
             "status": "FETCH_FAILED"},
            {"workspace_id": "ws-ok", "workspace_name": "OK WS", "status": "OK"},
        ])

        api_calls = []

        def tracking_api_get(url, **kwargs):
            api_calls.append(url)
            if "ws-ok/datasets" in url and "/datasources" not in url:
                return {"value": []}
            return {"value": []}

        with patch("fase1_discovery.connection_audit.get_headers", return_value={}), \
             patch("fase1_discovery.connection_audit.api_get",
                   side_effect=tracking_api_get):
            run_connection_audit(_cfg(tmp_path))

        # Personal and failed workspace should never be called
        assert not any("ws-personal" in u for u in api_calls)
        assert not any("ws-failed" in u for u in api_calls)
        assert any("ws-ok" in u for u in api_calls)


def _write_audit(tmp_path, rows):
    path = tmp_path / "connection_audit_20260512_000000.csv"
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_AUDIT_COLS)
        writer.writeheader()
        for row in rows:
            full = {c: row.get(c, "") for c in _AUDIT_COLS}
            writer.writerow(full)
    return str(path)


# ---------------------------------------------------------------------------
# AC 8–11: run_dependency_map coverage
# ---------------------------------------------------------------------------

class TestDependencyMap:
    def test_no_audit_raises_config_error(self, tmp_path):
        from fase1_discovery.dependency_map import run_dependency_map
        with pytest.raises(ConfigError, match="Run connection audit first"):
            run_dependency_map(_cfg(tmp_path))

    def test_output_has_correct_columns(self, tmp_path):
        from fase1_discovery.dependency_map import run_dependency_map
        _write_audit(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "dataset_id": "ds-1",
             "dataset_name": "DS1", "datasource_id": "src-1", "gateway_id": "gw-1",
             "gateway_name": "GW1", "connection_string": "", "datasource_type": "Sql",
             "gateway_status": "MAPPED"},
        ])
        out_path = run_dependency_map(_cfg(tmp_path))
        with open(out_path) as f:
            reader = csv.DictReader(f)
            assert set(reader.fieldnames) == {
                "workspace_id", "workspace_name", "dataset_id", "dataset_name",
                "total_connections", "unmapped_gateways", "mapped_gateways",
                "no_gateway", "risk_level",
            }

    def test_risk_level_high_when_unmapped_gateways(self, tmp_path):
        from fase1_discovery.dependency_map import run_dependency_map
        _write_audit(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "dataset_id": "ds-1",
             "dataset_name": "DS1", "gateway_status": "UNMAPPED"},
        ])
        out_path = run_dependency_map(_cfg(tmp_path))
        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["risk_level"] == "HIGH"

    def test_risk_level_medium_when_total_connections_over_5_no_unmapped(self, tmp_path):
        from fase1_discovery.dependency_map import run_dependency_map
        _write_audit(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "dataset_id": "ds-1",
             "dataset_name": "DS1", "datasource_id": f"src-{i}",
             "gateway_status": "MAPPED"}
            for i in range(6)
        ])
        out_path = run_dependency_map(_cfg(tmp_path))
        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["risk_level"] == "MEDIUM"

    def test_risk_level_low_otherwise(self, tmp_path):
        from fase1_discovery.dependency_map import run_dependency_map
        _write_audit(tmp_path, [
            {"workspace_id": "ws-1", "workspace_name": "WS1", "dataset_id": "ds-1",
             "dataset_name": "DS1", "gateway_status": "MAPPED"},
        ])
        out_path = run_dependency_map(_cfg(tmp_path))
        with open(out_path) as f:
            rows = list(csv.DictReader(f))
        assert rows[0]["risk_level"] == "LOW"
