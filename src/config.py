"""
src/config.py — Canonical Config Pipeline
==========================================
Provides the four-step config pipeline used by pipelines/run_wave.py:

    cfg = load_yaml("config/config.yaml")
    cfg = apply_defaults(cfg)
    # cfg = apply_env_overrides(cfg)  # placeholder — not implemented MVP
    cfg = apply_cli_overrides(cfg, overrides_dict)  # CLI flags always win
    validate_config(cfg)              # raises ConfigError on first missing key

Usage:
    from src.config import load_yaml, apply_defaults, apply_cli_overrides, validate_config
"""

import yaml
import logging
from src.exceptions import ConfigError

log = logging.getLogger(__name__)

# Required keys — validate_config() checks these in declaration order (fail-fast)
REQUIRED_KEYS = [
    "source.tenant_id",
    "source.client_id",
    "source.client_secret",
    "target.tenant_id",
    "target.client_id",
    "target.client_secret",
    "auth.method",
    "uat.tolerance_pct",
]

# Safe defaults for optional keys — apply_defaults() sets these only when absent
DEFAULTS = {
    "api.dry_run": True,            # safe default — never mutate without explicit opt-in
    "api.skip_discovery": False,
    "auth.method": "service_principal",
    "migration.refresh_timeout_minutes": 60,
    "migration.pbix_backup": False,
    "migration.pbix_import_timeout_minutes": 10,
    "mappings.gateway_csv": "mappings/gateway_mapping.csv",
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get(cfg: dict, dotted_path: str):
    """Return value at dotted path, or None if any segment is missing."""
    node = cfg
    for key in dotted_path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _set(cfg: dict, dotted_path: str, value) -> None:
    """Set value at dotted path, creating intermediate dicts as needed."""
    keys = dotted_path.split(".")
    node = cfg
    for key in keys[:-1]:
        existing = node.get(key)
        if existing is not None and not isinstance(existing, dict):
            raise ConfigError(
                f"Config key '{key}' in path '{dotted_path}' is not a mapping — "
                f"cannot set nested key."
            )
        node = node.setdefault(key, {})
    node[keys[-1]] = value


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def load_yaml(path: str) -> dict:
    """
    Load a YAML file and return the parsed dict.

    Args:
        path: Path to the YAML file.

    Returns:
        Parsed dict.

    Raises:
        FileNotFoundError: if the file does not exist.
    """
    try:
        with open(path) as f:
            result = yaml.safe_load(f)
    except yaml.YAMLError as exc:
        raise ConfigError(
            f"Failed to parse YAML config at '{path}': {exc}"
        ) from exc
    if not isinstance(result, dict):
        raise ConfigError(
            f"Config file '{path}' is empty or not a YAML mapping."
        )
    return result


def apply_defaults(cfg: dict) -> dict:
    """
    Apply safe defaults for optional config keys.

    Only sets a key when it is currently absent (None via _get).
    Never overrides a value the operator has explicitly set.

    Args:
        cfg: Config dict (mutated in-place).

    Returns:
        The same cfg dict (allows chaining).
    """
    for dotted_path, default_value in DEFAULTS.items():
        if _get(cfg, dotted_path) is None:
            _set(cfg, dotted_path, default_value)
            log.debug("[config] Default applied: %s = %r", dotted_path, default_value)
    return cfg


def apply_cli_overrides(cfg: dict, overrides: dict) -> dict:
    """
    Merge CLI flag values into the config dict.

    Takes a plain dict of {dotted_key: value} pairs — no argparse dependency.
    Story 1.4 calls this as apply_cli_overrides(cfg, vars(args)).

    Only applies entries where value is not None (allows callers to pass
    the full args namespace without filtering unset flags first).

    Args:
        cfg:       Config dict (mutated in-place).
        overrides: Dict of {dotted_key: value}. None values are skipped.

    Returns:
        The same cfg dict (allows chaining).

    Example:
        apply_cli_overrides(cfg, {"api.dry_run": True, "api.wave": "wave1"})
    """
    # CLI flags always win — documented explicitly
    for dotted_path, value in overrides.items():
        if value is not None:
            _set(cfg, dotted_path, value)
            log.debug("[config] CLI override: %s = %r", dotted_path, value)
    return cfg


def validate_config(cfg: dict) -> None:
    """
    Validate that all required config keys are present.

    Checks REQUIRED_KEYS in order and raises ConfigError on the first
    missing key (fail-fast). On success, returns None with no side effects.

    Args:
        cfg: Config dict to validate.

    Raises:
        ConfigError: with an actionable message identifying the missing key.
    """
    for dotted_path in REQUIRED_KEYS:
        if _get(cfg, dotted_path) is None:
            raise ConfigError(
                f"Missing required config key '{dotted_path}'. "
                f"Add it to config/config.yaml."
            )
    log.debug("[config] validate_config passed — all required keys present")
