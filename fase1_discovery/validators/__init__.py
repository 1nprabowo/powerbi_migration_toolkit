"""
fase1_discovery/validators/__init__.py
Pre-flight validation pipeline:
  ValidationResult, VALIDATORS, run_preflight, print_preflight_report.
"""
import logging
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Step 1: Define ValidationResult FIRST (check_* files import from here)
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    name: str
    passed: bool
    message: str
    severity: str  # "error" | "warning"


# ---------------------------------------------------------------------------
# Step 2: Import check functions AFTER ValidationResult is defined
# ---------------------------------------------------------------------------

from fase1_discovery.validators.check_wave_config import check_wave_config          # noqa: E402
from fase1_discovery.validators.check_source import check_source_connectivity       # noqa: E402
from fase1_discovery.validators.check_target import check_target_connectivity       # noqa: E402
from fase1_discovery.validators.check_gateway import check_gateway_mapping          # noqa: E402
from fase1_discovery.validators.check_license import check_license_capacity         # noqa: E402
from fase1_discovery.validators.check_my_workspace import check_my_workspace_exclusion  # noqa: E402
from fase1_discovery.validators.check_rls import check_rls_roles                    # noqa: E402


# ---------------------------------------------------------------------------
# Step 3: Registration list — single source of truth, ordered
# ---------------------------------------------------------------------------

VALIDATORS: list[Callable] = [
    check_wave_config,
    check_source_connectivity,
    check_target_connectivity,
    check_gateway_mapping,
    check_license_capacity,
    check_my_workspace_exclusion,
    check_rls_roles,
]


# ---------------------------------------------------------------------------
# Step 4: Pipeline functions
# ---------------------------------------------------------------------------

def run_preflight(cfg: dict, fail_fast: bool = False) -> list[ValidationResult]:
    """
    Run all registered VALIDATORS in order.

    Args:
        cfg:       Full validated config dict.
        fail_fast: If True, stop on first error-severity failure.
                   Warning-severity failures never stop iteration.

    Returns:
        List of ValidationResult objects (may be shorter than VALIDATORS
        when fail_fast=True stops early).
    """
    results = []
    for validator in VALIDATORS:
        try:
            result = validator(cfg)
        except Exception as exc:
            log.error("[preflight] %s raised unexpectedly: %s", validator.__name__, exc)
            result = ValidationResult(
                name=validator.__name__,
                passed=False,
                message=f"Validator crashed: {exc}",
                severity="error",
            )
        results.append(result)
        log.info(
            "[preflight] %s %s: %s",
            "✅" if result.passed else "❌",
            result.name,
            result.message,
        )
        if fail_fast and not result.passed and result.severity == "error":
            log.warning("[preflight] fail_fast: stopping after %s", result.name)
            break
    return results


def print_preflight_report(results: list[ValidationResult]) -> None:
    """
    Print a formatted pre-flight report to stdout.

    IMPORTANT: This function returns None only.
    It MUST NOT call sys.exit() — exit decisions belong to the caller.
    """
    for r in results:
        icon = "✅" if r.passed else "❌"
        print(f"{icon} {r.name}: {r.message}")

    errors = [r for r in results if not r.passed and r.severity == "error"]
    if errors:
        print(f"\n{len(errors)} check(s) failed. Migration blocked.")
    # DO NOT call sys.exit() here — return None only
