"""Golden resolution test cases against the built official dataset."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from cn_hospital_aliases import Registry

GOLDEN_CSV = Path(__file__).resolve().parent / "golden" / "resolve_cases.csv"


def _load_cases() -> list[dict[str, str]]:
    with GOLDEN_CSV.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry.load_default()


@pytest.mark.parametrize("case", _load_cases(), ids=lambda c: f"{c['query'][:24]}:{c['expected_status']}")
def test_golden_case(registry: Registry, case: dict[str, str]) -> None:
    res = registry.resolve(
        case["query"],
        province=case["province"] or None,
        city=case["city"] or None,
    )
    assert res.status == case["expected_status"], (
        f"Query {case['query']!r} ({case['note']}): expected {case['expected_status']}, "
        f"got {res.status} (inst={res.institution.id if res.institution else None})"
    )
    if case["expected_status"] == "matched":
        assert res.institution is not None
        assert res.institution.id == case["expected_id"]
        assert res.matched_alias is not None
        assert res.matched_alias.grade in {"A", "B", "C"}
    else:
        assert res.institution is None
        assert res.matched_alias is None
