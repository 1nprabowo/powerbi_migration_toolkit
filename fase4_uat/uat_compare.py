"""
fase4_uat/uat_compare.py — Source vs Target Metric Comparison (Stories 6.1, 6.2)
==================================================================================
Compares source and target dataset refresh-history counts per workspace to
validate that migration was successful. Attaches root-cause diagnostics to every row.

Known MVP limitation: refresh count is capped at 100 per dataset (API limit).
Comparison is symmetric — both sides capped the same way.
Future: replace with executeQueries for exact row counts.

How to call:
    from fase4_uat.uat_compare import run_uat
    rows = run_uat(cfg, workspace_id, state, rls_flags=rls_flags)
"""

import csv
import logging

from src.auth import get_headers
from src.utils.retry import api_get

log = logging.getLogger(__name__)


def _fetch_row_count(
    base_url: str,
    workspace_id: str,
    dataset_id: str,
    headers: dict,
    api_cfg: dict,
) -> int:
    """
    Return the number of refresh history entries for a dataset (capped at 100).

    MVP proxy for row count — see Known Limitation in story 6.1.
    Returns 0 on any API error (non-fatal).
    """
    try:
        data = api_get(
            f"{base_url}/groups/{workspace_id}/datasets/{dataset_id}/refreshes",
            headers=headers,
            cfg=api_cfg,
            params={"$top": 100},
        )
        return len(data.get("value", []))
    except Exception:
        log.debug("row count unavailable for dataset %s", dataset_id)
        return None


def _fetch_last_refresh(
    base_url: str,
    workspace_id: str,
    dataset_id: str,
    headers: dict,
    api_cfg: dict,
) -> str:
    """
    Return the endTime of the most recent refresh entry, or "UNKNOWN".

    Uses $top=1 — distinct from _fetch_row_count which uses $top=100.
    Do NOT reuse _fetch_row_count for this purpose — different intent, different param.
    Returns "UNKNOWN" on any exception — never raises.
    """
    try:
        data = api_get(
            f"{base_url}/groups/{workspace_id}/datasets/{dataset_id}/refreshes",
            headers=headers,
            cfg=api_cfg,
            params={"$top": 1},
        )
        value = data.get("value", [])
        if value:
            return value[0].get("endTime") or "UNKNOWN"
        return "UNKNOWN"
    except Exception:
        log.debug("last refresh unavailable for dataset %s", dataset_id)
        return "UNKNOWN"


def _lookup_connection_env(dataset_id: str, connection_csv_path: str) -> str:
    """
    Return the environment tag for a dataset from connection_mapping.csv.

    Returns "UNKNOWN" if:
    - File not found
    - CSV has no "environment" column (current schema does not include it — MVP gap)
    - No matching dataset_id row
    - environment value is empty
    """
    try:
        with open(connection_csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if "environment" not in (reader.fieldnames or []):
                return "UNKNOWN"
            for row in reader:
                if row.get("dataset_id") == dataset_id:
                    return row["environment"] or "UNKNOWN"
    except FileNotFoundError:
        pass
    return "UNKNOWN"


def _load_connection_env_map(connection_csv_path: str) -> dict:
    """
    Pre-load connection_mapping.csv into a {dataset_id: environment} dict.

    Returns an empty dict if the file is missing or lacks an "environment" or
    "dataset_id" column.
    Replaces per-dataset calls to _lookup_connection_env inside run_uat to reduce
    repeated full-file scans from O(datasets * rows) to O(rows) total.
    """
    result: dict = {}
    try:
        with open(connection_csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = reader.fieldnames or []
            if "environment" not in fieldnames or "dataset_id" not in fieldnames:
                return result
            for row in reader:
                ds_id = (row.get("dataset_id") or "").strip()
                if ds_id:
                    result[ds_id] = row.get("environment") or "UNKNOWN"
    except FileNotFoundError:
        pass
    return result


def run_uat(
    cfg: dict,
    workspace_id: str,
    state: dict,
    target_workspace_id: str = None,
    rls_flags: dict = None,
) -> list:
    """
    Compare source and target dataset states for a single workspace.

    Args:
        cfg:                  Full config dict.
        workspace_id:         Source workspace ID.
        state:                Wave state dict — must contain
                              state["workspaces"][workspace_id]["dataset_id_map"].
        target_workspace_id:  Target workspace ID. Defaults to workspace_id
                              when None (same ID in both tenants).
        rls_flags:            {dataset_id: True} mapping from generate_rls_remediation_csv.
                              None  → rls_email_flag = "UNKNOWN" (pre-flight skipped)
                              {}    → rls_email_flag = "NO" (clean scan)
                              {id: True} → rls_email_flag = "YES" for flagged datasets

    Returns:
        list[dict] — one row per source dataset with keys:
            dataset_id, dataset_name, source_value, target_value,
            tolerance_applied, result,
            last_refresh_source, last_refresh_target, connection_env, rls_email_flag
    """
    source_url = cfg.get("source", {}).get("base_url", "https://api.powerbi.com/v1.0/myorg")
    target_url = cfg.get("target", {}).get("base_url", "https://api.powerbi.com/v1.0/myorg")
    tgt_ws_id = target_workspace_id if target_workspace_id is not None else workspace_id
    tolerance_pct = cfg.get("uat", {}).get("tolerance_pct", 0)
    api_cfg = cfg.get("api", {})
    connection_csv = cfg.get("mappings", {}).get("connection_csv", "mappings/connection_mapping.csv")

    src_headers = get_headers(cfg, tenant_key="source")
    tgt_headers = get_headers(cfg, tenant_key="target")

    dataset_id_map = state["workspaces"][workspace_id]["dataset_id_map"]

    log.info(
        "UAT row-count proxy: refresh history count (capped at 100 per dataset, MVP limitation)"
    )

    ds_data = api_get(
        f"{source_url}/groups/{workspace_id}/datasets",
        headers=src_headers,
        cfg=api_cfg,
    )

    connection_env_map = _load_connection_env_map(connection_csv)

    rows = []
    for dataset in ds_data.get("value", []):
        ds_id = dataset.get("id")
        if not ds_id:
            log.warning("UAT: dataset with missing id in workspace %s, skipping", workspace_id)
            continue
        ds_name = dataset.get("name", ds_id)

        # --- diagnostics common to all rows ---
        last_refresh_src = _fetch_last_refresh(source_url, workspace_id, ds_id, src_headers, api_cfg)
        connection_env = connection_env_map.get(ds_id, "UNKNOWN")
        if rls_flags is None:
            rls_email_flag = "UNKNOWN"
        elif rls_flags.get(ds_id, False):
            rls_email_flag = "YES"
        else:
            rls_email_flag = "NO"

        target_ds_id = dataset_id_map.get(ds_id)
        if target_ds_id is None:
            rows.append({
                "dataset_id": ds_id,
                "dataset_name": ds_name,
                "source_value": None,
                "target_value": None,
                "tolerance_applied": tolerance_pct,
                "result": "FAIL (MISSING_IN_TARGET)",
                "last_refresh_source": last_refresh_src,
                "last_refresh_target": "UNKNOWN",
                "connection_env": connection_env,
                "rls_email_flag": rls_email_flag,
            })
            continue

        src_val = _fetch_row_count(source_url, workspace_id, ds_id, src_headers, api_cfg)
        tgt_val = _fetch_row_count(target_url, tgt_ws_id, target_ds_id, tgt_headers, api_cfg)
        last_refresh_tgt = _fetch_last_refresh(target_url, tgt_ws_id, target_ds_id, tgt_headers, api_cfg)

        if src_val is None or tgt_val is None:
            result = "FAIL (FETCH_ERROR)"
        elif src_val == tgt_val:
            result = "PASS"
        elif (
            tolerance_pct > 0
            and abs(src_val - tgt_val) / max(src_val, 1) <= tolerance_pct
        ):
            result = "PASS (within tolerance)"
        else:
            result = "FAIL"

        rows.append({
            "dataset_id": ds_id,
            "dataset_name": ds_name,
            "source_value": src_val,
            "target_value": tgt_val,
            "tolerance_applied": tolerance_pct,
            "result": result,
            "last_refresh_source": last_refresh_src,
            "last_refresh_target": last_refresh_tgt,
            "connection_env": connection_env,
            "rls_email_flag": rls_email_flag,
        })

    return rows
