"""
tests/test_config.py — Unit tests for src/config.py
"""
import os
import pytest
import yaml

from src.config import load_yaml, apply_defaults, apply_cli_overrides, validate_config
from src.exceptions import ConfigError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _valid_cfg() -> dict:
    """Minimal valid config dict covering all required keys."""
    return {
        "source": {"tenant_id": "src-tenant-id", "client_id": "src-client-id", "client_secret": "src-secret"},
        "target": {"tenant_id": "tgt-tenant-id", "client_id": "tgt-client-id", "client_secret": "tgt-secret"},
        "auth": {
            "method": "service_principal",
        },
        "uat": {"tolerance_pct": 0},
    }


# ---------------------------------------------------------------------------
# load_yaml
# ---------------------------------------------------------------------------

class TestLoadYaml:
    def test_loads_valid_yaml_file(self, tmp_path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("project:\n  name: test\napi:\n  dry_run: true\n")
        result = load_yaml(str(cfg_file))
        assert result["project"]["name"] == "test"
        assert result["api"]["dry_run"] is True

    def test_returns_dict(self, tmp_path):
        cfg_file = tmp_path / "config.yaml"
        cfg_file.write_text("key: value\n")
        result = load_yaml(str(cfg_file))
        assert isinstance(result, dict)

    def test_raises_on_missing_file(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_yaml(str(tmp_path / "nonexistent.yaml"))


# ---------------------------------------------------------------------------
# apply_defaults
# ---------------------------------------------------------------------------

class TestApplyDefaults:
    def test_sets_api_dry_run_when_absent(self):
        cfg = {}
        apply_defaults(cfg)
        assert cfg["api"]["dry_run"] is True

    def test_sets_api_skip_discovery_when_absent(self):
        cfg = {}
        apply_defaults(cfg)
        assert cfg["api"]["skip_discovery"] is False

    def test_sets_auth_method_when_absent(self):
        cfg = {}
        apply_defaults(cfg)
        assert cfg["auth"]["method"] == "service_principal"

    def test_does_not_override_existing_dry_run(self):
        cfg = {"api": {"dry_run": False}}
        apply_defaults(cfg)
        assert cfg["api"]["dry_run"] is False

    def test_does_not_override_existing_skip_discovery(self):
        cfg = {"api": {"skip_discovery": True}}
        apply_defaults(cfg)
        assert cfg["api"]["skip_discovery"] is True

    def test_does_not_override_existing_auth_method(self):
        cfg = {"auth": {"method": "oauth2"}}
        apply_defaults(cfg)
        assert cfg["auth"]["method"] == "oauth2"

    def test_returns_same_cfg_dict(self):
        cfg = {}
        result = apply_defaults(cfg)
        assert result is cfg


# ---------------------------------------------------------------------------
# apply_cli_overrides
# ---------------------------------------------------------------------------

class TestApplyCliOverrides:
    def test_sets_key_from_overrides(self):
        cfg = {}
        apply_cli_overrides(cfg, {"api.dry_run": True})
        assert cfg["api"]["dry_run"] is True

    def test_skips_none_values(self):
        cfg = {"api": {"dry_run": True}}
        apply_cli_overrides(cfg, {"api.dry_run": None})
        assert cfg["api"]["dry_run"] is True  # unchanged

    def test_overrides_existing_value(self):
        cfg = {"api": {"dry_run": True}}
        apply_cli_overrides(cfg, {"api.dry_run": False})
        assert cfg["api"]["dry_run"] is False

    def test_multiple_overrides(self):
        cfg = {}
        apply_cli_overrides(cfg, {"api.dry_run": True, "api.wave": "wave1"})
        assert cfg["api"]["dry_run"] is True
        assert cfg["api"]["wave"] == "wave1"

    def test_returns_same_cfg_dict(self):
        cfg = {}
        result = apply_cli_overrides(cfg, {})
        assert result is cfg

    def test_creates_intermediate_dicts(self):
        cfg = {}
        apply_cli_overrides(cfg, {"a.b.c": "deep"})
        assert cfg["a"]["b"]["c"] == "deep"


# ---------------------------------------------------------------------------
# validate_config — valid pass
# ---------------------------------------------------------------------------

class TestValidateConfigValid:
    def test_passes_on_valid_config(self):
        validate_config(_valid_cfg())  # must not raise


# ---------------------------------------------------------------------------
# validate_config — each required key individually
# ---------------------------------------------------------------------------

class TestValidateConfigMissingKeys:
    def test_raises_on_missing_source_tenant_id(self):
        cfg = _valid_cfg()
        del cfg["source"]["tenant_id"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "source.tenant_id" in str(exc_info.value)

    def test_raises_on_missing_target_tenant_id(self):
        cfg = _valid_cfg()
        del cfg["target"]["tenant_id"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "target.tenant_id" in str(exc_info.value)

    def test_raises_on_missing_auth_method(self):
        cfg = _valid_cfg()
        del cfg["auth"]["method"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "auth.method" in str(exc_info.value)

    def test_raises_on_missing_source_client_id(self):
        cfg = _valid_cfg()
        del cfg["source"]["client_id"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "source.client_id" in str(exc_info.value)

    def test_raises_on_missing_source_client_secret(self):
        cfg = _valid_cfg()
        del cfg["source"]["client_secret"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "source.client_secret" in str(exc_info.value)

    def test_raises_on_missing_target_client_id(self):
        cfg = _valid_cfg()
        del cfg["target"]["client_id"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "target.client_id" in str(exc_info.value)

    def test_raises_on_missing_target_client_secret(self):
        cfg = _valid_cfg()
        del cfg["target"]["client_secret"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "target.client_secret" in str(exc_info.value)

    def test_raises_on_missing_uat_tolerance_pct(self):
        cfg = _valid_cfg()
        del cfg["uat"]["tolerance_pct"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "uat.tolerance_pct" in str(exc_info.value)

    def test_raises_on_missing_source_section(self):
        cfg = _valid_cfg()
        del cfg["source"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "source.tenant_id" in str(exc_info.value)

    def test_raises_on_missing_uat_section(self):
        cfg = _valid_cfg()
        del cfg["uat"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        assert "uat.tolerance_pct" in str(exc_info.value)

    def test_fail_fast_stops_at_first_missing(self):
        """With source and target both missing, only first error raised."""
        cfg = _valid_cfg()
        del cfg["source"]["tenant_id"]
        del cfg["target"]["tenant_id"]
        with pytest.raises(ConfigError) as exc_info:
            validate_config(cfg)
        # First required key is source.tenant_id
        assert "source.tenant_id" in str(exc_info.value)
