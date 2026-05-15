"""
fase3_migration/assign_access.py — Assign Azure AD Groups to Workspace Roles
=============================================================================
FASE 3 — Step 3.5 (Runbook)

What this does:
    Reads the user access matrix CSV and assigns Azure AD security groups
    to the correct workspace roles in the TARGET tenant.

    ⚠ Per runbook: Do NOT run this until all datasets in the workspace
      are fully migrated and refreshing cleanly.

Input:
    mappings/user_access_matrix.csv

    CSV columns required:
        target_workspace_id, group_object_id, group_display_name, role
        (role values: Admin | Member | Contributor | Viewer)

Output:
    output/access_log_<timestamp>.csv

DRY RUN:
    Set api.dry_run: true to preview without making live changes.

How to run:
    python -m fase3_migration.assign_access
"""

import os
import sys
import csv
import yaml
import requests
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from src.auth import get_headers
from src.utils.logger import setup_logger

with open("config/config.yaml") as f:
    cfg = yaml.safe_load(f)

logger = setup_logger("assign_access", cfg["project"]["log_dir"])
os.makedirs(cfg["project"]["output_dir"], exist_ok=True)

TARGET_URL = cfg["target"]["base_url"]
API_CFG = cfg["api"]
DRY_RUN = cfg["api"].get("dry_run", True)

VALID_ROLES = {"Admin", "Member", "Contributor", "Viewer"}

if DRY_RUN:
    logger.warning("⚠ DRY RUN MODE — no group assignments will be made.")


def load_access_matrix() -> list[dict]:
    """Load user access matrix from CSV."""
    path = cfg["mappings"]["user_access_csv"]
    if not os.path.exists(path):
        raise FileNotFoundError(f"User access matrix not found: {path}")

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    logger.info(f"[access] Loaded {len(rows)} group access assignments")
    return rows


def assign_group(workspace_id: str, group_object_id: str, role: str, group_name: str) -> dict:
    """
    POST /groups/{workspaceId}/users
    Assign an Azure AD group to a workspace with the specified role.

    Returns result dict for audit logging.
    """
    result = {
        "timestamp": datetime.now().isoformat(),
        "workspace_id": workspace_id,
        "group_object_id": group_object_id,
        "group_display_name": group_name,
        "role": role,
        "status": "PENDING",
        "error": "",
    }

    if role not in VALID_ROLES:
        result["status"] = "INVALID_ROLE"
        result["error"] = f"Role '{role}' is not valid. Must be one of: {VALID_ROLES}"
        logger.warning(f"[access] ⚠ Invalid role '{role}' for group {group_name} — skipping")
        return result

    if DRY_RUN:
        logger.info(f"[access][DRY] Would assign group '{group_name}' as {role} in ws {workspace_id}")
        result["status"] = "SKIPPED_DRY_RUN"
        return result

    url = f"{TARGET_URL}/groups/{workspace_id}/users"
    headers = get_headers(cfg["target"])
    payload = {
        "identifier": group_object_id,
        "groupUserAccessRight": role,
        "principalType": "Group",
    }

    try:
        resp = requests.post(url, headers=headers, json=payload,
                             timeout=cfg["api"]["request_timeout_seconds"])
        if resp.status_code in (200, 201):
            result["status"] = "OK"
            logger.info(f"[access] ✅ Assigned {group_name} → {role} in workspace {workspace_id}")
        elif resp.status_code == 409:
            result["status"] = "ALREADY_EXISTS"
            logger.info(f"[access] ⏭ {group_name} already assigned in workspace {workspace_id}")
        else:
            result["status"] = f"FAILED_{resp.status_code}"
            result["error"] = resp.text[:200]
            logger.warning(f"[access] ⚠ {group_name} [{resp.status_code}]: {resp.text[:100]}")
    except Exception as e:
        result["status"] = "ERROR"
        result["error"] = str(e)
        logger.error(f"[access] ❌ {group_name}: {e}")

    return result


def run_assign_access():
    """Main access assignment loop."""
    logger.info("=" * 60)
    logger.info("FASE 3 — Step 3.5: User Access Assignment")
    logger.info(f"Mode: {'DRY RUN' if DRY_RUN else '⚡ LIVE'}")
    logger.info("=" * 60)

    matrix = load_access_matrix()
    results = []

    for row in matrix:
        result = assign_group(
            workspace_id=row["target_workspace_id"],
            group_object_id=row["group_object_id"],
            role=row["role"],
            group_name=row.get("group_display_name", row["group_object_id"]),
        )
        results.append(result)

    # Write audit log
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = os.path.join(cfg["project"]["output_dir"], f"access_log_{timestamp}.csv")

    if results:
        with open(log_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=results[0].keys())
            writer.writeheader()
            writer.writerows(results)

    ok = sum(1 for r in results if r["status"] == "OK")
    skipped = sum(1 for r in results if r["status"] in ("ALREADY_EXISTS", "SKIPPED_DRY_RUN"))
    failed = sum(1 for r in results if "FAILED" in r.get("status", "") or r["status"] == "ERROR")

    logger.info(f"\n[access] ===== ACCESS ASSIGNMENT SUMMARY =====")
    logger.info(f"[access] Total: {len(results)} | ✅ OK: {ok} | ⏭ Skipped: {skipped} | ❌ Failed: {failed}")
    logger.info(f"[access] Audit log → {log_path}")


if __name__ == "__main__":
    run_assign_access()


# ---------------------------------------------------------------------------
# Orchestration-facing function — called by pipelines/run_wave.py
# ---------------------------------------------------------------------------

import logging as _logging
import requests as _requests
from src.auth import get_headers as _get_headers
from src.utils.retry import api_post as _api_post

_log_access = _logging.getLogger(__name__)


_SKIPPED_CSV_FIELDNAMES = ["target_workspace_id", "group_object_id", "group_display_name", "role", "reason"]


def _resolve_target_ws_access(cfg: dict, workspace_id: str) -> str:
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


def run_access_assignment(cfg: dict, workspace_id: str, audit=None) -> None:
    """
    Assign workspace groups to target tenant for a single workspace.

    Idempotent — safe to re-run. No state parameter needed.
    Skips groups not found in target tenant (HTTP 400/404) with a warning.
    Dry-run: logs [DRY-RUN] lines, skips api_post calls.
    audit: Optional AuditWriter; skips logging when None.
    """
    csv_path = cfg.get("mappings", {}).get("user_access_csv", "mappings/user_access_matrix.csv")
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"User access matrix not found: {csv_path}")

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        all_rows = list(reader)
        missing = [c for c in ("target_workspace_id", "group_object_id", "group_display_name", "role")
                   if reader.fieldnames is None or c not in reader.fieldnames]
        if missing:
            raise FileNotFoundError(
                f"User access matrix CSV missing required column(s): {missing} — check {csv_path}"
            )

    target_workspace_id = _resolve_target_ws_access(cfg, workspace_id)
    rows = [r for r in all_rows if r.get("target_workspace_id") == target_workspace_id]

    if not rows:
        _log_access.info(
            "[access] No access rows for workspace %s (target: %s) — skipping",
            workspace_id, target_workspace_id,
        )
        return

    dry_run = cfg.get("api", {}).get("dry_run", True)
    target_base_url = cfg["target"]["base_url"]
    output_dir = cfg.get("project", {}).get("output_dir", "output")
    headers = _get_headers(cfg, tenant_key="target") if not dry_run else {}
    skipped = []

    if audit:
        audit.log(
            workspace_id=workspace_id,
            operation="access_assignment",
            http_method="POST",
            endpoint=f"/groups/{target_workspace_id}/users",
            response_code=0,
            result="stub",
        )

    for row in rows:
        group_id = row["group_object_id"]
        group_name = row.get("group_display_name", group_id)
        role = row["role"]

        if dry_run:
            _log_access.info(
                "[DRY-RUN] Would assign %s as %s to workspace %s",
                group_name, role, target_workspace_id,
            )
            continue

        url = f"{target_base_url}/groups/{target_workspace_id}/users"
        payload = {
            "identifier": group_id,
            "groupUserAccessRight": role,
            "principalType": "Group",
        }

        try:
            _api_post(url, headers=headers, cfg=cfg.get("api", {}), payload=payload)
            _log_access.info(
                "[access] Assigned %s as %s to workspace %s",
                group_name, role, target_workspace_id,
            )
        except _requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status == 404:
                _log_access.warning(
                    "Group %s not found in target tenant — skipped", group_name
                )
                skipped.append({
                    "target_workspace_id": target_workspace_id,
                    "group_object_id": group_id,
                    "group_display_name": group_name,
                    "role": role,
                    "reason": f"HTTP {status} — group not found in target tenant",
                })
            elif status == 400:
                _log_access.warning(
                    "Bad request assigning group %s (HTTP 400) — check payload or principalType",
                    group_name,
                )
                skipped.append({
                    "target_workspace_id": target_workspace_id,
                    "group_object_id": group_id,
                    "group_display_name": group_name,
                    "role": role,
                    "reason": "HTTP 400 — bad request; verify group_object_id and role are correct",
                })
            else:
                raise

    # Write skipped CSV (live mode only, only if any skipped)
    if skipped:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        os.makedirs(output_dir, exist_ok=True)
        skip_path = os.path.join(output_dir, f"access_skipped_{workspace_id}_{ts}.csv")
        with open(skip_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=_SKIPPED_CSV_FIELDNAMES)
            writer.writeheader()
            writer.writerows(skipped)
        _log_access.warning(
            "[access] %d group(s) skipped for workspace %s — see %s",
            len(skipped), workspace_id, skip_path,
        )
