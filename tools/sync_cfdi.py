"""Polite CFDI public drug-trial institution listing collector.

Preserves v0.4 safety rules:
- >= 15s delay between 100-row pages
- Stops immediately on CAPTCHA, HTML challenge, or schema drift
- Deliberately discards contact names and phone numbers
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases import __version__  # noqa: E402
from cn_hospital_aliases.normalize import province_code  # noqa: E402

PUBLIC_URL = "https://beian.cfdi.org.cn/CTMDS/apps/pub/drugPublic1.jsp"
LIST_URL = "https://beian.cfdi.org.cn/CTMDS/pub/PUB010100.do"
FIELDS = ("companyId", "compName", "areaName", "address", "recordNo", "recordStatus")
STATUS_MAP = {"8": "filed", "9": "cancelled"}


def validate_snapshot(rows: list[dict]) -> None:
    """Validate both collected rows and offline CSV imports before publishing changes."""
    if not rows:
        raise ValueError("Empty CFDI snapshot")
    seen: set[str] = set()
    numbers: set[str] = set()
    for i, row in enumerate(rows, start=2):
        for field in ("cfdi_company_id", "name", "province", "filing_number", "filing_status", "source_url", "accessed_at"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"CFDI row {i}: missing {field}")
        cid = row["cfdi_company_id"]
        if cid != cid.strip() or cid in seen:
            raise ValueError(f"CFDI row {i}: invalid or duplicate cfdi_company_id {cid!r}")
        seen.add(cid)
        number = row["filing_number"]
        if number.strip() != number or number in numbers:
            raise ValueError(f"CFDI row {i}: invalid or duplicate filing_number {number!r}")
        numbers.add(number)
        if not province_code(row["province"]) or row["filing_status"] not in STATUS_MAP.values():
            raise ValueError(f"CFDI row {i}: unknown province or filing status")
        if not row["source_url"].startswith(("https://", "http://")):
            raise ValueError(f"CFDI row {i}: invalid source_url")
        if date.fromisoformat(row["accessed_at"]).isoformat() != row["accessed_at"]:
            raise ValueError(f"CFDI row {i}: expected accessed_at in YYYY-MM-DD format")


def fetch_pages(raw_dir: Path, *, delay: float = 15.0) -> list[dict]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    page_number = 1
    expected_total: int | None = None
    institutions: dict[str, dict] = {}
    hashes: dict[str, str] = {}

    while True:
        path = raw_dir / f"page-{page_number:05d}.json"
        params = {"method": "handle06", "curPage": page_number, "pageSize": 100}
        url = LIST_URL + "?" + urlencode(params)

        if path.exists():
            page = json.loads(path.read_text(encoding="utf-8"))
        else:
            req = Request(
                url,
                headers={"User-Agent": f"cn-hospital-aliases/{__version__} (public institution index)"},
            )
            with urlopen(req, timeout=40) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"CFDI access stopped: HTTP {resp.status}")
                raw = resp.read()
            try:
                payload = json.loads(raw)
            except (ValueError, UnicodeError) as exc:
                raise RuntimeError("CFDI returned non-JSON response (possible challenge/CAPTCHA); stopping.") from exc
            if not payload.get("success") or not isinstance(payload.get("data"), list):
                raise RuntimeError("CFDI schema changed or access denied; stopping.")

            page = {
                "totalRows": int(payload["totalRows"]),
                "curPage": int(payload["curPage"]),
                "page_size": 100,
                "source_url": url,
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                "response_sha256": hashlib.sha256(raw).hexdigest(),
                "data": [{k: row.get(k, "") for k in FIELDS} for row in payload["data"]],
            }
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(page, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(path)
            time.sleep(max(delay, 15.0))

        if page.get("curPage") != page_number:
            raise RuntimeError(f"Unexpected page {page.get('curPage')} != {page_number}")
        expected_total = expected_total or page["totalRows"]
        if page["totalRows"] != expected_total:
            raise RuntimeError("CFDI total changed mid-run; retry in a fresh snapshot directory.")

        if expected_total <= 0 or not page.get("data"):
            raise RuntimeError("Empty CFDI page or invalid total")
        accessed_at = page["retrieved_at"][:10]
        for row in page["data"]:
            if not all(key in row for key in FIELDS if key != "address"):
                raise RuntimeError(f"Incomplete CFDI record on page {page_number}")
            cid = row["companyId"]
            if not cid or cid in institutions:
                raise RuntimeError(f"Empty or duplicate companyId on page {page_number}")
            institutions[cid] = {
                "cfdi_company_id": cid,
                "name": row["compName"],
                "province": row["areaName"],
                "address": row.get("address", ""),
                "filing_number": row["recordNo"],
                "filing_status": STATUS_MAP.get(str(row["recordStatus"]), str(row["recordStatus"])),
                "source_url": page["source_url"],
                "accessed_at": accessed_at,
            }

        hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f"CFDI page {page_number}: {len(institutions)}/{expected_total}", flush=True)
        if len(institutions) == expected_total:
            break
        if len(institutions) > expected_total:
            raise RuntimeError("CFDI pagination did not reconcile to declared total.")
        page_number += 1

    validate_snapshot(list(institutions.values()))
    manifest = {
        "complete": True,
        "source": "CFDI public drug-trial institution filings",
        "source_url": PUBLIC_URL,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "total_institutions": len(institutions),
        "page_count": page_number,
        "file_sha256": hashes,
    }
    (raw_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return sorted(
        institutions.values(),
        key=lambda r: (province_code(r["province"]), r["filing_number"], r["cfdi_company_id"]),
    )


def write_latest_csv(rows: list[dict], out_csv: Path) -> None:
    validate_snapshot(rows)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_csv.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "cfdi_company_id",
                "name",
                "province",
                "address",
                "filing_number",
                "filing_status",
                "source_url",
                "accessed_at",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(out_csv)


def main() -> int:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=ROOT / "data/sources/cfdi/raw" / today,
    )
    parser.add_argument(
        "--out-csv",
        type=Path,
        default=ROOT / "data/sources/cfdi/latest.csv",
    )
    parser.add_argument("--delay", type=float, default=15.0)
    args = parser.parse_args()

    rows = fetch_pages(args.raw_dir, delay=args.delay)
    write_latest_csv(rows, args.out_csv)
    print(f"Wrote {len(rows)} institutions to {args.out_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
