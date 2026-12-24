"""Unit tests for maintenance tools: cfdi_diff, issue_to_pr, apply_review, release_notes."""

from __future__ import annotations

import csv
import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.apply_review import apply_review_file  # noqa: E402
from tools.cfdi_diff import apply_cfdi_snapshot, format_markdown  # noqa: E402
from tools.issue_to_pr import apply_alias_issue, parse_issue_body  # noqa: E402
from tools.release_notes import diff_bundles  # noqa: E402
from tools.sync_cfdi import fetch_pages, write_latest_csv  # noqa: E402


def _setup_mini_data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    inst = {
        "id": "CNH-43-0001",
        "name": "中南大学湘雅二医院",
        "province": "湖南省",
        "city": "长沙市",
        "status": "active",
        "filings": [
            {
                "type": "drug",
                "number": "药临床机构备字2020000438",
                "status": "filed",
                "cfdi_company_id": "CID-XY2",
                "first_seen": "2026-09-05",
                "last_seen": "2026-09-05",
                "source_url": "https://beian.cfdi.org.cn/page1",
            }
        ],
        "aliases": [
            {"name": "湘雅二院", "kind": "short_name", "grade": "C", "status": "proposed"}
        ],
    }
    p = data / "institutions/43/CNH-43-0001.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(inst, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with (data / "id_ledger.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "cfdi_company_id", "assigned_at", "retired_at", "note"])
        w.writeheader()
        w.writerow({"id": "CNH-43-0001", "cfdi_company_id": "CID-XY2", "assigned_at": "2026-09-05", "retired_at": "", "note": ""})
    return data


def test_cfdi_diff_add_and_rename(tmp_path: Path) -> None:
    data = _setup_mini_data(tmp_path)
    snap = tmp_path / "latest.csv"
    with snap.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["cfdi_company_id", "name", "province", "address", "filing_number", "filing_status", "source_url", "accessed_at"],
        )
        w.writeheader()
        # Rename existing hospital
        w.writerow({
            "cfdi_company_id": "CID-XY2",
            "name": "中南大学湘雅二医院（更名测试）",
            "province": "湖南省",
            "address": "湖南省长沙市人民中路139号",
            "filing_number": "药临床机构备字2020000438",
            "filing_status": "filed",
            "source_url": "https://beian.cfdi.org.cn/page2",
            "accessed_at": "2026-12-01",
        })
        # Add new institution in Hunan
        w.writerow({
            "cfdi_company_id": "CID-NEW",
            "name": "长沙市新增医院",
            "province": "湖南省",
            "address": "湖南省长沙市测试路1号",
            "filing_number": "药临床机构备字2026000999",
            "filing_status": "filed",
            "source_url": "https://beian.cfdi.org.cn/page2",
            "accessed_at": "2026-12-01",
        })

    diff = apply_cfdi_snapshot(snapshot_csv=snap, data_dir=data)
    assert len(diff["added"]) == 1
    assert diff["added"][0]["id"] == "CNH-43-0002"
    assert len(diff["renamed"]) == 1

    # Check old name preserved as historical A alias
    updated = yaml.safe_load((data / "institutions/43/CNH-43-0001.yaml").read_text(encoding="utf-8"))
    assert updated["name"] == "中南大学湘雅二医院（更名测试）"
    hist = [a for a in updated["aliases"] if a.get("kind") == "historical"]
    assert len(hist) == 1
    assert hist[0]["name"] == "中南大学湘雅二医院"
    assert hist[0]["grade"] == "A"
    assert "新增备案机构" in format_markdown(diff, "2026-12-01")


def test_issue_to_pr_and_apply_review(tmp_path: Path) -> None:
    data = _setup_mini_data(tmp_path)
    body = """### 所属机构（ID 或完整备案名称）

CNH-43-0001

### 建议别名

湘雅二院

### 别名类型

short_name（简称/俗称）

### 建议证据等级

C（行业通用口语：需维护者确认）

### 证据链接（A/B 级必填）

_No response_

### 补充说明

临床试验常用口语简称
"""
    fields = parse_issue_body(body)
    assert "CNH-43-0001" in fields["所属机构（ID 或完整备案名称）"]

    path, entry = apply_alias_issue(body=body, data_dir=data, reviewer="pppfff", issue_number=12)
    assert entry["grade"] == "C"
    assert entry["reviewed_by"] == "pppfff"
    rec = yaml.safe_load(path.read_text(encoding="utf-8"))
    # Upgraded proposed in place (no duplicate)
    assert len(rec["aliases"]) == 1
    assert "status" not in rec["aliases"][0]

    # Apply review CSV with a rejection and an approval
    review_csv = tmp_path / "review.csv"
    with review_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "official_name", "candidate_alias", "kind", "suggested_grade", "evidence_url", "accessed", "note", "decision"])
        w.writeheader()
        w.writerow({"id": "CNH-43-0001", "official_name": "中南大学湘雅二医院", "candidate_alias": "湘雅医院", "kind": "short_name", "suggested_grade": "C", "evidence_url": "", "note": "实为湘雅一院", "decision": "N"})
        w.writerow({"id": "CNH-43-0001", "official_name": "中南大学湘雅二医院", "candidate_alias": "湖南医科大学附属第二医院", "kind": "historical", "suggested_grade": "A", "evidence_url": "https://www.xyeyy.com/history", "accessed": "2026-11-11", "note": "", "decision": "Y"})

    counts = apply_review_file(review_path=review_csv, data_dir=data, reviewer="pppfff")
    assert counts["approved"] == 1
    assert counts["rejected"] == 1
    rec2 = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert any(a["name"] == "湘雅医院" and a.get("status") == "rejected" for a in rec2["aliases"])
    approved = next(a for a in rec2["aliases"] if a["name"] == "湖南医科大学附属第二医院")
    assert approved["grade"] == "A"
    assert approved["evidence"][0]["accessed"] == "2026-11-11"


def test_release_notes_diff() -> None:
    old = {
        "version": "1.0.0",
        "cfdi_snapshot_date": "2026-09-05",
        "stats": {"institutions": 1, "approved_aliases": 0, "grades": {"A": 0, "B": 0, "C": 0}},
        "institutions": [{"id": "CNH-43-0001", "name": "中南大学湘雅二医院", "province": "湖南省", "status": "active", "filing_status": "filed", "aliases": []}],
    }
    new = {
        "version": "1.0.1",
        "cfdi_snapshot_date": "2026-09-05",
        "stats": {"institutions": 1, "approved_aliases": 1, "grades": {"A": 0, "B": 0, "C": 1}},
        "institutions": [
            {
                "id": "CNH-43-0001",
                "name": "中南大学湘雅二医院",
                "province": "湖南省",
                "status": "active",
                "filing_status": "filed",
                "aliases": [{"name": "湘雅二院", "kind": "short_name", "grade": "C"}],
            }
        ],
    }
    md = diff_bundles(old, new)
    assert "湘雅二院" in md
    assert "+1" in md


def _snapshot_row(**changes: str) -> dict:
    return {
        "cfdi_company_id": "CID-XY2",
        "name": "中南大学湘雅二医院",
        "province": "湖南省",
        "address": "湖南省长沙市",
        "filing_number": "药临床机构备字2020000438",
        "filing_status": "filed",
        "source_url": "https://beian.cfdi.org.cn/page2",
        "accessed_at": "2026-12-01",
        **changes,
    }


def test_review_selects_template_or_explicit_sheet(tmp_path: Path) -> None:
    from cn_hospital_aliases.xlsx import write_xlsx

    data = _setup_mini_data(tmp_path)
    review = tmp_path / "proposed-batch2.xlsx"
    rows = [
        ["id", "candidate_alias", "kind", "suggested_grade", "decision"],
        ["CNH-43-0001", "湘雅二院", "short_name", "C", "Y"],
    ]
    write_xlsx(review, [("填写说明", [["说明"]]), ("待审候选_批次2", rows)])
    counts = apply_review_file(review_path=review, data_dir=data, reviewer="maintainer", dry_run=True)
    assert counts["approved"] == 1
    renamed = review.rename(tmp_path / "custom.xlsx")
    counts = apply_review_file(review_path=renamed, data_dir=data, reviewer="maintainer", sheet="待审候选_批次2")
    assert counts["approved"] == 1


def test_missing_is_pending_then_explicit_cancel_and_reactivation(tmp_path: Path) -> None:
    data = _setup_mini_data(tmp_path)
    path = data / "institutions/43/CNH-43-0001.yaml"
    original = path.read_bytes()
    snap = tmp_path / "latest.csv"
    other = _snapshot_row(cfdi_company_id="CID-NEW", filing_number="TEST-2", name="新增医院")
    write_latest_csv([other], snap)
    missing = apply_cfdi_snapshot(snapshot_csv=snap, data_dir=data)
    assert not missing["status_changed"]
    assert [r["id"] for r in missing["missing_pending_review"]] == ["CNH-43-0001"]
    assert "待核" in format_markdown(missing, "2026-12-01")
    assert path.read_bytes() == original

    for day, status, state in [("02", "filed", "active"), ("03", "cancelled", "inactive"), ("04", "filed", "active")]:
        date = f"2026-12-{day}"
        row = _snapshot_row(filing_status=status, accessed_at=date)
        write_latest_csv([row, {**other, "accessed_at": date}], snap)
        diff = apply_cfdi_snapshot(snapshot_csv=snap, data_dir=data)
        assert not diff["missing_pending_review"]
        assert len(diff["status_changed"]) == (0 if day == "02" else 1)
        rec = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert rec["status"] == state
        assert rec["filings"][0]["status"] == status
        assert rec["filings"][0]["last_seen"] == date
        assert rec["filings"][0]["source_url"] == row["source_url"]


def test_invalid_snapshot_rejected_before_any_write(tmp_path: Path) -> None:
    data = _setup_mini_data(tmp_path)
    snap = tmp_path / "import.csv"
    first = _snapshot_row(filing_status="cancelled")
    other = _snapshot_row(cfdi_company_id="CID-NEW", filing_number="TEST-2", name="新增医院")
    before = {p: p.read_bytes() for p in data.rglob("*") if p.is_file()}
    for rows in (
        [], [first, first], [first, {**other, "name": ""}],
        [first, {**other, "accessed_at": ""}], [first, {**other, "accessed_at": "2026-02-31"}],
        [first, {**other, "filing_status": "unknown"}], [first, {**other, "source_url": ""}],
    ):
        with snap.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(first))
            writer.writeheader()
            writer.writerows(rows)
        with unittest.TestCase().assertRaises(ValueError):
            apply_cfdi_snapshot(snapshot_csv=snap, data_dir=data)
        assert before == {p: p.read_bytes() for p in data.rglob("*") if p.is_file()}


def test_empty_or_incomplete_cfdi_page_is_not_complete(tmp_path: Path) -> None:
    page = {
        "totalRows": 0, "curPage": 1, "retrieved_at": "2026-12-01T12:00:00Z",
        "source_url": "https://beian.cfdi.org.cn/page1", "data": [],
    }
    for total, records in [(0, []), (1, []), (1, [{"companyId": "CID", "compName": ""}])]:
        page.update(totalRows=total, data=records)
        (tmp_path / "page-00001.json").write_text(json.dumps(page), encoding="utf-8")
        with unittest.TestCase().assertRaises((ValueError, RuntimeError)):
            fetch_pages(tmp_path)
        assert not (tmp_path / "manifest.json").exists()


def test_evidence_requires_real_access_date(tmp_path: Path) -> None:
    data = _setup_mini_data(tmp_path)
    path = data / "institutions/43/CNH-43-0001.yaml"
    original = path.read_bytes()
    review = tmp_path / "review.csv"
    for value in ("", "2026-02-31"):
        review.write_text(
            "id,candidate_alias,kind,suggested_grade,evidence_url,accessed,decision\n"
            f"CNH-43-0001,湘雅二院,short_name,A,https://example.org/ref,{value},Y\n",
            encoding="utf-8",
        )
        with unittest.TestCase().assertRaises(ValueError):
            apply_review_file(review_path=review, data_dir=data, reviewer="maintainer")
        assert path.read_bytes() == original


def _setup_english_record(tmp_path: Path) -> tuple[Path, Path]:
    data = _setup_mini_data(tmp_path)
    path = data / "institutions/43/CNH-43-0001.yaml"
    rec = yaml.safe_load(path.read_text(encoding="utf-8"))
    rec["english_name"] = "Test Hospital"
    rec["aliases"] = [
        {
            "name": "Test Hospital", "kind": "english", "grade": "C",
            "reviewed_by": "original-reviewer", "reviewed_at": "2026-01-15",
            "valid_from": "2001", "valid_to": "2025",
            "evidence": [{"url": "https://example.org/ref", "accessed": "2026-01-14", "note": "original"}],
        },
        {"name": "Alternate Hospital", "kind": "english_variant", "grade": "B",
         "evidence": [{"url": "https://example.org/other", "accessed": "2026-09-01"}]},
    ]
    path.write_text(yaml.safe_dump(rec), encoding="utf-8")
    return data, path


def test_upgrade_primary_english_preserves_original_history(tmp_path: Path) -> None:
    data, path = _setup_english_record(tmp_path)
    review = tmp_path / "review.csv"
    upgrade = (
        "id,candidate_alias,kind,suggested_grade,evidence_url,accessed,decision\n"
        "CNH-43-0001,Test Hospital,english,B,https://example.org/ref,2026-06-01,Y\n"
    )
    review.write_text(upgrade, encoding="utf-8")
    apply_review_file(review_path=review, data_dir=data, reviewer="importer")
    upgraded = yaml.safe_load(path.read_text(encoding="utf-8"))["aliases"][0]
    assert (upgraded["kind"], upgraded["grade"]) == ("english", "B")
    review.write_text(
        upgrade
        + "CNH-43-0001,Test Hospital,english,A,https://example.org/official,2026-11-01,Y\n"
        "CNH-43-0001,Other Hospital,english,B,https://example.org/new,2026-11-01,Y\n",
        encoding="utf-8",
    )
    for _ in range(2):
        apply_review_file(review_path=review, data_dir=data, reviewer="importer")
        rec = yaml.safe_load(path.read_text(encoding="utf-8"))
        primary = [a for a in rec["aliases"] if a["kind"] == "english"]
        assert len(primary) == 1
        entry = primary[0]
        assert entry["name"] == rec["english_name"] == "Test Hospital"
        assert entry["grade"] == "A"
        assert entry["reviewed_by"] == "original-reviewer"
        assert entry["reviewed_at"] == "2026-01-15"
        assert (entry["valid_from"], entry["valid_to"]) == ("2001", "2025")
        assert entry["evidence"] == [
            {"url": "https://example.org/ref", "accessed": "2026-01-14", "note": "original"},
            {"url": "https://example.org/ref", "accessed": "2026-06-01"},
            {"url": "https://example.org/official", "accessed": "2026-11-01"},
        ]
        assert len(rec["aliases"]) == 3
        assert rec["aliases"][-1]["kind"] == "english_variant"
        assert "reviewed_by" not in rec["aliases"][-1]


def test_reject_primary_english_clears_display_name_without_promoting_variant(tmp_path: Path) -> None:
    data, path = _setup_english_record(tmp_path)
    review = tmp_path / "review.csv"
    review.write_text(
        "id,candidate_alias,kind,decision,note\n"
        "CNH-43-0001,Test Hospital,english,N,invalid\n",
        encoding="utf-8",
    )
    apply_review_file(review_path=review, data_dir=data, reviewer="importer")
    rec = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "english_name" not in rec
    assert rec["aliases"][0]["status"] == "rejected"
    assert rec["aliases"][1]["kind"] == "english_variant"
