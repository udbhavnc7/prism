"""Regression tests for Excel (.xlsx) ingestion including mixed types and banner rows."""

from __future__ import annotations

import io
from pathlib import Path

import openpyxl

from prism.service import AnalystService


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_mixed_int_and_string_column_ingests_cleanly(service: AnalystService):
    data = _xlsx_bytes(
        [
            ["student_id", "name", "marks", "grade"],
            [1, "Alice", 42, "A"],
            [2, "Bob", "A", "B"],
            [3, "Cara", 38.5, "A"],
        ]
    )
    dv = service.create_dataset("mixed.xlsx", data)
    assert dv.rows == 3
    names = [c.name for c in dv.columns]
    assert names == ["student_id", "name", "marks", "grade"]


def test_xlsx_title_banner_and_trailing_blank_rows_and_cols_handled(service: AnalystService):
    data = _xlsx_bytes(
        [
            ["Example Institution", None, None, None],
            ["Assignment - 1", None, None, None],
            ["SL. No.", "USN", "Name", "Marks", None],
            [1.0, "4SO24CS001", "Aaditya", 42.0, None],
            [2.0, "4SO24CS002", "Aarnavi", "A", None],
            [None, None, None, None, None],
            [None, None, None, None, None],
        ]
    )
    dv = service.create_dataset("banner.xlsx", data)
    assert dv.rows == 2
    assert [c.name for c in dv.columns] == ["SL. No.", "USN", "Name", "Marks"]


def test_quarantined_xlsx_if_present_parses_cleanly(service: AnalystService):
    sample = Path("var/uploads/ds_1ac1b11d5b6b_v1_a017732afb74.xlsx")
    if not sample.is_file():
        return
    dv = service.create_dataset("ds_real.xlsx", sample.read_bytes())
    assert dv.rows > 0
    assert len(dv.columns) >= 5
