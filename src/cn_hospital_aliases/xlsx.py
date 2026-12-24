"""Minimal zero-dependency XLSX (OOXML) reader and writer using Python stdlib."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_COL_RE = re.compile(r"^([A-Za-z]+)")


def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _index_to_col_letters(idx: int) -> str:
    chars = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    return "".join(reversed(chars))


def _sheet_path(zf: zipfile.ZipFile, sheet: str | None) -> str:
    names = set(zf.namelist())
    if "xl/workbook.xml" not in names:
        # A single-sheet archive without workbook metadata cannot be selected by name.
        paths = [n for n in names if n.startswith("xl/worksheets/") and n.endswith(".xml")]
        if len(paths) == 1 and sheet is None:
            return paths[0]
        raise ValueError("Missing workbook metadata for worksheet selection")

    workbook = ET.fromstring(zf.read("xl/workbook.xml"))
    sheets = workbook.findall(f"{{{_MAIN_NS}}}sheets/{{{_MAIN_NS}}}sheet")
    if not sheets:
        raise ValueError("No worksheet found in XLSX archive")
    if sheet is None and len(sheets) > 1:
        raise ValueError("Multiple worksheets found. Select one by name with --sheet.")
    selected = [s for s in sheets if sheet is None or s.get("name") == sheet]
    if len(selected) != 1:
        raise ValueError("Worksheet name not found or not unique. Check --sheet.")
    rid = selected[0].get(f"{{{_REL_NS}}}id")
    rels_path = "xl/_rels/workbook.xml.rels"
    if rid and rels_path in names:
        rels = ET.fromstring(zf.read(rels_path))
        for rel in rels.findall(f"{{{_PKG_REL_NS}}}Relationship"):
            if rel.get("Id") == rid and rel.get("TargetMode") != "External":
                target = rel.get("Target", "").lstrip("/")
                path = target if target.startswith("xl/") else "xl/" + target
                if path in names and rel.get("Type", "").endswith("/worksheet"):
                    return path
    raise ValueError("Selected XLSX worksheet has no valid worksheet relationship")


def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for si in root.findall(f"{{{_MAIN_NS}}}si"):
        texts = [t.text or "" for t in si.iter(f"{{{_MAIN_NS}}}t")]
        strings.append("".join(texts))
    return strings


def read_xlsx_bytes(
    data: bytes, *, sheet: str | None = None, reject_formulas: bool = False,
) -> list[list[str]]:
    """Read one worksheet. Multi-sheet workbooks require an exact sheet name."""
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            sheet_path = _sheet_path(zf, sheet)
            shared = _read_shared_strings(zf)
            worksheet = ET.fromstring(zf.read(sheet_path))
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        raise ValueError("Invalid XLSX archive or XML content") from exc

    sheet_data = worksheet.find(f"{{{_MAIN_NS}}}sheetData")
    if sheet_data is None:
        return []

    rows: list[list[str]] = []
    max_cols = 0
    for row_el in sheet_data.findall(f"{{{_MAIN_NS}}}row"):
        row_cells: dict[int, str] = {}
        fallback_col = 0
        for c_el in row_el.findall(f"{{{_MAIN_NS}}}c"):
            if reject_formulas and c_el.find(f"{{{_MAIN_NS}}}f") is not None:
                raise ValueError(
                    "The selected worksheet contains formulas. Recalculate, paste as values "
                    "into a values-only copy, verify the text fields and retry."
                )
            ref = c_el.attrib.get("r", "")
            m = _COL_RE.match(ref)
            col_idx = _col_letters_to_index(m.group(1)) if m else fallback_col
            fallback_col = col_idx + 1

            ctype = c_el.attrib.get("t", "")
            val = ""
            if ctype == "s":
                v_el = c_el.find(f"{{{_MAIN_NS}}}v")
                if v_el is not None and v_el.text is not None:
                    s_idx = int(v_el.text)
                    val = shared[s_idx] if 0 <= s_idx < len(shared) else ""
            elif ctype == "inlineStr":
                texts = [t.text or "" for t in c_el.iter(f"{{{_MAIN_NS}}}t")]
                val = "".join(texts)
            elif ctype == "b":
                v_el = c_el.find(f"{{{_MAIN_NS}}}v")
                val = "TRUE" if (v_el is not None and v_el.text == "1") else "FALSE"
            else:
                v_el = c_el.find(f"{{{_MAIN_NS}}}v")
                if v_el is not None and v_el.text is not None:
                    val = v_el.text
            row_cells[col_idx] = val
            if col_idx + 1 > max_cols:
                max_cols = col_idx + 1

        if row_cells:
            row_list = [row_cells.get(i, "") for i in range(max(row_cells) + 1)]
            if any(cell.strip() for cell in row_list):
                rows.append(row_list)

    # Pad all rows to uniform width
    for row in rows:
        if len(row) < max_cols:
            row.extend([""] * (max_cols - len(row)))
    return rows


def read_xlsx(path: str | Path, *, sheet: str | None = None) -> list[list[str]]:
    return read_xlsx_bytes(Path(path).read_bytes(), sheet=sheet)


def _sanitize_xml_text(value: object) -> str:
    text = "" if value is None else str(value)
    # Strip invalid XML 1.0 control characters
    cleaned = "".join(
        ch for ch in text if ch in ("\t", "\n", "\r") or ord(ch) >= 0x20
    )
    return escape(cleaned)


def _build_sheet_xml(rows: list[list[object]], *, bold_header: bool = True) -> str:
    col_widths: list[int] = []
    for row in rows[:200]:
        for i, cell in enumerate(row):
            s = "" if cell is None else str(cell)
            # Approximate display width (CJK chars ~2)
            w = sum(2 if ord(ch) > 127 else 1 for ch in s)
            if i >= len(col_widths):
                col_widths.append(min(max(w + 3, 10), 48))
            else:
                col_widths[i] = max(col_widths[i], min(max(w + 3, 10), 48))

    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<worksheet xmlns="{_MAIN_NS}">',
    ]
    if col_widths:
        parts.append("<cols>")
        for i, w in enumerate(col_widths, start=1):
            parts.append(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>')
        parts.append("</cols>")
    parts.append("<sheetData>")
    for r_idx, row in enumerate(rows, start=1):
        parts.append(f'<row r="{r_idx}">')
        style_attr = ' s="1"' if (bold_header and r_idx == 1) else ""
        for c_idx, cell in enumerate(row):
            ref = f"{_index_to_col_letters(c_idx)}{r_idx}"
            if isinstance(cell, (int, float)) and not isinstance(cell, bool):
                parts.append(f'<c r="{ref}"{style_attr}><v>{cell}</v></c>')
            else:
                txt = _sanitize_xml_text(cell)
                parts.append(
                    f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{txt}</t></is></c>'
                )
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def write_xlsx_bytes(sheets: list[tuple[str, list[list[object]]]]) -> bytes:
    """Create a multi-sheet XLSX archive in memory using only Python stdlib."""
    if not sheets:
        raise ValueError("At least one sheet is required")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        overrides = [
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        wb_sheets = []
        wb_rels = []

        for idx, (title, rows) in enumerate(sheets, start=1):
            safe_title = escape(re.sub(r"[\[\]:*?/\\]", "_", title)[:31] or f"Sheet{idx}")
            safe_title = safe_title.replace('"', "&quot;")
            overrides.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            wb_sheets.append(
                f'<sheet name="{safe_title}" sheetId="{idx}" r:id="rId{idx}"/>'
            )
            wb_rels.append(
                f'<Relationship Id="rId{idx}" '
                f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _build_sheet_xml(rows))

        style_rid = len(sheets) + 1
        wb_rels.append(
            f'<Relationship Id="rId{style_rid}" '
            f'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            f'Target="styles.xml"/>'
        )

        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            + "".join(overrides)
            + "</Types>"
        )
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_PKG_REL_NS}">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            "</Relationships>"
        )
        workbook = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="{_MAIN_NS}" xmlns:r="{_REL_NS}">'
            "<sheets>" + "".join(wb_sheets) + "</sheets></workbook>"
        )
        workbook_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_PKG_REL_NS}">'
            + "".join(wb_rels)
            + "</Relationships>"
        )
        styles = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<styleSheet xmlns="{_MAIN_NS}">'
            '<fonts count="2">'
            '<font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font>'
            "</fonts>"
            '<fills count="2"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            "</cellXfs>"
            "</styleSheet>"
        )

        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        zf.writestr("xl/styles.xml", styles)

    return buf.getvalue()


def write_xlsx(path: str | Path, sheets: list[tuple[str, list[list[object]]]]) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = write_xlsx_bytes(sheets)
    with out.open("xb") as handle:
        handle.write(data)
