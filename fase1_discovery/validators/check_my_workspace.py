"""
fase1_discovery/validators/check_my_workspace.py
Reads the latest inventory_*.csv, counts PersonalGroup rows, and writes
a my_workspace_checklist_<ts>.csv if any are found.
Exclusion is automatic (not an error) — severity is always "warning".
"""
import csv
import glob
import os
from datetime import datetime

from fase1_discovery.validators import ValidationResult

_CHECKLIST_COLUMNS = ["workspace_id", "workspace_name", "type"]


def check_my_workspace_exclusion(cfg: dict) -> ValidationResult:
    output_dir = cfg["project"]["output_dir"]
    pattern = os.path.join(output_dir, "inventory_*.csv")
    files = sorted(glob.glob(pattern))

    if not files:
        return ValidationResult(
            name="check_my_workspace_exclusion",
            passed=True,
            message="No inventory found — run Fase 1 inventory first. My Workspace check skipped.",
            severity="warning",
        )

    latest = files[-1]
    personal_rows = []
    with open(latest, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("is_personal_workspace") == "True":
                personal_rows.append(row)

    if not personal_rows:
        return ValidationResult(
            name="check_my_workspace_exclusion",
            passed=True,
            message="No My Workspace reports found.",
            severity="warning",
        )

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    checklist_path = os.path.join(output_dir, f"my_workspace_checklist_{ts}.csv")
    os.makedirs(output_dir, exist_ok=True)
    with open(checklist_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CHECKLIST_COLUMNS)
        writer.writeheader()
        for row in personal_rows:
            writer.writerow({k: row.get(k, "") for k in _CHECKLIST_COLUMNS})

    count = len(personal_rows)
    return ValidationResult(
        name="check_my_workspace_exclusion",
        passed=True,
        message=(
            f"{count} My Workspace reports excluded from automated migration. "
            f"See {checklist_path}"
        ),
        severity="warning",
    )
