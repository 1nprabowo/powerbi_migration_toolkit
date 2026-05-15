"""
fase1_discovery/connection_audit.py — Connection & Gateway Audit
================================================================
FASE 1 — Step 1.3 (Runbook)

What this does:
    For every non-excluded workspace in the latest inventory CSV, fetches all
    datasets and their datasource connections via Power BI REST API. Cross-
    references each connection's gateway_id against mappings/gateway_mapping.csv
    and tags each row: MAPPED | UNMAPPED | NO_GATEWAY.

Input:
    output/inventory_<timestamp>.csv  (run inventory.py first)
    mappings/gateway_mapping.csv      (optional — absent = all gateways UNMAPPED)

Output:
    output/connection_audit_<timestamp>.csv

How to run:
    python -m fase1_discovery.connection_audit
"""

import csv
import os
import logging
from datetime import datetime
from glob import glob

from src.auth import get_headers
from src.exceptions import ConfigError
from src.utils.retry import api_get

log = logging.getLogger(__name__)

_AUDIT_COLUMNS = [
    "workspace_id",
    "workspace_name",
    "dataset_id",
    "dataset_name",
    "datasource_id",
    "gateway_id",
    "gateway_name",
    "connection_string",
    "datasource_type",
    "gateway_status",
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _find_latest_inventory(output_dir: str) -> str:
    """Glob for inventory_*.csv; return the latest one by name sort."""
    files = sorted(glob(os.path.join(output_dir, "inventory_*.csv")))
    if not files:
        raise ConfigError("Inventory output not found. Run Fase 1 inventory first.")
    return files[-1]


def _load_gateway_mapping(mappings_dir: str) -> dict:
    """
    Read gateway_mapping.csv keyed by source_gateway_id.
    Returns empty dict if the file does not exist — no crash.
    """
    path = os.path.join(mappings_dir, "gateway_mapping.csv")
    if not os.path.exists(path):
        log.warning("[conn_audit] gateway_mapping.csv not found at %s — all gateways will be UNMAPPED", path)
        return {}
    with open(path, newline="") as f:
        return {row["source_gateway_id"]: row for row in csv.DictReader(f)}


def _load_workspace_ids(inventory_path: str) -> list:
    """Read inventory CSV; skip EXCLUDED and FETCH_FAILED rows."""
    with open(inventory_path, newline="") as f:
        return [
            {"workspace_id": r["workspace_id"], "workspace_name": r["workspace_name"]}
            for r in csv.DictReader(f)
            if r.get("status") not in ("EXCLUDED", "FETCH_FAILED")
        ]


def _fetch_datasets_for_workspace(cfg: dict, base_url: str, workspace_id: str) -> list:
    headers = get_headers(cfg, tenant_key="source")
    data = api_get(
        f"{base_url}/groups/{workspace_id}/datasets",
        headers=headers, cfg=cfg["api"],
    )
    return data.get("value", [])


def _fetch_datasources_for_dataset(cfg: dict, base_url: str, workspace_id: str, dataset_id: str) -> list:
    headers = get_headers(cfg, tenant_key="source")
    data = api_get(
        f"{base_url}/groups/{workspace_id}/datasets/{dataset_id}/datasources",
        headers=headers, cfg=cfg["api"],
    )
    return data.get("value", [])


def _write_audit_csv(rows: list, output_dir: str) -> str:
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(output_dir, f"connection_audit_{ts}.csv")
    with open(out_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_AUDIT_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return out_path


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_connection_audit(cfg: dict) -> str:
    """
    Run Fase 1 connection audit against source tenant.

    Args:
        cfg: Full validated config dict.

    Returns:
        Path to the written connection_audit_*.csv file.

    Raises:
        ConfigError: if no inventory CSV found in output_dir.
    """
    log.info("=" * 60)
    log.info("FASE 1 — Step 1.3: Connection & Gateway Audit")
    log.info("=" * 60)

    output_dir = cfg["project"]["output_dir"]
    base_url = cfg["source"]["base_url"]

    inventory_path = _find_latest_inventory(output_dir)
    log.info("[conn_audit] Using inventory: %s", inventory_path)

    gateway_map = _load_gateway_mapping(cfg["project"].get("mappings_dir", "mappings"))
    log.info("[conn_audit] Loaded %d gateway mappings", len(gateway_map))

    workspaces = _load_workspace_ids(inventory_path)
    log.info("[conn_audit] Auditing %d workspaces", len(workspaces))

    rows = []
    unmapped_count = 0

    for ws in workspaces:
        workspace_id = ws["workspace_id"]
        workspace_name = ws["workspace_name"]

        try:
            datasets = _fetch_datasets_for_workspace(cfg, base_url, workspace_id)
        except Exception as exc:
            log.warning("[conn_audit] Skipping workspace %s: %s", workspace_id, exc)
            continue

        for ds in datasets:
            dataset_id = ds.get("id", "")
            if not dataset_id:
                log.warning("[conn_audit] Dataset with missing id in workspace %s, skipping", workspace_id)
                continue
            dataset_name = ds.get("name", "Unknown")

            try:
                datasources = _fetch_datasources_for_dataset(
                    cfg, base_url, workspace_id, dataset_id
                )
            except Exception as exc:
                log.warning("[conn_audit] Skipping dataset %s: %s", dataset_id, exc)
                continue

            for src in datasources:
                gateway_id = src.get("gatewayId") or ""
                gateway_name = src.get("gatewayName") or ""
                conn = src.get("connectionDetails") or {}
                connection_string = conn.get("server") or conn.get("url") or ""

                if not gateway_id:
                    gateway_status = "NO_GATEWAY"
                elif gateway_id in gateway_map:
                    gateway_status = "MAPPED"
                else:
                    gateway_status = "UNMAPPED"
                    unmapped_count += 1
                    log.warning(
                        "[conn_audit] Unmapped gateway %s (%s) for dataset %s",
                        gateway_id, gateway_name, dataset_id,
                    )

                rows.append({
                    "workspace_id": workspace_id,
                    "workspace_name": workspace_name,
                    "dataset_id": dataset_id,
                    "dataset_name": dataset_name,
                    "datasource_id": src.get("datasourceId", ""),
                    "gateway_id": gateway_id,
                    "gateway_name": gateway_name,
                    "connection_string": connection_string,
                    "datasource_type": src.get("datasourceType", ""),
                    "gateway_status": gateway_status,
                })

    out_path = _write_audit_csv(rows, output_dir)
    log.info(
        "[conn_audit] Audit complete: %d connections, %d unmapped gateways → %s",
        len(rows), unmapped_count, out_path,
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
    out = run_connection_audit(cfg)
    print(f"Connection audit saved to: {out}")

