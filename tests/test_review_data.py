"""Production regressions for campus evidence and unqualified group names."""

from __future__ import annotations

from cn_hospital_aliases import Registry, resolve_table


def test_campus_labels_survive_packaging_and_resolve_to_the_parent():
    reg = Registry.load_default()
    count = 0
    for inst in reg.institutions:
        for alias in inst.aliases:
            if alias.kind != "campus":
                continue
            result = reg.resolve(alias.name)
            assert result.status == "matched"
            assert result.institution.id == inst.id
            assert result.matched_alias.campus == alias.campus
            if alias.grade == "A":
                assert alias.evidence and all(e.url and e.accessed for e in alias.evidence)
                count += 1
    assert count >= 17


def test_group_names_do_not_silently_select_one_registered_center():
    reg = Registry.load_default()
    names = ["Chinese PLA General Hospital", "Fuwai Hospital, Chinese Academy of Medical Sciences"]
    rows = [[name, location] for name in names for location in ("", "北京", "深圳")]
    headers, output, _ = resolve_table(reg, ["site_name", "city"], rows)
    assert len(output) == len(rows)
    for row in output:
        fields = dict(zip(headers, row, strict=True))
        assert fields["cnh_status"] != "matched"
        assert not fields["cnh_id"] and not fields["cnh_filing_number"]
    for name, expected in [
        ("中国人民解放军总医院第一医学中心", "CNH-11-0031"),
        ("中国医学科学院阜外医院", "CNH-11-0010"),
    ]:
        assert reg.resolve(name).institution.id == expected


def test_site_list_qc_regressions():
    cases = [
        ("泰州市人民医院", "江苏省", "Taizhou", "CNH-32-0007", "consistent"),
        ("泰州市人民医院", "江苏省", "泰州", "CNH-32-0007", "consistent"),
        ("献县中医医院", "", "上海", "", "conflict"),
        ("献县中医医院", "上海市", "上海", "", "conflict"),
        ("北京协和医院", "Guangdon", "", "", "unknown"),
        ("北京协和医院", "Guangdong", "", "", "conflict"),
        ("北京协和医院西单院区", "", "", "CNH-11-0038", "not_provided"),
        ("协和医院", "", "", "", "not_provided"),
        ("协和医院", "湖北", "武汉", "", "unknown"),
        ("武汉协和医院车谷院区", "湖北", "武汉", "", "unknown"),
        ("Union Hospital, Tongji Medical University", "", "", "CNH-42-0002", "not_provided"),
        ("Shandong Cancer Hospital and Institute", "", "", "CNH-37-0010", "not_provided"),
        ("北京协和医院", "", "", "CNH-11-0038", "not_provided"),
        ("PUMCH", "", "", "CNH-11-0038", "not_provided"),
    ]
    reg = Registry.load_default()
    headers, rows, summary = resolve_table(
        reg, ["site_name", "province", "city"], [list(case[:3]) for case in cases]
    )
    assert summary["total"] == 14 and summary["matched"] == summary["suggested"] == 7
    for case, row in zip(cases, rows, strict=True):
        fields = dict(zip(headers, row, strict=True))
        assert tuple(row[:3]) == case[:3]
        assert fields["cnh_id"] == case[3]
        assert fields["cnh_location_check"] == case[4]
        assert fields["cnh_snapshot_date"] == reg.cfdi_snapshot_date
