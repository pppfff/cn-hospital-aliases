"""Apply maintainer decisions from a reviewed XLSX/CSV candidate workbook back into YAML files.

Supported values in the `decision` column:
- blank: skip
- Y / YES / approved: approve using `suggested_grade` (or `Y:A`, `Y:B`, `Y:C` to override grade)
- N / NO / rejected: record as `status: rejected` so it will not be re-proposed
- any other text: approve that rewritten alias name (with `suggested_grade`)
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from cn_hospital_aliases.normalize import normalize  # noqa: E402
from cn_hospital_aliases.xlsx import read_xlsx  # noqa: E402
from tools.migrate_v04 import dump_yaml  # noqa: E402

_HAS_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_GRADE_RANK = {"A": 0, "B": 1, "C": 2}


def _read_rows(path: Path) -> list[dict[str, str]]:
    if path.suffix.lower() == ".xlsx":
        raw = read_xlsx(path)
        if not raw:
            return []
        headers = [h.strip() for h in raw[0]]
        return [
            {headers[i]: (r[i].strip() if i < len(r) else "") for i in range(len(headers))}
            for r in raw[1:]
            if any(c.strip() for c in r)
        ]
    with path.open(encoding="utf-8-sig") as fh:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


def _has_approved_english(aliases: list[dict]) -> bool:
    return any(
        al.get("status", "approved") == "approved" and al.get("kind") == "english"
        for al in aliases
    )


def apply_review_file(
    *,
    review_path: Path,
    data_dir: Path,
    reviewer: str,
    dry_run: bool = False,
) -> dict[str, int]:
    rows = _read_rows(review_path)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    counts = {"approved": 0, "rejected": 0, "skipped": 0, "rewritten": 0}

    grouped: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        dec = row.get("decision", "").strip()
        if not dec:
            counts["skipped"] += 1
            continue
        inst_id = row.get("id", "").strip()
        if not inst_id:
            counts["skipped"] += 1
            continue
        grouped.setdefault(inst_id, []).append(row)

    for inst_id, items in sorted(grouped.items()):
        pcode = inst_id.split("-")[1]
        yaml_path = data_dir / "institutions" / pcode / f"{inst_id}.yaml"
        if not yaml_path.exists():
            raise FileNotFoundError(f"Institution YAML not found: {yaml_path}")
        rec = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        aliases = rec.setdefault("aliases", [])
        modified = False

        for row in items:
            dec = row["decision"].strip()
            dec_up = dec.upper()
            cand_name = row.get("candidate_alias", "").strip()
            kind = row.get("kind", "short_name").strip() or "short_name"
            grade = row.get("suggested_grade", "C").strip().upper() or "C"
            campus = row.get("campus", "").strip()
            ev_url = row.get("evidence_url", "").strip() or row.get("source_url", "").strip()
            accessed = row.get("accessed", "").strip() or today
            note = row.get("note", "").strip()

            if dec_up in {"N", "NO", "REJECT", "REJECTED"}:
                entry = {
                    "name": cand_name,
                    "status": "rejected",
                    "reason": note or f"Rejected by {reviewer} on {today}",
                }
                _upsert_alias(aliases, cand_name, entry)
                counts["rejected"] += 1
                modified = True
                continue

            # Approve (possibly with grade override or rewritten alias name)
            alias_name = cand_name
            if dec_up.startswith("Y:") and len(dec_up) == 3 and dec_up[2] in {"A", "B", "C"}:
                grade = dec_up[2]
            elif dec_up not in {"Y", "YES", "APPROVE", "APPROVED"}:
                alias_name = dec
                counts["rewritten"] += 1

            if normalize(alias_name) == normalize(rec["name"]):
                counts["skipped"] += 1
                continue

            # Fix Latin-only entries that were tagged official_variant due to smart quotes
            if kind == "official_variant" and not _HAS_CJK_RE.search(alias_name):
                kind = "english_variant" if _has_approved_english(aliases) else "english"

            # Enforce at most one approved kind='english' per institution
            if kind == "english" and _has_approved_english(aliases):
                kind = "english_variant"

            # Fall back to C if A/B lacks URL
            if grade in {"A", "B"} and not (ev_url.startswith("http://") or ev_url.startswith("https://")):
                grade = "C"

            entry = {"name": alias_name, "kind": kind, "grade": grade}
            if kind == "campus":
                entry["campus"] = campus or alias_name
            if ev_url.startswith("http://") or ev_url.startswith("https://"):
                entry["evidence"] = [{"url": ev_url, "accessed": accessed}]
            if grade == "C":
                entry["reviewed_by"] = reviewer
                entry["reviewed_at"] = today
            if note and not note.startswith("Migrated from") and not note.startswith("ROR 参考线索"):
                entry["note"] = note

            _upsert_alias(aliases, cand_name, entry)
            if kind == "english" and not rec.get("english_name"):
                rec["english_name"] = alias_name
            counts["approved"] += 1
            modified = True

        if modified and not dry_run:
            # Ensure top-level english_name stays synced with primary approved english alias
            primary_en = next(
                (a["name"] for a in aliases if a.get("status", "approved") == "approved" and a.get("kind") == "english"),
                "",
            )
            if primary_en:
                rec["english_name"] = primary_en
            yaml_path.write_text(dump_yaml(rec), encoding="utf-8")

    return counts


def _upsert_alias(aliases: list[dict], orig_name: str, new_entry: dict) -> None:
    orig_norm = normalize(orig_name)
    new_norm = normalize(new_entry["name"])
    for i, al in enumerate(aliases):
        al_n = normalize(al["name"])
        if al_n == orig_norm and al.get("status") == "proposed":
            if new_entry.get("status", "approved") == "approved":
                for field in ("valid_from", "valid_to"):
                    if al.get(field) and not new_entry.get(field):
                        new_entry[field] = al[field]
            aliases[i] = new_entry
            return
        if al_n == new_norm:
            # Do not overwrite a higher-grade approved alias with a lower-grade one
            if al.get("status", "approved") == "approved" and new_entry.get("status", "approved") == "approved":
                old_rank = _GRADE_RANK.get(al.get("grade", "C"), 9)
                new_rank = _GRADE_RANK.get(new_entry.get("grade", "C"), 9)
                if old_rank <= new_rank:
                    # Merge any new evidence URLs onto existing approved entry
                    old_ev = al.setdefault("evidence", [])
                    old_urls = {e["url"] for e in old_ev}
                    for ev in new_entry.get("evidence", []):
                        if ev["url"] not in old_urls:
                            old_ev.append(ev)
                    return
            aliases[i] = new_entry
            return
    aliases.append(new_entry)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_file", type=Path)
    parser.add_argument("--reviewer", default="pppfff")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    counts = apply_review_file(
        review_path=args.review_file,
        data_dir=args.data_dir,
        reviewer=args.reviewer,
        dry_run=args.dry_run,
    )
    print(f"Review applied: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
