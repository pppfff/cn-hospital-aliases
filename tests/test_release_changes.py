"""Release notes distinguish corrections from new or removed aliases."""

from __future__ import annotations

import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.release_notes import diff_bundles  # noqa: E402


def _bundle() -> dict:
    return {
        "version": "1.0.0",
        "cfdi_snapshot_date": "2026-09-05",
        "stats": {"institutions": 1, "approved_aliases": 1, "grades": {"C": 1}},
        "institutions": [{
            "id": "CNH-13-0001", "name": "示例医院", "province": "河北省",
            "status": "active", "filing_status": "filed",
            "aliases": [{"name": "示例东院", "kind": "campus", "grade": "C"}],
        }],
    }


class ReleaseChangeTests(unittest.TestCase):
    def test_city_fill_and_grade_upgrade_are_not_new_aliases(self) -> None:
        old = _bundle()
        new = deepcopy(old)
        new["institutions"][0]["city"] = "沧州市"
        new["institutions"][0]["aliases"][0]["grade"] = "A"
        new["stats"]["grades"] = {"A": 1}
        report = diff_bundles(old, new)
        self.assertIn("城市变更 **1**", report)
        self.assertIn("未填写 → 沧州市", report)
        self.assertIn("别名证据等级变更 **1**", report)
        self.assertIn("`CNH-13-0001` 示例医院「示例东院」（C → A）", report)
        self.assertIn("新增别名 **+0**", report)
        self.assertIn("移除别名 **-0**", report)
        self.assertIn("沧州市 → 未填写", diff_bundles(new, old))
        self.assertIn("A → C", diff_bundles(new, old))

    def test_snapshot_only_and_legacy_inputs(self) -> None:
        old = _bundle()
        new = {**old, "cfdi_snapshot_date": "2026-12-24"}
        self.assertIn("`2026-09-05` → `2026-12-24`", diff_bundles(old, new))
        self.assertNotIn("快照日期变更", diff_bundles(old, old))
        self.assertIn("首次发布", diff_bundles(None, new))
        del old["cfdi_snapshot_date"]
        self.assertIn("`未记录` → `2026-12-24`", diff_bundles(old, new))

    def test_changed_name_is_an_addition_and_removal(self) -> None:
        old = _bundle()
        new = deepcopy(old)
        new["institutions"][0]["aliases"][0]["name"] = "示例西院"
        report = diff_bundles(old, new)
        self.assertIn("新增别名 **+1**", report)
        self.assertIn("移除别名 **-1**", report)
        self.assertNotIn("### 别名证据等级变更", report)
