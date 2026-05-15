"""
fase1_discovery/validators/check_wave_config.py
Validates that --wave is specified, exists in config, and has non-empty workspace_ids.
"""
from fase1_discovery.validators import ValidationResult


def check_wave_config(cfg: dict) -> ValidationResult:
    wave_name = cfg.get("api", {}).get("wave")
    if not wave_name:
        return ValidationResult(
            name="check_wave_config",
            passed=False,
            message="No wave specified. Pass --wave <wave_name> to the CLI.",
            severity="error",
        )
    waves = cfg.get("waves", {})
    if wave_name not in waves:
        return ValidationResult(
            name="check_wave_config",
            passed=False,
            message=f"Wave '{wave_name}' not found in config.yaml waves section.",
            severity="error",
        )
    workspace_ids = waves[wave_name].get("workspace_ids", [])
    if not workspace_ids:
        return ValidationResult(
            name="check_wave_config",
            passed=False,
            message=f"workspace_ids for wave '{wave_name}' is empty. Run Fase 1 inventory and populate this field.",
            severity="error",
        )
    return ValidationResult(
        name="check_wave_config",
        passed=True,
        message="Wave config OK",
        severity="warning",
    )
