"""Exercise every unique approved label in the built bundle through the batch API."""

from collections import defaultdict

from cn_hospital_aliases import Registry, normalize, resolve_table


def test_all_unique_registry_names_and_conflicting_provinces():
    reg = Registry.load_default()
    owners = defaultdict(set)
    labels = []
    for inst in reg.institutions:
        for name in [inst.name, *(a.name for a in inst.aliases)]:
            labels.append((inst, name))
            owners[normalize(name)].add(inst.id)

    # Intentional ambiguities have separate tests. Never choose a winner by order.
    inputs = []
    expected = []
    for inst, name in labels:
        if len(owners[normalize(name)]) != 1:
            continue
        wrong = "广东省" if inst.province_code == "11" else "北京市"
        inputs.extend([[name, "", ""], [name, inst.province, inst.city], [name, wrong, ""]])
        expected.extend([inst, inst, None])
    assert inputs
    fields, output, _ = resolve_table(reg, ["site_name", "province", "city"], inputs)
    for source, owner, result in zip(inputs, expected, output, strict=True):
        row = dict(zip(fields, result, strict=True))
        assert result[:3] == source
        assert row["cnh_snapshot_date"] == reg.cfdi_snapshot_date
        if owner is None:
            assert row["cnh_status"] != "matched", source
            assert not row["cnh_id"] and not row["cnh_filing_number"], source
            assert row["cnh_location_check"] == "conflict", source
        else:
            assert row["cnh_status"] == "matched", source
            assert row["cnh_id"] == owner.id, source
            assert row["cnh_filing_number"] == owner.filing_number, source
            assert row["cnh_filing_status"] == owner.filing_status, source
