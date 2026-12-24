"""Tests for tools/validate.py catching schema, ambiguity, and ledger violations."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.validate import validate_repo  # noqa: E402

SCHEMA = ROOT / "schema" / "institution.schema.json"


def _write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _make_mini_repo(tmp_path: Path, inst1: dict, inst2: dict, ambiguities: list | None = None) -> Path:
    data = tmp_path / "data"
    _write_yaml(data / "institutions/11/CNH-11-0001.yaml", inst1)
    _write_yaml(data / "institutions/42/CNH-42-0001.yaml", inst2)
    with (data / "id_ledger.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "cfdi_company_id", "assigned_at", "retired_at", "note"])
        w.writeheader()
        w.writerow({"id": "CNH-11-0001", "cfdi_company_id": "CID1", "assigned_at": "2026-09-05", "retired_at": "", "note": ""})
        w.writerow({"id": "CNH-42-0001", "cfdi_company_id": "CID2", "assigned_at": "2026-09-05", "retired_at": "", "note": ""})
    _write_yaml(data / "known_ambiguities.yaml", {"ambiguities": ambiguities or []})
    return data


def _base_inst(inst_id: str, name: str, prov: str, cid: str, aliases: list | None = None) -> dict:
    d = {
        "id": inst_id,
        "name": name,
        "province": prov,
        "city": "",
        "status": "active",
        "filings": [
            {
                "type": "drug",
                "number": f"药临床机构备字2020{cid}",
                "status": "filed",
                "cfdi_company_id": cid,
                "first_seen": "2026-09-05",
                "last_seen": "2026-09-05",
            }
        ],
    }
    if aliases:
        d["aliases"] = aliases
    return d


def test_real_repo_passes_validation() -> None:
    errors, _, stats = validate_repo(data_dir=ROOT / "data", schema_path=SCHEMA)
    assert errors == []
    with (ROOT / "data" / "id_ledger.csv").open(encoding="utf-8-sig") as fh:
        ids = {row["id"] for row in csv.DictReader(fh)}
    assert stats["institutions"] == len(ids) >= 2039


def test_unregistered_ambiguity_fails(tmp_path: Path) -> None:
    al = {"name": "协和医院", "kind": "short_name", "grade": "C", "reviewed_by": "pppfff", "reviewed_at": "2026-12-05"}
    i1 = _base_inst("CNH-11-0001", "中国医学科学院北京协和医院", "北京市", "CID1", [al])
    i2 = _base_inst("CNH-42-0001", "华中科技大学同济医学院附属协和医院", "湖北省", "CID2", [al])
    data = _make_mini_repo(tmp_path, i1, i2, ambiguities=[])
    errors, _, _ = validate_repo(data_dir=data, schema_path=SCHEMA)
    assert any("Unregistered cross-institution ambiguity" in e for e in errors)

    # Registering it in known_ambiguities.yaml makes it pass
    _write_yaml(
        data / "known_ambiguities.yaml",
        {"ambiguities": [{"normalized_name": "协和医院", "institutions": ["CNH-11-0001", "CNH-42-0001"]}]},
    )
    errors2, _, _ = validate_repo(data_dir=data, schema_path=SCHEMA)
    assert errors2 == []


def test_alias_colliding_with_other_canonical_always_fails(tmp_path: Path) -> None:
    i1 = _base_inst("CNH-11-0001", "北京协和医院", "北京市", "CID1")
    i2 = _base_inst(
        "CNH-42-0001",
        "武汉协和医院",
        "湖北省",
        "CID2",
        [{"name": "北京协和医院", "kind": "short_name", "grade": "C", "reviewed_by": "pppfff", "reviewed_at": "2026-12-05"}],
    )
    data = _make_mini_repo(tmp_path, i1, i2)
    errors, _, _ = validate_repo(data_dir=data, schema_path=SCHEMA)
    assert any("Alias collision with canonical name" in e for e in errors)


def test_grade_c_without_reviewer_fails(tmp_path: Path) -> None:
    i1 = _base_inst("CNH-11-0001", "医院甲", "北京市", "CID1", [{"name": "甲院", "kind": "short_name", "grade": "C"}])
    i2 = _base_inst("CNH-42-0001", "医院乙", "湖北省", "CID2")
    data = _make_mini_repo(tmp_path, i1, i2)
    errors, _, _ = validate_repo(data_dir=data, schema_path=SCHEMA)
    assert any("reviewed_by" in e for e in errors)
