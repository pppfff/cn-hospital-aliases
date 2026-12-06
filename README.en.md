# cn-hospital-aliases

An auditable, zero-dependency Chinese hospital & clinical-trial site alias database anchored on official **NMPA/CFDI drug clinical-trial institution filings** (2,039 institutions in v1.0).

See [README.md](README.md) for the full Chinese documentation.

## Highlights

- **Single source of truth**: One YAML file per institution under `data/institutions/<province_code>/<id>.yaml`, with stable non-reusable IDs (`CNH-XX-XXXX`).
- **Graded evidence**: `A` (official filing/website/government), `B` (public verifiable: papers/media/CTG), `C` (clinical-trial colloquial short name confirmed by a maintainer). All three participate in exact resolution with explicit grade labels; `proposed` and `rejected` entries never enter the index.
- **Conservative matching**: Returns `matched`, `ambiguous` (returns all collisions for province/city disambiguation), `suggested` (fuzzy candidates only; never populates a canonical ID), or `unmatched`.
- **Unified engine**: Same zero-dependency Python package powers the CLI (`cnh`), FastAPI web service/API, and offline-capable WorkBuddy skill zip.

## Quick Start

```bash
pip install cn-hospital-aliases

cnh resolve "West China Hospital of Sichuan University" --json
cnh resolve "北京协和医院"
cnh batch sites.xlsx resolved.xlsx
cnh info
```

```python
from cn_hospital_aliases import Registry

registry = Registry.load_default()
result = registry.resolve("PUMCH")
assert result.status == "matched"
print(result.institution.id, result.institution.name, result.institution.filing_number)
```

## Disclaimer & License

For hospital-name standardization and clinical-research data linkage only; does **not** certify live regulatory trial eligibility. Code is licensed under [MIT](LICENSE); curated dataset mappings are licensed under [CC BY 4.0](DATA_LICENSE.md).
