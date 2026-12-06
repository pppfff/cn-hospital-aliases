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
_KIND_TOKEN_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ALIAS_FORM_IDS = ("institution", "alias", "kind", "campus", "grade", "evidence", "note")
_ALIAS_FORM_PATH = ROOT / ".github" / "ISSUE_TEMPLATE" / "alias.yml"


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


def load_alias_form(path: Path | None = None) -> dict[str, dict]:
    """Read alias issue-form field ids, exact headings, and dropdown options.

    Headings come from `.github/ISSUE_TEMPLATE/alias.yml`, which is also what the
    web feedback payload copies. Callers must match those headings exactly.
    """
    form_path = path or _ALIAS_FORM_PATH
    doc = yaml.safe_load(form_path.read_text(encoding="utf-8")) or {}
    fields: dict[str, dict] = {}
    for item in doc.get("body", []):
        field_id = item.get("id")
        if not field_id:
            continue
        attrs = item.get("attributes") or {}
        fields[field_id] = {
            "label": attrs["label"],
            "options": list(attrs.get("options") or []),
        }
    missing = [field_id for field_id in _ALIAS_FORM_IDS if field_id not in fields]
    if missing:
        raise ValueError(f"{form_path} is missing field ids: {', '.join(missing)}")
    return fields


def _field(fields: dict[str, str], form: dict[str, dict], field_id: str) -> str:
    return fields.get(form[field_id]["label"], "").strip()


def _split_option(option: str) -> tuple[str, str]:
    head, sep, tail = option.partition("（")
    close = "）"
    if not sep:
        head, sep, tail = option.partition("(")
        close = ")"
    inner = tail[:-1].strip() if sep and tail.endswith(close) else ""
    return head.strip(), inner


def kind_lookup(options: list[str]) -> dict[str, str]:
    """Map an exact dropdown option, kind token, or parenthetical label to its kind token."""
    lookup: dict[str, str] = {}
    for option in options:
        token, inner = _split_option(option)
        if not _KIND_TOKEN_RE.fullmatch(token):
            raise ValueError(
                f"Alias kind option {option!r} must start with a kind token such as 'english_variant'"
            )
        phrases = {option.strip(), token}
        if inner:
            phrases.add(inner)
        for phrase in phrases:
            prev = lookup.get(phrase)
            if prev is not None and prev != token:
                raise ValueError(f"Alias kind label {phrase!r} maps to both {prev!r} and {token!r}")
            lookup[phrase] = token
    return lookup


def grade_lookup(options: list[str]) -> dict[str, str]:
    """Map an exact grade option, or a bare A/B/C, to its grade letter."""
    lookup: dict[str, str] = {}
    for option in options:
        letter = option.strip()[:1].upper()
        if letter not in {"A", "B", "C"}:
            raise ValueError(f"Grade option {option!r} must start with A, B, or C")
        lookup[option.strip()] = letter
        lookup[letter] = letter
    return lookup


def parse_kind(kind_raw: str, options: list[str]) -> str:
    kind = kind_lookup(options).get(kind_raw.strip())
    if kind is None:
        raise ValueError(f"Unrecognized alias kind: {kind_raw!r}")
    return kind


def parse_grade(grade_raw: str, options: list[str]) -> str:
    text = grade_raw.strip()
    if not text:
        return "C"
    grade = grade_lookup(options).get(text)
    if grade is None:
        raise ValueError(f"Unrecognized alias grade: {text!r}")
    return grade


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
    form = load_alias_form()
    fields = parse_issue_body(body)
    inst_ref = _field(fields, form, "institution")
    alias_name = _field(fields, form, "alias")
    kind_raw = _field(fields, form, "kind")
    grade_raw = _field(fields, form, "grade")
    campus = _field(fields, form, "campus")
    evidence_raw = _field(fields, form, "evidence")
    note = _field(fields, form, "note")

    if not inst_ref or not alias_name:
        raise ValueError("Issue body must specify both institution and alias name")

    kind = parse_kind(kind_raw, form["kind"]["options"])
    grade = parse_grade(grade_raw, form["grade"]["options"])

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
