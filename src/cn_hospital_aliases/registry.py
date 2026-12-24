"""In-memory hospital registry and inverted indexes (zero runtime dependencies)."""

from __future__ import annotations

import gzip
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from .normalize import normalize, normalize_city, province_code

_GRADE_RANK = {"A": 0, "B": 1, "C": 2}


@dataclass(frozen=True, slots=True)
class Evidence:
    url: str
    accessed: str
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Evidence:
        return cls(
            url=data["url"],
            accessed=data["accessed"],
            note=data.get("note", ""),
        )


@dataclass(frozen=True, slots=True)
class Filing:
    type: str
    number: str
    status: str
    cfdi_company_id: str
    first_seen: str
    last_seen: str
    source_url: str = ""
    last_observed_status: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Filing:
        return cls(
            type=data["type"],
            number=data["number"],
            status=data["status"],
            cfdi_company_id=data["cfdi_company_id"],
            first_seen=data["first_seen"],
            last_seen=data["last_seen"],
            source_url=data.get("source_url", ""),
            last_observed_status=data.get("last_observed_status", data["status"]),
        )


@dataclass(frozen=True, slots=True)
class Alias:
    name: str
    kind: str
    grade: str
    campus: str | None = None
    valid_from: str | None = None
    valid_to: str | None = None
    evidence: tuple[Evidence, ...] = ()
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    note: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Alias:
        return cls(
            name=data["name"],
            kind=data["kind"],
            grade=data["grade"],
            campus=data.get("campus"),
            valid_from=data.get("valid_from"),
            valid_to=data.get("valid_to"),
            evidence=tuple(Evidence.from_dict(e) for e in data.get("evidence", [])),
            reviewed_by=data.get("reviewed_by"),
            reviewed_at=data.get("reviewed_at"),
            note=data.get("note"),
        )


@dataclass(frozen=True, slots=True)
class RelatedInstitution:
    id: str
    relation: str
    note: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RelatedInstitution:
        return cls(
            id=data["id"],
            relation=data["relation"],
            note=data.get("note", ""),
        )


@dataclass(frozen=True, slots=True)
class Institution:
    id: str
    name: str
    province: str
    city: str
    status: str
    filing_number: str
    filing_status: str
    english_name: str = ""
    filings: tuple[Filing, ...] = ()
    identifiers: dict[str, str] | None = None
    aliases: tuple[Alias, ...] = ()
    related: tuple[RelatedInstitution, ...] = ()

    @property
    def province_code(self) -> str:
        return province_code(self.province)

    @property
    def normalized_city(self) -> str:
        return normalize_city(self.city, province=self.province)

    def summary_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "province": self.province,
            "city": self.city,
            "status": self.status,
            "filing_number": self.filing_number,
            "filing_status": self.filing_status,
            "english_name": self.english_name,
        }

    def detail_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "province": self.province,
            "city": self.city,
            "status": self.status,
            "filing_number": self.filing_number,
            "filing_status": self.filing_status,
            "english_name": self.english_name,
            "filings": [asdict(f) for f in self.filings],
            "identifiers": dict(self.identifiers or {}),
            "aliases": [asdict(a) for a in self.aliases],
            "related": [asdict(r) for r in self.related],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Institution:
        filings = tuple(Filing.from_dict(f) for f in data.get("filings", []))
        filing_number = data.get("filing_number") or (filings[0].number if filings else "")
        filing_status = data.get("filing_status") or (filings[0].status if filings else "")
        aliases = tuple(
            Alias.from_dict(a)
            for a in data.get("aliases", [])
            if a.get("status", "approved") == "approved"
        )
        related = tuple(RelatedInstitution.from_dict(r) for r in data.get("related", []))
        return cls(
            id=data["id"],
            name=data["name"],
            province=data["province"],
            city=data.get("city", ""),
            status=data.get("status", "active"),
            filing_number=filing_number,
            filing_status=filing_status,
            english_name=data.get("english_name", ""),
            filings=filings,
            identifiers=dict(data.get("identifiers", {})),
            aliases=aliases,
            related=related,
        )


@dataclass(frozen=True, slots=True)
class _IndexEntry:
    norm_name: str
    display_name: str
    institution: Institution
    alias: Alias | None  # None means canonical name


def _bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[i : i + 2] for i in range(len(text) - 1)}


class Registry:
    """In-memory registry for exact resolution, fuzzy suggestion, and autocomplete."""

    def __init__(
        self,
        institutions: list[Institution],
        *,
        version: str = "1.0.0",
        built_at: str = "",
        cfdi_snapshot_date: str = "",
        stats: dict[str, Any] | None = None,
    ) -> None:
        self.institutions: tuple[Institution, ...] = tuple(institutions)
        self.version = version
        self.built_at = built_at
        self.cfdi_snapshot_date = cfdi_snapshot_date
        self.by_id: dict[str, Institution] = {}
        self.by_identifier: dict[tuple[str, str], list[Institution]] = defaultdict(list)
        self._exact_index: dict[str, list[_IndexEntry]] = defaultdict(list)
        self._entries: list[_IndexEntry] = []
        self._bigram_index: dict[str, list[int]] = defaultdict(list)

        grade_counts = {"A": 0, "B": 0, "C": 0}
        kind_counts: dict[str, int] = defaultdict(int)
        alias_total = 0

        for inst in self.institutions:
            self.by_id[inst.id] = inst
            if inst.filing_number:
                self.by_identifier[("filing_number", inst.filing_number)].append(inst)
            for f in inst.filings:
                self.by_identifier[("cfdi_company_id", f.cfdi_company_id)].append(inst)
                if f.number != inst.filing_number:
                    self.by_identifier[("filing_number", f.number)].append(inst)
            for scheme, val in (inst.identifiers or {}).items():
                if val:
                    self.by_identifier[(scheme, val)].append(inst)

            # Index canonical name
            self._add_entry(normalize(inst.name), inst.name, inst, None)

            # Index approved aliases
            for al in inst.aliases:
                alias_total += 1
                if al.grade in grade_counts:
                    grade_counts[al.grade] += 1
                kind_counts[al.kind] += 1
                self._add_entry(normalize(al.name), al.name, inst, al)

        self.stats = stats or {
            "institutions": len(self.institutions),
            "approved_aliases": alias_total,
            "grades": grade_counts,
            "kinds": dict(sorted(kind_counts.items())),
        }

    def _add_entry(
        self,
        norm_name: str,
        display_name: str,
        inst: Institution,
        alias: Alias | None,
    ) -> None:
        if not norm_name:
            return
        entry = _IndexEntry(norm_name, display_name, inst, alias)
        idx = len(self._entries)
        self._entries.append(entry)
        self._exact_index[norm_name].append(entry)
        for bg in _bigrams(norm_name):
            self._bigram_index[bg].append(idx)

    @classmethod
    def from_dict(cls, bundle: dict[str, Any]) -> Registry:
        institutions = [Institution.from_dict(item) for item in bundle.get("institutions", [])]
        return cls(
            institutions,
            version=bundle.get("version", "1.0.0"),
            built_at=bundle.get("built_at", ""),
            cfdi_snapshot_date=bundle.get("cfdi_snapshot_date", ""),
            stats=bundle.get("stats"),
        )

    @classmethod
    def from_file(cls, path: str | Path) -> Registry:
        file_path = Path(path)
        if file_path.suffix == ".gz":
            with gzip.open(file_path, "rt", encoding="utf-8") as fh:
                bundle = json.load(fh)
        else:
            bundle = json.loads(file_path.read_text(encoding="utf-8"))
        return cls.from_dict(bundle)

    @classmethod
    def load_default(cls) -> Registry:
        data_file = resources.files("cn_hospital_aliases.data").joinpath("cnh-data.json.gz")
        with data_file.open("rb") as raw:
            with gzip.open(raw, "rt", encoding="utf-8") as fh:
                bundle = json.load(fh)
        return cls.from_dict(bundle)

    def get(self, institution_id: str) -> Institution | None:
        return self.by_id.get(institution_id)

    def lookup_identifier(self, scheme: str, value: str) -> tuple[Institution, ...]:
        return tuple(self.by_identifier.get((scheme, value), ()))

    def list_institutions(
        self,
        *,
        province: str | None = None,
        city: str | None = None,
        status: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Institution], int]:
        pcode = province_code(province) if province else ""
        ncity = normalize_city(city, province=province) if city else ""
        filtered: list[Institution] = []
        for inst in self.institutions:
            if province and (not pcode or inst.province_code != pcode):
                continue
            if city and (not ncity or inst.normalized_city != ncity):
                continue
            if status and inst.status != status:
                continue
            filtered.append(inst)
        return filtered[offset : offset + limit], len(filtered)

    def resolve(
        self,
        query: str,
        *,
        province: str | None = None,
        city: str | None = None,
        limit: int = 5,
        min_score: float = 0.50,
    ) -> Any:
        from .resolve import resolve_name

        return resolve_name(
            self,
            query,
            province=province,
            city=city,
            limit=limit,
            min_score=min_score,
        )

    def suggest(
        self,
        query: str,
        *,
        province: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        from .resolve import suggest_names

        return suggest_names(self, query, province=province, limit=limit)

    def info(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "built_at": self.built_at,
            "cfdi_snapshot_date": self.cfdi_snapshot_date,
            "stats": self.stats,
        }
