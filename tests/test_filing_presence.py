"""Offline release checks for explicit status versus absence in a new snapshot."""

from __future__ import annotations

import csv
import json
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases import Registry  # noqa: E402
from cn_hospital_aliases.batch import resolve_table  # noqa: E402
from tools import cfdi_diff  # noqa: E402
from tools.build import build_bundle, write_csv_exports, write_gzip_json, write_sqlite_export  # noqa: E402
from tools.cfdi_diff import apply_cfdi_snapshot  # noqa: E402
from tools.sync_cfdi import write_latest_csv  # noqa: E402


def _row(cid: str, status: str = "filed", day: str = "01") -> dict:
    return {
        "cfdi_company_id": cid, "name": f"测试医院{cid}", "province": "湖南省",
        "address": "长沙市", "filing_number": f"TEST-{cid}", "filing_status": status,
        "source_url": "https://beian.cfdi.org.cn/test", "accessed_at": f"2026-12-{day}",
    }


class TestFilingPresence(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.snapshot = self.data / "sources/cfdi/latest.csv"
        self.sync([_row("A"), _row("B"), _row("C", "cancelled")])
        self.first = self.data / "institutions/43/CNH-43-0001.yaml"

    def sync(self, rows: list[dict]) -> None:
        write_latest_csv(rows, self.snapshot)
        apply_cfdi_snapshot(data_dir=self.data, snapshot_csv=self.snapshot)

    def test_pending_in_all_outputs_with_last_verified_observation(self) -> None:
        original = self.first.read_bytes()
        self.sync([_row("B", day="02")])
        bundle = build_bundle(self.data, version="test")
        self.assertEqual(bundle["cfdi_snapshot_date"], "2026-12-02")
        self.assertEqual(bundle["stats"]["missing_pending_review"], 1)
        pending = "missing_pending_review"
        self.assertEqual([r["filing_status"] for r in bundle["institutions"]], [pending, "filed", "cancelled"])
        path = self.root / "test.json.gz"
        write_gzip_json(path, bundle)
        registry = Registry.from_file(path)
        inst = registry.get("CNH-43-0001")
        self.assertIsNotNone(inst)
        self.assertEqual(inst.filing_status, pending)
        self.assertEqual(registry.info()["stats"]["missing_pending_review"], 1)
        self.assertEqual(inst.summary_dict()["filing_status"], pending)
        for record in registry.institutions:
            detail = json.loads(json.dumps(record.detail_dict()))
            self.assertEqual(type(record).from_dict(detail), record)
        self.assertEqual(registry.resolve(inst.name).to_dict()["institution"]["filing_status"], pending)
        evidence = inst.detail_dict()["filings"][0]
        self.assertEqual(evidence["status"], pending)
        self.assertEqual(evidence["last_observed_status"], "filed")
        self.assertEqual(evidence["source_url"], _row("A")["source_url"])
        self.assertEqual(evidence["last_seen"], "2026-12-01")
        headers, rows, _ = resolve_table(registry, ["site_name"], [[inst.name]])
        self.assertEqual(rows[0][headers.index("cnh_filing_status")], pending)

        write_csv_exports(bundle, self.root, "test")
        with (self.root / "cnh-institutions-test.csv").open(encoding="utf-8-sig") as fh:
            first = next(csv.DictReader(fh))
        self.assertEqual(first["filing_status"], pending)
        self.assertEqual(first["filing_last_seen"], "2026-12-01")
        self.assertEqual(first["filing_last_observed_status"], "filed")
        self.assertEqual(first["cfdi_snapshot_date"], "2026-12-02")

        write_sqlite_export(bundle, self.root, "test")
        with closing(sqlite3.connect(self.root / "cnh-test.sqlite")) as conn:
            row = conn.execute(
                "SELECT i.filing_status, f.status, f.last_observed_status, f.last_seen "
                "FROM institutions i JOIN filings f ON i.id = f.institution_id "
                "WHERE f.cfdi_company_id = 'A'"
            ).fetchone()
        self.assertEqual(row, (pending, pending, "filed", "2026-12-01"))
        self.assertEqual(self.first.read_bytes(), original)

    def test_same_day_absence_and_reappearance_use_snapshot_membership(self) -> None:
        self.sync([_row("B")])
        self.assertEqual(build_bundle(self.data)["institutions"][0]["filing_status"], "missing_pending_review")
        self.sync([_row("A"), _row("B")])
        self.assertEqual(build_bundle(self.data)["institutions"][0]["filing_status"], "filed")

    def test_only_previous_pending_reappearance_triggers_recovery_pr(self) -> None:
        self.sync([_row("B")])
        prior = self.snapshot.read_text(encoding="utf-8")
        write_latest_csv([_row("A"), _row("B")], self.snapshot)
        with (
            patch.object(cfdi_diff, "ROOT", self.root),
            patch.object(cfdi_diff.subprocess, "check_output", return_value=prior) as head,
            patch.object(cfdi_diff, "open_github_pr", return_value="test-only") as submit,
            patch.dict(cfdi_diff.os.environ, {"GITHUB_TOKEN": "test-only"}),
            patch.object(sys, "argv", ["cfdi_diff.py", "--open-pr"]),
        ):
            self.assertEqual(cfdi_diff.main(), 0)
            submit.assert_called_once()
            self.assertIn("重新出现", submit.call_args.args[2])
            self.assertIn("CNH-43-0001", submit.call_args.args[2])
            # Refresh-only data stays outside the PR gate.
            head.return_value = self.snapshot.read_text(encoding="utf-8")
            write_latest_csv([_row("A", day="02"), _row("B", day="02")], self.snapshot)
            self.assertEqual(cfdi_diff.main(), 0)
            submit.assert_called_once()

    def test_ambiguous_or_missing_source_cannot_publish(self) -> None:
        # A snapshot was replaced but its explicit cancellation was not yet applied.
        write_latest_csv([_row("A", "cancelled"), _row("B")], self.snapshot)
        with self.assertRaises(ValueError):
            build_bundle(self.data)
        self.snapshot.unlink()
        with self.assertRaises(FileNotFoundError):
            build_bundle(self.data)

    def test_device_filing_is_outside_drug_snapshot_scope(self) -> None:
        raw = yaml.safe_load(self.first.read_text(encoding="utf-8"))
        raw["filings"][0]["type"] = "device"
        self.first.write_text(yaml.safe_dump(raw), encoding="utf-8")
        write_latest_csv([_row("B")], self.snapshot)
        self.assertEqual(build_bundle(self.data)["institutions"][0]["filing_status"], "filed")

    def test_snapshot_row_requires_matching_drug_record(self) -> None:
        write_latest_csv([_row("A"), _row("B"), _row("NEW")], self.snapshot)
        with self.assertRaisesRegex(ValueError, "NEW"):
            build_bundle(self.data)

        # A device filing with the same ID cannot fill the gap in the drug snapshot.
        raw = yaml.safe_load(self.first.read_text(encoding="utf-8"))
        raw["filings"][0]["type"] = "device"
        self.first.write_text(yaml.safe_dump(raw), encoding="utf-8")
        write_latest_csv([_row("A"), _row("B")], self.snapshot)
        with self.assertRaisesRegex(ValueError, "A"):
            build_bundle(self.data)

    def test_unapplied_name_or_province_changes_block_packaging(self) -> None:
        for field, value in [("name", "待审更名"), ("province", "湖北省")]:
            with self.subTest(field=field):
                write_latest_csv([{**_row("A"), field: value}, _row("B")], self.snapshot)
                with self.assertRaisesRegex(ValueError, "A"):
                    build_bundle(self.data)

    def test_outdated_or_cross_province_snapshot_cannot_mutate_data(self) -> None:
        self.sync([_row("A", day="03"), _row("B")])
        stale = [_row("B"), _row("NEW")]
        moved = [_row("NEW", day="04"), {**_row("A", day="04"), "province": "湖北省"}]
        for rows in (stale, moved):
            with self.subTest(rows=rows):
                write_latest_csv(rows, self.snapshot)
                before = {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
                with self.assertRaisesRegex(ValueError, "A"):
                    apply_cfdi_snapshot(data_dir=self.data, snapshot_csv=self.snapshot)
                self.assertEqual(before, {p: p.read_bytes() for p in self.data.rglob("*") if p.is_file()})
        # A stale snapshot is unsafe even when every row it contains has matching YAML.
        write_latest_csv([_row("B")], self.snapshot)
        with self.assertRaisesRegex(ValueError, "A"):
            build_bundle(self.data)

    def test_mixed_drug_and_device_exports_use_the_drug_filing(self) -> None:
        raw = yaml.safe_load(self.first.read_text(encoding="utf-8"))
        device = {
            **raw["filings"][0], "type": "device", "number": "DEVICE-99",
            "cfdi_company_id": "DEVICE", "status": "cancelled", "last_seen": "2026-12-05",
        }
        raw["filings"].insert(0, device)
        self.first.write_text(yaml.safe_dump(raw), encoding="utf-8")
        self.sync([_row("B", day="02")])
        bundle = build_bundle(self.data)
        first = bundle["institutions"][0]
        self.assertEqual(first["filing_number"], "TEST-A")
        self.assertEqual(first["filing_status"], "missing_pending_review")
        self.assertEqual([f["type"] for f in first["filings"]], ["drug", "device"])
        self.assertEqual(first["filings"][1]["status"], "cancelled")
        write_csv_exports(bundle, self.root, "mixed")
        with (self.root / "cnh-institutions-mixed.csv").open(encoding="utf-8-sig") as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual(row["cfdi_company_id"], "A")
        self.assertEqual(row["filing_number"], "TEST-A")
        self.assertEqual(row["filing_status"], "missing_pending_review")
        self.assertEqual(row["filing_last_observed_status"], "filed")
        self.assertEqual(row["filing_last_seen"], "2026-12-01")
        self.assertEqual(row["cfdi_snapshot_date"], "2026-12-02")
