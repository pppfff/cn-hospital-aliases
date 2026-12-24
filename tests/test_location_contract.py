"""Offline batch contract for synthetic names, incomplete cities and overlapping aliases."""

from cn_hospital_aliases import Registry, resolve_table


def synthetic_registry():
    sites = [
        ("A", "甲市立医院", "江苏省", "泰州市", "双城医院"),
        ("B", "乙市立医院", "浙江省", "台州市", "双城医院"),
        ("C", "丙中心医院", "江苏省", "苏州市", "明德医院"),
        ("D", "丁中心医院", "江苏省", "", "明德医院"),
        ("E", "戊医院", "福建省", "福州市", "东城医院"),
        ("F", "己医院", "江西省", "抚州市", "东城医院"),
        ("G", "庚总医院", "北京市", "北京市", "庚总医院西院区"),
    ]
    records = []
    for key, name, province, city, alias in sites:
        label = {"name": alias, "grade": "C", "kind": "short_name"}
        if key == "G":
            label.update(kind="campus", campus="西院区")
        records.append({
            "id": key, "name": name, "province": province, "city": city,
            "aliases": [label], "filing_number": f"TEST-{key}", "filing_status": "filed",
        })
    return Registry.from_dict({"institutions": records})


def test_batch_decisions_for_ambiguous_places_and_campuses():
    # Expected IDs were specified before replay. An empty ID means abstain.
    cases = [
        ("双城医院", "江苏", "Taizhou", "A"),
        ("甲市立医院", "", "Taizhou", ""),
        ("双城医院", "浙江省", "泰州", ""),
        ("双城医院", "", "台州", "B"),
        ("明德医院", "江苏省", "苏州", ""),
        ("丁中心医院", "江苏", "南京", ""),
        ("明德医院", "安徽", "Suzhou", ""),
        ("东城医院", "Jiangxi", "Fuzhou", "F"),
        ("东城医院", "福建省", "抚州市", ""),
        ("庚总医院西院区", "北京市", "北京", "G"),
        ("庚总医院西院区", "Beijing", "Shanghai", ""),
        ("庚总医院", "Beijng", "", ""),
        ("甲市立医院", "江苏", "泰州", "A"),
        ("庚总医院东院区", "北京", "北京", ""),
        ("戊医院", "Fujian", "Fuzhou City", "E"),
        ("双城医院", "", "", ""),
        ("丙中心医院", "", "Suzhou", ""),
        ("明德医院", "", "苏州市", ""),
        ("西院区", "北京市", "北京市", ""),
        ("甲市立医院", "泰州市", "江苏省", ""),
        ("甲市立医院", "江苏省", "台州市", ""),
        ("总医院", "北京市", "北京市", ""),
    ]
    inputs = [list(row[:3]) for row in cases]
    fields, output, _ = resolve_table(synthetic_registry(), ["site_name", "province", "city"], inputs)
    for (name, province, city, key), result in zip(cases, output, strict=True):
        row = dict(zip(fields, result, strict=True))
        assert result[:3] == [name, province, city]
        assert row["cnh_id"] == key, result[:3]
        assert (row["cnh_status"] == "matched") == bool(key), result[:3]
        assert row["cnh_filing_number"] == (f"TEST-{key}" if key else ""), result[:3]
        assert row["cnh_campus"] == ("西院区" if key == "G" else ""), result[:3]
