"""Batch safety and QC contract tests with a synthetic registry."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cn_hospital_aliases import Registry, resolve_bytes, resolve_file, resolve_table
from cn_hospital_aliases.batch import APPEND_COLUMNS
from cn_hospital_aliases.xlsx import read_xlsx_bytes, write_xlsx, write_xlsx_bytes

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = {
    "version": "demo",
    "cfdi_snapshot_date": "2026-09-05",
    "institutions": [{
        "id": "CNH-11-9999",
        "name": "示例测试医院",
        "province": "北京市",
        "city": "北京市",
        "filing_number": "DEMO",
        "filing_status": "cancelled",
        "status": "inactive",
        "aliases": [{"name": "模拟旧名", "kind": "historical", "grade": "A"}],
    }],
}
SHEETS = [("说明", [["说明"], ["跳过"]]), ("中心表", [["中心名称"], ["模拟旧名"]])]


class BatchSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = Registry.from_dict(BUNDLE)

    def test_legacy_order_and_qc_fields(self) -> None:
        raw = "中心名称,城市,备注\n模拟旧名,,原值\n示例测试医院,上海市,保留\nXYZ,,另外".encode()
        output, summary, headers, rows = resolve_bytes(self.reg, raw, "test.csv")
        parsed = list(csv.DictReader(io.StringIO(output.decode("utf-8-sig"))))
        self.assertEqual(headers[3:12], [
            "cnh_status", "cnh_id", "cnh_name", "cnh_filing_number", "cnh_campus",
            "cnh_matched_alias", "cnh_grade", "cnh_candidates", "cnh_data_version",
        ])
        self.assertEqual(headers[12:], [
            "cnh_alias_kind", "cnh_filing_status", "cnh_location_check", "cnh_match_reason",
            "cnh_snapshot_date",
        ])
        self.assertEqual(summary["cfdi_snapshot_date"], "2026-09-05")
        self.assertEqual(parsed[0]["cnh_alias_kind"], "historical")
        self.assertEqual(parsed[0]["cnh_filing_status"], "cancelled")
        self.assertEqual(parsed[0]["cnh_location_check"], "not_provided")
        self.assertEqual(parsed[1]["cnh_status"], "suggested")
        self.assertEqual(parsed[1]["cnh_location_check"], "conflict")
        for record in parsed[1:]:
            for field in ("cnh_id", "cnh_alias_kind", "cnh_filing_status"):
                self.assertEqual(record[field], "")
        for record, row in zip(parsed, rows, strict=True):
            self.assertEqual(len(row), len(headers))
            self.assertEqual(record["备注"], row[2])
            self.assertEqual(record["cnh_snapshot_date"], "2026-09-05")
            self.assertTrue(record["cnh_match_reason"])

    def test_reject_duplicate_blank_and_reserved_headers(self) -> None:
        for header in [" Name ", "ＮＡＭＥ", " ", *APPEND_COLUMNS, "ＣＮＨ_ID"]:
            with self.subTest(header=header), self.assertRaises(ValueError):
                resolve_table(self.reg, ["name", header], [["A", "B"]])

    def test_metadata_and_empty_rows_do_not_change_results(self) -> None:
        raw = "site_name,enrollment_capacity,statement\n模拟旧名,200,no\n,,\n  , , \n".encode()
        _, summary, headers, rows = resolve_bytes(self.reg, raw, "sites.csv")
        self.assertEqual(summary["total"], 1)
        self.assertEqual(rows[0][headers.index("cnh_location_check")], "not_provided")
        self.assertEqual(rows[0][headers.index("cnh_status")], "matched")
        _, _, summary = resolve_table(self.reg, ["site_name", "site_city"], [["模拟旧名", "上海"]])
        self.assertEqual(summary["suggested"], 1)

    def test_invalid_csv(self) -> None:
        for row in [b"a", b"a,b,c", b'"broken,b', b",,", b"a,\xff"]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                resolve_bytes(self.reg, b"name,city\n" + row, "sites.csv")
        with self.assertRaisesRegex(ValueError, "sheet"):
            resolve_bytes(self.reg, b"name\nA", "sites.csv", sheet="Main")

    def test_single_and_multiple_sheets(self) -> None:
        with self.assertRaisesRegex(ValueError, "Invalid XLSX"):
            read_xlsx_bytes(b"plain text")
        self.assertEqual(read_xlsx_bytes(write_xlsx_bytes(SHEETS[1:])), SHEETS[1][1])
        raw = write_xlsx_bytes(SHEETS)
        for sheet in (None, "不存在"):
            with self.subTest(sheet=sheet), self.assertRaisesRegex(ValueError, "--sheet"):
                resolve_bytes(self.reg, raw, "sites.xlsx", sheet=sheet)
        output, summary, headers, rows = resolve_bytes(self.reg, raw, "sites.xlsx", sheet="中心表")
        self.assertEqual(summary["total"], 1)
        self.assertEqual(read_xlsx_bytes(output, sheet="归一化结果"), [headers, *rows])
        self.assertEqual(rows[0][0], "模拟旧名")

    def test_existing_target_and_input_stay_unchanged(self) -> None:
        with TemporaryDirectory() as directory:
            source = Path(directory) / "sites.xlsx"
            target = Path(directory) / "out.csv"
            write_xlsx(source, SHEETS)
            target.write_bytes(b"existing")
            for dest in (source, target):
                before = dest.read_bytes()
                with self.assertRaises(FileExistsError):
                    resolve_file(self.reg, source, dest, sheet="中心表")
                self.assertEqual(dest.read_bytes(), before)
            with self.assertRaises(FileExistsError):
                write_xlsx(source, SHEETS[1:])

    def test_both_cli_entrypoints(self) -> None:
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / "sites.xlsx"
            write_xlsx(source, SHEETS)
            bundle = folder / "data.json"
            bundle.write_text(json.dumps(BUNDLE), encoding="utf-8")
            skill = ROOT / "skills/workbuddy/cn-hospital-aliases/scripts/cnh.py"
            for label, command in [("cli", ["-m", "cn_hospital_aliases"]), ("skill", ["-I", str(skill)])]:
                for city, explanation in [("上海市", "地区冲突"), ("Beijng", "地区无法核实")]:
                    args = [sys.executable, "-B", *command, "--data", str(bundle),
                            "resolve", "模拟旧名", "--city", city]
                    review = subprocess.run(args, cwd=ROOT / "src", capture_output=True, check=True)
                    message = review.stdout.decode("utf-8")
                    self.assertIn(explanation, message)
                    self.assertIn("2026-09-05", message)
                    self.assertNotIn("模糊候选", message)
                target = folder / f"{label}.csv"
                args = [sys.executable, "-B", *command, "--data", str(bundle), "batch",
                        str(source), str(target), "--json"]
                fail = subprocess.run(args, cwd=ROOT / "src", capture_output=True)
                self.assertNotEqual(fail.returncode, 0)
                self.assertIn(b"--sheet", fail.stderr)
                self.assertFalse(target.exists())
                ok = subprocess.run([*args, "--sheet", "中心表"], cwd=ROOT / "src", capture_output=True, check=True)
                self.assertEqual(json.loads(ok.stdout)["total"], 1)
                self.assertIn("模拟旧名", target.read_text(encoding="utf-8-sig"))
