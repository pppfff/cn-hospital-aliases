"""Validate all institution YAML records, ID ledger, CFDI alignment, and ambiguity rules.

Usage:
    python tools/validate.py
    python tools/validate.py --data-dir data --schema schema/institution.schema.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases.normalize import normalize  # noqa: E402


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def validate_repo(
    *,
    data_dir: Path,
    schema_path: Path,
) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)

    inst_root = data_dir / "institutions"
    yaml_files = sorted(inst_root.glob("*/*.yaml"))
    if not yaml_files:
        errors.append(f"No institution YAML files found under {inst_root}")
        return errors, warnings, {}

    # Load ID ledger
    ledger_path = data_dir / "id_ledger.csv"
    ledger_active: dict[str, dict] = {}
    ledger_retired: set[str] = set()
    ledger_cfdi_to_id: dict[str, str] = {}
    if not ledger_path.exists():
        errors.append(f"Missing ID ledger: {ledger_path}")
    else:
        with ledger_path.open(encoding="utf-8") as fh:
            for line_no, row in enumerate(csv.DictReader(fh), start=2):
                inst_id = row["id"].strip()
                cfdi_id = row["cfdi_company_id"].strip()
                retired = row.get("retired_at", "").strip()
                if inst_id in ledger_active or inst_id in ledger_retired:
                    errors.append(f"id_ledger.csv:{line_no}: duplicate id {inst_id}")
                    continue
                if retired:
                    ledger_retired.add(inst_id)
                else:
                    ledger_active[inst_id] = row
                    if cfdi_id:
                        if cfdi_id in ledger_cfdi_to_id:
                            errors.append(
                                f"id_ledger.csv:{line_no}: duplicate cfdi_company_id {cfdi_id}"
                            )
                        ledger_cfdi_to_id[cfdi_id] = inst_id

    # Load latest CFDI snapshot
    cfdi_path = data_dir / "sources/cfdi/latest.csv"
    cfdi_by_cid: dict[str, dict] = {}
    if cfdi_path.exists():
        with cfdi_path.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                cfdi_by_cid[row["cfdi_company_id"]] = row
    else:
        warnings.append(f"CFDI snapshot not found at {cfdi_path}; skipping literal name check")

    # Load known ambiguities
    ambig_path = data_dir / "known_ambiguities.yaml"
    known_ambiguities: dict[str, set[str]] = {}
    if ambig_path.exists():
        ambig_doc = load_yaml(ambig_path) or {}
        for item in ambig_doc.get("ambiguities", []):
            key = normalize(item["normalized_name"])
            known_ambiguities[key] = set(item["institutions"])

    records_by_id: dict[str, dict] = {}
    seen_cfdi_ids: dict[str, str] = {}
    canonical_norm_map: dict[str, set[str]] = defaultdict(set)
    alias_norm_map: dict[str, set[str]] = defaultdict(set)
    all_norm_map: dict[str, set[str]] = defaultdict(set)

    stats = {
        "institutions": 0,
        "approved_aliases": 0,
        "proposed_aliases": 0,
        "rejected_aliases": 0,
        "grades": {"A": 0, "B": 0, "C": 0},
    }

    for path in yaml_files:
        try:
            rec = load_yaml(path)
        except Exception as exc:
            errors.append(f"{path}: YAML parse error: {exc}")
            continue
        if not isinstance(rec, dict):
            errors.append(f"{path}: root must be a YAML mapping")
            continue

        # 1. JSON schema check
        for err in validator.iter_errors(rec):
            loc = ".".join(str(p) for p in err.absolute_path) or "<root>"
            errors.append(f"{path}: schema error at {loc}: {err.message}")

        inst_id = rec.get("id", "")
        if not inst_id:
            continue

        # Path/ID consistency
        parts = inst_id.split("-")
        expected_rel = f"{parts[1]}/{inst_id}.yaml" if len(parts) == 3 else ""
        actual_rel = f"{path.parent.name}/{path.name}"
        if expected_rel and actual_rel != expected_rel:
            errors.append(f"{path}: path mismatch; expected {expected_rel}, got {actual_rel}")

        if inst_id in records_by_id:
            errors.append(f"{path}: duplicate institution id {inst_id}")
            continue
        records_by_id[inst_id] = rec
        stats["institutions"] += 1

        # Ledger checks
        if inst_id in ledger_retired:
            errors.append(f"{path}: retired id {inst_id} must not be reused")
        elif ledger_path.exists() and inst_id not in ledger_active:
            errors.append(f"{path}: id {inst_id} is missing from data/id_ledger.csv")

        # Filings and CFDI alignment
        for filing in rec.get("filings", []):
            cid = filing.get("cfdi_company_id", "")
            ftype = filing.get("type", "")
            key_pair = f"{ftype}:{cid}"
            if cid:
                if key_pair in seen_cfdi_ids:
                    errors.append(
                        f"{path}: duplicate {ftype} cfdi_company_id {cid} (also in {seen_cfdi_ids[key_pair]})"
                    )
                seen_cfdi_ids[key_pair] = inst_id

                if ftype == "drug" and cid in cfdi_by_cid:
                    snap = cfdi_by_cid[cid]
                    if filing.get("status") == "filed" and rec.get("name") != snap["name"]:
                        errors.append(
                            f"{path}: name {rec.get('name')!r} != CFDI snapshot {snap['name']!r}; run cfdi_diff.py"
                        )

        canon_norm = normalize(rec["name"])
        canonical_norm_map[canon_norm].add(inst_id)
        all_norm_map[canon_norm].add(inst_id)

        # Alias checks
        seen_local_approved: set[str] = set()
        english_aliases: list[str] = []
        for idx, al in enumerate(rec.get("aliases", [])):
            al_status = al.get("status", "approved")
            if al_status == "proposed":
                stats["proposed_aliases"] += 1
                continue
            if al_status == "rejected":
                stats["rejected_aliases"] += 1
                continue

            stats["approved_aliases"] += 1
            grade = al.get("grade")
            if grade in stats["grades"]:
                stats["grades"][grade] += 1

            al_name = al.get("name", "")
            al_norm = normalize(al_name)
            if not al_norm:
                errors.append(f"{path}: alias[{idx}] normalizes to empty string")
                continue
            if al_norm == canon_norm:
                errors.append(f"{path}: alias {al_name!r} duplicates institution canonical name")
            elif al_norm in seen_local_approved:
                errors.append(f"{path}: duplicate normalized approved alias {al_name!r}")
            seen_local_approved.add(al_norm)

            if al.get("kind") == "english":
                english_aliases.append(al_name)

            # Evidence URL scheme check
            for ev in al.get("evidence", []):
                url = ev.get("url", "")
                if not (url.startswith("https://") or url.startswith("http://")):
                    errors.append(f"{path}: alias {al_name!r} has invalid evidence URL {url!r}")
                elif url.startswith("http://"):
                    warnings.append(f"{path}: alias {al_name!r} uses non-HTTPS URL {url}")

            alias_norm_map[al_norm].add(inst_id)
            all_norm_map[al_norm].add(inst_id)

        if len(english_aliases) > 1:
            errors.append(f"{path}: at most one approved kind='english' alias allowed, found {len(english_aliases)}")
        if rec.get("english_name"):
            if english_aliases and rec["english_name"] != english_aliases[0]:
                errors.append(
                    f"{path}: english_name {rec['english_name']!r} != kind='english' alias {english_aliases[0]!r}"
                )

    # Check related references
    for inst_id, rec in records_by_id.items():
        for rel in rec.get("related", []):
            target_id = rel["id"]
            if target_id == inst_id:
                errors.append(f"{inst_id}: related cannot reference itself")
            elif target_id not in records_by_id:
                errors.append(f"{inst_id}: related target {target_id} does not exist")

    # Check ledger orphans (active ledger entries without YAML)
    for inst_id in sorted(ledger_active):
        if inst_id not in records_by_id:
            errors.append(f"id_ledger.csv: active id {inst_id} has no corresponding YAML file")

    # Rule 5: Alias colliding with ANOTHER institution's canonical name is always an error
    for norm_name, alias_ids in alias_norm_map.items():
        canon_ids = canonical_norm_map.get(norm_name, set())
        conflicts = alias_ids - canon_ids
        if canon_ids and conflicts:
            errors.append(
                f"Alias collision with canonical name ({norm_name!r}): "
                f"canonical in {sorted(canon_ids)}, used as alias in {sorted(conflicts)}"
            )

    # Rule 4: Cross-institution ambiguity must be registered in known_ambiguities.yaml
    actual_ambiguities: dict[str, set[str]] = {
        k: v for k, v in all_norm_map.items() if len(v) > 1
    }
    for norm_name, inst_ids in sorted(actual_ambiguities.items()):
        registered = known_ambiguities.get(norm_name)
        if registered is None:
            errors.append(
                f"Unregistered cross-institution ambiguity {norm_name!r}: {sorted(inst_ids)}. "
                f"Resolve conflict or register in data/known_ambiguities.yaml."
            )
        elif registered != inst_ids:
            errors.append(
                f"known_ambiguities.yaml mismatch for {norm_name!r}: "
                f"registered={sorted(registered)}, actual={sorted(inst_ids)}"
            )

    for norm_name in sorted(known_ambiguities):
        if norm_name not in actual_ambiguities:
            warnings.append(f"known_ambiguities.yaml: stale entry {norm_name!r} (no longer ambiguous)")

    stats["ambiguities"] = len(actual_ambiguities)
    return errors, warnings, stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--schema", type=Path, default=ROOT / "schema/institution.schema.json")
    parser.add_argument("--strict-warnings", action="store_true")
    args = parser.parse_args()

    errors, warnings, stats = validate_repo(data_dir=args.data_dir, schema_path=args.schema)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print(f"Validation complete: {len(errors)} error(s), {len(warnings)} warning(s)")
    for w in warnings[:20]:
        print(f"  WARN: {w}")
    if len(warnings) > 20:
        print(f"  ... and {len(warnings) - 20} more warning(s)")
    for e in errors[:50]:
        print(f"  ERROR: {e}")
    if len(errors) > 50:
        print(f"  ... and {len(errors) - 50} more error(s)")

    if errors or (args.strict_warnings and warnings):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
