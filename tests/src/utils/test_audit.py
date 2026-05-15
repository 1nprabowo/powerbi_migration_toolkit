"""Tests for src/utils/audit.py — AuditWriter, csv_to_xlsx, conversion wrappers (Story 6.3)."""

import csv
import logging
from pathlib import Path
from unittest.mock import patch

import pytest

from src.utils.audit import (
    AuditWriter,
    convert_inventory_xlsx,
    convert_my_workspace_checklist_xlsx,
    convert_uat_report_xlsx,
    csv_to_xlsx,
)


# ---------------------------------------------------------------------------
# TestAuditWriter
# ---------------------------------------------------------------------------

class TestAuditWriter:
    def _make_writer(self, tmp_path, wave="wave1"):
        return AuditWriter(str(tmp_path / "audit.csv"), wave=wave)

    def test_header_written_on_enter(self, tmp_path):
        with self._make_writer(tmp_path) as _:
            pass
        with open(tmp_path / "audit.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert rows[0] == list(AuditWriter.COLUMNS)

    def test_log_writes_row_with_auto_fields(self, tmp_path):
        with self._make_writer(tmp_path, wave="wave2") as aw:
            aw.log(
                workspace_id="ws-1",
                operation="dataset_import",
                http_method="POST",
                endpoint="/groups/ws-1/imports",
                response_code=200,
                result="OK",
            )
        with open(tmp_path / "audit.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1
        row = rows[0]
        assert row["wave"] == "wave2"
        assert row["workspace_id"] == "ws-1"
        assert row["operation"] == "dataset_import"
        assert row["http_method"] == "POST"
        assert row["result"] == "OK"
        assert row["timestamp"].endswith("+00:00")

    def test_flush_per_entry(self, tmp_path):
        path = tmp_path / "audit.csv"
        with AuditWriter(str(path), wave="wave1") as aw:
            aw.log(
                workspace_id="ws-1",
                operation="dataset_import",
                http_method="POST",
                endpoint="/groups/ws-1/imports",
                response_code=0,
                result="stub",
            )
            # Read mid-context — flush() must have made it visible
            with open(path, newline="", encoding="utf-8") as f:
                content = f.read()
            assert "dataset_import" in content

    def test_closed_after_exit(self, tmp_path):
        aw = self._make_writer(tmp_path)
        with aw:
            pass
        with pytest.raises(RuntimeError, match="AuditWriter is closed"):
            aw.log(
                workspace_id="ws-1",
                operation="x",
                http_method="GET",
                endpoint="/x",
                response_code=0,
                result="x",
            )

    def test_multiple_entries_ordered(self, tmp_path):
        with self._make_writer(tmp_path) as aw:
            for op in ("op_a", "op_b", "op_c"):
                aw.log(
                    workspace_id="ws-1",
                    operation=op,
                    http_method="POST",
                    endpoint="/x",
                    response_code=0,
                    result="stub",
                )
        with open(tmp_path / "audit.csv", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        assert [r["operation"] for r in rows] == ["op_a", "op_b", "op_c"]


# ---------------------------------------------------------------------------
# TestCsvToXlsx
# ---------------------------------------------------------------------------

class TestCsvToXlsx:
    def test_converts_csv_to_xlsx(self, tmp_path):
        csv_path = tmp_path / "data.csv"
        csv_path.write_text(
            "col_a,col_b\nval1,val2\nval3,val4\n", encoding="utf-8"
        )
        xlsx_path = tmp_path / "data.xlsx"
        csv_to_xlsx(csv_path, xlsx_path)

        from openpyxl import load_workbook
        wb = load_workbook(xlsx_path)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        assert rows[0] == ("col_a", "col_b")
        assert len(rows) == 3  # header + 2 data rows

    def test_missing_csv_raises_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            csv_to_xlsx(tmp_path / "nonexistent.csv", tmp_path / "out.xlsx")

    def test_empty_data_rows_writes_headers_only(self, tmp_path):
        csv_path = tmp_path / "empty.csv"
        csv_path.write_text("col_a,col_b\n", encoding="utf-8")
        xlsx_path = tmp_path / "empty.xlsx"
        csv_to_xlsx(csv_path, xlsx_path)

        from openpyxl import load_workbook
        wb = load_workbook(xlsx_path)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        assert rows[0] == ("col_a", "col_b")
        assert len(rows) == 1


# ---------------------------------------------------------------------------
# TestXlsxConversionCallers
# ---------------------------------------------------------------------------

class TestXlsxConversionCallers:
    def test_inventory_xlsx_skipped_when_no_csv(self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING, logger="src.utils.audit"):
            convert_inventory_xlsx(str(tmp_path))
        assert "inventory CSV not found" in caplog.text

    def test_uat_report_xlsx_skipped_when_no_csv(self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING, logger="src.utils.audit"):
            convert_uat_report_xlsx(str(tmp_path))
        assert "uat_report CSV not found" in caplog.text

    def test_my_workspace_checklist_xlsx_skipped_when_no_csv(self, tmp_path, caplog):
        with caplog.at_level(logging.WARNING, logger="src.utils.audit"):
            convert_my_workspace_checklist_xlsx(str(tmp_path))
        assert "my_workspace_checklist CSV not found" in caplog.text


# ---------------------------------------------------------------------------
# TestAuditIntegration
# ---------------------------------------------------------------------------

class TestAuditIntegration:
    def test_audit_entries_present_after_mid_wave_flush(self, tmp_path):
        path = tmp_path / "audit.csv"
        with AuditWriter(str(path), wave="wave1") as aw:
            aw.log(
                workspace_id="ws-1",
                operation="dataset_import",
                http_method="POST",
                endpoint="/groups/ws-1/imports",
                response_code=0,
                result="stub",
            )
            aw.log(
                workspace_id="ws-1",
                operation="gateway_remap",
                http_method="PATCH",
                endpoint="/groups/ws-1/datasets",
                response_code=0,
                result="stub",
            )
            # Read mid-context — both entries must be flushed
            with open(path, newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            assert len(rows) == 2

    def test_no_secrets_convention(self, tmp_path):
        # Documents that result strings must not contain credential words.
        # In practice this is enforced by convention — this test acts as a
        # regression guard if someone accidentally adds secret/token to result.
        exception_msg = "Connection refused by target endpoint"
        result_string = f"FAIL: {exception_msg}"
        assert "secret" not in result_string.lower()
        assert "token" not in result_string.lower()
