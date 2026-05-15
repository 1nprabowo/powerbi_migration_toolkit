"""
fase1_discovery/list_artifacts.py — Detailed Artifact Listing
==============================================================
FASE 1 — Source Tenant Artifact Discovery

What this does:
    Calls Power BI REST API to enumerate every workspace, report, and
    dataset/semantic model in the SOURCE tenant, then writes one row per
    artifact to a timestamped CSV in output/.

Output CSV columns:
    workspace_id, workspace_name, workspace_type,
    artifact_type, artifact_id, artifact_name,
    dataset_id (for reports — the bound dataset),
    is_certified, endorsement, configured_by, created_date, modified_date

How to run:
    python -m fase1_discovery.list_artifacts
    python -m fase1_discovery.list_artifacts --config config/config.yaml
    python -m fase1_discovery.list_artifacts --workspace-filter ws-id-1 ws-id-2
"""

import argparse
import csv
import logging
import os
import sys
from datetime import datetime

from src.auth import get_headers
from src.config import apply_defaults, load_yaml, validate_config
from src.utils.retry import api_get

log = logging.getLogger(__name__)

_CSV_COLUMNS = [
    "workspace_id",
    "workspace_name",
    "workspace_type",
    "artifact_type",       # workspace | report | dataset
    "artifact_id",
    "artifact_name",
    "dataset_id",          # bound dataset id (reports only)
    "is_certified",        # datasets only
    "endorsement",         # datasets only
    "configured_by",       # datasets only
    "created_date",
    "modified_date",
]


# ---------------------------------------------------------------------------
# Fetch helpers
# ---------------------------------------------------------------------------

def _fetch_all_workspaces(cfg: dict, admin: bool = False) -> list:
    base_url = cfg["source"]["base_url"]
    headers = get_headers(cfg, tenant_key="source")
    if admin:
        url = f"{base_url}/admin/groups"
        params = {"$top": 100, "$skip": 0}
    else:
        url = f"{base_url}/groups"
        params = {"$top": 100, "$skip": 0}
    result = []
    while True:
        batch = api_get(url, headers=headers, cfg=cfg["api"], params=params).get("value", [])
        result.extend(batch)
        if len(batch) < 100:
            break
        params["$skip"] += 100
    return result


def _fetch_reports(cfg: dict, workspace_id: str, admin: bool = False) -> list:
    base_url = cfg["source"]["base_url"]
    headers = get_headers(cfg, tenant_key="source")
    endpoint = f"{base_url}/admin/groups/{workspace_id}/reports" if admin else f"{base_url}/groups/{workspace_id}/reports"
    return api_get(
        endpoint,
        headers=headers, cfg=cfg["api"],
    ).get("value", [])


def _fetch_datasets(cfg: dict, workspace_id: str, admin: bool = False) -> list:
    base_url = cfg["source"]["base_url"]
    headers = get_headers(cfg, tenant_key="source")
    endpoint = f"{base_url}/admin/groups/{workspace_id}/datasets" if admin else f"{base_url}/groups/{workspace_id}/datasets"
    return api_get(
        endpoint,
        headers=headers, cfg=cfg["api"],
    ).get("value", [])


# ---------------------------------------------------------------------------
# Row builders
# ---------------------------------------------------------------------------

def _workspace_row(ws: dict) -> dict:
    return {
        "workspace_id": ws.get("id", ""),
        "workspace_name": ws.get("name", ""),
        "workspace_type": ws.get("type", "Workspace"),
        "artifact_type": "workspace",
        "artifact_id": ws.get("id", ""),
        "artifact_name": ws.get("name", ""),
        "dataset_id": "",
        "is_certified": "",
        "endorsement": "",
        "configured_by": "",
        "created_date": "",
        "modified_date": "",
    }


def _report_row(ws: dict, rpt: dict) -> dict:
    return {
        "workspace_id": ws.get("id", ""),
        "workspace_name": ws.get("name", ""),
        "workspace_type": ws.get("type", "Workspace"),
        "artifact_type": "report",
        "artifact_id": rpt.get("id", ""),
        "artifact_name": rpt.get("name", ""),
        "dataset_id": rpt.get("datasetId", ""),
        "is_certified": "",
        "endorsement": "",
        "configured_by": "",
        "created_date": rpt.get("createdDateTime", ""),
        "modified_date": rpt.get("modifiedDateTime", ""),
    }


def _dataset_row(ws: dict, ds: dict) -> dict:
    endorsement_info = ds.get("endorsementDetails", {}) or {}
    endorsement = endorsement_info.get("endorsement", "")
    is_certified = str(endorsement == "Certified").lower()
    return {
        "workspace_id": ws.get("id", ""),
        "workspace_name": ws.get("name", ""),
        "workspace_type": ws.get("type", "Workspace"),
        "artifact_type": "dataset",
        "artifact_id": ds.get("id", ""),
        "artifact_name": ds.get("name", ""),
        "dataset_id": ds.get("id", ""),
        "is_certified": is_certified,
        "endorsement": endorsement,
        "configured_by": ds.get("configuredBy", ""),
        "created_date": ds.get("createdDate", ""),
        "modified_date": ds.get("ContentProviderType", ""),  # API does not expose modified_date for datasets directly
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_list_artifacts(cfg: dict, workspace_filter: list = None, admin: bool = False) -> str:
    """
    Enumerate all workspaces, reports, and datasets from the source tenant
    and write a flat per-artifact CSV.

    Args:
        cfg: Validated config dict.
        workspace_filter: Optional list of workspace IDs to include.
                          If None or empty, all non-personal workspaces are included.
        admin: Use Power BI Admin API endpoints (/admin/groups) to see all
               workspaces regardless of SP membership. Requires the tenant
               admin to have enabled "Service principals can use read-only
               Power BI admin APIs" in the Admin portal → Tenant settings.

    Returns:
        Path to the written CSV file.
    """
    log.info("=" * 60)
    log.info("FASE 1 — Source Artifact Listing%s", " [ADMIN API]" if admin else "")
    log.info("=" * 60)

    workspaces = _fetch_all_workspaces(cfg, admin=admin)
    log.info("[list_artifacts] %d workspaces found", len(workspaces))

    # Apply workspace filter (CLI or config scope.workspace_filter)
    filter_ids = set(workspace_filter or cfg.get("scope", {}).get("workspace_filter") or [])
    if filter_ids:
        workspaces = [w for w in workspaces if w.get("id") in filter_ids]
        log.info("[list_artifacts] Filtered to %d workspaces", len(workspaces))

    rows = []
    report_total = dataset_total = 0

    for ws in workspaces:
        ws_id = ws.get("id")
        ws_type = ws.get("type", "Workspace")

        if ws_type == "PersonalGroup":
            log.info("[list_artifacts] SKIP personal workspace %s", ws.get("name"))
            continue

        # Workspace row
        rows.append(_workspace_row(ws))

        try:
            reports = _fetch_reports(cfg, ws_id, admin=admin)
            datasets = _fetch_datasets(cfg, ws_id, admin=admin)
        except Exception as exc:
            log.warning("[list_artifacts] workspace %s fetch failed: %s", ws_id, exc)
            continue

        for rpt in reports:
            rows.append(_report_row(ws, rpt))
        for ds in datasets:
            rows.append(_dataset_row(ws, ds))

        report_total += len(reports)
        dataset_total += len(datasets)
        log.info(
            "[list_artifacts] workspace %s (%s): %d reports, %d datasets",
            ws.get("name"), ws_id, len(reports), len(datasets),
        )

    out_dir = cfg["project"]["output_dir"]
    os.makedirs(out_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(out_dir, f"source_artifacts_{timestamp}.csv")

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    log.info(
        "[list_artifacts] Done — %d workspaces, %d reports, %d datasets → %s",
        len([r for r in rows if r["artifact_type"] == "workspace"]),
        report_total, dataset_total, out_path,
    )
    return out_path


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="List all workspaces, reports, and datasets from the source tenant",
    )
    p.add_argument(
        "--config", default="config/config.yaml", metavar="PATH",
        help="Path to config.yaml (default: config/config.yaml)",
    )
    p.add_argument(
        "--workspace-filter", nargs="+", metavar="WS_ID",
        help="One or more workspace IDs to include (overrides scope.workspace_filter in config)",
    )
    p.add_argument(
        "--admin", action="store_true", default=False,
        help="Use Power BI Admin API (/admin/groups) to enumerate all workspaces. "
             "Requires 'Service principals can use read-only Power BI admin APIs' "
             "enabled in the tenant Admin portal.",
    )
    return p


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    args = _build_parser().parse_args()
    cfg = apply_defaults(load_yaml(args.config))
    validate_config(cfg)
    out = run_list_artifacts(cfg, workspace_filter=args.workspace_filter, admin=args.admin)
    print(f"Artifacts written to: {out}")
    sys.exit(0)
