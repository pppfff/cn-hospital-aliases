"""Batch CSV/XLSX resolution preserving all input columns and appending standard fields."""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from .registry import Registry
from .xlsx import read_xlsx_bytes, write_xlsx_bytes

APPEND_COLUMNS = [
    "cnh_status",
    "cnh_id",
    "cnh_name",
    "cnh_filing_number",
    "cnh_campus",
    "cnh_matched_alias",
    "cnh_grade",
    "cnh_candidates",
    "cnh_data_version",
    "cnh_alias_kind",
    "cnh_filing_status",
    "cnh_location_check",
    "cnh_match_reason",
    "cnh_snapshot_date",
]

_NAME_COL_CANDIDATES = (
    "中心名称",
    "机构名称",
    "医院名称",
    "研究中心",
    "研究中心名称",
    "临床试验机构",
    "医院",
    "site_name",
    "facility_name",
    "hospital_name",
    "institution_name",
    "site",
    "hospital",
    "name",
)
_PROVINCE_COL_CANDIDATES = ("省份", "省", "省/直辖市", "province", "state", "region")
_CITY_COL_CANDIDATES = ("城市", "市", "city")


def _find_col(
    headers: list[str], explicit: str | None, candidates: tuple[str, ...], flag: str,
) -> int | None:
    norm_headers = [unicodedata.normalize("NFKC", h).strip().casefold() for h in headers]
    if explicit:
        target = unicodedata.normalize("NFKC", explicit).strip().casefold()
        for i, h in enumerate(norm_headers):
            if h == target:
                return i
        raise ValueError(f"Column not found. Check {flag}.")
    exact = [i for i, h in enumerate(norm_headers) if h in candidates]
    if len(exact) > 1:
        raise ValueError(f"Multiple matching columns. Select one explicitly with {flag}.")
    if exact:
        return exact[0]
    # Substring fallback for Chinese headers like "参研医院名称"
    for cand in candidates:
        if len(cand) >= 2:
            c_low = cand.lower()
            for i, h in enumerate(norm_headers):
                if c_low.isascii():
                    # "site_city" can be a city column. "capacity" cannot.
                    if re.search(rf"(?<![a-z0-9]){re.escape(c_low)}(?![a-z0-9])", h):
                        return i
                elif c_low in h:
                    return i
    return None


def detect_columns(
    headers: list[str],
    *,
    column: str | None = None,
    province_column: str | None = None,
    city_column: str | None = None,
) -> tuple[int, int | None, int | None]:
    keys = [unicodedata.normalize("NFKC", h).strip().casefold() for h in headers]
    if not keys or not all(keys):
        raise ValueError("Empty column header")
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate column header")
    if set(keys).intersection(APPEND_COLUMNS):
        raise ValueError("Input contains existing cnh_ output columns. Use the original input.")
    name_idx = _find_col(headers, column, _NAME_COL_CANDIDATES, "--column")
    if name_idx is None:
        if len(headers) == 1:
            name_idx = 0
        else:
            raise ValueError("Cannot auto-detect hospital name column. Pass --column explicitly.")
    prov_idx = _find_col(headers, province_column, _PROVINCE_COL_CANDIDATES, "--province-column")
    city_idx = _find_col(headers, city_column, _CITY_COL_CANDIDATES, "--city-column")
    selected = [idx for idx in (name_idx, prov_idx, city_idx) if idx is not None]
    if len(selected) != len(set(selected)):
        raise ValueError("Name, province and city must be distinct columns. Select columns explicitly.")
    return name_idx, prov_idx, city_idx


def _decode_csv_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("Invalid CSV encoding. Use UTF-8 or GB18030.")


def read_tabular_bytes(
    data: bytes, filename: str, *, sheet: str | None = None,
) -> tuple[list[str], list[list[str]]]:
    lower = filename.lower()
    if lower.endswith(".xlsx"):
        rows = read_xlsx_bytes(data, sheet=sheet, reject_formulas=True)
    elif lower.endswith(".csv") or lower.endswith(".tsv"):
        if sheet is not None:
            raise ValueError("The sheet argument only applies to XLSX files")
        text = _decode_csv_bytes(data)
        delimiter = "\t" if lower.endswith(".tsv") else ","
        try:
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True))
        except csv.Error as exc:
            raise ValueError(f"Malformed CSV/TSV: {exc}") from exc
    else:
        raise ValueError(f"Unsupported file format: {filename} (expected .xlsx or .csv)")
    if not rows:
        raise ValueError("Input file is empty")
    headers = [c.strip() for c in rows[0]]
    data_rows = []
    for number, row in enumerate(rows[1:], start=2):
        if not row:
            continue
        if len(row) != len(headers):
            raise ValueError(f"Row {number}: expected {len(headers)} columns, got {len(row)}")
        if any(cell.strip() for cell in row):
            data_rows.append(row)
    return headers, data_rows


def resolve_table(
    registry: Registry,
    headers: list[str],
    rows: list[list[str]],
    *,
    column: str | None = None,
    province_column: str | None = None,
    city_column: str | None = None,
    max_rows: int | None = None,
) -> tuple[list[str], list[list[str]], dict[str, Any]]:
    if max_rows is not None and len(rows) > max_rows:
        raise ValueError(f"Row count {len(rows)} exceeds limit of {max_rows}")

    name_idx, prov_idx, city_idx = detect_columns(
        headers,
        column=column,
        province_column=province_column,
        city_column=city_column,
    )

    out_headers = list(headers) + APPEND_COLUMNS
    out_rows: list[list[str]] = []
    counts: Counter[str] = Counter()

    for row_number, row in enumerate(rows, start=2):
        if len(row) != len(headers):
            raise ValueError(f"Row {row_number}: expected {len(headers)} columns, got {len(row)}")
        q = row[name_idx].strip()
        prov = row[prov_idx].strip() if prov_idx is not None else None
        city = row[city_idx].strip() if city_idx is not None else None

        res = registry.resolve(q, province=prov or None, city=city or None)
        counts[res.status] += 1

        if res.status == "matched" and res.institution and res.matched_alias:
            appended = [
                res.status,
                res.institution.id,
                res.institution.name,
                res.institution.filing_number,
                res.matched_alias.campus or "",
                res.matched_alias.name,
                res.matched_alias.grade,
                "",
                res.data_version,
                res.matched_alias.kind,
                res.institution.filing_status,
            ]
        else:
            cand_str = " | ".join(
                f"{c.institution.id} {c.institution.name} ({c.institution.province}, {c.score:.2f})"
                for c in res.candidates
            )
            appended = [
                res.status,
                "",
                "",
                "",
                "",
                "",
                "",
                cand_str,
                res.data_version,
                "",
                "",
            ]
        appended.extend([res.location_check, res.match_reason, registry.cfdi_snapshot_date])
        out_rows.append(list(row) + appended)

    total = len(rows)
    summary = {
        "total": total,
        "matched": counts["matched"],
        "ambiguous": counts["ambiguous"],
        "suggested": counts["suggested"],
        "unmatched": counts["unmatched"],
        "matched_rate": round(counts["matched"] / total, 4) if total else 0.0,
        "data_version": registry.version,
        "cfdi_snapshot_date": registry.cfdi_snapshot_date,
        "detected_columns": {
            "name": headers[name_idx],
            "province": headers[prov_idx] if prov_idx is not None else None,
            "city": headers[city_idx] if city_idx is not None else None,
        },
    }
    return out_headers, out_rows, summary


def _summary_sheet_rows(summary: dict[str, Any]) -> list[list[object]]:
    total = summary["total"] or 1
    return [
        ["指标", "数量", "占比"],
        ["总行数", summary["total"], "100.0%"],
        ["精确匹配 (matched)", summary["matched"], f"{summary['matched'] / total * 100:.1f}%"],
        ["存在歧义 (ambiguous)", summary["ambiguous"], f"{summary['ambiguous'] / total * 100:.1f}%"],
        ["待核候选 (suggested，未填标准ID)", summary["suggested"], f"{summary['suggested'] / total * 100:.1f}%"],
        ["未匹配 (unmatched)", summary["unmatched"], f"{summary['unmatched'] / total * 100:.1f}%"],
        ["", "", ""],
        ["数据版本", summary["data_version"], ""],
        ["CFDI 快照日期", summary["cfdi_snapshot_date"], ""],
        ["识别名称列", summary["detected_columns"]["name"], ""],
        ["识别省份列", summary["detected_columns"]["province"] or "(未检测到)", ""],
        ["识别城市列", summary["detected_columns"]["city"] or "(未检测到)", ""],
    ]


def serialize_table_bytes(
    out_headers: list[str],
    out_rows: list[list[str]],
    summary: dict[str, Any],
    *,
    output_format: str = "xlsx",
) -> bytes:
    fmt = output_format.lower().lstrip(".")
    if fmt == "xlsx":
        data_sheet: list[list[object]] = [list(out_headers), *[list(r) for r in out_rows]]
        return write_xlsx_bytes([
            ("归一化结果", data_sheet),
            ("汇总统计", _summary_sheet_rows(summary)),
        ])
    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(out_headers)
        writer.writerows(out_rows)
        return buf.getvalue().encode("utf-8-sig")
    raise ValueError(f"Unsupported output format: {output_format}")


def resolve_bytes(
    registry: Registry,
    data: bytes,
    filename: str,
    *,
    output_format: str | None = None,
    sheet: str | None = None,
    column: str | None = None,
    province_column: str | None = None,
    city_column: str | None = None,
    max_rows: int | None = None,
) -> tuple[bytes, dict[str, Any], list[str], list[list[str]]]:
    headers, rows = read_tabular_bytes(data, filename, sheet=sheet)
    out_headers, out_rows, summary = resolve_table(
        registry,
        headers,
        rows,
        column=column,
        province_column=province_column,
        city_column=city_column,
        max_rows=max_rows,
    )
    fmt = output_format or ("xlsx" if filename.lower().endswith(".xlsx") else "csv")
    out_bytes = serialize_table_bytes(out_headers, out_rows, summary, output_format=fmt)
    return out_bytes, summary, out_headers, out_rows


def resolve_file(
    registry: Registry,
    input_path: str | Path,
    output_path: str | Path,
    *,
    sheet: str | None = None,
    column: str | None = None,
    province_column: str | None = None,
    city_column: str | None = None,
) -> dict[str, Any]:
    in_path = Path(input_path)
    out_path = Path(output_path)
    if out_path.exists():
        raise FileExistsError("Output already exists. Choose a new output file.")
    fmt = "xlsx" if out_path.suffix.lower() == ".xlsx" else "csv"
    out_bytes, summary, _, _ = resolve_bytes(
        registry,
        in_path.read_bytes(),
        in_path.name,
        output_format=fmt,
        sheet=sheet,
        column=column,
        province_column=province_column,
        city_column=city_column,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("xb") as handle:
        handle.write(out_bytes)
    return summary
