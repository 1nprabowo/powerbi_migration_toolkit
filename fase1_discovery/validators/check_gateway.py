"""
fase1_discovery/validators/check_gateway.py
Scans mapping CSVs for FILL_* sentinel values.

gateway_mapping.csv — required (created by Story 2.2 connection_audit); absent = structural error.
workspace_mapping.csv, connection_mapping.csv, user_access_matrix.csv — operator-populated;
  absent files are skipped silently (they may not exist yet before operator population).
"""
import csv
import os

from fase1_discovery.validators import ValidationResult

# Default paths relative to project root — can be overridden via cfg["project"]["mappings_dir"]
_DEFAULT_MAPPINGS_DIR = "mappings"
_GATEWAY_MAPPING_FILENAME = "gateway_mapping.csv"
_OPTIONAL_MAPPING_FILENAMES = [
    "workspace_mapping.csv",
    "connection_mapping.csv",
    "user_access_matrix.csv",
]


def _first_sentinel(filepath: str):
    """Return (column, value) for the first FILL_* cell found, or None."""
    with open(filepath, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for col, val in row.items():
                if str(val).startswith("FILL_"):
                    return col, val
    return None


def check_gateway_mapping(cfg: dict) -> ValidationResult:
    mappings_dir = cfg.get("project", {}).get("mappings_dir", _DEFAULT_MAPPINGS_DIR)
    gateway_mapping = os.path.join(mappings_dir, _GATEWAY_MAPPING_FILENAME)
    optional_mappings = [os.path.join(mappings_dir, f) for f in _OPTIONAL_MAPPING_FILENAMES]

    # gateway_mapping.csv must exist — it is a Story 2.2 deliverable
    if not os.path.exists(gateway_mapping):
        return ValidationResult(
            name="check_gateway_mapping",
            passed=False,
            message=(
                f"{gateway_mapping} not found. "
                "This file is required — run Fase 1 connection_audit to generate it."
            ),
            severity="error",
        )

    for filepath in [gateway_mapping] + optional_mappings:
        if not os.path.exists(filepath):
            continue  # optional files may not exist yet
        hit = _first_sentinel(filepath)
        if hit:
            col, val = hit
            return ValidationResult(
                name="check_gateway_mapping",
                passed=False,
                message=(
                    f"Sentinel value '{val}' found in {filepath}::{col}. "
                    "Replace all FILL_* placeholders before running."
                ),
                severity="error",
            )

    return ValidationResult(
        name="check_gateway_mapping",
        passed=True,
        message="No FILL_* sentinels found in mapping CSVs",
        severity="warning",
    )
