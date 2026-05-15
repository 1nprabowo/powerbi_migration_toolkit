"""
fase3_migration/migrate_reports.py — Report Migration
======================================================
Orchestration-facing module — called by pipelines/run_wave.py as step 5 per workspace.
"""

import os
import csv
import logging

from src.auth import get_headers
from src.utils.retry import api_get, api_post
from src.exceptions import ApiError

log = logging.getLogger(__name__)


def _resolve_target_workspace(cfg: dict, workspace_id: str) -> str:
    """Return target workspace ID from mapping CSV, or workspace_id if not found."""
    mapping_path = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    if not os.path.exists(mapping_path):
        log.warning(
            "[migrate] workspace_mapping.csv not found — using source ID as target ID: %s",
            workspace_id,
        )
        return workspace_id
    with open(mapping_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("source_workspace_id") == workspace_id:
                return row["target_workspace_id"]
    log.warning(
        "[migrate] No mapping for workspace %s — using source ID as target ID", workspace_id
    )
    return workspace_id


def run_report_migration(cfg: dict, workspace_id: str, state: dict, audit=None) -> None:
    """
    Migrate all reports in workspace_id from source to target tenant.

    Reads dataset_id_map from state (populated by run_dataset_migration phase=import).
    Raises ApiError if a report's source dataset has no entry in dataset_id_map.
    Does NOT call save_state() — the orchestration loop owns persistence.

    Args:
        cfg:          Full validated config dict.
        workspace_id: Source workspace ID to process.
        state:        Shared mutable state dict from the orchestration loop.
        audit:        Optional AuditWriter; skips logging when None.
    """
    if audit:
        audit.log(
            workspace_id=workspace_id,
            operation="report_migration",
            http_method="POST",
            endpoint=f"/groups/{workspace_id}/reports",
            response_code=0,
            result="stub",
        )
    dry_run = cfg.get("api", {}).get("dry_run", True)
    source_url = cfg["source"]["base_url"]
    target_url = cfg["target"]["base_url"]
    dataset_id_map = state["workspaces"][workspace_id]["dataset_id_map"]
    target_workspace_id = _resolve_target_workspace(cfg, workspace_id)

    # Fetch all reports from source workspace
    src_headers = get_headers(cfg, tenant_key="source")
    data = api_get(
        f"{source_url}/groups/{workspace_id}/reports",
        headers=src_headers,
        cfg=cfg["api"],
    )
    reports = data.get("value", [])

    tgt_headers = get_headers(cfg, tenant_key="target")

    for report in reports:
        report_id = report["id"]
        report_name = report.get("name", report_id)
        source_dataset_id = report.get("datasetId")

        # Reports without a dataset binding (paginated reports, etc.) — skip, not an error
        if not source_dataset_id:
            log.warning(
                "[migrate] Report %s has no datasetId — skipping rebind (paginated or unbound report)",
                report_id,
            )
            continue

        # Look up target dataset ID — raise (not skip) if missing
        if source_dataset_id not in dataset_id_map:
            raise ApiError(
                f"No target dataset ID found for source dataset {source_dataset_id}"
                " — dataset migration may have failed"
            )
        target_dataset_id = dataset_id_map[source_dataset_id]

        if dry_run:
            log.info(
                "[DRY-RUN] Would clone report %s rebound to dataset %s",
                report_id, target_dataset_id,
            )
            continue

        api_post(
            f"{target_url}/groups/{target_workspace_id}/reports/{report_id}/Clone",
            headers=tgt_headers,
            cfg=cfg["api"],
            payload={
                "name": report_name,
                "targetModelId": target_dataset_id,
                "targetWorkspaceId": target_workspace_id,
            },
        )
        log.info("[migrate] Report %s cloned and rebound to dataset %s", report_id, target_dataset_id)

