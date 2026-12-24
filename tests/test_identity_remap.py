"""Identity continuity across a provider's company ID change. Synthetic data only."""

from __future__ import annotations

import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases.normalize import normalize  # noqa: E402
from tools.build import build_bundle  # noqa: E402
from tools.cfdi_diff import apply_cfdi_snapshot  # noqa: E402


def _snapshot(path: Path, *rows: dict) -> None:
    # Exercise the import boundary even for invalid snapshots rejected by the collector.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


class TestIdentityRemap(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.previous = self.root / "prior.csv"
        self.current = self.data / "sources/cfdi/latest.csv"
        self.history = self.data / "sources/cfdi/id_changes.csv"
        self.ledger = self.data / "id_ledger.csv"
        self.path = self.data / "institutions/43/CNH-43-0001.yaml"
        self.old = {
            "cfdi_company_id": "OLD-01",
            "name": "甲测试医院",
            "province": "湖南省",
            "address": "湖南省长沙市测试路100号",
            "filing_number": "药临床机构备字2026000001",
            "filing_status": "filed",
            "source_url": "https://beian.cfdi.org.cn/test/prior",
            "accessed_at": "2026-09-05",
        }
        self.new = {
            **self.old, "cfdi_company_id": "NEW-01",
            "source_url": "https://beian.cfdi.org.cn/test/current", "accessed_at": "2026-12-01",
        }
        _snapshot(self.previous, self.old)
        apply_cfdi_snapshot(snapshot_csv=self.previous, data_dir=self.data)
        _snapshot(self.current, self.new)

    def _all_files(self) -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def _apply(self, **kwargs) -> dict:
        return apply_cfdi_snapshot(
            snapshot_csv=self.current, data_dir=self.data, previous_snapshot=self.previous, **kwargs
        )

    def _assert_blocked(self) -> None:
        before = self._all_files()
        with self.assertRaises(ValueError):
            self._apply()
        self.assertEqual(self._all_files(), before)

    def test_company_id_reuse_cannot_turn_one_hospital_into_another(self) -> None:
        replacement = {
            **self.new, "cfdi_company_id": self.old["cfdi_company_id"],
            "name": "乙医院", "address": "湖南省衡阳市示例路2号",
            "filing_number": "药临床机构备字2026000002",
        }
        unrelated = {
            **self.new, "cfdi_company_id": "EXTRA", "name": "丙医院",
            "filing_number": "药临床机构备字2026000003",
        }
        _snapshot(self.current, unrelated, replacement)
        for dry in (True, False):
            for prior in (None, self.previous):
                with self.subTest(previous=bool(prior), dry_run=dry):
                    before = self._all_files()
                    with self.assertRaisesRegex(ValueError, "OLD-01"):
                        apply_cfdi_snapshot(
                            snapshot_csv=self.current, data_dir=self.data,
                            previous_snapshot=prior, dry_run=dry,
                        )
                    self.assertEqual(self._all_files(), before)

    def test_rename_cannot_keep_a_conflicting_city(self) -> None:
        _snapshot(self.current, {
            **self.new, "cfdi_company_id": self.old["cfdi_company_id"],
            "name": "乙医院", "address": "湖南省衡阳市示例路2号",
        })
        self._assert_blocked()

    def test_same_city_does_not_justify_a_new_name_and_filing_number(self) -> None:
        _snapshot(self.current, {
            **self.new, "cfdi_company_id": self.old["cfdi_company_id"],
            "name": "同址乙医院", "filing_number": "药临床机构备字2026000002",
        })
        self._assert_blocked()

    def test_new_number_cannot_keep_a_conflicting_city(self) -> None:
        _snapshot(self.current, {
            **self.new, "cfdi_company_id": self.old["cfdi_company_id"],
            "filing_number": "药临床机构备字2026000002", "address": "湖南省衡阳市示例路2号",
        })
        self._assert_blocked()

    def test_number_only_change_preserves_owner(self) -> None:
        revised = {
            **self.new, "cfdi_company_id": self.old["cfdi_company_id"],
            "filing_number": "药临床机构备字2026000002",
        }
        _snapshot(self.current, revised)
        owner = _read(self.ledger)
        result = self._apply()
        self.assertEqual(_read(self.ledger), owner)
        self.assertEqual(len(result["filing_number_changed"]), 1)
        self.assertEqual(result["renamed"], [])
        self.assertEqual(result["remapped"], [])
        record = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertEqual(record["id"], owner[0]["id"])
        self.assertEqual(record["filings"][0]["number"], revised["filing_number"])

    def test_reused_number_requires_prior_snapshot(self) -> None:
        before = self._all_files()
        with self.assertRaises(ValueError):
            apply_cfdi_snapshot(snapshot_csv=self.current, data_dir=self.data)
        self.assertEqual(self._all_files(), before)

    def test_unrelated_name_and_address_are_blocked(self) -> None:
        _snapshot(self.current, {**self.new, "name": "乙测试医院", "address": "长沙市测试路101号"})
        self._assert_blocked()

    def test_two_empty_addresses_cannot_corroborate_a_rename(self) -> None:
        _snapshot(self.previous, {**self.old, "address": ""})
        _snapshot(self.current, {**self.new, "name": "乙测试医院", "address": ""})
        self._assert_blocked()

    def test_cross_province_change_is_blocked(self) -> None:
        _snapshot(self.current, {**self.new, "province": "湖北省"})
        self._assert_blocked()

    def test_duplicate_filing_number_in_either_snapshot_is_blocked(self) -> None:
        duplicate = {**self.new, "cfdi_company_id": "DUP"}
        _snapshot(self.current, self.new, duplicate)
        self._assert_blocked()
        _snapshot(self.current, self.new)
        _snapshot(self.previous, self.old, {**self.old, "cfdi_company_id": "DUP"})
        self._assert_blocked()

    def test_prior_snapshot_must_correspond_to_the_old_id(self) -> None:
        _snapshot(self.previous, {**self.old, "cfdi_company_id": "NOT-THE-OLD-ID"})
        self._assert_blocked()

    def test_dry_run_reports_identity_change_without_writing(self) -> None:
        before = self._all_files()
        diff = self._apply(dry_run=True)
        self.assertEqual(len(diff["remapped"]), 1)
        self.assertEqual(diff["added"], [])
        self.assertEqual(diff["missing_pending_review"], [])
        self.assertEqual(self._all_files(), before)

    def test_same_name_new_address_keeps_identity_and_is_idempotent(self) -> None:
        _snapshot(self.current, {**self.new, "address": "长沙市新区路2号"})
        initial = _read(self.ledger)[0]
        diff = self._apply()
        self.assertEqual(len(diff["remapped"]), 1)
        self.assertEqual(diff["added"], [])
        self.assertEqual(diff["missing_pending_review"], [])
        self.assertEqual(diff["status_changed"], [])
        self.assertEqual(list((self.data / "institutions").glob("*/*.yaml")), [self.path])
        rec = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rec["id"], initial["id"])
        self.assertEqual(rec["status"], "active")
        self.assertEqual(len(rec["filings"]), 1)
        filing = rec["filings"][0]
        self.assertEqual(filing["cfdi_company_id"], self.new["cfdi_company_id"])
        self.assertEqual(filing["number"], self.old["filing_number"])
        self.assertEqual(filing["status"], "filed")
        self.assertEqual(filing["first_seen"], self.old["accessed_at"])
        self.assertEqual(filing["last_seen"], self.new["accessed_at"])
        self.assertEqual(filing["source_url"], self.new["source_url"])
        self.assertEqual(_read(self.ledger), [initial])
        history = _read(self.history)
        self.assertEqual(len(history), 1)
        self.assertIn(self.old["cfdi_company_id"], history[0].values())
        self.assertIn(self.new["cfdi_company_id"], history[0].values())
        self.assertIn(initial["id"], history[0].values())
        bundle = build_bundle(self.data)
        self.assertEqual(bundle["institutions"][0]["filing_status"], "filed")
        self.assertEqual(bundle["stats"]["missing_pending_review"], 0)
        before = self._all_files()
        repeated = self._apply()
        self.assertEqual(repeated["remapped"], [])
        self.assertEqual(self._all_files(), before)

    def test_name_suffix_is_ignored_when_old_address_is_unavailable(self) -> None:
        _snapshot(self.previous, {**self.old, "address": ""})
        _snapshot(self.current, {**self.new, "name": self.old["name"] + "药物临床试验机构"})
        diff = self._apply()
        self.assertEqual(len(diff["remapped"]), 1)
        self.assertEqual(diff["added"], [])
        self.assertEqual(diff["missing_pending_review"], [])

    def test_verified_address_allows_rename_without_duplicate_canonical_alias(self) -> None:
        new_name = "乙测试医院"
        rec = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        rec["aliases"] = [{
            "name": "乙 测试医院", "kind": "official_variant", "grade": "A",
            "evidence": [{"url": self.old["source_url"], "accessed": self.old["accessed_at"]}],
        }]
        self.path.write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
        _snapshot(self.current, {**self.new, "name": new_name, "address": "长沙市测试路100号"})
        diff = self._apply()
        self.assertEqual(len(diff["remapped"]), 1)
        self.assertEqual(len(diff["renamed"]), 1)
        self.assertEqual(diff["missing_pending_review"], [])
        rec = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertEqual(rec["name"], new_name)
        self.assertEqual(rec["filings"][0]["status"], "filed")
        approved = [a for a in rec["aliases"] if a.get("status", "approved") == "approved"]
        keys = [normalize(a["name"]) for a in approved]
        self.assertNotIn(normalize(new_name), keys)
        self.assertEqual(keys.count(normalize(self.old["name"])), 1)
        old = next(a for a in approved if normalize(a["name"]) == normalize(self.old["name"]))
        self.assertEqual(old["kind"], "historical")
        self.assertEqual(old["evidence"][0]["accessed"], self.old["accessed_at"])
        self.assertEqual(old["evidence"][0]["url"], self.old["source_url"])
