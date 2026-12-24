"""Core library unit tests: normalization, 3-tier matching, disambiguation, campus, cancelled, CLI."""

from __future__ import annotations

import json

from cn_hospital_aliases import Registry, __version__, normalize, normalize_city, province_code
from cn_hospital_aliases.cli import main as cli_main


def _fixture_registry() -> Registry:
    bundle = {
        "version": "1.0.0-test",
        "cfdi_snapshot_date": "2026-09-05",
        "institutions": [
            {
                "id": "CNH-11-0001",
                "name": "中国医学科学院北京协和医院",
                "province": "北京市",
                "city": "北京市",
                "status": "active",
                "filing_number": "药临床机构备字2020000347",
                "filing_status": "filed",
                "filings": [
                    {
                        "type": "drug",
                        "number": "药临床机构备字2020000347",
                        "status": "filed",
                        "cfdi_company_id": "CID-PUMCH",
                        "first_seen": "2026-09-05",
                        "last_seen": "2026-09-05",
                    }
                ],
                "aliases": [
                    {"name": "北京协和医院", "kind": "official_variant", "grade": "A"},
                    {"name": "协和医院", "kind": "short_name", "grade": "C", "reviewed_by": "pppfff", "reviewed_at": "2026-12-05"},
                    {"name": "北京协和医院西单院区", "kind": "campus", "campus": "西单院区", "grade": "A"},
                    {"name": "未确认候选", "kind": "short_name", "grade": "C", "status": "proposed"},
                    {"name": "已否决名称", "status": "rejected", "reason": "test"},
                ],
            },
            {
                "id": "CNH-42-0001",
                "name": "华中科技大学同济医学院附属协和医院",
                "province": "湖北省",
                "city": "武汉市",
                "status": "active",
                "filing_number": "药临床机构备字2020000101",
                "filing_status": "filed",
                "aliases": [
                    {"name": "武汉协和医院", "kind": "short_name", "grade": "A"},
                    {"name": "协和医院", "kind": "short_name", "grade": "C", "reviewed_by": "pppfff", "reviewed_at": "2026-12-05"},
                ],
            },
            {
                "id": "CNH-35-0001",
                "name": "福建医科大学附属协和医院",
                "province": "福建省",
                "city": "福州市",
                "status": "active",
                "filing_number": "药临床机构备字2020000102",
                "filing_status": "filed",
                "aliases": [
                    {"name": "协和医院", "kind": "short_name", "grade": "C", "reviewed_by": "pppfff", "reviewed_at": "2026-12-05"},
                ],
            },
            {
                "id": "CNH-43-0007",
                "name": "中南大学湘雅二医院",
                "province": "湖南省",
                "city": "长沙市",
                "status": "active",
                "filing_number": "药临床机构备字2020000438",
                "filing_status": "filed",
                "aliases": [
                    {"name": "湘雅二院", "kind": "short_name", "grade": "C", "reviewed_by": "pppfff", "reviewed_at": "2026-12-05"},
                    {"name": "The Second Xiangya Hospital of Central South University", "kind": "english", "grade": "A"},
                ],
            },
            {
                "id": "CNH-31-0001",
                "name": "上海交通大学医学院附属瑞金医院",
                "province": "上海市",
                "city": "上海市",
                "status": "inactive",
                "filing_number": "药临床机构备字2019000099",
                "filing_status": "cancelled",
                "aliases": [
                    {"name": "广慈医院", "kind": "historical", "grade": "A", "valid_from": "1907", "valid_to": "1972"},
                ],
            },
        ],
    }
    return Registry.from_dict(bundle)


def test_normalize_conservative() -> None:
    assert normalize("中國醫學科學院北京協和醫院") == "中国医学科学院北京协和医院"
    assert normalize("  The First Hospital, Peking Univ. ") == "firsthospitalpekinguniv"
    assert normalize("Therapy Center") == "therapycenter"
    assert normalize("华西医院（四川省国际医院）") == normalize("华西医院(四川省国际医院)")
    # Semantic words are preserved
    assert normalize("北京市医院") != normalize("北京医院")


def test_location_normalization() -> None:
    assert province_code("湖南省") == "43"
    assert province_code("湖南") == "43"
    assert province_code("Hunan Province") == "43"
    assert province_code("中国香港") == "81"
    assert province_code("Hong Kong") == "81"
    assert normalize_city("长沙市") == "长沙"
    assert normalize_city("Changsha City") == "长沙"
    assert normalize_city("Beijing") == "北京"


def test_matched_grade_c_and_english_the() -> None:
    reg = _fixture_registry()
    r1 = reg.resolve("湘雅二院")
    assert r1.status == "matched"
    assert r1.institution.id == "CNH-43-0007"
    assert r1.matched_alias.grade == "C"
    assert r1.matched_alias.kind == "short_name"

    r2 = reg.resolve("Second Xiangya Hospital of Central South University")
    assert r2.status == "matched"
    assert r2.institution.id == "CNH-43-0007"


def test_campus_resolution() -> None:
    reg = _fixture_registry()
    r = reg.resolve("北京协和医院西单院区")
    assert r.status == "matched"
    assert r.institution.id == "CNH-11-0001"
    assert r.matched_alias.kind == "campus"
    assert r.matched_alias.campus == "西单院区"


def test_cancelled_filing_still_resolves() -> None:
    reg = _fixture_registry()
    r = reg.resolve("广慈医院")
    assert r.status == "matched"
    assert r.institution.id == "CNH-31-0001"
    assert r.institution.filing_status == "cancelled"
    assert r.matched_alias.kind == "historical"


def test_proposed_and_rejected_excluded() -> None:
    reg = _fixture_registry()
    assert reg.resolve("未确认候选").status != "matched"
    assert reg.resolve("已否决名称").status != "matched"


def test_ambiguous_and_disambiguation() -> None:
    reg = _fixture_registry()
    # Without location -> ambiguous returning ALL 3 exact candidates even if limit=1
    r_all = reg.resolve("协和医院", limit=1)
    assert r_all.status == "ambiguous"
    assert r_all.institution is None
    assert len(r_all.candidates) == 3
    assert {c.institution.id for c in r_all.candidates} == {"CNH-11-0001", "CNH-42-0001", "CNH-35-0001"}

    # Disambiguate by province
    r_hb = reg.resolve("协和医院", province="湖北")
    assert r_hb.status == "matched"
    assert r_hb.institution.id == "CNH-42-0001"

    # Disambiguate by English city
    assert reg.resolve("协和医院", city="Wuhan").institution.id == "CNH-42-0001"
    assert reg.resolve("协和医院", city="Fuzhou").status == "ambiguous"
    r_fz = reg.resolve("协和医院", city="Fuzhou", province="福建")
    assert r_fz.status == "matched"
    assert r_fz.institution.id == "CNH-35-0001"

    # Non-matching province stays ambiguous (does not pick arbitrary match)
    r_gd = reg.resolve("协和医院", province="广东省")
    assert r_gd.status == "ambiguous"
    assert r_gd.institution is None


def test_fuzzy_suggested_never_fills_id() -> None:
    reg = _fixture_registry()
    r = reg.resolve("中南大学湘雅第二医院")
    assert r.status == "suggested"
    assert r.institution is None
    assert len(r.candidates) >= 1
    assert r.candidates[0].institution.id == "CNH-43-0007"


def test_suggest_autocomplete() -> None:
    reg = _fixture_registry()
    items = reg.suggest("湘雅")
    assert len(items) == 1
    assert items[0]["id"] == "CNH-43-0007"


def test_cli_json_output(capsys) -> None:
    rc = cli_main(["resolve", "华西医院", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "matched"
    assert payload["institution"]["id"] == "CNH-51-0011"
    assert payload["data_version"] == __version__

    rc2 = cli_main(["info", "--json"])
    assert rc2 == 0
    info = json.loads(capsys.readouterr().out)
    assert info["stats"]["institutions"] == len(Registry.load_default().institutions) >= 2039
