"""Build packaged data bundle and optional release artifacts (JSON.gz, CSV, SQLite).

Usage:
    python tools/build.py
    python tools/build.py --release-dir dist/release
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases import __version__  # noqa: E402
from cn_hospital_aliases.normalize import normalize  # noqa: E402


def write_gzip_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with path.open("wb") as fh:
        with gzip.GzipFile(filename="cnh-data.json", mode="wb", fileobj=fh, mtime=0) as gz:
            gz.write(raw)


def load_institutions(data_dir: Path) -> list[dict]:
    records = []
    for path in sorted((data_dir / "institutions").glob("*/*.yaml")):
        rec = yaml.safe_load(path.read_text(encoding="utf-8"))
        records.append(rec)
    records.sort(key=lambda r: r["id"])
    return records


def build_bundle(data_dir: Path, version: str = __version__) -> dict:
    records = load_institutions(data_dir)
    grade_counts: Counter[str] = Counter()
    kind_counts: Counter[str] = Counter()
    snapshot_dates: set[str] = set()
    packaged_institutions = []
    total_approved_aliases = 0

    for rec in records:
        filings = rec.get("filings", [])
        for f in filings:
            if f.get("last_seen"):
                snapshot_dates.add(f["last_seen"])

        approved_aliases = []
        for al in rec.get("aliases", []):
            if al.get("status", "approved") != "approved":
                continue
            grade = al["grade"]
            kind = al["kind"]
            grade_counts[grade] += 1
            kind_counts[kind] += 1
            total_approved_aliases += 1
            entry = {
                "name": al["name"],
                "kind": kind,
                "grade": grade,
            }
            if al.get("campus"):
                entry["campus"] = al["campus"]
            if al.get("valid_from"):
                entry["valid_from"] = al["valid_from"]
            if al.get("valid_to"):
                entry["valid_to"] = al["valid_to"]
            if al.get("evidence"):
                entry["evidence"] = al["evidence"]
            if al.get("reviewed_by"):
                entry["reviewed_by"] = al["reviewed_by"]
            if al.get("reviewed_at"):
                entry["reviewed_at"] = al["reviewed_at"]
            if al.get("note"):
                entry["note"] = al["note"]
            approved_aliases.append(entry)

        primary_filing = filings[0] if filings else {}
        item = {
            "id": rec["id"],
            "name": rec["name"],
            "province": rec["province"],
            "city": rec.get("city", ""),
            "status": rec["status"],
            "filing_number": primary_filing.get("number", ""),
            "filing_status": primary_filing.get("status", ""),
            "filings": filings,
            "english_name": rec.get("english_name", ""),
            "identifiers": rec.get("identifiers", {}),
            "aliases": approved_aliases,
            "related": rec.get("related", []),
        }
        packaged_institutions.append(item)

    return {
        "schema_version": "1.0",
        "version": version,
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cfdi_snapshot_date": max(snapshot_dates) if snapshot_dates else "",
        "stats": {
            "institutions": len(packaged_institutions),
            "approved_aliases": total_approved_aliases,
            "grades": {"A": grade_counts["A"], "B": grade_counts["B"], "C": grade_counts["C"]},
            "kinds": dict(sorted(kind_counts.items())),
        },
        "institutions": packaged_institutions,
    }


def write_csv_exports(bundle: dict, release_dir: Path, version: str) -> None:
    inst_csv = release_dir / f"cnh-institutions-{version}.csv"
    alias_csv = release_dir / f"cnh-aliases-{version}.csv"

    with inst_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "id",
                "name",
                "province",
                "city",
                "status",
                "filing_number",
                "filing_status",
                "english_name",
                "cfdi_company_id",
                "ror",
                "uscc",
                "legacy_v04",
            ],
        )
        writer.writeheader()
        for inst in bundle["institutions"]:
            idents = inst.get("identifiers", {})
            filings = inst.get("filings", [])
            writer.writerow({
                "id": inst["id"],
                "name": inst["name"],
                "province": inst["province"],
                "city": inst["city"],
                "status": inst["status"],
                "filing_number": inst["filing_number"],
                "filing_status": inst["filing_status"],
                "english_name": inst["english_name"],
                "cfdi_company_id": filings[0]["cfdi_company_id"] if filings else "",
                "ror": idents.get("ror", ""),
                "uscc": idents.get("uscc", ""),
                "legacy_v04": idents.get("legacy_v04", ""),
            })

    with alias_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "institution_id",
                "institution_name",
                "alias",
                "normalized_alias",
                "kind",
                "grade",
                "campus",
                "valid_from",
                "valid_to",
                "evidence_urls",
                "reviewed_by",
                "reviewed_at",
            ],
        )
        writer.writeheader()
        for inst in bundle["institutions"]:
            for al in inst["aliases"]:
                urls = "; ".join(ev["url"] for ev in al.get("evidence", []))
                writer.writerow({
                    "institution_id": inst["id"],
                    "institution_name": inst["name"],
                    "alias": al["name"],
                    "normalized_alias": normalize(al["name"]),
                    "kind": al["kind"],
                    "grade": al["grade"],
                    "campus": al.get("campus", ""),
                    "valid_from": al.get("valid_from", ""),
                    "valid_to": al.get("valid_to", ""),
                    "evidence_urls": urls,
                    "reviewed_by": al.get("reviewed_by", ""),
                    "reviewed_at": al.get("reviewed_at", ""),
                })


def write_sqlite_export(bundle: dict, release_dir: Path, version: str) -> None:
    db_path = release_dir / f"cnh-{version}.sqlite"
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            PRAGMA foreign_keys = ON;
            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE institutions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                province TEXT NOT NULL,
                city TEXT NOT NULL,
                status TEXT NOT NULL,
                filing_number TEXT NOT NULL,
                filing_status TEXT NOT NULL,
                english_name TEXT NOT NULL,
                ror TEXT NOT NULL,
                uscc TEXT NOT NULL,
                legacy_v04 TEXT NOT NULL
            );
            CREATE TABLE filings (
                institution_id TEXT NOT NULL REFERENCES institutions(id),
                type TEXT NOT NULL,
                number TEXT NOT NULL,
                status TEXT NOT NULL,
                cfdi_company_id TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                source_url TEXT NOT NULL
            );
            CREATE TABLE aliases (
                institution_id TEXT NOT NULL REFERENCES institutions(id),
                name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                kind TEXT NOT NULL,
                grade TEXT NOT NULL,
                campus TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                valid_to TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                reviewed_by TEXT NOT NULL,
                reviewed_at TEXT NOT NULL
            );
            CREATE TABLE related (
                institution_id TEXT NOT NULL REFERENCES institutions(id),
                target_id TEXT NOT NULL REFERENCES institutions(id),
                relation TEXT NOT NULL,
                note TEXT NOT NULL
            );
            CREATE INDEX idx_inst_norm ON institutions(normalized_name);
            CREATE INDEX idx_inst_prov ON institutions(province, city);
            CREATE INDEX idx_alias_norm ON aliases(normalized_name);
            CREATE INDEX idx_alias_inst ON aliases(institution_id);
            CREATE INDEX idx_filings_inst ON filings(institution_id);
            """
        )
        conn.executemany(
            "INSERT INTO meta(key, value) VALUES (?, ?)",
            [
                ("version", bundle["version"]),
                ("schema_version", bundle["schema_version"]),
                ("built_at", bundle["built_at"]),
                ("cfdi_snapshot_date", bundle["cfdi_snapshot_date"]),
                ("stats_json", json.dumps(bundle["stats"], ensure_ascii=False)),
            ],
        )
        for inst in bundle["institutions"]:
            idents = inst.get("identifiers", {})
            conn.execute(
                "INSERT INTO institutions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    inst["id"],
                    inst["name"],
                    normalize(inst["name"]),
                    inst["province"],
                    inst["city"],
                    inst["status"],
                    inst["filing_number"],
                    inst["filing_status"],
                    inst["english_name"],
                    idents.get("ror", ""),
                    idents.get("uscc", ""),
                    idents.get("legacy_v04", ""),
                ),
            )
            for f in inst.get("filings", []):
                conn.execute(
                    "INSERT INTO filings VALUES (?,?,?,?,?,?,?,?)",
                    (
                        inst["id"],
                        f["type"],
                        f["number"],
                        f["status"],
                        f["cfdi_company_id"],
                        f["first_seen"],
                        f["last_seen"],
                        f.get("source_url", ""),
                    ),
                )
            for al in inst.get("aliases", []):
                conn.execute(
                    "INSERT INTO aliases VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        inst["id"],
                        al["name"],
                        normalize(al["name"]),
                        al["kind"],
                        al["grade"],
                        al.get("campus", ""),
                        al.get("valid_from", ""),
                        al.get("valid_to", ""),
                        json.dumps(al.get("evidence", []), ensure_ascii=False),
                        al.get("reviewed_by", ""),
                        al.get("reviewed_at", ""),
                    ),
                )
            for rel in inst.get("related", []):
                conn.execute(
                    "INSERT INTO related VALUES (?,?,?,?)",
                    (inst["id"], rel["id"], rel["relation"], rel.get("note", "")),
                )
        conn.commit()
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument(
        "--package-out",
        type=Path,
        default=ROOT / "src/cn_hospital_aliases/data/cnh-data.json.gz",
    )
    parser.add_argument("--release-dir", type=Path, default=None)
    parser.add_argument("--version", default=__version__)
    args = parser.parse_args()

    bundle = build_bundle(args.data_dir, version=args.version)
    write_gzip_json(args.package_out, bundle)
    print(f"Wrote {args.package_out} ({args.package_out.stat().st_size:,} bytes)")

    if args.release_dir is not None:
        args.release_dir.mkdir(parents=True, exist_ok=True)
        rel_json = args.release_dir / f"cnh-data-{args.version}.json.gz"
        write_gzip_json(rel_json, bundle)
        write_csv_exports(bundle, args.release_dir, args.version)
        write_sqlite_export(bundle, args.release_dir, args.version)
        for p in sorted(args.release_dir.iterdir()):
            print(f"  release artifact: {p.name} ({p.stat().st_size:,} bytes)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
