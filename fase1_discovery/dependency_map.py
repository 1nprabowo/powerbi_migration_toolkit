"""
fase1_discovery/dependency_map.py — Dataset→Connection→Gateway Dependency Map
==============================================================================
FASE 1 — Step 1.2 (Runbook)

What this does:
    Reads the latest connection_audit_*.csv and builds a per-dataset summary
    of gateway coverage: MAPPED, UNMAPPED, NO_GATEWAY counts and a risk level.

Input:
    output/connection_audit_<timestamp>.csv  (run connection_audit.py first)

Output:
    output/dependency_map_<timestamp>.csv

How to run:
    python -m fase1_discovery.dependency_map
"""

import csv
import os
import logging
from collections import defaultdict
from datetime import datetime
from glob import glob

from src.exceptions import ConfigError

log = logging.getLogger(__name__)

_DEP_COLUMNS = [
    "workspace_id",
    "workspace_name",
    "dataset_id",
    "dataset_name",
    "total_connections",
    "unmapped_gateways",
    "mapped_gateways",
    "no_gateway",
    "risk_level",
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _find_latest_audit(output_dir: str) -> str:
    """Glob for connection_audit_*.csv; return the latest one by name sort."""
    files = sorted(glob(os.path.join(output_dir, "connection_audit_*.csv")))
    if not files:
        raise ConfigError(
            "Connection audit output not found. Run connection audit first."
        )
    return files[-1]


def _write_dep_csv(rows: list, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(output_dir, f"dependency_map_{ts}.csv")
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_DEP_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_dependency_map(cfg: dict) -> str:
    """
    Build dependency map from latest connection_audit CSV.

    Args:
        cfg: Full validated config dict.

    Returns:
        Path to the written dependency_map_*.csv file.

    Raises:
        ConfigError: if no connection_audit CSV found in output_dir.
    """
    log.info("=" * 60)
    log.info("FASE 1 — Step 1.2: Dataset→Gateway Dependency Map")
    log.info("=" * 60)

    output_dir = cfg["project"]["output_dir"]
    audit_path = _find_latest_audit(output_dir)
    log.info("[dep_map] Using audit: %s", audit_path)

    # Group connection rows by (workspace_id, dataset_id)
    groups = defaultdict(lambda: {
        "workspace_name": "",
        "dataset_name": "",
        "total": 0,
        "unmapped": 0,
        "mapped": 0,
        "no_gateway": 0,
    })

    with open(audit_path, newline="") as f:
        for row in csv.DictReader(f):
            key = (row["workspace_id"], row["dataset_id"])
            g = groups[key]
            g["workspace_name"] = row["workspace_name"]
            g["dataset_name"] = row["dataset_name"]
            g["total"] += 1
            status = row.get("gateway_status", "")
            if status == "UNMAPPED":
                g["unmapped"] += 1
            elif status == "MAPPED":
                g["mapped"] += 1
            elif status == "NO_GATEWAY":
                g["no_gateway"] += 1

    rows = []
    for (ws_id, ds_id), g in groups.items():
        if g["unmapped"] > 0:
            risk = "HIGH"
        elif g["total"] > 5:
            risk = "MEDIUM"
        else:
            risk = "LOW"
        rows.append({
            "workspace_id": ws_id,
            "workspace_name": g["workspace_name"],
            "dataset_id": ds_id,
            "dataset_name": g["dataset_name"],
            "total_connections": g["total"],
            "unmapped_gateways": g["unmapped"],
            "mapped_gateways": g["mapped"],
            "no_gateway": g["no_gateway"],
            "risk_level": risk,
        })

    out_path = _write_dep_csv(rows, output_dir)
    high_risk = sum(1 for r in rows if r["risk_level"] == "HIGH")
    log.info(
        "[dep_map] Dependency map complete: %d datasets, %d HIGH risk → %s",
        len(rows), high_risk, out_path,
    )
    return out_path


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from src.config import load_yaml, apply_defaults, validate_config
    cfg = load_yaml("config/config.yaml")
    apply_defaults(cfg)
    validate_config(cfg)
    out = run_dependency_map(cfg)
    print(f"Dependency map saved to: {out}")

