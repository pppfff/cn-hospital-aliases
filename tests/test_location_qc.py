"""Conservative location checks for exact matches and batch output."""

from cn_hospital_aliases import Registry, normalize_city


def _sites(*rows):
    return Registry.from_dict({"institutions": [
        {"id": f"test-{n}", "name": name, "province": province, "city": city,
         "aliases": [{"name": "同名示例", "grade": "C", "kind": "short_name"}]}
        for n, (name, province, city) in enumerate(rows)
    ]})


def test_location_missing_is_not_a_match():
    reg = _sites(("献县中医医院", "河北省", ""))
    for city in ("上海", "沧州", "City"):
        out = reg.resolve("献县中医医院", city=city)
        assert out.status == "suggested" and out.institution is None
        assert out.location_check == "unknown"
    assert reg.resolve("献县中医医院").location_check == "not_provided"
    assert reg.resolve("献县中医医院", province="河北").location_check == "consistent"


def test_invalid_province_and_real_conflict_are_distinct():
    reg = _sites(("北京协和医院", "北京市", "北京市"))
    for province, check in [("Guangdon", "unknown"), ("Guangdong", "conflict")]:
        result = reg.resolve("北京协和医院", province=province, city="北京")
        assert result.status == "suggested" and result.institution is None
        assert result.location_check == check
        assert result.match_reason == result.candidates[0].reason
        assert result.to_dict()["location_check"] == check
    assert reg.resolve("北京协和医院", province="  ").status == "matched"


def test_homophone_cities_require_province():
    for p1, c1, p2, c2, spelling in [
        ("江苏", "泰州", "浙江", "台州", "Taizhou City"),
        ("江苏", "苏州", "安徽", "宿州", "Suzhou"),
        ("福建", "福州", "江西", "抚州", "Fuzhou"),
    ]:
        reg = _sites(("甲医院", p1, c1), ("乙医院", p2, c2))
        assert normalize_city(spelling, province=p1) == c1
        assert normalize_city(spelling, province=p2) == c2
        for name, province, city in [("甲医院", p1, c1), ("乙医院", p2, c2)]:
            assert reg.resolve(name, city=spelling).status == "suggested"
            assert reg.resolve(name, city=city).status == "matched"
            result = reg.resolve("同名示例", province=province, city=spelling)
            assert result.status == "matched" and result.institution.name == name
            assert reg.list_institutions(province=province, city=spelling)[1] == 1
        assert reg.resolve("同名示例", city=spelling).status == "ambiguous"


def test_unknown_competitor_does_not_break_a_tie():
    reg = _sites(("甲医院", "江苏省", "泰州"), ("乙医院", "江苏省", ""))
    res = reg.resolve("同名示例", city="泰州", limit=1)
    assert res.status == "ambiguous" and len(res.candidates) == 2
    assert res.location_check == "unknown" and res.institution is None
    assert reg.resolve("同名示例", city="上海").institution is None
    assert reg.resolve("甲医院", city="泰州", province="invalid").institution is None


def test_missing_and_fuzzy_results_do_not_confirm_location():
    reg = _sites(("示例市第一人民医院", "江苏省", "泰州"))
    for name in ("", "xyz", "示例市第一人民医"):
        result = reg.resolve(name, city="泰州")
        assert result.status in {"unmatched", "suggested"}
        assert result.location_check == "unknown" and result.match_reason
        assert result.institution is None


def test_real_xianxian_city_and_wrong_city():
    reg = Registry.load_default()
    result = reg.resolve("献县中医医院", city="沧州")
    assert result.status == "matched" and result.institution.id == "CNH-13-0064"
    assert result.location_check == "consistent"
    wrong = reg.resolve("献县中医医院", city="上海")
    assert wrong.status == "suggested" and wrong.institution is None
    assert wrong.match_reason == "location_conflict"


def test_unmapped_pinyin_is_unknown_not_a_conflict():
    reg = _sites(("测试机构", "河北", "沧州市"))
    assert reg.resolve("测试机构", city="Cangzhou City").status == "matched"
    typo = reg.resolve("测试机构", city="Cangzho")
    assert typo.location_check == "unknown" and typo.institution is None
    assert reg.resolve("测试机构", city="Changzhou").location_check == "conflict"
