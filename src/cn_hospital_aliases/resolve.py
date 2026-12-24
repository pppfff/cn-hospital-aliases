"""Hospital name resolution: exact (matched / ambiguous) and fuzzy (suggested / unmatched)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from .normalize import normalize, normalize_city, province_code
from .registry import Institution, Registry, _bigrams, _IndexEntry

_GRADE_PRIORITY = {"A": 0, "B": 1, "C": 2}


@dataclass(frozen=True, slots=True)
class MatchedAlias:
    name: str
    kind: str
    grade: str
    campus: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "grade": self.grade,
            "campus": self.campus,
        }


@dataclass(frozen=True, slots=True)
class Candidate:
    institution: Institution
    matched_alias: MatchedAlias
    score: float
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "institution": self.institution.summary_dict(),
            "matched_alias": self.matched_alias.to_dict(),
            "score": round(self.score, 4),
        }
        if self.reason:
            d["reason"] = self.reason
        return d


@dataclass(frozen=True, slots=True)
class ResolveResult:
    query: str
    status: str  # "matched" | "ambiguous" | "suggested" | "unmatched"
    institution: Institution | None
    matched_alias: MatchedAlias | None
    candidates: tuple[Candidate, ...]
    data_version: str
    location_check: str = "not_provided"
    match_reason: str = ""
    cfdi_snapshot_date: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "status": self.status,
            "institution": self.institution.summary_dict() if self.institution else None,
            "matched_alias": self.matched_alias.to_dict() if self.matched_alias else None,
            "candidates": [c.to_dict() for c in self.candidates],
            "data_version": self.data_version,
            "location_check": self.location_check,
            "match_reason": self.match_reason,
            "cfdi_snapshot_date": self.cfdi_snapshot_date,
        }


def _entry_to_matched_alias(entry: _IndexEntry) -> MatchedAlias:
    if entry.alias is None:
        return MatchedAlias(
            name=entry.institution.name,
            kind="canonical",
            grade="A",
            campus=None,
        )
    return MatchedAlias(
        name=entry.alias.name,
        kind=entry.alias.kind,
        grade=entry.alias.grade,
        campus=entry.alias.campus,
    )


def _entry_rank(entry: _IndexEntry) -> tuple[int, int, str]:
    if entry.alias is None:
        return (0, 0, entry.institution.id)
    return (1, _GRADE_PRIORITY.get(entry.alias.grade, 9), entry.institution.id)


def _fuzzy_score(q_norm: str, cand_norm: str) -> float:
    if not q_norm or not cand_norm:
        return 0.0
    if q_norm == cand_norm:
        return 1.0
    seq = SequenceMatcher(None, q_norm, cand_norm).ratio()
    q_bg = _bigrams(q_norm)
    c_bg = _bigrams(cand_norm)
    dice = (2.0 * len(q_bg & c_bg) / (len(q_bg) + len(c_bg))) if (q_bg and c_bg) else 0.0
    score = 0.65 * seq + 0.35 * dice
    if q_norm in cand_norm or cand_norm in q_norm:
        shorter = min(len(q_norm), len(cand_norm))
        longer = max(len(q_norm), len(cand_norm))
        # Reward meaningful containment without over-rewarding 1-2 char substrings
        if shorter >= 3:
            score = max(score, 0.55 + 0.35 * (shorter / longer))
    return min(score, 0.99)


def resolve_name(
    registry: Registry,
    query: str,
    *,
    province: str | None = None,
    city: str | None = None,
    limit: int = 5,
    min_score: float = 0.50,
) -> ResolveResult:
    """Resolve a hospital name against the registry.

    Exact matches use only approved names after conservative normalization.
    Fuzzy candidates are returned as status='suggested' with institution=None.
    """
    raw_query = query.strip() if isinstance(query, str) else ""
    q_norm = normalize(raw_query)
    province = (province or "").strip()
    city = (city or "").strip()
    q_pcode = province_code(province)
    q_city = normalize_city(city, province=province)
    unchecked = "unknown" if province or city else "not_provided"

    def location(inst: Institution) -> str:
        if not province and not city:
            return "not_provided"
        if q_pcode and inst.province_code and inst.province_code != q_pcode:
            return "conflict"
        if q_city and inst.normalized_city and inst.normalized_city != q_city:
            return "conflict"
        if province and (not q_pcode or not inst.province_code):
            return "unknown"
        if city and (not q_city or not inst.normalized_city):
            return "unknown"
        return "consistent"

    def result(
        status: str,
        reason: str,
        check: str,
        *,
        entry: _IndexEntry | None = None,
        candidates: tuple[Candidate, ...] = (),
    ) -> ResolveResult:
        return ResolveResult(
            query=raw_query,
            status=status,
            institution=entry.institution if entry else None,
            matched_alias=_entry_to_matched_alias(entry) if entry else None,
            candidates=candidates,
            data_version=registry.version,
            location_check=check,
            match_reason=reason,
            cfdi_snapshot_date=registry.cfdi_snapshot_date,
        )

    if not q_norm:
        return result("unmatched", "no_match", unchecked)

    # Deduplicate exact names before comparing locations. Missing data cannot
    # rule out a competing institution, even when one other location agrees.
    exact_entries = registry._exact_index.get(q_norm, [])
    if exact_entries:
        best_by_inst: dict[str, _IndexEntry] = {}
        for entry in sorted(exact_entries, key=_entry_rank):
            best_by_inst.setdefault(entry.institution.id, entry)
        checked = [(e, location(e.institution)) for e in best_by_inst.values()]
        if len(checked) == 1:
            only, check = checked[0]
            if check in {"unknown", "conflict"}:
                reason = "location_" + check
                candidate = Candidate(only.institution, _entry_to_matched_alias(only), 0.95, reason)
                return result("suggested", reason, check, candidates=(candidate,))
            reason = "exact_alias" if only.alias else "exact_name"
            return result("matched", reason, check, entry=only)

        possible = [(e, c) for e, c in checked if c != "conflict"]
        if len(possible) == 1 and possible[0][1] == "consistent":
            return result("matched", "location_disambiguated", "consistent", entry=possible[0][0])

        order = {"consistent": 0, "not_provided": 0, "unknown": 1, "conflict": 2}
        checked.sort(key=lambda pair: order[pair[1]])
        overall = "conflict" if not possible else max(possible, key=lambda pair: order[pair[1]])[1]
        candidates = tuple(
            Candidate(e.institution, _entry_to_matched_alias(e), 1.0, "ambiguous_exact")
            for e, _ in checked
        )
        return result("ambiguous", "ambiguous_exact", overall, candidates=candidates)

    # 2. Fuzzy candidate retrieval via bigram inverted index
    q_bgs = _bigrams(q_norm)
    hit_counts: Counter[int] = Counter()
    for bg in sorted(q_bgs):
        for idx in registry._bigram_index.get(bg, ()):
            hit_counts[idx] += 1

    if not hit_counts:
        return result("unmatched", "no_match", unchecked)

    # Pre-filter top 250 entries by bigram overlap for speed
    shortlist = [idx for idx, _ in hit_counts.most_common(250)]

    best_fuzzy: dict[str, tuple[float, _IndexEntry]] = {}
    for idx in shortlist:
        entry = registry._entries[idx]
        score = _fuzzy_score(q_norm, entry.norm_name)
        if q_pcode:
            if entry.institution.province_code == q_pcode:
                score = min(0.99, score + 0.06)
            else:
                score = max(0.0, score - 0.10)
        if q_city and entry.institution.normalized_city:
            if entry.institution.normalized_city == q_city:
                score = min(0.99, score + 0.05)
            else:
                score = max(0.0, score - 0.05)
        if score < min_score:
            continue
        prev = best_fuzzy.get(entry.institution.id)
        if prev is None or score > prev[0]:
            best_fuzzy[entry.institution.id] = (score, entry)

    if not best_fuzzy:
        return result("unmatched", "no_match", unchecked)

    ranked = sorted(
        best_fuzzy.values(),
        key=lambda item: (-item[0], _entry_rank(item[1])),
    )[: max(1, limit)]

    cands = tuple(
        Candidate(
            institution=entry.institution,
            matched_alias=_entry_to_matched_alias(entry),
            score=score,
            reason="fuzzy",
        )
        for score, entry in ranked
    )
    return result("suggested", "fuzzy", unchecked, candidates=cands)


def suggest_names(
    registry: Registry,
    query: str,
    *,
    province: str | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Fast autocomplete suggestions for web search boxes."""
    raw = query.strip() if isinstance(query, str) else ""
    q_norm = normalize(raw)
    if not q_norm:
        return []
    q_pcode = province_code(province) if province else ""

    scored: dict[str, tuple[float, _IndexEntry]] = {}

    # Exact + prefix + containment scan via bigram index (or full scan for 1-char query)
    if len(q_norm) < 2:
        cand_indices = range(len(registry._entries))
    else:
        hit_counts: Counter[int] = Counter()
        for bg in sorted(_bigrams(q_norm)):
            for idx in registry._bigram_index.get(bg, ()):
                hit_counts[idx] += 1
        cand_indices = [idx for idx, _ in hit_counts.most_common(300)]

    for idx in cand_indices:
        entry = registry._entries[idx]
        if q_pcode and entry.institution.province_code != q_pcode:
            continue
        cn = entry.norm_name
        if cn == q_norm:
            score = 1.0
        elif cn.startswith(q_norm):
            score = 0.92 + 0.05 * (len(q_norm) / len(cn))
        elif q_norm in cn:
            score = 0.78 + 0.10 * (len(q_norm) / len(cn))
        elif len(q_norm) >= 2:
            score = _fuzzy_score(q_norm, cn) * 0.75
            if score < 0.35:
                continue
        else:
            continue
        prev = scored.get(entry.institution.id)
        if prev is None or score > prev[0]:
            scored[entry.institution.id] = (score, entry)

    top = sorted(scored.values(), key=lambda x: (-x[0], _entry_rank(x[1])))[: max(1, limit)]
    results = []
    for score, entry in top:
        ma = _entry_to_matched_alias(entry)
        results.append({
            "id": entry.institution.id,
            "name": entry.institution.name,
            "province": entry.institution.province,
            "city": entry.institution.city,
            "filing_number": entry.institution.filing_number,
            "filing_status": entry.institution.filing_status,
            "matched_name": ma.name,
            "kind": ma.kind,
            "grade": ma.grade,
            "campus": ma.campus,
            "score": round(score, 4),
        })
    return results
