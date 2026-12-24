"""Command-line interface (`cnh` / `cn-hospital-alias`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .batch import resolve_file
from .registry import Registry


def _load_registry(data_path: Path | None) -> Registry:
    if data_path is not None:
        return Registry.from_file(data_path)
    return Registry.load_default()


def _cmd_resolve(args: argparse.Namespace) -> int:
    reg = _load_registry(args.data)
    res = reg.resolve(
        args.name,
        province=args.province,
        city=args.city,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
        return 0

    print(f"查询: {res.query}  |  状态: {res.status}  |  数据版本: {res.data_version}")
    print(f"CFDI 快照 {res.cfdi_snapshot_date or '未提供'}")
    if res.status == "matched" and res.institution and res.matched_alias:
        inst = res.institution
        ma = res.matched_alias
        print(f"  标准名称: {inst.name}")
        print(f"  机构 ID : {inst.id}")
        print(f"  备案号  : {inst.filing_number} ({inst.filing_status})")
        print(f"  地区    : {inst.province} {inst.city}".rstrip())
        campus_txt = f"  院区: {ma.campus}" if ma.campus else ""
        print(f"  命中名称: {ma.name} [{ma.kind} / 等级 {ma.grade}]{campus_txt}")
    elif res.candidates:
        if res.status == "ambiguous":
            label = "歧义候选（请补充省市）"
        elif res.match_reason == "location_conflict":
            label = "地区冲突（请核对省市，未填标准 ID）"
        elif res.match_reason == "location_unknown":
            label = "地区无法核实（请补充省市全称，未填标准 ID）"
        else:
            label = "模糊候选（仅供参考，未填标准 ID）"
        print(f"  {label}:")
        for c in res.candidates:
            inst = c.institution
            print(
                f"    - {inst.id}  {inst.name}  ({inst.province} {inst.city})  "
                f"命中: {c.matched_alias.name}  相似度: {c.score:.2f}"
            )
    else:
        print("  未找到匹配机构。")
    return 0


def _cmd_batch(args: argparse.Namespace) -> int:
    reg = _load_registry(args.data)
    summary = resolve_file(
        reg,
        args.input,
        args.output,
        sheet=args.sheet,
        column=args.column,
        province_column=args.province_column,
        city_column=args.city_column,
    )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"已输出: {args.output}")
        print(
            f"总计 {summary['total']} 行 | "
            f"matched={summary['matched']} ({summary['matched_rate'] * 100:.1f}%) | "
            f"ambiguous={summary['ambiguous']} | "
            f"suggested={summary['suggested']} | "
            f"unmatched={summary['unmatched']} | "
            f"数据版本={summary['data_version']} | CFDI 快照={summary['cfdi_snapshot_date'] or '未提供'}"
        )
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    reg = _load_registry(args.data)
    inst = reg.get(args.id)
    if inst is None:
        print(f"未找到机构: {args.id}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(inst.detail_dict(), ensure_ascii=False, indent=2))
        return 0
    print(f"{inst.id}  {inst.name}")
    print(f"地区: {inst.province} {inst.city}".rstrip())
    print(f"状态: {inst.status}  |  备案号: {inst.filing_number} ({inst.filing_status})")
    if inst.english_name:
        print(f"英文: {inst.english_name}")
    if inst.aliases:
        print(f"已确认别名 ({len(inst.aliases)}):")
        for al in inst.aliases:
            extra = f" [院区:{al.campus}]" if al.campus else ""
            print(f"  - {al.name}  ({al.kind}, 等级 {al.grade}){extra}")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    reg = _load_registry(args.data)
    info = reg.info()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    st = info["stats"]
    grades = st.get("grades", {})
    print(f"cn-hospital-aliases v{info['version']}")
    print(f"CFDI 快照日期: {info['cfdi_snapshot_date']}")
    print(f"备案机构数  : {st['institutions']}")
    print(
        f"已确认别名数: {st['approved_aliases']} "
        f"(A={grades.get('A', 0)}, B={grades.get('B', 0)}, C={grades.get('C', 0)})"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cnh",
        description="中国医院与临床试验研究中心名称标准化工具",
    )
    parser.add_argument("--data", type=Path, default=None, help="自定义 cnh-data.json(.gz) 路径")
    sub = parser.add_subparsers(dest="command", required=True)

    p_res = sub.add_parser("resolve", help="单条医院名称归一")
    p_res.add_argument("name", help="待查询的医院名称/简称/英文名/院区名")
    p_res.add_argument("--province", "-p", default=None, help="省份（用于消歧）")
    p_res.add_argument("--city", "-c", default=None, help="城市（用于消歧）")
    p_res.add_argument("--limit", type=int, default=5, help="模糊候选最大条数")
    p_res.add_argument("--json", action="store_true", help="输出 JSON")
    p_res.set_defaults(func=_cmd_resolve)

    p_batch = sub.add_parser("batch", help="批量处理 Excel/CSV 中心列表")
    p_batch.add_argument("input", type=Path, help="输入文件 (.xlsx/.csv)")
    p_batch.add_argument("output", type=Path, help="输出文件 (.xlsx/.csv)")
    p_batch.add_argument("--sheet", help="工作表原名（多表 Excel 必填）")
    p_batch.add_argument("--column", default=None, help="医院名称列名")
    p_batch.add_argument("--province-column", default=None, help="省份列名")
    p_batch.add_argument("--city-column", default=None, help="城市列名")
    p_batch.add_argument("--json", action="store_true", help="以 JSON 输出统计摘要")
    p_batch.set_defaults(func=_cmd_batch)

    p_show = sub.add_parser("show", help="查看机构详情")
    p_show.add_argument("id", help="机构 ID（如 CNH-11-0038）")
    p_show.add_argument("--json", action="store_true", help="输出 JSON")
    p_show.set_defaults(func=_cmd_show)

    p_info = sub.add_parser("info", help="查看数据集版本和统计")
    p_info.add_argument("--json", action="store_true", help="输出 JSON")
    p_info.set_defaults(func=_cmd_info)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
