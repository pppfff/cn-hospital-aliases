"""Apply a new CFDI snapshot (`latest.csv`) to `data/institutions/` and generate a diff report.

Handles:
- New institutions: allocates next sequential `CNH-<prov>-<seq>` in `data/id_ledger.csv`
- Renamed institutions: updates literal `name`, records previous name as grade-A `historical` alias
- Cancelled / missing filings: marks filing `cancelled` and updates institution `status` (never deletes)
- Optional `--open-pr`: creates branch, commits, pushes, and opens a GitHub PR via REST API.
"""

from __future__ import annotations

import argparse
import csv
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

from cn_hospital_aliases.normalize import normalize, province_code  # noqa: E402
from tools.migrate_v04 import dump_yaml, extract_city  # noqa: E402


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


def apply_cfdi_snapshot(
    *,
    snapshot_csv: Path,
    data_dir: Path,
    dry_run: bool = False,
) -> dict:
    with snapshot_csv.open(encoding="utf-8") as fh:
        snap_rows = list(csv.DictReader(fh))
    snap_by_cid = {r["cfdi_company_id"]: r for r in snap_rows}

    inst_dir = data_dir / "institutions"
    ledger_path = data_dir / "id_ledger.csv"
    ledger_rows, max_seq = _load_ledger(ledger_path)

    existing_by_cid: dict[str, tuple[Path, dict]] = {}
    for path in sorted(inst_dir.glob("*/*.yaml")):
        rec = yaml.safe_load(path.read_text(encoding="utf-8"))
        for f in rec.get("filings", []):
            if f.get("type") == "drug" and f.get("cfdi_company_id"):
                existing_by_cid[f["cfdi_company_id"]] = (path, rec)

    diff = {
        "added": [],
        "renamed": [],
        "status_changed": [],
        "filing_number_changed": [],
        "unchanged": 0,
    }
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # 1. Process institutions present in snapshot
    for cid, snap in snap_by_cid.items():
        snap_date = snap.get("accessed_at") or today
        if cid not in existing_by_cid:
            pcode = province_code(snap["province"])
            if not pcode:
                raise ValueError(f"Unknown province {snap['province']!r} for {cid}")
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
                        "source_url": snap.get("source_url", ""),
                    }
                ],
            }
            diff["added"].append({"id": new_id, "name": snap["name"], "province": snap["province"], "filing_number": snap["filing_number"]})
            if not dry_run:
                out_path = inst_dir / pcode / f"{new_id}.yaml"
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(dump_yaml(rec), encoding="utf-8")
                ledger_rows.append({
                    "id": new_id,
                    "cfdi_company_id": cid,
                    "assigned_at": snap_date,
                    "retired_at": "",
                    "note": f"cfdi sync {snap_date}",
                })
            continue

        path, rec = existing_by_cid[cid]
        changed = False
        drug_filing = next(f for f in rec["filings"] if f["type"] == "drug" and f["cfdi_company_id"] == cid)

        # Rename handling: preserve old literal name as grade-A historical alias
        if rec["name"] != snap["name"]:
            old_name = rec["name"]
            old_url = drug_filing.get("source_url") or snap.get("source_url", "")
            old_seen = drug_filing.get("last_seen", snap_date)
            aliases = rec.setdefault("aliases", [])
            existing_norms = {normalize(a["name"]) for a in aliases if a.get("status", "approved") == "approved"}
            if normalize(old_name) not in existing_norms and normalize(old_name) != normalize(snap["name"]):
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

        if drug_filing.get("last_seen") != snap_date:
            drug_filing["last_seen"] = snap_date
            if snap.get("source_url"):
                drug_filing["source_url"] = snap["source_url"]
            changed = True

        if changed and not dry_run:
            path.write_text(dump_yaml(rec), encoding="utf-8")
        if not changed:
            diff["unchanged"] += 1

    # 2. Institutions absent from new snapshot -> mark drug filing cancelled
    for cid, (path, rec) in existing_by_cid.items():
        if cid in snap_by_cid:
            continue
        drug_filing = next(f for f in rec["filings"] if f["type"] == "drug" and f["cfdi_company_id"] == cid)
        if drug_filing["status"] != "cancelled":
            diff["status_changed"].append({
                "id": rec["id"],
                "name": rec["name"],
                "old_status": drug_filing["status"],
                "new_status": "cancelled (removed from public list)",
            })
            drug_filing["status"] = "cancelled"
            rec["status"] = "active" if any(f["status"] == "filed" for f in rec["filings"]) else "inactive"
            if not dry_run:
                path.write_text(dump_yaml(rec), encoding="utf-8")

    if not dry_run and diff["added"]:
        with ledger_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["id", "cfdi_company_id", "assigned_at", "retired_at", "note"])
            writer.writeheader()
            writer.writerows(ledger_rows)

    return diff


def format_markdown(diff: dict, date_str: str) -> str:
    lines = [f"## CFDI 备案同步摘要 ({date_str})", ""]
    lines.append(f"- 新增备案机构：**{len(diff['added'])}**")
    lines.append(f"- 机构更名（旧名已转 historical A 级）：**{len(diff['renamed'])}**")
    lines.append(f"- 备案状态变更：**{len(diff['status_changed'])}**")
    lines.append(f"- 备案号变更：**{len(diff['filing_number_changed'])}**")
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
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summary-out", type=Path, default=None)
    parser.add_argument("--open-pr", action="store_true")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "pppfff/cn-hospital-aliases"))
    args = parser.parse_args()

    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    diff = apply_cfdi_snapshot(snapshot_csv=args.snapshot, data_dir=args.data_dir, dry_run=args.dry_run)
    md = format_markdown(diff, date_str)
    print(md)
    if args.summary_out:
        args.summary_out.write_text(md, encoding="utf-8")

    has_substantive = bool(
        diff["added"] or diff["renamed"] or diff["status_changed"] or diff["filing_number_changed"]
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
