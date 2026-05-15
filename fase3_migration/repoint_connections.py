"""
fase3_migration/repoint_connections.py — Batch Connection Re-pointing
======================================================================
FASE 3 — Step 3.4 (Runbook)

What this does:
    Reads a connection mapping CSV and batch-PATCHes all 1,078 datasource
    bindings from source tenant values to target tenant values.
    Handles cloud connections and on-premises gateway rebinding.

Input:
    mappings/connection_mapping.csv  — produced during Fase 1/2 planning

    CSV columns required:
        dataset_id, workspace_id (target),
        old_server, old_database,
        new_server, new_database,
        new_gateway_id (blank for cloud connections)

Output:
    output/repoint_log_<timestamp>.csv

DRY RUN:
    Set api.dry_run: true in config.yaml to preview changes without applying.

How to run:
    python -m fase3_migration.repoint_connections
"""

import os
import sys
import csv
import yaml
import requests
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from src.auth import get_headers
from src.utils.logger import setup_logger
from src.utils.retry import api_patch

with open("config/config.yaml") as f:
    cfg = yaml.safe_load(f)

logger = setup_logger("repoint_connections", cfg["project"]["log_dir"])
os.makedirs(cfg["project"]["output_dir"], exist_ok=True)

TARGET_URL = cfg["target"]["base_url"]
API_CFG = cfg["api"]
DRY_RUN = cfg["api"].get("dry_run", True)

if DRY_RUN:
    logger.warning("⚠ DRY RUN MODE — PATCH calls will be simulated, not sent.")


def load_connection_mapping() -> list[dict]:
    """
    Load connection mapping from CSV.

    Returns list of dicts with keys:
        dataset_id, workspace_id, old_server, old_database,
        new_server, new_database, new_gateway_id
    """
    path = cfg["mappings"]["connection_csv"]
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Connection mapping CSV not found: {path}\n"
            f"Generate this from the connection_audit output during Fase 1."
        )

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    logger.info(f"[repoint] Loaded {len(rows)} connection mappings from {path}")
    return rows


def build_patch_payload(row: dict) -> dict:
    """
    Build PATCH payload for UpdateDatasources API.
    Handles both cloud (no gateway) and on-premises (with gateway) connections.

    Power BI API:
        PATCH /groups/{id}/datasets/{datasetId}/Default.UpdateDatasources
    """
    update_detail = {
        "datasourceSelector": {
            "datasourceType": row.get("datasource_type", "Sql"),
            "connectionDetails": {
                "server": row["old_server"],
                "database": row.get("old_database", ""),
            },
        },
        "connectionDetails": {
            "server": row["new_server"],
            "database": row.get("new_database", ""),
        },
    }

    # On-premises: include gatewayObjectId binding
    new_gateway_id = row.get("new_gateway_id", "").strip()
    new_datasource_id = row.get("new_datasource_id", "").strip()
    if new_gateway_id:
        update_detail["datasourceSelector"]["gatewayObjectId"] = row.get("old_gateway_id", "")
        update_detail["gatewayObjectId"] = new_gateway_id
        if new_datasource_id:
            update_detail["datasourceObjectId"] = new_datasource_id

    return {"updateDetails": [update_detail]}


def repoint_connection(row: dict) -> dict:
    """
    Execute one connection re-point PATCH for a given dataset/datasource row.

    Returns a result dict for audit logging.
    """
    dataset_id = row["dataset_id"]
    workspace_id = row["workspace_id"]
    result = {
        "timestamp": datetime.now().isoformat(),
        "workspace_id": workspace_id,
        "dataset_id": dataset_id,
        "old_server": row.get("old_server"),
        "new_server": row.get("new_server"),
        "gateway_rebind": bool(row.get("new_gateway_id", "").strip()),
        "status": "PENDING",
        "error": "",
    }

    url = (
        f"{TARGET_URL}/groups/{workspace_id}/datasets/"
        f"{dataset_id}/Default.UpdateDatasources"
    )
    payload = build_patch_payload(row)

    if DRY_RUN:
        logger.info(
            f"[repoint][DRY] Would PATCH dataset {dataset_id}: "
            f"{row.get('old_server')} → {row.get('new_server')}"
        )
        result["status"] = "SKIPPED_DRY_RUN"
        return result

    try:
        headers = get_headers(cfg["target"])
        resp = api_patch(url, headers=headers, cfg=API_CFG, payload=payload)

        if resp.status_code in (200, 202):
            result["status"] = "OK"
            logger.info(
                f"[repoint] ✅ {dataset_id}: "
                f"{row.get('old_server')} → {row.get('new_server')}"
            )
        else:
            result["status"] = f"FAILED_{resp.status_code}"
            result["error"] = resp.text[:200]
            logger.warning(
                f"[repoint] ⚠ {dataset_id} [{resp.status_code}]: {resp.text[:100]}"
            )

    except Exception as e:
        result["status"] = "ERROR"
        result["error"] = str(e)
        logger.error(f"[repoint] ❌ {dataset_id}: {e}")

    return result


def run_repoint():
    """Main re-pointing loop with audit logging."""
    logger.info("=" * 60)
    logger.info("FASE 3 — Step 3.4: Connection Re-pointing")
    logger.info(f"Mode: {'DRY RUN' if DRY_RUN else '⚡ LIVE'}")
    logger.info("=" * 60)

    mappings = load_connection_mapping()
    results = [repoint_connection(row) for row in mappings]

    # Write audit log
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(
        cfg["project"]["output_dir"], f"repoint_log_{timestamp}.csv"
    )

    if results:
        with open(log_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=results[0].keys())
            writer.writeheader()
            writer.writerows(results)

    # Summary
    ok = sum(1 for r in results if r["status"] == "OK")
    failed = sum(1 for r in results if "FAILED" in r.get("status", ""))
    errors = sum(1 for r in results if r["status"] == "ERROR")
    skipped = sum(1 for r in results if "DRY" in r.get("status", ""))

    logger.info(f"\n[repoint] ===== RE-POINT SUMMARY =====")
    logger.info(f"[repoint] Total connections: {len(results)}")
    logger.info(f"[repoint] ✅ OK: {ok} | ❌ Failed: {failed} | ⚠ Errors: {errors} | ⏭ Skipped: {skipped}")
    logger.info(f"[repoint] Audit log → {log_path}")


if __name__ == "__main__":
    run_repoint()


# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# ---------------------------------------------------------------------------

import logging as _logging
from src.exceptions import ApiError as _ApiError
from src.auth import get_headers as _get_headers
from src.utils.retry import api_patch as _api_patch

_log_repoint = _logging.getLogger(__name__)


def _resolve_target_workspace(cfg: dict, workspace_id: str) -> str:
    """Return target workspace ID from workspace_mapping.csv, or workspace_id if not found."""
    mapping_path = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    if not os.path.exists(mapping_path):
        return workspace_id
    with open(mapping_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("source_workspace_id") == workspace_id:
                target = row.get("target_workspace_id", "").strip()
                if target:
                    return target
    return workspace_id


def run_connection_repoint(cfg: dict, workspace_id: str, state: dict, audit=None) -> None:
    """
    Repoint dataset connections to target-tenant data sources for a single workspace.

    Gate: raises ApiError if any gateway is still unmapped (FR23 defense-in-depth — the
    orchestration loop is the primary gate; this is a secondary gate for direct callers).
    Gate: raises ApiError if connection_mapping.csv is missing.
    Gate: raises ApiError if a dataset in dataset_id_map has no CSV row.
    Dry-run: logs [DRY-RUN] lines, skips api_patch calls.

    Note: any() on empty gateway_map = False — a workspace with no gateway dependencies
    proceeds without triggering this gate. Consistent with all() on empty = True in the loop.
    audit: Optional AuditWriter; skips logging when None.
    """
    # Guard: workspace_id must be present in state (orchestration bug if missing)
    if workspace_id not in state.get("workspaces", {}):
        raise _ApiError(
            f"workspace_id '{workspace_id}' not found in state['workspaces'] — "
            f"this indicates a bug in the orchestration layer that populates state before calling run_connection_repoint"
        )

    # FR23 self-enforcement gate (defense-in-depth — do NOT remove; orchestration loop is primary)
    workspace_state = state["workspaces"][workspace_id]
    gateway_map = workspace_state.get("gateway_map", {})
    if any(v.get("status") == "unmapped" for v in gateway_map.values()):
        raise _ApiError(
            "Gateway remap incomplete — cannot repoint connections until all gateways are remapped"
        )

    # Missing CSV gate
    csv_path = cfg.get("mappings", {}).get("connection_csv", "mappings/connection_mapping.csv")
    if not os.path.exists(csv_path):
        raise _ApiError(
            f"Connection mapping CSV not found: {csv_path} — add rows to connection_mapping.csv"
        )

    # Load CSV — index by source dataset_id for O(1) lookup
    with open(csv_path, newline="", encoding="utf-8") as f:
        _reader = csv.DictReader(f)
        if not _reader.fieldnames or "dataset_id" not in _reader.fieldnames:
            raise _ApiError(
                f"Connection mapping CSV missing required 'dataset_id' column: {csv_path}"
            )
        conn_rows = {}
        for row in _reader:
            ds_key = row["dataset_id"].strip()
            if ds_key in conn_rows:
                _log_repoint.warning(
                    "[repoint] Duplicate dataset_id '%s' in %s — later row wins",
                    ds_key, csv_path,
                )
            conn_rows[ds_key] = row

    dry_run = cfg.get("api", {}).get("dry_run", True)
    target_base_url = cfg["target"]["base_url"]
    target_workspace_id = _resolve_target_workspace(cfg, workspace_id)
    dataset_id_map = workspace_state.get("dataset_id_map", {})
    repoint_progress = workspace_state.get("connection_repoint_progress", {})
    completed_source_dataset_ids = set(repoint_progress.get("completed_source_dataset_ids", []))

    if audit:
        audit.log(
            workspace_id=workspace_id,
            operation="connection_repoint",
            http_method="PATCH",
            endpoint=f"/groups/{target_workspace_id}/datasets/*/Default.UpdateDatasources",
            response_code=0,
            result="stub",
        )

    for src_ds_id, tgt_ds_id in dataset_id_map.items():
        if src_ds_id in completed_source_dataset_ids:
            _log_repoint.info(
                "[repoint] Skipping previously repointed dataset %s on resume",
                src_ds_id,
            )
            continue

        row = conn_rows.get(src_ds_id)
        if row is None:
            raise _ApiError(
                f"No target connection found for source dataset {src_ds_id}"
                f" — add row to connection_mapping.csv"
            )

        old_server = row.get("old_server", "").strip()
        new_server = row.get("new_server", "").strip()

        if not new_server:
            raise _ApiError(
                f"Connection mapping CSV row for dataset {src_ds_id} has blank 'new_server'"
                f" — fill in the target server before repointing"
            )

        if dry_run:
            _log_repoint.info(
                "[DRY-RUN] Would repoint dataset %s: %s → %s",
                src_ds_id, old_server, new_server,
            )
            continue

        # Build UpdateDatasources payload
        update_detail = {
            "datasourceSelector": {
                "datasourceType": row.get("datasource_type", "Sql"),
                "connectionDetails": {
                    "server": old_server,
                    "database": row.get("old_database", ""),
                },
            },
            "connectionDetails": {
                "server": new_server,
                "database": row.get("new_database", ""),
            },
        }
        new_gw_id = row.get("new_gateway_id", "").strip()
        new_ds_obj_id = row.get("new_datasource_id", "").strip()
        if new_gw_id:
            update_detail["datasourceSelector"]["gatewayObjectId"] = row.get("old_gateway_id", "")
            update_detail["gatewayObjectId"] = new_gw_id
            if new_ds_obj_id:
                update_detail["datasourceObjectId"] = new_ds_obj_id

        url = (
            f"{target_base_url}/groups/{target_workspace_id}/datasets/"
            f"{tgt_ds_id}/Default.UpdateDatasources"
        )
        headers = _get_headers(cfg, tenant_key="target")
        resp = _api_patch(
            url, headers=headers, cfg=cfg.get("api", {}), payload={"updateDetails": [update_detail]}
        )
        if resp.status_code not in (200, 202):
            _log_repoint.debug(
                "[repoint] API error response for dataset %s: %s", src_ds_id, resp.text
            )
            raise _ApiError(
                f"Repoint failed for dataset {src_ds_id} [{resp.status_code}]"
            )
        repoint_progress = workspace_state.setdefault("connection_repoint_progress", {})
        repoint_progress.setdefault("completed_source_dataset_ids", []).append(src_ds_id)
        completed_source_dataset_ids.add(src_ds_id)
        _log_repoint.info(
            "[repoint] Repointed dataset %s: %s → %s", src_ds_id, old_server, new_server
        )
