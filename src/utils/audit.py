"""Audit log writer and CSV-to-XLSX conversion utilities (Story 6.3)."""

import csv
import glob
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)


class AuditWriter:
    """
    Context manager that writes timestamped audit entries to a CSV file.

    One file handle is kept open for the lifetime of the context; flush() is
    called after every log() call so a mid-wave crash preserves all entries up
    to the failure point (NFR4).

    Usage::

        with AuditWriter(audit_path, wave=wave_name) as audit:
            audit.log(
                workspace_id=ws_id,
                operation="dataset_import",
                http_method="POST",
                endpoint="/groups/.../imports",
                response_code=200,
                result="OK",
            )
    """

    COLUMNS = (
        "timestamp",
        "wave",
        "workspace_id",
        "operation",
        "http_method",
        "endpoint",
        "response_code",
        "result",
    )

    def __init__(self, path: str, wave: str):
        self._path = path
        self._wave = wave
        self._fh = None
        self._writer = None

    def __enter__(self):
        self._fh = open(self._path, "w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._fh, fieldnames=self.COLUMNS)
        self._writer.writeheader()
        self._fh.flush()
        return self

    def __exit__(self, *_):
        if self._fh:
            self._fh.close()
            self._fh = None

    def log(
        self,
        *,
        workspace_id,
        operation,
        http_method,
        endpoint,
        response_code,
        result,
    ):
        if self._fh is None:
            raise RuntimeError("AuditWriter is closed")
        self._writer.writerow(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "wave": self._wave,
                "workspace_id": workspace_id,
                "operation": operation,
                "http_method": http_method,
                "endpoint": endpoint,
                "response_code": response_code,
                "result": result,
            }
        )
        self._fh.flush()


# ---------------------------------------------------------------------------
# CSV → XLSX conversion
# ---------------------------------------------------------------------------


def csv_to_xlsx(csv_path: Path, xlsx_path: Path) -> None:
    """Convert *csv_path* to *xlsx_path* using openpyxl. Raises FileNotFoundError
    if csv_path does not exist — callers are responsible for the skip/warn logic."""
    from openpyxl import Workbook

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        rows = list(reader)
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    wb.save(xlsx_path)


def convert_inventory_xlsx(output_dir: str) -> None:
    """Convert the latest inventory_*.csv in *output_dir* to XLSX. Skips silently
    with a warning if no CSV exists."""
    matches = sorted(glob.glob(os.path.join(output_dir, "inventory_*.csv")))
    if not matches:
        log.warning("inventory CSV not found — XLSX conversion skipped")
        return
    csv_path = Path(matches[-1])
    m = re.search(r"inventory_(\d{8}_\d{6})\.csv", csv_path.name)
    ts = m.group(1) if m else "unknown"
    xlsx_path = csv_path.parent / f"inventory_{ts}.xlsx"
    csv_to_xlsx(csv_path, xlsx_path)
    log.info("Converted %s → %s", csv_path.name, xlsx_path.name)


def convert_uat_report_xlsx(output_dir: str) -> None:
    """Convert the latest uat_report_*.csv in *output_dir* to XLSX."""
    matches = sorted(glob.glob(os.path.join(output_dir, "uat_report_*.csv")))
    if not matches:
        log.warning("uat_report CSV not found — XLSX conversion skipped")
        return
    csv_path = Path(matches[-1])
    m = re.search(r"uat_report_(\d{8}_\d{6})\.csv", csv_path.name)
    ts = m.group(1) if m else "unknown"
    xlsx_path = csv_path.parent / f"uat_report_{ts}.xlsx"
    csv_to_xlsx(csv_path, xlsx_path)
    log.info("Converted %s → %s", csv_path.name, xlsx_path.name)


def convert_my_workspace_checklist_xlsx(output_dir: str) -> None:
    """Convert the latest my_workspace_checklist_*.csv in *output_dir* to XLSX."""
    matches = sorted(
        glob.glob(os.path.join(output_dir, "my_workspace_checklist_*.csv"))
    )
    if not matches:
        log.warning("my_workspace_checklist CSV not found — XLSX conversion skipped")
        return
    csv_path = Path(matches[-1])
    m = re.search(r"my_workspace_checklist_(\d{8}_\d{6})\.csv", csv_path.name)
    ts = m.group(1) if m else "unknown"
    xlsx_path = csv_path.parent / f"my_workspace_checklist_{ts}.xlsx"
    csv_to_xlsx(csv_path, xlsx_path)
    log.info("Converted %s → %s", csv_path.name, xlsx_path.name)
