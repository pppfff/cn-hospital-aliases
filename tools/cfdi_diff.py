"""Apply a new CFDI snapshot (`latest.csv`) to `data/institutions/` and generate a diff report.

Handles:
- New institutions: allocates next sequential `CNH-<prov>-<seq>` in `data/id_ledger.csv`
- Renamed institutions: updates literal `name`, records previous name as grade-A `historical` alias
- Explicit cancellations update status. Missing records retain their last observation for review.
- Optional `--open-pr`: creates branch, commits, pushes, and opens a GitHub PR via REST API.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from cn_hospital_aliases.normalize import normalize, normalize_city, province_code  # noqa: E402
from tools.migrate_v04 import dump_yaml, extract_city  # noqa: E402
from tools.sync_cfdi import validate_snapshot  # noqa: E402


def _load_ledger(ledger_path: Path) -> tuple[list[dict], dict[str, int]]:
    rows = []
    max_seq: dict[str, int] = defaultdict(int)
    if ledger_path.exists():
        with ledger_path.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                rows.append(row)
                parts = row["id"].split("-")
                if len(parts) == 3:
                    max_seq[parts[1]] = max(max_seq[parts[1]], int(parts[2]))
    return rows, max_seq


_CHANGE_FIELDS = [
    "id", "filing_number", "old_company_id", "new_company_id", "old_date", "new_date",
    "basis", "old_url", "new_url",
]


def _corroboration(before: dict, after: dict) -> str:
    """Require a second, exact identity signal beyond filing number and province."""
    if before["name"] == after["name"]:
        return "same_name"
    old_addr = (before.get("address") or "").strip()
    new_addr = (after.get("address") or "").strip()
    if old_addr and old_addr == new_addr:
        return "same_address"
    old_addr = old_addr.removeprefix(before["province"])
    if old_addr and old_addr == new_addr.removeprefix(after["province"]):
        return "same_address_without_province_prefix"
    suffix = "药物临床试验机构"
    old_name = before["name"].removesuffix(suffix)
    if old_name and old_name == after["name"].removesuffix(suffix):
        return "same_name_without_drug_filing_suffix"
    raise ValueError(f"Uncorroborated change to filing {before['filing_number']}. Manual review required.")


def _reconcile_ids(
    existing: dict, current: dict, previous_path: Path | None, history_path: Path, ledger: list[dict],
) -> list[dict]:
    # CNH IDs and the initial assignment ledger are immutable. A CFDI companyId
    # can change when a filing is revised. Never infer a remap from a name alone.
    prior = {}
    if previous_path:
        with previous_path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        validate_snapshot(rows)
        prior = {r["cfdi_company_id"]: r for r in rows}
    by_number = {}
    owners = {r["cfdi_company_id"]: r["id"] for r in ledger if r["cfdi_company_id"]}
    if history_path.exists():
        with history_path.open(encoding="utf-8-sig", newline="") as fh:
            table = csv.DictReader(fh)
            if table.fieldnames != _CHANGE_FIELDS:
                raise ValueError("Invalid CFDI identity history header")
            for row in table:
                for key in ("old_company_id", "new_company_id"):
                    if owners.setdefault(row[key], row["id"]) != row["id"]:
                        raise ValueError("Conflicting ownership in CFDI identity history")
    for cid, (_, rec) in existing.items():
        drug = next(f for f in rec["filings"] if f["type"] == "drug" and f["cfdi_company_id"] == cid)
        if drug["number"] in by_number:
            raise ValueError(f"Duplicate previous filing number {drug['number']}")
        by_number[drug["number"]] = cid
        if owners.setdefault(cid, rec["id"]) != rec["id"]:
            raise ValueError("CFDI identifier belongs to a different CNH institution")

    changes = []
    for cid, snap in current.items():
        before_id = by_number.get(snap["filing_number"])
        if before_id == cid:
            continue
        if not before_id:
            if cid not in existing and cid in owners:
                raise ValueError(f"Previously assigned CFDI ID {cid} requires review")
            continue
        if before_id in current or cid in existing or cid in owners:
            raise ValueError(f"Conflicting CFDI identifiers for {snap['filing_number']}")
        path, rec = existing[before_id]
        drug = next(f for f in rec["filings"] if f["type"] == "drug" and f["cfdi_company_id"] == before_id)
        old = prior.get(before_id)
        if not old:
            raise ValueError(f"Company ID changed for {drug['number']}. Supply --previous-snapshot for review.")
        if (
            old["filing_number"] != drug["number"] or old["province"] != rec["province"]
            or old["name"] != rec["name"] or old["accessed_at"] != drug["last_seen"]
            or old["filing_status"] != drug["status"] or snap["province"] != rec["province"]
            or snap["accessed_at"] < drug["last_seen"] or cid in prior
        ):
            raise ValueError(f"Inconsistent identity evidence for {drug['number']}")
        changes.append({
            "id": rec["id"], "filing_number": drug["number"],
            "old_company_id": before_id, "new_company_id": cid,
            "old_date": old["accessed_at"], "new_date": snap["accessed_at"],
            "basis": _corroboration(old, snap), "old_url": old["source_url"], "new_url": snap["source_url"],
        })
        del existing[before_id]
        drug["cfdi_company_id"] = cid
        existing[cid] = (path, rec)
    return changes


def apply_cfdi_snapshot(
    *,
    snapshot_csv: Path,
    data_dir: Path,
    dry_run: bool = False,
    previous_snapshot_ids: set[str] | None = None,
    previous_snapshot: Path | None = None,
) -> dict:
    with snapshot_csv.open(encoding="utf-8-sig", newline="") as fh:
        snap_rows = list(csv.DictReader(fh))
    validate_snapshot(snap_rows)
    snap_by_cid = {r["cfdi_company_id"]: r for r in snap_rows}
    snapshot_date = max(r["accessed_at"] for r in snap_rows)

    inst_dir = data_dir / "institutions"
    ledger_path = data_dir / "id_ledger.csv"
    ledger_rows, max_seq = _load_ledger(ledger_path)

    existing_by_cid: dict[str, tuple[Path, dict]] = {}
    for path in sorted(inst_dir.glob("*/*.yaml")):
        rec = yaml.safe_load(path.read_text(encoding="utf-8"))
        for f in rec.get("filings", []):
            if f.get("type") == "drug" and f.get("cfdi_company_id"):
                cid = f["cfdi_company_id"]
                if cid in existing_by_cid:
                    raise ValueError(f"Duplicate existing drug filing ID {cid}")
                observed = snap_by_cid.get(cid)
                as_of = observed["accessed_at"] if observed else snapshot_date
                if as_of < f["last_seen"]:
                    raise ValueError(f"Out-of-order CFDI observation for {cid}")
                if observed and observed["province"] != rec["province"]:
                    raise ValueError(f"CFDI province change for {cid} requires manual review")
                renamed = observed is not None and observed["name"] != rec["name"]
                renumbered = observed is not None and observed["filing_number"] != f["number"]
                if observed and (renamed or renumbered):
                    # A reused source key must not silently transfer an unrelated
                    # filing or turn the former owner into a historical alias.
                    if renamed and renumbered:
                        raise ValueError(f"CFDI name and filing number both changed for {cid}. Review identity.")
                    province = rec["province"]
                    stored = normalize_city(rec.get("city"), province=province)
                    city = extract_city(province, observed.get("address") or "", "", "")
                    reported = normalize_city(city, province=province)
                    if stored and reported and stored != reported:
                        raise ValueError(f"CFDI identity change conflicts with the stored city for {cid}. Review identity.")
                existing_by_cid[cid] = (path, rec)

    history_path = data_dir / "sources/cfdi/id_changes.csv"
    remaps = _reconcile_ids(existing_by_cid, snap_by_cid, previous_snapshot, history_path, ledger_rows)
    remapped = {row["new_company_id"] for row in remaps}
    diff = {
        "remapped": remaps,
        "added": [],
        "renamed": [],
        "status_changed": [],
        "missing_pending_review": [],
        "reappeared": [],
        "filing_number_changed": [],
        "unchanged": 0,
    }

    # Stage all record edits so a late validation failure cannot partially update the dataset.
    pending: dict[Path, str] = {}
    # 1. Process institutions present in snapshot
    for cid, snap in snap_by_cid.items():
        snap_date = snap["accessed_at"]
        if cid not in existing_by_cid:
            pcode = province_code(snap["province"])
            max_seq[pcode] += 1
            new_id = f"CNH-{pcode}-{max_seq[pcode]:04d}"
            city = extract_city(snap["province"], snap.get("address", ""), snap["name"], "")
            rec = {
                "id": new_id,
                "name": snap["name"],
                "province": snap["province"],
                "city": city,
                "status": "active" if snap["filing_status"] == "filed" else "inactive",
                "filings": [
                    {
                        "type": "drug",
                        "number": snap["filing_number"],
                        "status": snap["filing_status"],
                        "cfdi_company_id": cid,
                        "first_seen": snap_date,
                        "last_seen": snap_date,
                        "source_url": snap["source_url"],
                    }
                ],
            }
            diff["added"].append({"id": new_id, "name": snap["name"], "province": snap["province"], "filing_number": snap["filing_number"]})
            if not dry_run:
                out_path = inst_dir / pcode / f"{new_id}.yaml"
                if out_path.exists():
                    raise ValueError(f"Ledger collision for {new_id}")
                pending[out_path] = dump_yaml(rec)
                ledger_rows.append({
                    "id": new_id,
                    "cfdi_company_id": cid,
                    "assigned_at": snap_date,
                    "retired_at": "",
                    "note": f"cfdi sync {snap_date}",
                })
            continue

        path, rec = existing_by_cid[cid]
        changed = cid in remapped
        drug_filing = next(f for f in rec["filings"] if f["type"] == "drug" and f["cfdi_company_id"] == cid)

        if (
            previous_snapshot_ids is not None and cid not in previous_snapshot_ids and cid not in remapped
            and drug_filing["status"] == snap["filing_status"] == "filed"
        ):
            diff["reappeared"].append({"id": rec["id"], "name": snap["name"]})

        # Rename handling: preserve old literal name as grade-A historical alias
        if rec["name"] != snap["name"]:
            old_name = rec["name"]
            old_url = drug_filing.get("source_url")
            old_seen = drug_filing["last_seen"]
            aliases = rec.setdefault("aliases", [])
            for alias in aliases:
                if alias.get("status", "approved") == "approved" and normalize(alias["name"]) == normalize(snap["name"]):
                    alias.update(status="proposed", reason="Now represented by the current CFDI name")
            existing_norms = {normalize(a["name"]) for a in aliases if a.get("status", "approved") == "approved"}
            if normalize(old_name) not in existing_norms and normalize(old_name) != normalize(snap["name"]):
                if not old_url:
                    raise ValueError(f"Missing prior source for historical name of {cid}")
                aliases.append({
                    "name": old_name,
                    "kind": "historical",
                    "grade": "A",
                    "valid_to": snap_date,
                    "evidence": [{"url": old_url, "accessed": old_seen, "note": "Previous CFDI literal filing name"}],
                })
            rec["name"] = snap["name"]
            diff["renamed"].append({"id": rec["id"], "old_name": old_name, "new_name": snap["name"]})
            changed = True

        if drug_filing["number"] != snap["filing_number"]:
            diff["filing_number_changed"].append({
                "id": rec["id"],
                "name": rec["name"],
                "old_number": drug_filing["number"],
                "new_number": snap["filing_number"],
            })
            drug_filing["number"] = snap["filing_number"]
            changed = True

        if drug_filing["status"] != snap["filing_status"]:
            diff["status_changed"].append({
                "id": rec["id"],
                "name": rec["name"],
                "old_status": drug_filing["status"],
                "new_status": snap["filing_status"],
            })
            drug_filing["status"] = snap["filing_status"]
            rec["status"] = "active" if any(f["status"] == "filed" for f in rec["filings"]) else "inactive"
            changed = True

        if drug_filing["last_seen"] != snap_date or drug_filing.get("source_url") != snap["source_url"]:
            drug_filing["last_seen"] = snap_date
            drug_filing["source_url"] = snap["source_url"]
            changed = True

        if changed and not dry_run:
            pending[path] = dump_yaml(rec)
        if not changed:
            diff["unchanged"] += 1

    # Absence alone cannot establish cancellation. Preserve the last verified state.
    for cid, (_, rec) in existing_by_cid.items():
        if cid in snap_by_cid:
            continue
        filing = next(f for f in rec["filings"] if f["type"] == "drug" and f["cfdi_company_id"] == cid)
        if filing["status"] != "cancelled":
            diff["missing_pending_review"].append({
                "id": rec["id"], "name": rec["name"], "cfdi_company_id": cid,
                "last_seen": filing["last_seen"], "last_status": filing["status"],
            })

    for path, text in pending.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    if not dry_run and diff["added"]:
        with ledger_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["id", "cfdi_company_id", "assigned_at", "retired_at", "note"])
            writer.writeheader()
            writer.writerows(ledger_rows)

    if remaps and not dry_run:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        with history_path.open("a", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=_CHANGE_FIELDS)
            if fh.tell() == 0:
                writer.writeheader()
            writer.writerows(remaps)

    return diff


def format_markdown(diff: dict, date_str: str) -> str:
    lines = [f"## CFDI 备案同步摘要 ({date_str})", ""]
    lines.append(f"- 新增备案机构：**{len(diff['added'])}**")
    lines.append(f"- 机构更名（旧名已转 historical A 级）：**{len(diff['renamed'])}**")
    lines.append(f"- 备案状态变更：**{len(diff['status_changed'])}**")
    lines.append(f"- 备案号变更：**{len(diff['filing_number_changed'])}**")
    lines.append("")
    if diff["remapped"]:
        lines.append(f"CFDI 系统编号更新 **{len(diff['remapped'])}** 条，保留原 CNH ID。详见 data/sources/cfdi/id_changes.csv。")
    if diff["missing_pending_review"]:
        lines.append(f"### 快照缺失，待核实（保留原备案状态，共 {len(diff['missing_pending_review'])} 条）")
        for item in diff["missing_pending_review"]:
            lines.append(f"- `{item['id']}` {item['name']}（上次观察 {item['last_seen']}，{item['last_status']}）")
        lines.append("")
    if diff["reappeared"]:
        lines.append("### 上期缺失，本期重新出现")
        for item in diff["reappeared"]:
            lines.append(f"- `{item['id']}` {item['name']}")
        lines.append("")
    if diff["added"]:
        lines.append("### 新增机构")
        for item in diff["added"][:50]:
            lines.append(f"- `{item['id']}` {item['name']} ({item['province']}, {item['filing_number']})")
        if len(diff["added"]) > 50:
            lines.append(f"- ... 共 {len(diff['added'])} 家")
        lines.append("")
    if diff["renamed"]:
        lines.append("### 机构更名")
        for item in diff["renamed"]:
            lines.append(f"- `{item['id']}` {item['old_name']} -> **{item['new_name']}**")
        lines.append("")
    if diff["status_changed"]:
        lines.append("### 备案状态变更")
        for item in diff["status_changed"]:
            lines.append(f"- `{item['id']}` {item['name']}: `{item['old_status']}` -> `{item['new_status']}`")
        lines.append("")
    if diff["filing_number_changed"]:
        lines.append("### 备案号变更")
        for item in diff["filing_number_changed"]:
            lines.append(f"- `{item['id']}` {item['name']}: `{item['old_number']}` -> `{item['new_number']}`")
        lines.append("")
    return "\n".join(lines)


def open_github_pr(branch: str, title: str, body: str, repo: str, token: str) -> str:
    subprocess.run(["git", "checkout", "-b", branch], check=True)
    subprocess.run(["git", "add", "data/"], check=True)
    subprocess.run(["git", "commit", "-m", title], check=True)
    subprocess.run(["git", "push", "-u", "origin", branch], check=True)

    payload = json.dumps({
        "title": title,
        "head": branch,
        "base": "main",
        "body": body,
    }).encode("utf-8")
    req = Request(
        f"https://api.github.com/repos/{repo}/pulls",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    with urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["html_url"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data/sources/cfdi/latest.csv")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--previous-snapshot", type=Path, help="Verified previous CSV for company ID reconciliation")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summary-out", type=Path, default=None)
    parser.add_argument("--open-pr", action="store_true")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "pppfff/cn-hospital-aliases"))
    args = parser.parse_args()

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    previous_ids = None
    if (
        args.open_pr and not args.dry_run
        and args.data_dir.resolve() == ROOT / "data"
        and args.snapshot.resolve() == ROOT / "data/sources/cfdi/latest.csv"
    ):
        # The collector has already replaced latest.csv. Only HEAD tells us whether a
        # formerly filed record was missing in the previous committed snapshot.
        previous = subprocess.check_output(
            ["git", "show", "HEAD:data/sources/cfdi/latest.csv"], cwd=ROOT, encoding="utf-8-sig"
        )
        rows = list(csv.DictReader(io.StringIO(previous)))
        validate_snapshot(rows)
        previous_ids = {row["cfdi_company_id"] for row in rows}

    diff = apply_cfdi_snapshot(
        snapshot_csv=args.snapshot, data_dir=args.data_dir, dry_run=args.dry_run,
        previous_snapshot_ids=previous_ids, previous_snapshot=args.previous_snapshot,
    )
    md = format_markdown(diff, date_str)
    print(md)
    if args.summary_out:
        args.summary_out.write_text(md, encoding="utf-8")

    has_substantive = bool(
        diff["added"] or diff["renamed"] or diff["status_changed"] or diff["filing_number_changed"]
        or diff["missing_pending_review"] or diff["reappeared"] or diff["remapped"]
    )
    if args.open_pr and has_substantive and not args.dry_run:
        token = os.environ.get("GITHUB_TOKEN", "")
        if not token:
            raise RuntimeError("GITHUB_TOKEN environment variable is required for --open-pr")
        branch = f"chore/cfdi-sync-{date_str}"
        pr_url = open_github_pr(branch, f"chore(data): CFDI 备案同步 ({date_str})", md, args.repo, token)
        print(f"Opened PR: {pr_url}")
    elif args.open_pr and not has_substantive:
        print("No substantive CFDI changes; skipping PR.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
