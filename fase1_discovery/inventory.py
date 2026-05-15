"""
fase1_discovery/inventory.py — Workspace & Artifact Inventory
==============================================================
FASE 1 — Step 1.1 (Runbook)

What this does:
    Calls Power BI REST API to enumerate all workspaces, reports, datasets,
    and datasource connections in the SOURCE tenant, then exports to CSV.

Output:
    output/inventory_<timestamp>.csv

How to run:
    python -m fase1_discovery.inventory

Config:
    config/config.yaml → source, api, project sections
"""

import csv
import os
import logging
from datetime import datetime

from src.auth import get_headers
from src.utils.retry import api_get

log = logging.getLogger(__name__)

# CSV column order — fixed, always written in this order
_CSV_COLUMNS = [
    "workspace_id",
    "workspace_name",
    "type",
    "is_personal_workspace",
    "status",
    "report_count",
    "dataset_count",
    "connection_count",
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fetch_all_workspaces(cfg: dict) -> list:
    """Fetch all workspaces with $top=100 pagination loop."""
    base_url = cfg["source"]["base_url"]
    api_cfg = cfg["api"]
    headers = get_headers(cfg, tenant_key="source")

    url = f"{base_url}/groups"
    params = {"$top": 100, "$skip": 0}
    all_ws = []

    while True:
        data = api_get(url, headers=headers, cfg=api_cfg, params=params)
        batch = data.get("value", [])
        all_ws.extend(batch)
        if len(batch) < 100:
            break
        params["$skip"] += 100

    return all_ws


def _fetch_reports(cfg: dict, workspace_id: str) -> list:
    """GET /groups/{id}/reports"""
    base_url = cfg["source"]["base_url"]
    headers = get_headers(cfg, tenant_key="source")
    data = api_get(f"{base_url}/groups/{workspace_id}/reports",
                   headers=headers, cfg=cfg["api"])
    return data.get("value", [])


def _fetch_datasets(cfg: dict, workspace_id: str) -> list:
    """GET /groups/{id}/datasets"""
    base_url = cfg["source"]["base_url"]
    headers = get_headers(cfg, tenant_key="source")
    data = api_get(f"{base_url}/groups/{workspace_id}/datasets",
                   headers=headers, cfg=cfg["api"])
    return data.get("value", [])


def _fetch_connections(cfg: dict, datasets: list) -> list:
    """GET /datasets/{id}/datasources per dataset. Accepts already-fetched datasets list."""
    base_url = cfg["source"]["base_url"]
    headers = get_headers(cfg, tenant_key="source")
    connections = []
    for ds in datasets:
        srcs = api_get(f"{base_url}/datasets/{ds['id']}/datasources",
                       headers=headers, cfg=cfg["api"]).get("value", [])
        connections.extend(srcs)
    return connections


def _write_csv(rows: list, output_dir: str) -> str:
    """Write inventory rows to a timestamped CSV. Returns file path."""
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(output_dir, f"inventory_{timestamp}.csv")
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_inventory(cfg: dict) -> str:
    """
    Run Fase 1 workspace inventory against the source tenant.

    Args:
        cfg: Full validated config dict (from load_yaml + apply_defaults).

    Returns:
        Path to the written CSV file.
    """
    log.info("=" * 60)
    log.info("FASE 1 — Step 1.1: Workspace & Artifact Inventory")
    log.info("=" * 60)

    workspaces = _fetch_all_workspaces(cfg)
    log.info("[inventory] %d workspaces found in source tenant", len(workspaces))

    rows = []
    fetched, skipped, excluded = 0, 0, 0

    for ws in workspaces:
        ws_id = ws.get("id")
        if ws_id is None:
            log.warning("[inventory] workspace entry with missing id skipped")
            skipped += 1
            continue
        ws_name = ws.get("name", "Unknown")
        ws_type = ws.get("type", "Workspace")
        is_personal = ws_type == "PersonalGroup"

        if is_personal:
            rows.append({
                "workspace_id": ws_id,
                "workspace_name": ws_name,
                "type": ws_type,
                "is_personal_workspace": True,
                "status": "EXCLUDED",
                "report_count": 0,
                "dataset_count": 0,
                "connection_count": 0,
            })
            log.info("[inventory] workspace %s (%s): EXCLUDED (PersonalGroup)", ws_name, ws_id)
            excluded += 1
            continue

        try:
            reports = _fetch_reports(cfg, ws_id)
            datasets = _fetch_datasets(cfg, ws_id)
            connections = _fetch_connections(cfg, datasets)

            rows.append({
                "workspace_id": ws_id,
                "workspace_name": ws_name,
                "type": ws_type,
                "is_personal_workspace": False,
                "status": "OK",
                "report_count": len(reports),
                "dataset_count": len(datasets),
                "connection_count": len(connections),
            })
            log.info("[inventory] workspace %s (%s): %d reports, %d datasets, %d connections",
                     ws_name, ws_id, len(reports), len(datasets), len(connections))
            fetched += 1

        except Exception as exc:
            log.warning("[inventory] workspace %s skipped: %s", ws_id, exc)
            rows.append({
                "workspace_id": ws_id,
                "workspace_name": ws_name,
                "type": ws_type,
                "is_personal_workspace": False,
                "status": "FETCH_FAILED",
                "report_count": 0,
                "dataset_count": 0,
                "connection_count": 0,
            })
            skipped += 1

    out_path = _write_csv(rows, cfg["project"]["output_dir"])
    log.info("[inventory] Inventory complete: %d fetched, %d skipped, %d excluded", fetched, skipped, excluded)
    log.info("[inventory] Output: %s", out_path)
    return out_path


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from src.config import load_yaml, apply_defaults, validate_config
    cfg = load_yaml("config/config.yaml")
    apply_defaults(cfg)
    validate_config(cfg)
    out = run_inventory(cfg)
    print(f"Inventory saved to: {out}")

