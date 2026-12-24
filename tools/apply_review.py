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
from datetime import date, datetime, timezone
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


def _read_rows(path: Path, sheet: str | None = None) -> list[dict[str, str]]:
    if path.suffix.lower() == ".xlsx":
        # Follow the generated review template, never silently pick the instructions tab.
        batch = re.fullmatch(r"proposed-batch(\d+)", path.stem)
        if sheet is None and batch:
            sheet = f"待审候选_批次{batch[1]}"
        raw = read_xlsx(path, sheet=sheet)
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


def _has_other_approved_english(aliases: list[dict], name: str) -> bool:
    key = normalize(name)
    return any(
        al.get("status", "approved") == "approved" and al.get("kind") == "english"
        and normalize(al["name"]) != key
        for al in aliases
    )


def apply_review_file(
    *,
    review_path: Path,
    data_dir: Path,
    reviewer: str,
    dry_run: bool = False,
    sheet: str | None = None,
) -> dict[str, int]:
    rows = _read_rows(review_path, sheet)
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

    pending: dict[Path, str] = {}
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
            accessed = row.get("accessed", "").strip()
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
                kind = "english"

            # Enforce at most one approved kind='english' per institution
            if kind == "english" and _has_other_approved_english(aliases, alias_name):
                kind = "english_variant"

            # Review time is not the date a source was checked. Require explicit evidence.
            if grade in {"A", "B"} or ev_url:
                if not ev_url.startswith(("https://", "http://")):
                    raise ValueError(f"{inst_id} {alias_name}: valid evidence URL required")
                if not accessed or date.fromisoformat(accessed).isoformat() != accessed:
                    raise ValueError(f"{inst_id} {alias_name}: accessed date required (YYYY-MM-DD)")

            entry = {"name": alias_name, "kind": kind, "grade": grade}
            if kind == "campus":
                entry["campus"] = campus or alias_name
            if ev_url:
                entry["evidence"] = [{"url": ev_url, "accessed": accessed}]
            if grade == "C":
                entry["reviewed_by"] = reviewer
                entry["reviewed_at"] = today
            if note and not note.startswith("Migrated from") and not note.startswith("ROR 参考线索"):
                entry["note"] = note

            _upsert_alias(aliases, cand_name, entry)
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
            else:
                rec.pop("english_name", None)
            pending[yaml_path] = dump_yaml(rec)

    for path, text in pending.items():
        path.write_text(text, encoding="utf-8")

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
                # An evidence upgrade does not change the primary English spelling or
                # create a new human review. Keep dated observations across re-imports.
                merged = al
                if new_rank < old_rank:
                    merged = new_entry
                    if al.get("kind") == "english":
                        merged.update(name=al["name"], kind="english")
                    for field in ("reviewed_by", "reviewed_at", "valid_from", "valid_to"):
                        if field in al:
                            merged[field] = al[field]
                evidence = list(al.get("evidence", []))
                seen = {(ev["url"], ev["accessed"]) for ev in evidence}
                for ev in new_entry.get("evidence", []):
                    key = (ev["url"], ev["accessed"])
                    if key not in seen:
                        evidence.append(ev)
                        seen.add(key)
                if evidence:
                    merged["evidence"] = evidence
                aliases[i] = merged
                return
            aliases[i] = new_entry
            return
    aliases.append(new_entry)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_file", type=Path)
    parser.add_argument("--reviewer", default="pppfff")
    parser.add_argument("--sheet", help="Name of the review worksheet for multi-sheet XLSX")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    counts = apply_review_file(
        review_path=args.review_file,
        data_dir=args.data_dir,
        reviewer=args.reviewer,
        sheet=args.sheet,
        dry_run=args.dry_run,
    )
    print(f"Review applied: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
