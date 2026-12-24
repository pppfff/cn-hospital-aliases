"""Reject uncertain spreadsheet inputs before assigning hospital IDs."""

import io
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from cn_hospital_aliases import Registry, resolve_bytes, resolve_file, resolve_table
from cn_hospital_aliases.xlsx import write_xlsx_bytes


def _workbook(formula: str) -> bytes:
    rows = [["site_name", "province", "count"], ["示例医院", "", 15]]
    data = write_xlsx_bytes([("Sites", rows), ("Plain", rows)])
    # Excel may include a stale cached value, no cache, or an empty shared formula.
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(buf, "w") as dst:
        for path in src.namelist():
            content = src.read(path)
            if path == "xl/worksheets/sheet1.xml":
                cell = b'<c r="B2" t="inlineStr"><is><t xml:space="preserve"></t></is></c>'
                if cell not in content:
                    raise AssertionError("Expected worksheet cell missing from fixture")
                content = content.replace(cell, f'<c r="B2" t="str">{formula}</c>'.encode())
            dst.writestr(path, content)
    return buf.getvalue()


class BatchInputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = Registry.from_dict({"institutions": [
            {"id": "test", "name": "示例医院", "province": "北京市", "city": "北京市"},
        ]})

    def test_formula_cells_fail_before_writing_with_or_without_cache(self) -> None:
        for formula in ('<f>"PRIVATE"</f>', '<f>"PRIVATE"</f><v>北京市</v>', '<f t="shared" si="0"/>'):
            with self.subTest(formula=formula), TemporaryDirectory() as directory:
                source = Path(directory) / "input.xlsx"
                target = Path(directory) / "out.csv"
                raw = _workbook(formula)
                source.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "values-only") as err:
                    resolve_file(self.reg, source, target, sheet="Sites")
                self.assertNotIn("PRIVATE", str(err.exception))
                self.assertNotIn("北京市", str(err.exception))
                self.assertFalse(target.exists())
                self.assertEqual(source.read_bytes(), raw)

    def test_unselected_sheet_and_numeric_metadata_do_not_affect_matching(self) -> None:
        raw = _workbook('<f>"PRIVATE"</f>')
        _, info, _, rows = resolve_bytes(self.reg, raw, "sites.xlsx", sheet="Plain")
        self.assertEqual(info["matched"], 1)
        self.assertEqual(rows[0][:3], ["示例医院", "", "15"])

    def test_competing_columns_require_the_corresponding_flag(self) -> None:
        for headers, values, key, chosen in [
            (["研究中心", "医院名称"], ["示例医院", "其他名称"], "column", "研究中心"),
            (["name", "province", "省份"], ["示例医院", "上海", "北京"], "province_column", "province"),
            (["name", "城市", "ＣＩＴＹ "], ["示例医院", "上海", "北京"], "city_column", "城市"),
        ]:
            with self.subTest(key=key):
                flag = "--" + key.replace("_", "-")
                with self.assertRaisesRegex(ValueError, flag) as err:
                    resolve_table(self.reg, headers, [values])
                self.assertNotIn("示例医院", str(err.exception))
                fields, output, _ = resolve_table(self.reg, headers, [values], **{key: chosen})
                self.assertEqual(output[0][fields.index("cnh_id")], "test" if key == "column" else "")

    def test_column_errors_never_echo_supplied_headers(self) -> None:
        for options in ({}, {"column": "PRIVATE_FIELD"}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "--column") as err:
                resolve_table(self.reg, ["PRIVATE_HEADER", "other"], [["a", "b"]], **options)
            self.assertNotIn("PRIVATE", str(err.exception))
