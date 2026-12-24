"""Generate Markdown changelog summary by diffing two built cnh-data.json(.gz) bundles.

Usage:
    python tools/release_notes.py --new dist/release/cnh-data-1.0.1.json.gz --old prev.json.gz
    python tools/release_notes.py --new src/cn_hospital_aliases/data/cnh-data.json.gz
"""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from pathlib import Path


def _load_bundle(path: Path) -> dict:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(path.read_text(encoding="utf-8"))


def diff_bundles(old: dict | None, new: dict) -> str:
    new_insts = {i["id"]: i for i in new["institutions"]}
    st = new["stats"]
    grades = st["grades"]
    lines = [
        f"## 数据变更摘要 (`v{new['version']}`)",
        "",
        f"- 备案机构总数：**{st['institutions']}**（CFDI 快照：`{new.get('cfdi_snapshot_date', '')}`）",
        f"- 已确认别名总数：**{st['approved_aliases']}**（A={grades.get('A', 0)} / B={grades.get('B', 0)} / C={grades.get('C', 0)}）",
    ]
    if old is None:
        lines.append("- 首次发布（无上一版本对照）。")
        return "\n".join(lines) + "\n"

    old_date = old.get("cfdi_snapshot_date") or "未记录"
    new_date = new.get("cfdi_snapshot_date") or "未记录"
    if old_date != new_date:
        lines.append(f"- CFDI 快照日期变更 `{old_date}` → `{new_date}`")

    old_insts = {i["id"]: i for i in old["institutions"]}
    added_insts = [new_insts[k] for k in sorted(new_insts.keys() - old_insts.keys())]
    removed_insts = [old_insts[k] for k in sorted(old_insts.keys() - new_insts.keys())]

    renamed = []
    status_changed = []
    city_changed = []
    grade_changed = []
    added_aliases: list[tuple[str, str, dict]] = []
    removed_aliases: list[tuple[str, str, dict]] = []

    for inst_id in sorted(new_insts.keys() & old_insts.keys()):
        o, n = old_insts[inst_id], new_insts[inst_id]
        if o["name"] != n["name"]:
            renamed.append((inst_id, o["name"], n["name"]))
        old_city, new_city = o.get("city") or "", n.get("city") or ""
        if old_city != new_city:
            city_changed.append((inst_id, n["name"], old_city, new_city))
        if o["status"] != n["status"] or o["filing_status"] != n["filing_status"]:
            status_changed.append((inst_id, n["name"], o["filing_status"], n["filing_status"]))
        o_al = {a["name"]: a for a in o.get("aliases", [])}
        n_al = {a["name"]: a for a in n.get("aliases", [])}
        for k in sorted(o_al.keys() & n_al.keys()):
            old_grade = o_al[k].get("grade") or "未记录"
            new_grade = n_al[k].get("grade") or "未记录"
            if old_grade != new_grade:
                grade_changed.append((inst_id, n["name"], k, old_grade, new_grade))
        for k in sorted(n_al.keys() - o_al.keys()):
            added_aliases.append((inst_id, n["name"], n_al[k]))
        for k in sorted(o_al.keys() - n_al.keys()):
            removed_aliases.append((inst_id, n["name"], o_al[k]))

    for inst in added_insts:
        for a in inst.get("aliases", []):
            added_aliases.append((inst["id"], inst["name"], a))

    added_grades = Counter(a["grade"] for _, _, a in added_aliases)
    lines.extend([
        f"- 较 `v{old['version']}` 变化："
        f"新增机构 **+{len(added_insts)}**，"
        f"更名 **{len(renamed)}**，"
        f"状态变更 **{len(status_changed)}**，"
        f"城市变更 **{len(city_changed)}**，"
        f"别名证据等级变更 **{len(grade_changed)}**，"
        f"新增别名 **+{len(added_aliases)}**（A={added_grades['A']}/B={added_grades['B']}/C={added_grades['C']}），"
        f"移除别名 **-{len(removed_aliases)}**",
        "",
    ])

    if added_insts:
        lines.append("### 新增机构")
        for i in added_insts[:30]:
            lines.append(f"- `{i['id']}` {i['name']} ({i['province']})")
        if len(added_insts) > 30:
            lines.append(f"- ... 共 {len(added_insts)} 家")
        lines.append("")
    if renamed:
        lines.append("### 机构更名")
        for iid, old_n, new_n in renamed[:30]:
            lines.append(f"- `{iid}` {old_n} → **{new_n}**")
        lines.append("")
    if status_changed:
        lines.append("### 备案状态变更")
        for iid, name, old_s, new_s in status_changed[:30]:
            lines.append(f"- `{iid}` {name}: `{old_s}` → `{new_s}`")
        lines.append("")
    if city_changed:
        lines.append("### 机构城市变更")
        for iid, name, before, after in city_changed[:30]:
            lines.append(f"- `{iid}` {name}（{before or '未填写'} → {after or '未填写'}）")
        if len(city_changed) > 30:
            lines.append(f"- 仅展示前 30 家，共 {len(city_changed)} 家。")
        lines.append("")
    if grade_changed:
        lines.append("### 别名证据等级变更")
        for iid, name, alias, before, after in grade_changed[:40]:
            lines.append(f"- `{iid}` {name}「{alias}」（{before} → {after}）")
        if len(grade_changed) > 40:
            lines.append(f"- 仅展示前 40 条，共 {len(grade_changed)} 条。")
        lines.append("")
    if added_aliases:
        lines.append("### 新增别名")
        for iid, name, a in added_aliases[:40]:
            lines.append(f"- `{iid}` {name} ← **{a['name']}** (`{a['kind']}`, 等级 {a['grade']})")
        if len(added_aliases) > 40:
            lines.append(f"- ... 共 {len(added_aliases)} 条")
        lines.append("")
    if removed_aliases:
        lines.append("### 移除别名")
        for iid, name, a in removed_aliases[:30]:
            lines.append(f"- `{iid}` {name} ✕ ~~{a['name']}~~ (`{a['kind']}`)")
        lines.append("")
    if removed_insts:
        lines.append("### 移除机构")
        for i in removed_insts[:20]:
            lines.append(f"- `{i['id']}` {i['name']}")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new", type=Path, required=True)
    parser.add_argument("--old", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    new_bundle = _load_bundle(args.new)
    old_bundle = _load_bundle(args.old) if (args.old and args.old.exists()) else None
    md = diff_bundles(old_bundle, new_bundle)
    if args.out:
        args.out.write_text(md, encoding="utf-8")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
