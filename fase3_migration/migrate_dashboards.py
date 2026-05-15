"""
fase3_migration/migrate_dashboards.py — Dashboard Migration
===========================================================
Orchestration-facing module — called by pipelines/run_wave.py as step 6 per workspace.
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


def run_dashboard_migration(cfg: dict, workspace_id: str, state: dict, audit=None) -> None:
    """
    Migrate all dashboards (and their tiles) in workspace_id from source to target tenant.

    Creates an empty target dashboard via Add Dashboard In Group, then clones each source
    tile into it using Clone Tile In Group.  Tiles with a datasetId are rebound to the
    corresponding target dataset via targetModelId.  Tiles without a datasetId (image,
    web, text) are cloned as-is.

    Reads dataset_id_map from state for tile rebinding.
    Raises ApiError if a tile's source dataset has no entry in dataset_id_map.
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
            operation="dashboard_migration",
            http_method="POST",
            endpoint=f"/groups/{workspace_id}/dashboards",
            response_code=0,
            result="stub",
        )
    dry_run = cfg.get("api", {}).get("dry_run", True)
    source_url = cfg["source"]["base_url"]
    target_url = cfg["target"]["base_url"]
    workspace_state = state["workspaces"][workspace_id]
    dataset_id_map = workspace_state["dataset_id_map"]
    target_workspace_id = _resolve_target_workspace(cfg, workspace_id)
    dashboard_recovery = workspace_state.get("dashboard_recovery", {})

    src_headers = get_headers(cfg, tenant_key="source")
    tgt_headers = get_headers(cfg, tenant_key="target")

    # Fetch all dashboards from source workspace
    data = api_get(
        f"{source_url}/groups/{workspace_id}/dashboards",
        headers=src_headers,
        cfg=cfg["api"],
    )
    dashboards = data.get("value", [])

    for dashboard in dashboards:
        dashboard_id = dashboard["id"]
        dashboard_name = dashboard.get("displayName", dashboard_id)
        recovery_entry = dashboard_recovery.get(dashboard_id, {})
        completed_tile_ids = set(recovery_entry.get("completed_tile_ids", []))

        if dry_run:
            log.info(
                "[DRY-RUN] Would create dashboard %s in workspace %s",
                dashboard_name, target_workspace_id,
            )
            target_dashboard_id = None
        elif recovery_entry.get("target_dashboard_id"):
            target_dashboard_id = recovery_entry["target_dashboard_id"]
            try:
                api_get(
                    f"{target_url}/groups/{target_workspace_id}/dashboards/{target_dashboard_id}",
                    headers=tgt_headers,
                    cfg=cfg["api"],
                )
            except ApiError as exc:
                raise ApiError(
                    f"Checkpoint state is inconsistent for source dashboard {dashboard_id}: "
                    f"stored target dashboard {target_dashboard_id} was not found in target workspace "
                    f"{target_workspace_id} — clean up the target dashboard or checkpoint state before rerunning"
                ) from exc
            log.info(
                "[migrate] Reusing checkpointed target dashboard %s for source dashboard %s",
                target_dashboard_id,
                dashboard_id,
            )
        else:
            response = api_post(
                f"{target_url}/groups/{target_workspace_id}/dashboards",
                headers=tgt_headers,
                cfg=cfg["api"],
                payload={"name": dashboard_name},
            )
            target_dashboard_id = response["id"]
            dashboard_recovery = workspace_state.setdefault("dashboard_recovery", {})
            dashboard_recovery[dashboard_id] = {
                "target_dashboard_id": target_dashboard_id,
                "completed_tile_ids": [],
            }
            recovery_entry = dashboard_recovery[dashboard_id]
            completed_tile_ids = set()
            log.info("[migrate] Dashboard %s created as %s", dashboard_id, target_dashboard_id)

        # Fetch tiles for this source dashboard
        tiles_data = api_get(
            f"{source_url}/groups/{workspace_id}/dashboards/{dashboard_id}/tiles",
            headers=src_headers,
            cfg=cfg["api"],
        )
        tiles = tiles_data.get("value", [])

        for tile in tiles:
            tile_id = tile["id"]
            source_dataset_id = tile.get("datasetId")

            if tile_id in completed_tile_ids:
                log.info(
                    "[migrate] Skipping previously cloned tile %s for dashboard %s",
                    tile_id,
                    dashboard_id,
                )
                continue

            if source_dataset_id:
                # Raise if source dataset not in map — no silent skip
                if source_dataset_id not in dataset_id_map:
                    raise ApiError(
                        f"No target dataset ID found for source dataset {source_dataset_id}"
                        " — dataset migration may have failed"
                    )
                target_dataset_id = dataset_id_map[source_dataset_id]

                if dry_run:
                    log.info(
                        "[DRY-RUN] Would clone tile %s rebound to dataset %s",
                        tile_id, target_dataset_id,
                    )
                else:
                    api_post(
                        f"{source_url}/groups/{workspace_id}/dashboards/{dashboard_id}/tiles/{tile_id}/Clone",
                        headers=src_headers,
                        cfg=cfg["api"],
                        payload={
                            "targetDashboardId": target_dashboard_id,
                            "targetWorkspaceId": target_workspace_id,
                            "targetModelId": target_dataset_id,
                        },
                    )
                    recovery_entry.setdefault("completed_tile_ids", []).append(tile_id)
                    completed_tile_ids.add(tile_id)
                    log.info(
                        "[migrate] Tile %s cloned and rebound to dataset %s",
                        tile_id, target_dataset_id,
                    )
            else:
                # Image/web/text tile — clone without dataset rebind
                if dry_run:
                    log.info("[DRY-RUN] Would clone tile %s (no dataset binding)", tile_id)
                else:
                    api_post(
                        f"{source_url}/groups/{workspace_id}/dashboards/{dashboard_id}/tiles/{tile_id}/Clone",
                        headers=src_headers,
                        cfg=cfg["api"],
                        payload={
                            "targetDashboardId": target_dashboard_id,
                            "targetWorkspaceId": target_workspace_id,
                        },
                    )
                    recovery_entry.setdefault("completed_tile_ids", []).append(tile_id)
                    completed_tile_ids.add(tile_id)
                    log.info("[migrate] Tile %s cloned (no dataset binding)", tile_id)

