"""Unit tests for maintenance tools: cfdi_diff, issue_to_pr, apply_review, release_notes."""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "service"))

from app.feedback import GRADE_LABELS, KIND_LABELS, build_issue_payload  # noqa: E402

from tools.apply_review import apply_review_file  # noqa: E402
from tools.cfdi_diff import apply_cfdi_snapshot, format_markdown  # noqa: E402
from tools.issue_to_pr import apply_alias_issue, parse_issue_body  # noqa: E402
from tools.release_notes import diff_bundles  # noqa: E402
from tools.validate import validate_repo  # noqa: E402

SCHEMA_PATH = ROOT / "schema" / "institution.schema.json"
ALIAS_TEMPLATE_PATH = ROOT / ".github" / "ISSUE_TEMPLATE" / "alias.yml"
FEEDBACK_HTML_PATH = ROOT / "service" / "app" / "templates" / "feedback.html"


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


def test_cfdi_diff_add_rename_and_cancel(tmp_path: Path) -> None:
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
        w = csv.DictWriter(fh, fieldnames=["id", "official_name", "candidate_alias", "kind", "suggested_grade", "evidence_url", "note", "decision"])
        w.writeheader()
        w.writerow({"id": "CNH-43-0001", "official_name": "中南大学湘雅二医院", "candidate_alias": "湘雅医院", "kind": "short_name", "suggested_grade": "C", "evidence_url": "", "note": "实为湘雅一院", "decision": "N"})
        w.writerow({"id": "CNH-43-0001", "official_name": "中南大学湘雅二医院", "candidate_alias": "湖南医科大学附属第二医院", "kind": "historical", "suggested_grade": "A", "evidence_url": "https://www.xyeyy.com/history", "note": "", "decision": "Y"})

    counts = apply_review_file(review_path=review_csv, data_dir=data, reviewer="pppfff")
    assert counts["approved"] == 1
    assert counts["rejected"] == 1
    rec2 = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert any(a["name"] == "湘雅医院" and a.get("status") == "rejected" for a in rec2["aliases"])
    assert any(a["name"] == "湖南医科大学附属第二医院" and a["grade"] == "A" for a in rec2["aliases"])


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


def _render_alias_issue_form(values_by_id: dict[str, str]) -> str:
    template = yaml.safe_load(ALIAS_TEMPLATE_PATH.read_text(encoding="utf-8"))
    sections = []
    for item in template["body"]:
        field_id = item.get("id")
        if not field_id:
            continue
        label = item["attributes"]["label"]
        val = values_by_id.get(field_id, "") or "_No response_"
        sections.append(f"### {label}\n\n{val}")
    return "\n\n".join(sections) + "\n"


def test_alias_form_schema_and_feedback_in_sync() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    alias_props = schema["properties"]["aliases"]["items"]["properties"]
    schema_kinds = set(alias_props["kind"]["enum"])
    schema_grades = set(alias_props["grade"]["enum"])

    assert set(KIND_LABELS) == schema_kinds
    assert set(GRADE_LABELS) == schema_grades

    template = yaml.safe_load(ALIAS_TEMPLATE_PATH.read_text(encoding="utf-8"))
    by_id = {item["id"]: item for item in template["body"] if "id" in item}
    assert set(by_id["kind"]["attributes"]["options"]) == set(KIND_LABELS.values())
    assert set(by_id["grade"]["attributes"]["options"]) == set(GRADE_LABELS.values())

    html = FEEDBACK_HTML_PATH.read_text(encoding="utf-8")
    kind_block = re.search(r'<select[^>]*name="kind"[^>]*>(.*?)</select>', html, re.S)
    grade_block = re.search(r'<select[^>]*name="grade"[^>]*>(.*?)</select>', html, re.S)
    assert kind_block is not None and grade_block is not None
    assert set(re.findall(r'value="([^"]+)"', kind_block.group(1))) == schema_kinds
    assert set(re.findall(r'value="([^"]+)"', grade_block.group(1))) == schema_grades

    kind_tokens = {opt.split("（", 1)[0].strip() for opt in by_id["kind"]["attributes"]["options"]}
    assert kind_tokens == schema_kinds

    _, body, _ = build_issue_payload(
        feedback_type="alias",
        institution="CNH-43-0001",
        alias="湘雅二院",
        kind="english_variant",
        grade="B",
        evidence="https://clinicaltrials.gov/study/NCT00000001",
    )
    parsed = parse_issue_body(body)
    for item in template["body"]:
        if "id" not in item:
            continue
        assert item["attributes"]["label"] in parsed


@pytest.mark.parametrize("source", ["issue_template", "web_feedback"])
def test_issue_to_pr_roundtrip_all_kinds_and_grades(tmp_path: Path, source: str) -> None:
    data = _setup_mini_data(tmp_path)
    cases = [
        ("short_name", "C", "湘雅二院简称", "", "https://www.xyeyy.com/c-ref"),
        ("official_variant", "A", "中南大学湘雅第二附属医院", "", "https://www.xyeyy.com/official"),
        ("parallel_name", "A", "湖南省精神卫生中心", "", "https://www.xyeyy.com/parallel"),
        ("historical", "B", "湖南医科大学附属第二医院", "", "https://www.xyeyy.com/history"),
        ("campus", "A", "湘雅二医院芙蓉院区", "芙蓉院区", "https://www.xyeyy.com/campus"),
        ("english", "A", "The Second Xiangya Hospital of Central South University", "", "https://www.xyeyy.com/en"),
        ("english_variant", "B", "Second Xiangya Hospital, CSU", "", "https://clinicaltrials.gov/study/NCT00000001"),
    ]

    for idx, (kind, grade, alias, campus, evidence) in enumerate(cases, start=1):
        if source == "issue_template":
            body = _render_alias_issue_form({
                "institution": "CNH-43-0001",
                "alias": alias,
                "kind": KIND_LABELS[kind],
                "campus": campus,
                "grade": GRADE_LABELS[grade],
                "evidence": evidence,
                "note": f"case {idx}",
            })
        else:
            _, body, _ = build_issue_payload(
                feedback_type="alias",
                institution="CNH-43-0001",
                alias=alias,
                kind=kind,
                campus=campus,
                grade=grade,
                evidence=evidence,
                note=f"case {idx}",
            )

        path, entry = apply_alias_issue(
            body=body,
            data_dir=data,
            reviewer="pppfff",
            issue_number=100 + idx,
        )
        assert entry["kind"] == kind
        assert entry["grade"] == grade
        assert entry["evidence"][0]["url"] == evidence
        if kind == "campus":
            assert entry["campus"] == campus

    rec = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert rec["english_name"] == "The Second Xiangya Hospital of Central South University"
    errors, _, _ = validate_repo(data_dir=data, schema_path=SCHEMA_PATH)
    assert errors == []


def test_issue_to_pr_heading_order_chinese_kind_and_unknown_kind(tmp_path: Path) -> None:
    data = _setup_mini_data(tmp_path)
    reordered_body = """### 别名类型

并列挂牌名称

### 建议别名

中南大学附属湘雅二院

### 所属机构（ID 或完整备案名称）

CNH-43-0001

### 建议证据等级

A（官方来源：医院官网/备案/卫健委）

### 证据链接（A/B 级必填）

https://www.xyeyy.com/about
"""
    _, entry = apply_alias_issue(body=reordered_body, data_dir=data, reviewer="pppfff", issue_number=201)
    assert entry["name"] == "中南大学附属湘雅二院"
    assert entry["kind"] == "parallel_name"
    assert entry["grade"] == "A"
    assert entry["evidence"][0]["url"] == "https://www.xyeyy.com/about"

    bad_kind_body = _render_alias_issue_form({
        "institution": "CNH-43-0001",
        "alias": "未知类型测试",
        "kind": "not_a_real_kind",
        "grade": GRADE_LABELS["C"],
    })
    with pytest.raises(ValueError, match="Unrecognized alias kind"):
        apply_alias_issue(body=bad_kind_body, data_dir=data, reviewer="pppfff", issue_number=202)

