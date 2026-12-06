"""Migrate v0.4 filing-anchored dataset into v1.0 per-institution YAML files.

Usage:
    python tools/migrate_v04.py --source /path/to/v04-repo
    python tools/migrate_v04.py --source /path/to/v04-repo --check
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases.normalize import normalize, province_code  # noqa: E402

KIND_MAP = {
    "official_variant": "official_variant",
    "parallel_name": "parallel_name",
    "common_short_name": "short_name",
    "historical_name": "historical",
    "english_name": "english",
}

MUNICIPALITIES = {"北京市", "上海市", "天津市", "重庆市"}

_CITY_ADDR_RE = re.compile(
    r"^([\u4e00-\u9fff]{2,10}?(?:自治州|地区|盟|市))"
)
_CITY_ANYWHERE_RE = re.compile(
    r"([\u4e00-\u9fff]{2,8}?(?:自治州|地区|盟|市))"
)
_COMP_CITY_RE = re.compile(
    r"^(?:[\u4e00-\u9fff]{2,5}(?:省|自治区))?([\u4e00-\u9fff]{2,5}?市)"
)
_BAD_CITY_WORDS = {
    "人民", "中心", "第一", "第二", "第三", "第四", "第五", "中医", "妇幼",
    "肿瘤", "儿童", "附属", "医院", "解放军", "武警", "北大荒", "城区",
    "街", "路", "号",
}


def _strip_prov_prefix(text: str, province: str) -> str:
    s = text.strip()
    if s.startswith("中国"):
        s = s[2:].lstrip()
    if s.startswith(province):
        s = s[len(province):].lstrip()
    short_prov = (
        province.removesuffix("省")
        .removesuffix("自治区")
        .removesuffix("维吾尔")
        .removesuffix("回族")
        .removesuffix("壮族")
    )
    if short_prov and s.startswith(short_prov):
        rest = s[len(short_prov):]
        # Do not strip "吉林" from "吉林市"
        if not rest.startswith("市"):
            if rest.startswith("省"):
                rest = rest[1:]
            s = rest.lstrip()
    return s


def _clean_city(candidate: str, province: str) -> str:
    c = _strip_prov_prefix(candidate, province)
    m = _CITY_ADDR_RE.match(c)
    if m:
        c = m.group(1)
    if not c or any(bad in c for bad in _BAD_CITY_WORDS):
        return ""
    if "区" in c and not c.endswith("地区"):
        return ""
    return c


def extract_city(province: str, address: str, comp_name: str, v04_city: str) -> str:
    """Extract city conservatively from v0.4 city, CFDI address, or institution name."""
    if province in MUNICIPALITIES:
        return province
    if province in {"中国香港", "香港特别行政区"}:
        return "香港"
    if province in {"中国澳门", "澳门特别行政区"}:
        return "澳门"
    if v04_city and v04_city != "Unknown":
        cleaned = _clean_city(v04_city, province)
        if cleaned:
            return cleaned

    addr = _strip_prov_prefix(address, province)
    m = _CITY_ADDR_RE.match(addr)
    if m:
        cleaned = _clean_city(m.group(1), province)
        if cleaned:
            return cleaned

    m2 = _CITY_ANYWHERE_RE.search(addr)
    if m2:
        cleaned = _clean_city(m2.group(1), province)
        if cleaned and len(cleaned) <= 10:
            return cleaned

    m3 = _COMP_CITY_RE.match(comp_name.strip())
    if m3:
        cleaned = _clean_city(m3.group(1), province)
        if cleaned:
            return cleaned

    return ""


def load_cfdi_raw(source_dir: Path) -> list[dict]:
    cfdi_dir = source_dir / "data/raw/cfdi/2026-09-05-batch100"
    manifest = json.loads((cfdi_dir / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for filename in manifest["file_sha256"]:
        page = json.loads((cfdi_dir / filename).read_text(encoding="utf-8"))
        for row in page["data"]:
            rows.append({
                "cfdi_company_id": row["companyId"],
                "name": row["compName"],
                "province": row["areaName"],
                "address": row.get("address", ""),
                "filing_number": row["recordNo"],
                "filing_status": {"8": "filed", "9": "cancelled"}.get(row["recordStatus"], row["recordStatus"]),
                "source_url": page["source_url"],
                "accessed_at": page["retrieved_at"][:10],
            })
    return rows


def load_master_ror_map(source_dir: Path) -> dict[str, str]:
    ror_map: dict[str, str] = {}
    master_path = source_dir / "src/cn_hospital_aliases/data/hospital_master.jsonl.gz"
    if not master_path.exists():
        return ror_map
    with gzip.open(master_path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            cfdi_id = None
            ror = None
            for ident in d.get("identifiers", []):
                if ident["scheme"] == "cfdi_company_id":
                    cfdi_id = ident["value"]
                elif ident["scheme"] == "ror":
                    ror = ident["value"]
            if cfdi_id and ror:
                ror_map[cfdi_id] = ror
    return ror_map


def dump_yaml(data: dict) -> str:
    return yaml.safe_dump(
        data,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=120,
    )


def migrate(source_dir: Path, target_dir: Path) -> dict:
    cfdi_rows = load_cfdi_raw(source_dir)

    # Load v0.4 official records (for city, legacy_project_id, uscc)
    v04_records: dict[str, dict] = {}
    with gzip.open(source_dir / "src/cn_hospital_aliases/data/official_site_aliases.jsonl.gz", "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            cid = next(i["value"] for i in rec["identifiers"] if i["scheme"] == "cfdi_company_id")
            v04_records[cid] = rec

    ror_map = load_master_ror_map(source_dir)

    # Load v0.4 approved aliases
    aliases_by_hospital_id: dict[str, list[dict]] = defaultdict(list)
    with (source_dir / "data/official/approved_aliases.csv").open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            if row["kind"] == "canonical":
                continue
            aliases_by_hospital_id[row["hospital_id"]].append(row)

    # Write data/sources/cfdi/latest.csv
    sources_dir = target_dir / "data/sources/cfdi"
    sources_dir.mkdir(parents=True, exist_ok=True)
    cfdi_sorted = sorted(cfdi_rows, key=lambda r: (province_code(r["province"]), r["filing_number"], r["cfdi_company_id"]))
    with (sources_dir / "latest.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["cfdi_company_id", "name", "province", "address", "filing_number", "filing_status", "source_url", "accessed_at"],
        )
        writer.writeheader()
        writer.writerows(cfdi_sorted)

    # Assign deterministic IDs
    prov_counters: dict[str, int] = defaultdict(int)
    ledger_rows: list[dict] = []
    inst_dir = target_dir / "data/institutions"
    inst_dir.mkdir(parents=True, exist_ok=True)

    stats = {
        "institutions": 0,
        "approved_aliases": 0,
        "proposed_seed_aliases": 0,
        "deduped_english_variants": 0,
        "empty_cities": 0,
        "ror_linked": 0,
    }
    empty_city_list: list[dict] = []
    seed_proposed_rows: list[dict] = []
    norm_to_insts: dict[str, list[str]] = defaultdict(list)

    for cfdi in cfdi_sorted:
        cid = cfdi["cfdi_company_id"]
        pcode = province_code(cfdi["province"])
        if not pcode:
            raise ValueError(f"Unrecognized province: {cfdi['province']!r} for {cid}")
        prov_counters[pcode] += 1
        inst_id = f"CNH-{pcode}-{prov_counters[pcode]:04d}"

        v04 = v04_records[cid]
        legacy_v04_id = v04["hospital_id"]
        city = extract_city(cfdi["province"], cfdi["address"], cfdi["name"], v04.get("city", ""))
        if not city:
            stats["empty_cities"] += 1
            empty_city_list.append({"id": inst_id, "name": cfdi["name"], "province": cfdi["province"], "address": cfdi["address"]})

        identifiers: dict[str, str] = {"legacy_v04": legacy_v04_id}
        for ident in v04.get("identifiers", []):
            if ident["scheme"] == "cn_uscc":
                identifiers["uscc"] = ident["value"]
            elif ident["scheme"] == "legacy_project_id":
                identifiers["legacy_project_id"] = ident["value"]
        if cid in ror_map:
            identifiers["ror"] = ror_map[cid]
            stats["ror_linked"] += 1

        raw_aliases = aliases_by_hospital_id.get(legacy_v04_id, [])
        # Separate English and non-English, and seed_source_reviewed
        english_approved: list[dict] = []
        other_approved: list[dict] = []
        proposed_list: list[dict] = []

        for row in raw_aliases:
            ev_status = row["evidence_status"]
            kind_v04 = row["kind"]
            alias_name = row["alias"].strip()
            if not alias_name or normalize(alias_name) == normalize(cfdi["name"]):
                continue
            src_url = row["source_url"].strip()
            accessed = row["accessed_at"].strip() or cfdi["accessed_at"]
            entry: dict = {
                "name": alias_name,
                "kind": KIND_MAP[kind_v04],
                "grade": "B" if (kind_v04 == "english_name" and "gov.uk" in src_url) else "A",
            }
            if row.get("valid_from"):
                entry["valid_from"] = row["valid_from"].strip()
            if row.get("valid_to"):
                entry["valid_to"] = row["valid_to"].strip()
            entry["evidence"] = [{"url": src_url, "accessed": accessed}]

            if ev_status == "seed_source_reviewed":
                entry["status"] = "proposed"
                entry["note"] = "Migrated from v0.4 seed_source_reviewed; pending re-confirmation"
                proposed_list.append(entry)
                seed_proposed_rows.append({
                    "id": inst_id,
                    "official_name": cfdi["name"],
                    "candidate_alias": alias_name,
                    "kind": entry["kind"],
                    "suggested_grade": entry["grade"],
                    "evidence_url": src_url,
                    "accessed": accessed,
                    "note": entry["note"],
                    "decision": "",
                })
                stats["proposed_seed_aliases"] += 1
            elif kind_v04 == "english_name":
                english_approved.append(entry)
            else:
                other_approved.append(entry)

        # Deduplicate English aliases that normalize identically (e.g. "The First..." vs "First...")
        # Prefer the one starting with "The " or with grade A
        dedup_en: dict[str, dict] = {}
        for en in english_approved:
            nkey = normalize(en["name"])
            if nkey in dedup_en:
                existing = dedup_en[nkey]
                stats["deduped_english_variants"] += 1
                # Prefer grade A over B, then "The ..." phrasing
                prefer_new = (en["grade"] == "A" and existing["grade"] != "A") or (
                    en["grade"] == existing["grade"]
                    and en["name"].lower().startswith("the ")
                    and not existing["name"].lower().startswith("the ")
                )
                merged_ev = list(existing["evidence"])
                for ev in en["evidence"]:
                    if ev["url"] not in {e["url"] for e in merged_ev}:
                        merged_ev.append(ev)
                if prefer_new:
                    en["evidence"] = merged_ev
                    dedup_en[nkey] = en
                else:
                    existing["evidence"] = merged_ev
            else:
                dedup_en[nkey] = en

        en_final = list(dedup_en.values())
        # Prefer grade A as primary english_name
        en_final.sort(key=lambda e: (0 if e["grade"] == "A" else 1, e["name"]))
        english_name = ""
        for idx, en in enumerate(en_final):
            if idx == 0:
                en["kind"] = "english"
                english_name = en["name"]
            else:
                en["kind"] = "english_variant"

        # Deduplicate non-English approved aliases by normalized key
        dedup_other: dict[str, dict] = {}
        for al in other_approved:
            nkey = normalize(al["name"])
            if nkey not in dedup_other:
                dedup_other[nkey] = al
            else:
                for ev in al["evidence"]:
                    if ev["url"] not in {e["url"] for e in dedup_other[nkey]["evidence"]}:
                        dedup_other[nkey]["evidence"].append(ev)

        final_aliases = list(dedup_other.values()) + en_final + proposed_list
        stats["approved_aliases"] += len(dedup_other) + len(en_final)

        record: dict = {
            "id": inst_id,
            "name": cfdi["name"],
            "province": cfdi["province"],
            "city": city,
            "status": "active" if cfdi["filing_status"] == "filed" else "inactive",
            "filings": [
                {
                    "type": "drug",
                    "number": cfdi["filing_number"],
                    "status": cfdi["filing_status"],
                    "cfdi_company_id": cid,
                    "first_seen": cfdi["accessed_at"],
                    "last_seen": cfdi["accessed_at"],
                    "source_url": cfdi["source_url"],
                }
            ],
        }
        if english_name:
            record["english_name"] = english_name
        record["identifiers"] = identifiers
        if final_aliases:
            record["aliases"] = final_aliases

        prov_dir = inst_dir / pcode
        prov_dir.mkdir(parents=True, exist_ok=True)
        (prov_dir / f"{inst_id}.yaml").write_text(dump_yaml(record), encoding="utf-8")

        ledger_rows.append({
            "id": inst_id,
            "cfdi_company_id": cid,
            "assigned_at": cfdi["accessed_at"],
            "retired_at": "",
            "note": "migrated from v0.4",
        })
        stats["institutions"] += 1

        # Track normalized names for ambiguity check
        norm_to_insts[normalize(cfdi["name"])].append(inst_id)
        for al in list(dedup_other.values()) + en_final:
            norm_to_insts[normalize(al["name"])].append(inst_id)

    # Write id_ledger.csv
    with (target_dir / "data/id_ledger.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["id", "cfdi_company_id", "assigned_at", "retired_at", "note"])
        writer.writeheader()
        writer.writerows(ledger_rows)

    # Detect cross-institution normalized collisions and record in known_ambiguities.yaml
    collisions = {k: sorted(set(v)) for k, v in norm_to_insts.items() if len(set(v)) > 1}
    ambiguities_doc = {
        "ambiguities": [
            {"normalized_name": k, "institutions": v, "note": "Detected during v0.4 migration"}
            for k, v in sorted(collisions.items())
        ]
    }
    (target_dir / "data/known_ambiguities.yaml").write_text(dump_yaml(ambiguities_doc), encoding="utf-8")
    stats["collisions"] = len(collisions)

    # Export v0.4 review queue & seed proposed rows to data/review/
    review_dir = target_dir / "data/review"
    review_dir.mkdir(parents=True, exist_ok=True)
    legacy_to_new = {r["identifiers"]["legacy_v04"]: r["id"] for r in (yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted(inst_dir.glob("*/*.yaml")))}

    queue_in = source_dir / "data/official/alias_review_queue.csv"
    if queue_in.exists():
        out_rows = []
        with queue_in.open(encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                new_id = legacy_to_new.get(row["hospital_id"], "")
                out_rows.append({
                    "id": new_id,
                    "official_name": row["official_name"],
                    "candidate_alias": row["candidate_alias"],
                    "suggested_grade": "B",
                    "source_url": row["source_url"],
                    "reason": row["reason"],
                    "decision": "",
                })
        with (review_dir / "v04_ror_candidates.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["id", "official_name", "candidate_alias", "suggested_grade", "source_url", "reason", "decision"])
            writer.writeheader()
            writer.writerows(out_rows)
        stats["v04_ror_candidates"] = len(out_rows)

    if seed_proposed_rows:
        with (review_dir / "v04_seed_proposed.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["id", "official_name", "candidate_alias", "kind", "suggested_grade", "evidence_url", "accessed", "note", "decision"])
            writer.writeheader()
            writer.writerows(seed_proposed_rows)

    if empty_city_list:
        with (review_dir / "missing_cities.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["id", "name", "province", "address"])
            writer.writeheader()
            writer.writerows(empty_city_list)

    return stats


def check_equivalence(source_dir: Path, target_dir: Path) -> int:
    """Verify every v0.4 official_filing / official_source_reviewed alias resolves to the same CFDI institution."""
    inst_dir = target_dir / "data/institutions"
    norm_index: dict[str, set[str]] = defaultdict(set)
    legacy_to_cfdi: dict[str, str] = {}
    cfdi_to_new: dict[str, str] = {}

    for p in sorted(inst_dir.glob("*/*.yaml")):
        rec = yaml.safe_load(p.read_text(encoding="utf-8"))
        cfdi_id = rec["filings"][0]["cfdi_company_id"]
        legacy_id = rec.get("identifiers", {}).get("legacy_v04", "")
        if legacy_id:
            legacy_to_cfdi[legacy_id] = cfdi_id
        cfdi_to_new[cfdi_id] = rec["id"]
        norm_index[normalize(rec["name"])].add(cfdi_id)
        for al in rec.get("aliases", []):
            if al.get("status", "approved") == "approved":
                norm_index[normalize(al["name"])].add(cfdi_id)

    mismatches = []
    deferred_seed = []
    checked = 0

    with (source_dir / "data/official/approved_aliases.csv").open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            expected_cfdi = legacy_to_cfdi.get(row["hospital_id"])
            if row["evidence_status"] == "seed_source_reviewed":
                deferred_seed.append((row["official_name"], row["alias"], row["kind"]))
                continue
            checked += 1
            nkey = normalize(row["alias"])
            matched_cfdis = norm_index.get(nkey, set())
            if matched_cfdis != {expected_cfdi}:
                mismatches.append({
                    "alias": row["alias"],
                    "expected_cfdi": expected_cfdi,
                    "expected_name": row["official_name"],
                    "got_cfdis": sorted(matched_cfdis),
                })

    print(f"Equivalence check: checked={checked} v0.4 approved assertions, mismatches={len(mismatches)}, deferred_seed={len(deferred_seed)}")
    if deferred_seed:
        print("Deferred to proposed (v0.4 seed_source_reviewed):")
        for off_name, al, kind in deferred_seed:
            print(f"  - {off_name} <- {al} ({kind})")
    if mismatches:
        print("MISMATCHES:")
        for m in mismatches[:20]:
            print(f"  ! {m}")
        return 1
    print("OK: 100% of v0.4 official_filing & official_source_reviewed assertions map identically.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Path to v0.4 repository snapshot")
    parser.add_argument("--target", type=Path, default=ROOT, help="Target v1.0 repository root")
    parser.add_argument("--check", action="store_true", help="Only run v0.4->v1.0 equivalence check")
    args = parser.parse_args()

    if args.check:
        return check_equivalence(args.source, args.target)

    stats = migrate(args.source, args.target)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return check_equivalence(args.source, args.target)


if __name__ == "__main__":
    raise SystemExit(main())
