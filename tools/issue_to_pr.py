"""Convert an approved GitHub Issue (from Issue Form or Web feedback) into a YAML edit.

Used by `.github/workflows/issue-to-pr.yml` when a maintainer adds the `approved` label.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from cn_hospital_aliases.normalize import normalize  # noqa: E402
from tools.migrate_v04 import dump_yaml  # noqa: E402

_SECTION_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
_ID_RE = re.compile(r"CNH-\d{2}-\d{4}")
_URL_RE = re.compile(r"https?://\S+")

_KIND_MAP = {
    "short_name": "short_name",
    "简称": "short_name",
    "official_variant": "official_variant",
    "官方变体": "official_variant",
    "parallel_name": "parallel_name",
    "并列名称": "parallel_name",
    "historical": "historical",
    "曾用名": "historical",
    "campus": "campus",
    "院区": "campus",
    "english": "english",
    "官方英文名": "english",
    "english_variant": "english_variant",
    "英文变体": "english_variant",
}


def parse_issue_body(body: str) -> dict[str, str]:
    """Parse GitHub Issue Form markdown (`### Label\\n\\nValue`) into a dict."""
    matches = list(_SECTION_RE.finditer(body))
    fields: dict[str, str] = {}
    for i, m in enumerate(matches):
        key = m.group(1).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        val = body[start:end].strip()
        if val in {"_No response_", "None", ""}:
            val = ""
        fields[key] = val
    return fields


def _pick(fields: dict[str, str], *prefixes: str) -> str:
    for k, v in fields.items():
        kl = k.lower()
        for p in prefixes:
            if p.lower() in kl:
                return v
    return ""


def _find_institution_yaml(data_dir: Path, ref: str) -> Path:
    m = _ID_RE.search(ref)
    if m:
        inst_id = m.group(0)
        pcode = inst_id.split("-")[1]
        p = data_dir / "institutions" / pcode / f"{inst_id}.yaml"
        if p.exists():
            return p
        raise ValueError(f"Institution ID {inst_id} not found at {p}")

    target_norm = normalize(ref)
    matches = []
    for p in sorted((data_dir / "institutions").glob("*/*.yaml")):
        rec = yaml.safe_load(p.read_text(encoding="utf-8"))
        if normalize(rec["name"]) == target_norm:
            matches.append(p)
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f"Could not uniquely locate institution for {ref!r} (matches={len(matches)})")


def apply_alias_issue(
    *,
    body: str,
    data_dir: Path,
    reviewer: str,
    issue_number: int | None = None,
) -> tuple[Path, dict]:
    fields = parse_issue_body(body)
    inst_ref = _pick(fields, "机构", "institution")
    alias_name = _pick(fields, "别名", "alias").strip()
    kind_raw = _pick(fields, "类型", "kind").strip()
    grade_raw = _pick(fields, "等级", "grade").strip()
    campus = _pick(fields, "院区", "campus").strip()
    evidence_raw = _pick(fields, "证据", "evidence", "来源").strip()
    note = _pick(fields, "说明", "备注", "note").strip()

    if not inst_ref or not alias_name:
        raise ValueError("Issue body must specify both institution and alias name")

    # Map kind
    kind = ""
    for token, mapped in _KIND_MAP.items():
        if token in kind_raw:
            kind = mapped
            break
    if not kind:
        kind = "short_name"

    # Extract grade A/B/C
    grade = "C"
    for g in ("A", "B", "C"):
        if grade_raw.upper().startswith(g) or f"({g})" in grade_raw.upper() or f" {g}" in grade_raw.upper():
            grade = g
            break

    yaml_path = _find_institution_yaml(data_dir, inst_ref)
    rec = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    aliases = rec.setdefault("aliases", [])
    al_norm = normalize(alias_name)
    if al_norm == normalize(rec["name"]):
        raise ValueError(f"Alias {alias_name!r} equals canonical name")

    entry: dict = {"name": alias_name, "kind": kind, "grade": grade}
    if kind == "campus":
        entry["campus"] = campus or alias_name
    urls = _URL_RE.findall(evidence_raw)
    if grade in {"A", "B"}:
        if not urls:
            raise ValueError(f"Grade {grade} alias requires at least one http(s) evidence URL")
        entry["evidence"] = [{"url": u.rstrip(".,;)"), "accessed": today} for u in urls]
    else:
        entry["reviewed_by"] = reviewer
        entry["reviewed_at"] = today
        if urls:
            entry["evidence"] = [{"url": u.rstrip(".,;)"), "accessed": today} for u in urls]

    extra_note = f"From issue #{issue_number}" if issue_number else ""
    if note and extra_note:
        entry["note"] = f"{note} ({extra_note})"
    elif note or extra_note:
        entry["note"] = note or extra_note

    # Upgrade matching proposed alias or append new
    replaced = False
    for i, existing in enumerate(aliases):
        if normalize(existing["name"]) == al_norm:
            if existing.get("status", "approved") == "approved":
                raise ValueError(f"Alias {alias_name!r} is already approved in {rec['id']}")
            aliases[i] = entry
            replaced = True
            break
    if not replaced:
        aliases.append(entry)

    if kind == "english" and not rec.get("english_name"):
        rec["english_name"] = alias_name

    yaml_path.write_text(dump_yaml(rec), encoding="utf-8")
    return yaml_path, entry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-file", type=Path, required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--issue-number", type=int, default=None)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()

    body = args.body_file.read_text(encoding="utf-8")
    yaml_path, entry = apply_alias_issue(
        body=body,
        data_dir=args.data_dir,
        reviewer=args.reviewer,
        issue_number=args.issue_number,
    )
    print(f"Updated {yaml_path} with alias {entry['name']!r} (kind={entry['kind']}, grade={entry['grade']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
