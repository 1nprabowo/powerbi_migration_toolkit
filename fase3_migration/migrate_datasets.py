"""
fase3_migration/migrate_datasets.py — Dataset Export → Import → Refresh Pipeline
==================================================================================
FASE 3 — Step 3.2 (Runbook)

What this does:
    For each dataset (PBIX) in the source tenant:
        1. Export PBIX file from source workspace
        2. Import PBIX into matching target workspace
        3. Trigger a manual refresh
        4. Confirm refresh success
        5. Log result to audit CSV

CRITICAL SEQUENCING RULE (from runbook):
    Always migrate Datasets FIRST, then Reports, then Dashboard tiles.
    Never run this script after repoint_connections.py on the same workspace.

Input:
    config/config.yaml          → tenant credentials, api settings
    mappings/workspace_mapping.csv  → source workspace_id → target workspace_id

Output:
    output/migration_log_<timestamp>.csv  (one row per dataset)

DRY RUN:
    Set api.dry_run: true in config.yaml to simulate without making live changes.

How to run:
    python -m fase3_migration.migrate_datasets
    python -m fase3_migration.migrate_datasets --wave 1
"""

import os
import sys
import csv
import time
import yaml
import argparse
import requests
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from src.auth import get_headers
from src.utils.logger import setup_logger
from src.utils.retry import api_get, api_post

with open("config/config.yaml") as f:
    cfg = yaml.safe_load(f)

logger = setup_logger("migrate_datasets", cfg["project"]["log_dir"])
os.makedirs(cfg["project"]["output_dir"], exist_ok=True)

SOURCE_URL = cfg["source"]["base_url"]
TARGET_URL = cfg["target"]["base_url"]
API_CFG = cfg["api"]
DRY_RUN = cfg["api"].get("dry_run", True)

if DRY_RUN:
    logger.warning("⚠ DRY RUN MODE — no changes will be made to live tenants.")
    logger.warning("  Set api.dry_run: false in config.yaml to execute live.")


# ---------------------------------------------------------------------------
# Workspace mapping loader
# ---------------------------------------------------------------------------

def load_workspace_mapping() -> dict:
    """
    Load source_workspace_id → target_workspace_id mapping from CSV.

    CSV format (mappings/workspace_mapping.csv):
        source_workspace_id,target_workspace_id,workspace_name
    """
    mapping_path = cfg["mappings"]["workspace_csv"]
    mapping = {}
    if not os.path.exists(mapping_path):
        logger.warning(f"[migrate] Workspace mapping file not found: {mapping_path}")
        logger.warning("[migrate] Proceeding without workspace mapping — using source IDs.")
        return mapping

    with open(mapping_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            mapping[row["source_workspace_id"]] = row["target_workspace_id"]

    logger.info(f"[migrate] Loaded {len(mapping)} workspace mappings.")
    return mapping


# ---------------------------------------------------------------------------
# Core migration steps
# ---------------------------------------------------------------------------

def export_pbix(workspace_id: str, dataset_id: str) -> bytes:
    """
    Export PBIX file bytes from source tenant.
    POST /groups/{id}/datasets/{datasetId}/Export

    Returns raw PBIX bytes.
    Raises RuntimeError if export fails or is not supported (e.g., live connection datasets).
    """
    url = f"{SOURCE_URL}/groups/{workspace_id}/datasets/{dataset_id}/Export"
    headers = get_headers(cfg["source"])

    logger.debug(f"[migrate] Exporting PBIX: dataset {dataset_id}")
    resp = requests.post(url, headers=headers, timeout=120)

    if resp.status_code == 200:
        return resp.content
    elif resp.status_code == 400:
        raise RuntimeError(
            f"PBIX export not supported for dataset {dataset_id} "
            f"(likely a live connection or push dataset): {resp.text[:100]}"
        )
    else:
        resp.raise_for_status()


def import_pbix(target_workspace_id: str, pbix_bytes: bytes, dataset_name: str) -> dict:
    """
    Import PBIX bytes into target workspace.
    POST /groups/{id}/imports?datasetDisplayName={name}&nameConflict=Overwrite

    Returns import response dict with importId.
    """
    url = (
        f"{TARGET_URL}/groups/{target_workspace_id}/imports"
        f"?datasetDisplayName={requests.utils.quote(dataset_name)}"
        f"&nameConflict=Overwrite"
    )
    headers = get_headers(cfg["target"])
    headers.pop("Content-Type", None)  # multipart upload — let requests set boundary

    files = {"file": (f"{dataset_name}.pbix", pbix_bytes, "application/octet-stream")}

    logger.debug(f"[migrate] Importing PBIX into target workspace {target_workspace_id}")
    resp = requests.post(url, headers=headers, files=files, timeout=180)
    resp.raise_for_status()
    return resp.json()


def wait_for_import(target_workspace_id: str, import_id: str, max_wait_seconds: int = 300) -> bool:
    """
    Poll import status until succeeded or failed.
    GET /groups/{id}/imports/{importId}

    Returns True if import succeeded, False if failed or timed out.
    """
    url = f"{TARGET_URL}/groups/{target_workspace_id}/imports/{import_id}"
    headers = get_headers(cfg["target"])

    start = time.time()
    while time.time() - start < max_wait_seconds:
        data = api_get(url, headers=headers, cfg=API_CFG)
        state = data.get("importState", "Unknown")

        if state == "Succeeded":
            return True
        elif state == "Failed":
            logger.error(f"[migrate] Import {import_id} FAILED: {data}")
            return False

        logger.debug(f"[migrate] Import state: {state} — waiting 10s…")
        time.sleep(10)

    logger.error(f"[migrate] Import {import_id} timed out after {max_wait_seconds}s")
    return False


def trigger_refresh(target_workspace_id: str, dataset_id: str) -> bool:
    """
    Trigger dataset refresh in target tenant.
    POST /groups/{id}/datasets/{datasetId}/refreshes

    Returns True if refresh request accepted (202), False otherwise.
    """
    url = f"{TARGET_URL}/groups/{target_workspace_id}/datasets/{dataset_id}/refreshes"
    headers = get_headers(cfg["target"])

    resp = requests.post(url, headers=headers, json={}, timeout=30)
    if resp.status_code == 202:
        logger.info(f"[migrate] Refresh triggered for dataset {dataset_id}")
        return True
    else:
        logger.warning(f"[migrate] Refresh trigger failed [{resp.status_code}]: {resp.text[:100]}")
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run_migration(wave_filter: str = None):
    """
    Main migration loop.

    Args:
        wave_filter: Optional wave key (e.g., "wave1") to restrict workspaces.
    """
    logger.info("=" * 60)
    logger.info("FASE 3 — Step 3.2: Dataset Migration")
    logger.info(f"Mode: {'DRY RUN' if DRY_RUN else '⚡ LIVE'}")
    logger.info("=" * 60)

    ws_mapping = load_workspace_mapping()

    # Determine which workspaces to process
    if wave_filter and wave_filter in cfg.get("waves", {}):
        workspace_ids = cfg["waves"][wave_filter]["workspace_ids"]
        logger.info(f"[migrate] Wave filter: {wave_filter} → {len(workspace_ids)} workspaces")
    else:
        workspace_ids = list(ws_mapping.keys()) or cfg["scope"].get("workspace_filter", [])
        logger.info(f"[migrate] Processing all {len(workspace_ids)} workspaces")

    if not workspace_ids:
        logger.error("[migrate] No workspace IDs to process. Check workspace_mapping.csv or config.")
        return

    # Audit log
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(cfg["project"]["output_dir"], f"migration_log_{timestamp}.csv")
    log_fields = [
        "timestamp", "workspace_id", "target_workspace_id",
        "dataset_id", "dataset_name",
        "export_status", "import_status", "refresh_triggered",
        "error",
    ]

    results = []

    for source_ws_id in workspace_ids:
        target_ws_id = ws_mapping.get(source_ws_id, source_ws_id)

        logger.info(f"[migrate] Processing workspace: {source_ws_id} → {target_ws_id}")

        # Get datasets for this workspace
        headers_src = get_headers(cfg["source"])
        ds_data = api_get(
            f"{SOURCE_URL}/groups/{source_ws_id}/datasets",
            headers=headers_src,
            cfg=API_CFG,
        )
        datasets = ds_data.get("value", [])
        logger.info(f"[migrate] Found {len(datasets)} datasets in workspace")

        for ds in datasets:
            ds_id = ds["id"]
            ds_name = ds.get("name", "Unknown")
            row = {
                "timestamp": datetime.now().isoformat(),
                "workspace_id": source_ws_id,
                "target_workspace_id": target_ws_id,
                "dataset_id": ds_id,
                "dataset_name": ds_name,
                "export_status": "SKIPPED_DRY_RUN" if DRY_RUN else "PENDING",
                "import_status": "SKIPPED_DRY_RUN" if DRY_RUN else "PENDING",
                "refresh_triggered": False,
                "error": "",
            }

            if DRY_RUN:
                logger.info(f"[migrate][DRY] Would migrate: {ds_name} ({ds_id})")
                results.append(row)
                continue

            try:
                # Step 1: Export
                pbix_bytes = export_pbix(source_ws_id, ds_id)
                row["export_status"] = "OK"
                logger.info(f"[migrate] ✅ Exported: {ds_name} ({len(pbix_bytes):,} bytes)")

                # Step 2: Import
                import_resp = import_pbix(target_ws_id, pbix_bytes, ds_name)
                import_id = import_resp.get("id")
                success = wait_for_import(target_ws_id, import_id)
                row["import_status"] = "OK" if success else "FAILED"

                if success:
                    logger.info(f"[migrate] ✅ Imported: {ds_name}")
                    # Step 3: Trigger refresh
                    row["refresh_triggered"] = trigger_refresh(target_ws_id, ds_id)
                else:
                    logger.error(f"[migrate] ❌ Import failed: {ds_name}")

            except Exception as e:
                row["export_status"] = "ERROR"
                row["error"] = str(e)
                logger.error(f"[migrate] ❌ Error migrating {ds_name}: {e}")

            results.append(row)

    # Write audit log
    with open(log_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=log_fields)
        writer.writeheader()
        writer.writerows(results)

    # Summary
    ok = sum(1 for r in results if r["import_status"] == "OK")
    failed = sum(1 for r in results if r["import_status"] == "FAILED")
    errors = sum(1 for r in results if r["export_status"] == "ERROR")

    logger.info(f"\n[migrate] ===== MIGRATION SUMMARY =====")
    logger.info(f"[migrate] Total datasets processed: {len(results)}")
    logger.info(f"[migrate] ✅ Successful: {ok}")
    logger.info(f"[migrate] ❌ Failed: {failed}")
    logger.info(f"[migrate] ⚠ Errors: {errors}")
    logger.info(f"[migrate] Audit log → {log_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wave", help="Wave key from config.yaml (e.g., wave1, wave2)")
    args = parser.parse_args()
    run_migration(wave_filter=args.wave)


# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# Story 3.3: full implementation
# ---------------------------------------------------------------------------

import logging as _orch_logging
import time as _time

from src.exceptions import ApiError as _ApiError

_log = _orch_logging.getLogger(__name__)


def _resolve_target_workspace(cfg: dict, workspace_id: str) -> str:
    """Return target workspace ID from mapping CSV, or workspace_id if not found."""
    mapping_path = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    if not os.path.exists(mapping_path):
        _log.warning(
            "[migrate] workspace_mapping.csv not found — using source ID as target ID: %s",
            workspace_id,
        )
        return workspace_id
    with open(mapping_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("source_workspace_id") == workspace_id:
                return row["target_workspace_id"]
    _log.warning(
        "[migrate] No mapping for workspace %s — using source ID as target ID", workspace_id
    )
    return workspace_id


def run_dataset_migration(cfg: dict, workspace_id: str, state: dict, phase: str = "import", audit=None) -> None:
    """
    Migrate datasets for a single workspace.

    Mutates state["workspaces"][workspace_id]["dataset_id_map"] in-place.
    Does NOT call save_state() — the orchestration loop owns persistence.
    Does NOT return state.

    Args:
        cfg:          Full validated config dict.
        workspace_id: Source workspace ID to process.
        state:        Shared mutable state dict from the orchestration loop.
                      state["workspaces"][workspace_id]["dataset_id_map"] must already exist.
        phase:        "import" (orchestration step 1) or "refresh" (orchestration step 4).
        audit:        Optional AuditWriter; skips logging when None.
    """
    if audit:
        audit.log(
            workspace_id=workspace_id,
            operation=f"dataset_{phase}",
            http_method="POST",
            endpoint=f"/groups/{workspace_id}/imports",
            response_code=0,
            result="stub",
        )
    dry_run = cfg.get("api", {}).get("dry_run", True)
    source_url = cfg["source"]["base_url"]
    target_url = cfg["target"]["base_url"]
    output_dir = cfg.get("project", {}).get("output_dir", "output")
    migration_cfg = cfg.get("migration", {})

    # dataset_id_map is initialised by the orchestration loop (Story 3.2) before this call.
    # Do NOT re-initialise it here — that would lose state from a previous partial run.
    dataset_id_map = state["workspaces"][workspace_id]["dataset_id_map"]

    if phase == "import":
        target_workspace_id = _resolve_target_workspace(cfg, workspace_id)
        pbix_backup = migration_cfg.get("pbix_backup", False)
        import_timeout_min = migration_cfg.get("pbix_import_timeout_minutes", 10)

        # Fetch all datasets from source workspace
        src_headers = get_headers(cfg, tenant_key="source")
        ds_data = api_get(
            f"{source_url}/groups/{workspace_id}/datasets",
            headers=src_headers,
            cfg=cfg["api"],
        )
        datasets = ds_data.get("value", [])

        for ds in datasets:
            ds_id = ds["id"]
            ds_name = ds.get("name", ds_id)

            # Export PBIX — skip dataset if export is not supported (HTTP 400)
            # Done before dry-run gate: export is a read-only call, safe in dry-run
            export_url = f"{source_url}/groups/{workspace_id}/datasets/{ds_id}/Export"
            export_resp = requests.post(export_url, headers=src_headers, timeout=120)
            if export_resp.status_code == 400:
                _log.warning(
                    "[SKIP] Dataset %s cannot be exported (likely a live-connection or"
                    " push dataset) — skipping",
                    ds_id,
                )
                continue
            export_resp.raise_for_status()
            pbix_bytes = export_resp.content

            # Optional PBIX backup (write before import — backup is a read from source)
            # Written even in dry-run mode (AC3: export is read-only)
            if pbix_backup and pbix_bytes:
                backup_dir = os.path.join(output_dir, "pbix")
                os.makedirs(backup_dir, exist_ok=True)
                with open(os.path.join(backup_dir, f"{ds_id}.pbix"), "wb") as bf:
                    bf.write(pbix_bytes)
                _log.info("[migrate] PBIX backup written for dataset %s", ds_id)

            if dry_run:
                _log.info("[DRY-RUN] Would import dataset %s (%s)", ds_id, ds_name)
                continue

            # Import PBIX into target workspace
            tgt_headers = get_headers(cfg, tenant_key="target")
            tgt_headers.pop("Content-Type", None)  # let requests set multipart boundary
            import_url = (
                f"{target_url}/groups/{target_workspace_id}/imports"
                f"?datasetDisplayName={requests.utils.quote(ds_name)}"
                f"&nameConflict=Overwrite"
            )
            files = {"file": (f"{ds_name}.pbix", pbix_bytes, "application/octet-stream")}
            import_resp = requests.post(import_url, headers=tgt_headers, files=files, timeout=180)
            import_resp.raise_for_status()
            import_data = import_resp.json()
            import_id = import_data.get("id")

            # Poll import status
            deadline = _time.time() + import_timeout_min * 60
            target_dataset_id = None
            while _time.time() < deadline:
                status_data = api_get(
                    f"{target_url}/groups/{target_workspace_id}/imports/{import_id}",
                    headers=tgt_headers,
                    cfg=cfg["api"],
                )
                import_state = status_data.get("importState", "")
                if import_state == "Succeeded":
                    imported_datasets = status_data.get("datasets", [])
                    if imported_datasets:
                        target_dataset_id = imported_datasets[0]["id"]
                    break
                elif import_state == "Failed":
                    raise _ApiError(f"PBIX import failed for dataset {ds_id}")
                _time.sleep(10)
            else:
                raise _ApiError(
                    f"PBIX import timed out after {import_timeout_min}m for dataset {ds_id}"
                )

            # Mutate state in-place — save_state() is the orchestration loop's responsibility
            if target_dataset_id:
                dataset_id_map[ds_id] = target_dataset_id
                _log.info(
                    "[migrate] Dataset mapped: %s → %s", ds_id, target_dataset_id
                )

    elif phase == "refresh":
        refresh_timeout_min = migration_cfg.get("refresh_timeout_minutes", 60)
        tgt_headers = get_headers(cfg, tenant_key="target")
        target_workspace_id = _resolve_target_workspace(cfg, workspace_id)

        for source_ds_id, target_ds_id in dataset_id_map.items():
            if dry_run:
                _log.info("[DRY-RUN] Would refresh dataset %s", target_ds_id)
                continue

            # Trigger refresh
            api_post(
                f"{target_url}/groups/{target_workspace_id}/datasets/{target_ds_id}/refreshes",
                headers=tgt_headers,
                cfg=cfg["api"],
            )

            # Poll refresh history
            deadline = _time.time() + refresh_timeout_min * 60
            while _time.time() < deadline:
                history = api_get(
                    f"{target_url}/groups/{target_workspace_id}/datasets/{target_ds_id}"
                    f"/refreshes?$top=1",
                    headers=tgt_headers,
                    cfg=cfg["api"],
                )
                entries = history.get("value", [])
                if entries:
                    status = entries[0].get("status", "")
                    if status == "Completed":
                        _log.info("[migrate] Dataset %s refresh complete", target_ds_id)
                        break
                    elif status == "Failed":
                        raise _ApiError(
                            f"Dataset {target_ds_id} refresh failed"
                        )
                _time.sleep(30)
            else:
                raise _ApiError(
                    f"Dataset {target_ds_id} refresh timed out after {refresh_timeout_min}m"
                )
    else:
        raise ValueError(f"run_dataset_migration: unknown phase {phase!r}")
