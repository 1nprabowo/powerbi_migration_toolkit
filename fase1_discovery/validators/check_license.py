"""
fase1_discovery/validators/check_license.py
MVP license check — reads user_access_matrix.csv; skips if file is absent or FILL_-only.
Full per-user API license validation deferred to a future story.
"""
import csv
import os

from fase1_discovery.validators import ValidationResult

_DEFAULT_MAPPINGS_DIR = "mappings"
_USER_MATRIX_FILENAME = "user_access_matrix.csv"


def check_license_capacity(cfg: dict) -> ValidationResult:
    mappings_dir = cfg.get("project", {}).get("mappings_dir", _DEFAULT_MAPPINGS_DIR)
    user_matrix = os.path.join(mappings_dir, _USER_MATRIX_FILENAME)

    if not os.path.exists(user_matrix):
        return ValidationResult(
            name="check_license_capacity",
            passed=True,
            message="License check skipped — user matrix not yet populated",
            severity="warning",
        )

    with open(user_matrix, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    non_sentinel = [
        r for r in rows
        if not any(str(v).startswith("FILL_") for v in r.values())
    ]
    if not non_sentinel:
        return ValidationResult(
            name="check_license_capacity",
            passed=True,
            message="License check skipped — user matrix not yet populated",
            severity="warning",
        )

    # Full API-based license check deferred — return pass with informational message
    return ValidationResult(
        name="check_license_capacity",
        passed=True,
        message=f"License pre-check: {len(non_sentinel)} group(s) in matrix — manual verification recommended",
        severity="warning",
    )
