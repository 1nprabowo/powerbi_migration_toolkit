"""
fase1_discovery/validators/check_rls.py
RLS DAX Audit — Email-Based Rule Detection (Stories 5.2, 5.3).

Scans RLS role DAX filter expressions for hardcoded email addresses.
Email addresses are NEVER logged at any level (NFR5).
"""
import csv
import re
import logging
from datetime import datetime, timezone
from pathlib import Path

from fase1_discovery.validators import ValidationResult
from src.auth import get_headers
from src.utils.retry import api_get

log = logging.getLogger(__name__)

EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

_CSV_FIELDNAMES = ["workspace_id", "dataset_id", "dataset_name", "role_name", "dax_expression", "recommendation"]
_RECOMMENDATION_TEMPLATE = (
    'Replace with: USERNAME() IN GROUPMEMBERS("{ad_group_name}")'
    " — ask your AD admin for the security group that includes the redacted email address"
)


def _collect_workspace_ids(cfg: dict) -> list:
    """Return workspace IDs to scan: wave-scoped or all waves."""
    wave_name = cfg.get("api", {}).get("wave")
    waves = cfg.get("waves", {})
    if wave_name:
        wave_cfg = waves.get(wave_name)
        if wave_cfg is None:
            log.warning("RLS audit: unknown wave %r — no workspaces to scan", wave_name)
            return []
        return list(dict.fromkeys(wave_cfg.get("workspace_ids", [])))
    # --validate-only without --wave: union of all waves
    ids = []
    for wave_info in waves.values():
        ids.extend(wave_info.get("workspace_ids", []))
    return list(dict.fromkeys(ids))  # deduplicate, preserve order


def _scan_rls_violations(cfg: dict) -> list:
    """
    Scan all workspace datasets for email-based RLS DAX filter expressions.

    Returns a list of dicts with keys:
        workspace_id, dataset_id, dataset_name, role_name, dax_expression

    Collects ALL violations (not early-return) so downstream consumers
    (check_rls_roles and generate_rls_remediation_csv) each see the full set.

    NFR5: raw dax_expression is stored in-memory only.
    It must never be logged and must be redacted before writing to any file.
    """
    source_url = cfg.get("source", {}).get("base_url", "https://api.powerbi.com/v1.0/myorg")
    workspace_ids = _collect_workspace_ids(cfg)
    headers = get_headers(cfg, tenant_key="source")
    api_cfg = cfg.get("api", {})

    violations = []
    for workspace_id in workspace_ids:
        ds_data = api_get(
            f"{source_url}/groups/{workspace_id}/datasets",
            headers=headers,
            cfg=api_cfg,
        )
        for dataset in ds_data.get("value", []):
            ds_id = dataset.get("id")
            if not ds_id:
                log.warning("RLS audit: dataset with missing id in workspace %s, skipping", workspace_id)
                continue
            ds_name = dataset.get("name", ds_id)

            roles_data = api_get(
                f"{source_url}/groups/{workspace_id}/datasets/{ds_id}/roles",
                headers=headers,
                cfg=api_cfg,
            )
            roles = roles_data.get("value", [])
            log.info("RLS audit: %s — %d roles checked", ds_id, len(roles))

            for role in roles:
                role_name = role.get("name", "")
                for perm in role.get("tablePermissions") or []:
                    expr = perm.get("filterExpression") or ""
                    if EMAIL_PATTERN.search(expr):
                        # NFR5: do NOT log expr or the matched email
                        violations.append({
                            "workspace_id": workspace_id,
                            "dataset_id": ds_id,
                            "dataset_name": ds_name,
                            "role_name": role_name,
                            "dax_expression": expr,
                        })

    return violations


def check_rls_roles(cfg: dict) -> ValidationResult:
    """
    Audit RLS DAX filter expressions for email-based rules.

    Wave-scoped when cfg["api"]["wave"] is set; full-tenant otherwise.
    NFR5: email addresses must never appear in any log output.
    """
    violations = _scan_rls_violations(cfg)
    if violations:
        v = violations[0]
        count = len(violations)
        return ValidationResult(
            name="check_rls_roles",
            passed=False,
            severity="error",
            message=(
                f"{count} email-based RLS rule(s) found."
                f" First: dataset '{v['dataset_name']}', role '{v['role_name']}'."
                f" Replace with AD group membership checks."
            ),
        )
    return ValidationResult(
        name="check_rls_roles",
        passed=True,
        severity="warning",
        message="RLS audit complete — no email-based rules found",
    )


def generate_rls_remediation_csv(cfg: dict, output_dir: str = "output") -> "tuple[Path | None, dict]":
    """
    Generate a remediation CSV for all email-based RLS violations (FR25).

    Writes {output_dir}/rls_remediation_{ts}.csv with columns:
        dataset_id, dataset_name, role_name, dax_expression, recommendation

    Emails are redacted to [REDACTED_EMAIL] in dax_expression (NFR5).

    Returns:
        (csv_path, rls_flags) where:
          - csv_path is the Path written, or None if no violations found
          - rls_flags is {dataset_id: True} for every dataset with at least one violation
    """
    violations = _scan_rls_violations(cfg)
    rls_flags = {v["dataset_id"]: True for v in violations}
    if not violations:
        return None, {}

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = Path(output_dir) / f"rls_remediation_{ts}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_FIELDNAMES)
        writer.writeheader()
        for v in violations:
            redacted_expr = EMAIL_PATTERN.sub("[REDACTED_EMAIL]", v["dax_expression"])
            writer.writerow({
                "workspace_id": v["workspace_id"],
                "dataset_id": v["dataset_id"],
                "dataset_name": v["dataset_name"],
                "role_name": v["role_name"],
                "dax_expression": redacted_expr,
                "recommendation": _RECOMMENDATION_TEMPLATE,
            })

    log.info("RLS remediation CSV written: %s (%d rules)", out_path, len(violations))
    return out_path, rls_flags
