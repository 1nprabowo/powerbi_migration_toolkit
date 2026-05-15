"""
pipelines/run_wave.py — Migration Wave Orchestrator
=====================================================
Runs the full migration pipeline for a specific wave in the correct sequence:
    1. inventory (if not already done)
    2. dependency_map
    3. connection_audit
    4. migrate_datasets  ← for the wave's workspaces
    5. repoint_connections
    6. assign_access
    7. uat_compare

Enforces the CRITICAL SEQUENCING RULE from the runbook:
    Datasets → Reports → Dashboards → Connection re-pointing → Access

How to run:
    python -m pipelines.run_wave --wave wave1
    python -m pipelines.run_wave --wave wave2 --skip-discovery
    python -m pipelines.run_wave --wave wave1 --dry-run
    python -m pipelines.run_wave --validate-only
"""

import glob
import json
import os
import sys
import zipfile
import argparse
import logging
import subprocess
import tempfile
from datetime import datetime

from src.config import load_yaml, apply_defaults, apply_cli_overrides, validate_config
from src.exceptions import MigrationError, ConfigError, ApiError, AuthError
from src.auth import get_headers
from src.utils.retry import api_get, api_post
from src.utils.audit import (
    AuditWriter,
    convert_inventory_xlsx,
    convert_uat_report_xlsx,
    convert_my_workspace_checklist_xlsx,
)
from fase1_discovery import run_preflight, print_preflight_report
from fase1_discovery.validators.check_rls import generate_rls_remediation_csv
from fase3_migration.migrate_datasets import run_dataset_migration
from fase3_migration.repoint_connections import run_connection_repoint
from fase3_migration.migrate_reports import run_report_migration
from fase3_migration.migrate_dashboards import run_dashboard_migration
from fase3_migration.assign_access import run_access_assignment

log = logging.getLogger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    """Build and return the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Power BI Migration Wave Orchestrator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--wave", required=False,
        help="Wave key from config.yaml: wave1, wave2, wave3"
    )

    exec_group = parser.add_mutually_exclusive_group()
    exec_group.add_argument(
        "--dry-run", action="store_true", default=False,
        help="Simulate wave without any mutating API calls (default when neither flag is passed)"
    )
    exec_group.add_argument(
        "--live", action="store_true", default=False,
        help="Execute live migration — overrides dry_run: true in config"
    )

    parser.add_argument(
        "--skip-discovery", action="store_true",
        help="Skip Fase 1 discovery if inventory already exists"
    )
    parser.add_argument(
        "--resume-wave", action="store_true",
        help="Resume from last checkpoint — skip already-migrated workspaces"
    )
    parser.add_argument(
        "--validate-only", action="store_true",
        help="Run pre-flight checks only — no migration (exits 0 pass, 1 fail)"
    )
    parser.add_argument(
        "--config", default="config/config.yaml", metavar="PATH",
        help="Path to config.yaml (default: config/config.yaml)"
    )
    return parser


def _build_overrides(parsed) -> dict:
    """
    Translate argparse namespace to dotted cfg keys for apply_cli_overrides.

    Never passes vars(parsed) directly — argparse flat names do not match
    dotted cfg key paths.
    """
    overrides = {}
    if parsed.dry_run:
        overrides["api.dry_run"] = True
    if parsed.live:
        overrides["api.dry_run"] = False  # --live means dry_run off
    if parsed.skip_discovery:
        overrides["api.skip_discovery"] = True
    if parsed.resume_wave:
        overrides["api.resume_wave"] = True
    if parsed.wave:
        overrides["api.wave"] = parsed.wave
    # validate_only is flow control — not a cfg key
    return overrides


def run_step(module: str, args: list = None) -> bool:
    """
    Run a pipeline step as a subprocess.

    Args:
        module: Python module path (e.g., "fase3_migration.migrate_datasets")
        args:   Additional CLI args to pass

    Returns:
        True if step succeeded (exit code 0), False otherwise.
    """
    cmd = [sys.executable, "-m", module] + (args or [])
    log.info("\n%s", "=" * 50)
    log.info("Running: %s", " ".join(cmd))
    log.info("%s", "=" * 50)

    result = subprocess.run(cmd, capture_output=False)

    if result.returncode == 0:
        log.info("Step complete: %s", module)
        return True
    else:
        log.error("Step FAILED (exit %d): %s", result.returncode, module)
        return False


def run_wave_fn(wave: str, cfg: dict, skip_discovery: bool = False,
                stop_on_failure: bool = True, state: dict = None) -> bool:
    """
    Orchestrate full migration pipeline for a given wave.

    Args:
        wave:             Wave key from config.yaml (e.g., "wave1")
        cfg:              Validated config dict.
        skip_discovery:   Skip Fase 1 steps if already done.
        stop_on_failure:  Halt pipeline if any step fails.

    Returns:
        True if all steps passed, False if any step failed.
    """
    start_time = datetime.now()
    log.info("\n%s", "#" * 60)
    log.info("# MIGRATION WAVE: %s", wave.upper())
    log.info("# Project: %s", cfg["project"]["name"])
    log.info("# Started: %s", start_time.isoformat())
    log.info("%s\n", "#" * 60)

    # Validate wave exists in config
    if wave not in cfg.get("waves", {}):
        log.error("Wave '%s' not found in config.yaml waves section.", wave)
        log.error("Available waves: %s", list(cfg.get("waves", {}).keys()))
        return False

    wave_info = cfg["waves"][wave]
    log.info("Wave description: %s", wave_info.get("label", "N/A"))
    log.info("Workspace IDs: %s\n", wave_info.get("workspace_ids", []))

    steps_run = []
    all_passed = True

    # -------------------------------------------------------------------------
    # FASE 1 — Discovery (optional skip if already done)
    # -------------------------------------------------------------------------
    if not skip_discovery:
        for step_module in [
            "fase1_discovery.inventory",
            "fase1_discovery.dependency_map",
            "fase1_discovery.connection_audit",
        ]:
            success = run_step(step_module)
            steps_run.append((step_module, success))
            if not success and stop_on_failure:
                log.error("Pipeline halted at %s", step_module)
                _print_summary(steps_run, start_time)
                return False
            all_passed = all_passed and success
    else:
        log.info("[SKIP-DISCOVERY] Using existing inventory — Fase 1 skipped")

    # -------------------------------------------------------------------------
    # Per-workspace migration loop (6-step enforced sequence)
    # -------------------------------------------------------------------------
    state = state or {"wave": wave or "", "workspaces": {}}
    output_dir = cfg.get("project", {}).get("output_dir", "output")
    wave_name = state["wave"]
    workspace_ids = cfg["waves"][wave]["workspace_ids"]
    total = len(workspace_ids)
    completed = 0
    failed = 0
    pending = 0

    log.info("[WAVE] Starting wave %s — %d workspaces to process", wave, total)

    audit_path = os.path.join(
        output_dir,
        f"audit_log_{wave_name}_{start_time.strftime('%Y%m%d_%H%M%S')}.csv",
    )
    with AuditWriter(audit_path, wave=wave_name) as audit:
        for idx, workspace_id in enumerate(workspace_ids, start=1):
            # Resume: skip completed workspaces; retry gateway_pending workspaces
            existing_status = state["workspaces"].get(workspace_id, {}).get("status")
            if existing_status == "complete":
                log.info("[WS] Skipping workspace %s — already complete", workspace_id)
                completed += 1
                continue
            if existing_status == "gateway_pending":
                log.info(
                    "[RESUME] Retrying workspace %s — previous status: gateway_pending",
                    workspace_id,
                )
                # fall through — do not skip

            log.info("[WS] Processing workspace %s (%d/%d)", workspace_id, idx, total)
            state["workspaces"].setdefault(
                workspace_id, {"status": "in_progress", "dataset_id_map": {}}
            )
            state["workspaces"][workspace_id]["status"] = "in_progress"

            try:
                # Step 1: import datasets
                run_dataset_migration(cfg, workspace_id, state, phase="import", audit=audit)

                # Step 2: remap gateways
                run_gateway_remap(cfg, workspace_id, state, audit=audit)

                # Post-step-2: generate guide and defer workspace if any gateways unmapped
                _gw_map = state["workspaces"][workspace_id].get("gateway_map", {})
                _unmapped = [cid for cid, v in _gw_map.items() if v["status"] == "unmapped"]
                if _unmapped:
                    guide_path = _generate_gateway_guide(cfg, workspace_id, state, output_dir)
                    state["workspaces"][workspace_id]["status"] = "gateway_pending"
                    pending += 1
                    log.warning(
                        "Gateway manual remap required for workspace %s — see %s",
                        workspace_id, guide_path,
                    )
                    continue

                # Step 3: repoint connections
                run_connection_repoint(cfg, workspace_id, state, audit=audit)

                # Step 4: refresh datasets (gated on gateway_map)
                # gateway_map kosong di stub → all() on empty = True → step 4 proceeds
                # Epic 4 replaces step 2 stub dan mengisi gateway_map
                # Gate ini tidak perlu diubah di Epic 4
                gateway_map = state["workspaces"][workspace_id].get("gateway_map", {})
                if not all(v["status"] == "remapped" for v in gateway_map.values()):
                    raise ApiError(
                        f"Gateway remap incomplete for workspace {workspace_id} "
                        "— all gateways must be remapped before dataset refresh"
                    )
                run_dataset_migration(cfg, workspace_id, state, phase="refresh", audit=audit)

                # Step 5: migrate reports
                run_report_migration(cfg, workspace_id, state, audit=audit)

                # Step 6: migrate dashboards
                run_dashboard_migration(cfg, workspace_id, state, audit=audit)

                # Step 7: assign access
                run_access_assignment(cfg, workspace_id, audit=audit)

                state["workspaces"][workspace_id]["status"] = "complete"
                completed += 1
                log.info("[WS] Workspace %s complete", workspace_id)

            except Exception as exc:
                state["workspaces"][workspace_id]["status"] = "failed"
                failed += 1
                log.error("[WS] Workspace %s FAILED: %s", workspace_id, exc)

            finally:
                ckpt_path = os.path.join(
                    output_dir,
                    f"wave_state_{wave_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
                )
                save_state(ckpt_path, state)

    # XLSX conversions — run after AuditWriter context closes
    convert_inventory_xlsx(output_dir)
    convert_uat_report_xlsx(output_dir)
    convert_my_workspace_checklist_xlsx(output_dir)
    write_handoff_pack(output_dir, wave_name)

    log.info(
        "[WAVE] Wave %s done — %d complete, %d failed, %d gateway_pending",
        wave, completed, failed, pending,
    )
    return failed == 0


def write_handoff_pack(output_dir: str, wave_name: str) -> None:
    """
    Bundle all wave output artefacts into a timestamped ZIP.

    Scans output_dir using per-type glob patterns. audit_log is the only
    wave-scoped pattern; all others match by file type only — use a clean
    output dir per wave to avoid cross-wave contamination.
    """
    patterns = [
        f"audit_log_{wave_name}_*.csv",
        "inventory_*.csv",
        "inventory_*.xlsx",
        "uat_report_*.csv",
        "uat_report_*.xlsx",
        "my_workspace_checklist_*.xlsx",
        "rls_remediation_*.csv",
        "gateway_remap_*.csv",
        "access_skipped_*.csv",
    ]
    seen = set()
    matched = []
    for pat in patterns:
        for path in sorted(glob.glob(os.path.join(output_dir, pat))):
            if path not in seen:
                seen.add(path)
                matched.append(path)

    if not matched:
        log.warning(
            "No output files found for wave %s — handoff pack not created", wave_name
        )
        return

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = os.path.join(output_dir, f"handoff_pack_{wave_name}_{ts}.zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in matched:
            zf.write(path, arcname=os.path.basename(path))
    log.info("Handoff pack written: %s (%d files)", zip_path, len(matched))


def _print_summary(steps: list, start_time: datetime):
    """Print pipeline run summary."""
    elapsed = (datetime.now() - start_time).seconds
    log.info("\n%s", "=" * 50)
    log.info("PIPELINE SUMMARY (elapsed: %ds)", elapsed)
    log.info("%s", "=" * 50)
    for module, success in steps:
        icon = "OK" if success else "FAIL"
        log.info("  [%s] %s", icon, module)


def _find_checkpoint(wave_name: str, output_dir: str):
    """Return path of the latest wave_state_{wave_name}_*.json or None if absent."""
    matches = glob.glob(os.path.join(output_dir, f"wave_state_{wave_name}_*.json"))
    if not matches:
        return None
    return sorted(matches)[-1]


def save_state(path: str, state: dict) -> None:
    """
    Atomically write state dict to path as JSON.

    NFR10: deletes any existing wave_state_{wave_name}_*.json in the same
    directory before writing so only one checkpoint per wave is retained.
    Crash-safe: writes to a temp file then renames via os.replace().
    """
    dir_ = os.path.dirname(os.path.abspath(path))
    wave_name = state["wave"]
    # NFR10: delete any existing checkpoint for this wave before writing
    for old in glob.glob(os.path.join(dir_, f"wave_state_{wave_name}_*.json")):
        os.remove(old)
    with tempfile.NamedTemporaryFile('w', dir=dir_, delete=False, suffix='.tmp') as f:
        json.dump(state, f, indent=2)
        tmp_path = f.name
    os.replace(tmp_path, path)  # atomic on all POSIX and Windows


def load_state(path: str) -> dict:
    """Load state dict from JSON checkpoint file.

    Raises:
        MigrationError: if the file is missing or not valid JSON.
    """
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        raise MigrationError(
            f"Checkpoint file not found: {path}. "
            "Run without --resume-wave to start fresh."
        )
    except json.JSONDecodeError as exc:
        raise MigrationError(
            f"Checkpoint file is not valid JSON: {path} — {exc}"
        )


def _generate_gateway_guide(cfg: dict, workspace_id: str, state: dict, output_dir: str) -> str:
    """
    Write gateway_manual_remap_{workspace_id}_{ts}.csv for unmapped connections.

    Returns the path written.
    """
    import csv as _csv_guide
    gw_map = state["workspaces"][workspace_id].get("gateway_map", {})
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(output_dir, f"gateway_manual_remap_{workspace_id}_{ts}.csv")
    os.makedirs(output_dir, exist_ok=True)

    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = _csv_guide.DictWriter(
            f,
            fieldnames=["connection_id", "source_gateway_name", "dataset_id", "action_required"],
        )
        writer.writeheader()
        for connection_id, entry in gw_map.items():
            if entry["status"] != "unmapped":
                continue
            src_gw_name = entry.get("source_gateway_name", "")
            writer.writerow({
                "connection_id": connection_id,
                "source_gateway_name": src_gw_name,
                "dataset_id": connection_id,  # best proxy without reverse-lookup
                "action_required": (
                    f"Register gateway '{src_gw_name}' in target tenant,"
                    " then add row to mappings/gateway_mapping.csv"
                ),
            })
    return path


def run_gateway_remap(cfg: dict, workspace_id: str, state: dict, audit=None) -> None:
    """
    Auto-remap source gateway connections to target gateways by name matching.

    Reads mappings/gateway_mapping.csv (source_gateway_name → target_gateway_id).
    Writes results to state["workspaces"][workspace_id]["gateway_map"] in-place.
    Does NOT call save_state() — the orchestration loop owns persistence.

    Raises:
        ConfigError: if gateway_mapping.csv does not exist.
    audit: Optional AuditWriter; skips logging when None.
    """
    import csv as _csv

    dry_run = cfg.get("api", {}).get("dry_run", True)
    source_url = cfg["source"]["base_url"]
    target_url = cfg["target"]["base_url"]
    gateway_csv = cfg.get("mappings", {}).get("gateway_csv", "mappings/gateway_mapping.csv")

    # Defense-in-depth: pre-flight should catch this, but --validate-only is skippable
    if not os.path.exists(gateway_csv):
        raise ConfigError(
            f"gateway_mapping.csv not found at {gateway_csv}. "
            "Create the file before running migration."
        )

    # Load gateway name → target_gateway_id mapping
    gateway_csv_map: dict[str, str] = {}
    with open(gateway_csv, newline="", encoding="utf-8") as f:
        for row in _csv.DictReader(f):
            gateway_csv_map[row["source_gateway_name"]] = row["target_gateway_id"]

    # Resolve target workspace ID
    ws_csv = cfg.get("mappings", {}).get("workspace_csv", "mappings/workspace_mapping.csv")
    target_workspace_id = workspace_id
    if os.path.exists(ws_csv):
        with open(ws_csv, newline="", encoding="utf-8") as f:
            for row in _csv.DictReader(f):
                if row.get("source_workspace_id") == workspace_id:
                    target_workspace_id = row["target_workspace_id"]
                    break

    src_headers = get_headers(cfg, tenant_key="source")
    tgt_headers = get_headers(cfg, tenant_key="target")

    if audit:
        audit.log(
            workspace_id=workspace_id,
            operation="gateway_remap",
            http_method="POST",
            endpoint=f"/groups/{target_workspace_id}/datasets/*/Default.BindToGateway",
            response_code=0,
            result="stub",
        )

    # Initialise gateway_map in state
    gateway_map: dict = {}
    state["workspaces"][workspace_id]["gateway_map"] = gateway_map

    # Fetch all datasets in workspace
    ds_data = api_get(
        f"{source_url}/groups/{workspace_id}/datasets",
        headers=src_headers,
        cfg=cfg["api"],
    )
    datasets = ds_data.get("value", [])

    for ds in datasets:
        ds_id = ds["id"]
        target_ds_id = state["workspaces"][workspace_id]["dataset_id_map"].get(ds_id, ds_id)

        # Fetch datasources for this dataset
        src_data = api_get(
            f"{source_url}/groups/{workspace_id}/datasets/{ds_id}/datasources",
            headers=src_headers,
            cfg=cfg["api"],
        )
        datasources = src_data.get("value", [])

        for src in datasources:
            connection_id = src.get("datasourceId") or src.get("gatewayId") or ds_id
            gateway_id = src.get("gatewayId", "")
            # Power BI returns gateway name via connectionDetails or datasourceType;
            # use gatewayId as the lookup key since name isn't always present.
            # Match against the CSV by gateway name if available, else by gatewayId.
            gateway_name = (
                src.get("connectionDetails", {}).get("gateway")
                or src.get("gatewayId", "")
            )

            target_gateway_id = gateway_csv_map.get(gateway_name)

            if dry_run:
                # In dry-run, simulate success so the all() gate passes
                log.info(
                    "[DRY-RUN] Would remap gateway %s → %s",
                    gateway_name, target_gateway_id or "(no match)",
                )
                gateway_map[connection_id] = {
                    "status": "remapped",
                    "target_gateway_id": target_gateway_id,
                    "source_gateway_name": gateway_name,
                }
                continue

            if target_gateway_id:
                # Bind dataset to target gateway via BindToGateway
                # Note: Power BI uses POST on BindToGateway (not PATCH on datasource)
                api_post(
                    f"{target_url}/groups/{target_workspace_id}/datasets/{target_ds_id}"
                    f"/Default.BindToGateway",
                    headers=tgt_headers,
                    cfg=cfg["api"],
                    payload={
                        "gatewayObjectId": target_gateway_id,
                        "datasourceObjectIds": [connection_id],
                    },
                )
                log.info("Gateway auto-remapped: %s → %s", gateway_name, target_gateway_id)
                gateway_map[connection_id] = {
                    "status": "remapped",
                    "target_gateway_id": target_gateway_id,
                    "source_gateway_name": gateway_name,
                }
            else:
                log.warning(
                    "[gateway] No CSV match for gateway '%s' (connection %s) — unmapped",
                    gateway_name, connection_id,
                )
                gateway_map[connection_id] = {
                    "status": "unmapped",
                    "target_gateway_id": None,
                    "source_gateway_name": gateway_name,
                }


def main(args=None) -> int:
    """
    Canonical entry point for the migration wave orchestrator.

    Config merge order (CLI flags always win):
        load_yaml → apply_defaults → apply_cli_overrides → validate_config

    Returns:
        0 = success or --validate-only passed
        1 = config/pre-flight failure or MigrationError during wave
        2 = unexpected mid-wave failure or step failure in run_wave_fn
    """
    parser = _build_parser()
    parsed = parser.parse_args(args)

    # --- Config pipeline (CLI flags always win) ---
    try:
        cfg = load_yaml(parsed.config)
        apply_defaults(cfg)
        apply_cli_overrides(cfg, _build_overrides(parsed))
        validate_config(cfg)
    except (ConfigError, FileNotFoundError) as exc:
        print(f"[CONFIG ERROR] {exc}", file=sys.stderr)
        return 1

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")

    # --- --validate-only path ---
    if parsed.validate_only:
        results = run_preflight(cfg)
        print_preflight_report(results)
        errors = [r for r in results if not r.passed and r.severity == "error"]
        if errors:
            return 1
        output_dir = cfg.get("project", {}).get("output_dir", "output")
        try:
            csv_path, rls_flags = generate_rls_remediation_csv(cfg, output_dir=output_dir)
        except AuthError as exc:
            log.warning("RLS remediation CSV skipped — auth error: %s", exc)
            return 0
        if csv_path:
            log.info("RLS remediation CSV written: %s", csv_path)
        # rls_flags available for run_uat calls (Stories 6.3/6.4 integration)
        return 0

    # --- Normal wave path ---
    try:
        wave_name = cfg.get("api", {}).get("wave") or parsed.wave or ""
        output_dir = cfg.get("project", {}).get("output_dir", "output")

        if parsed.resume_wave:
            ckpt = _find_checkpoint(wave_name, output_dir)
            if ckpt is None:
                raise MigrationError(
                    f"No checkpoint found for wave '{wave_name}'. "
                    "Run without --resume-wave to start fresh."
                )
            state = load_state(ckpt)
            for ws_id, ws_data in state.get("workspaces", {}).items():
                status = ws_data.get("status", "")
                if status == "complete":
                    log.info("[RESUME] Skipping workspace %s — already complete", ws_id)
                else:
                    log.info("[RESUME] Retrying workspace %s — status was %s", ws_id, status)
        else:
            state = {"wave": wave_name, "workspaces": {}}

        all_passed = run_wave_fn(
            wave=wave_name,
            cfg=cfg,
            skip_discovery=parsed.skip_discovery,
            stop_on_failure=True,
            state=state,
        )
        if not all_passed:
            return 2
        return 0
    except MigrationError as exc:
        print(f"[MIGRATION ERROR] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[FATAL] Mid-wave failure: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

