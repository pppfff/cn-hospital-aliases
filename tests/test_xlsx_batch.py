"""Tests for stdlib XLSX round-trip and batch CSV/XLSX resolution."""

from __future__ import annotations

from pathlib import Path

import pytest

from cn_hospital_aliases import Registry, resolve_bytes, resolve_file
from cn_hospital_aliases.xlsx import read_xlsx_bytes, write_xlsx_bytes

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_xlsx_roundtrip_unicode_and_sparse_cells() -> None:
    rows = [
        ["编号", "中心名称", "备注 & <特殊字符>"],
        ["1", "四川大学华西医院", "A & B < C"],
        ["2", "", "空名称测试"],
    ]
    raw = write_xlsx_bytes([("测试表", rows), ("第二页", [["汇总", 2]])])
    with pytest.raises(ValueError, match="--sheet"):
        read_xlsx_bytes(raw)
    with pytest.raises(ValueError, match="--sheet"):
        read_xlsx_bytes(raw, sheet="不存在")
    assert read_xlsx_bytes(raw, sheet="测试表") == rows
    assert read_xlsx_bytes(raw, sheet="第二页") == [["汇总", "2"]]


def test_batch_xlsx_file(tmp_path: Path) -> None:
    reg = Registry.load_default()
    out = tmp_path / "resolved.xlsx"
    summary = resolve_file(reg, FIXTURES / "sites.xlsx", out)
    assert out.exists()
    assert summary["total"] == 6
    assert summary["matched"] == 4
    assert summary["suggested"] == 1
    assert summary["unmatched"] == 1
    assert summary["detected_columns"]["name"] == "中心名称"

    parsed = read_xlsx_bytes(out.read_bytes(), sheet="归一化结果")
    assert parsed[0][:4] == ["中心编号", "中心名称", "省份", "城市"]
    assert "cnh_id" in parsed[0]
    assert "cnh_grade" in parsed[0]
    # Fuzzy row must leave cnh_id blank
    id_col = parsed[0].index("cnh_id")
    status_col = parsed[0].index("cnh_status")
    fuzzy_row = [r for r in parsed[1:] if r[0] == "S05"][0]
    assert fuzzy_row[status_col] == "suggested"
    assert fuzzy_row[id_col] == ""


def test_batch_csv_bytes_and_row_limit() -> None:
    reg = Registry.load_default()
    csv_bytes = (FIXTURES / "sites.csv").read_bytes()
    out_bytes, summary, headers, rows = resolve_bytes(reg, csv_bytes, "sites.csv")
    assert summary["matched"] == 4
    assert len(rows) == 6
    assert out_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel

    with pytest.raises(ValueError, match="exceeds limit"):
        resolve_bytes(reg, csv_bytes, "sites.csv", max_rows=3)
