#!/usr/bin/env python3
"""Self-contained WorkBuddy skill entrypoint for cn-hospital-aliases.

Runs completely offline using the bundled `data/cnh-data.json.gz` and zero-dependency
`cn_hospital_aliases` library. Pass `--online` (with CNH_API_URL or `--api-url`)
to query the Lighthouse REST API first, automatically falling back to offline data.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent

# Prefer bundled copy inside skill; fall back to repo src/ during development
if (SCRIPTS_DIR / "cn_hospital_aliases").is_dir():
    sys.path.insert(0, str(SCRIPTS_DIR))
else:
    repo_src = SKILL_ROOT.parent.parent.parent / "src"
    if repo_src.is_dir():
        sys.path.insert(0, str(repo_src))

from cn_hospital_aliases import Registry, resolve_file  # noqa: E402


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def _load_offline_registry(data_override: Path | None) -> Registry:
    if data_override is not None:
        return Registry.from_file(data_override)
    bundled = SKILL_ROOT / "data" / "cnh-data.json.gz"
    if bundled.exists():
        return Registry.from_file(bundled)
    return Registry.load_default()


def _fetch_online_json(url: str, timeout: float = 8.0) -> dict:
    req = Request(url, headers={"Accept": "application/json", "User-Agent": "cn-hospital-aliases-skill"})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _cmd_resolve(args: argparse.Namespace) -> int:
    payload: dict | None = None
    source_mode = "offline"

    if args.online:
        base_url = (args.api_url or os.environ.get("CNH_API_URL", "")).strip().rstrip("/")
        if base_url:
            params = {"q": args.name, "limit": str(args.limit)}
            if args.province:
                params["province"] = args.province
            if args.city:
                params["city"] = args.city
            try:
                payload = _fetch_online_json(f"{base_url}/v1/resolve?{urlencode(params)}")
                source_mode = "online"
            except Exception as exc:
                print(f"[cnh] 联网查询失败（{exc}），已自动回退至离线数据。", file=sys.stderr)
        else:
            print("[cnh] 未配置 CNH_API_URL / --api-url，使用内置离线数据。", file=sys.stderr)

    if payload is None:
        reg = _load_offline_registry(args.data)
        payload = reg.resolve(
            args.name,
            province=args.province,
            city=args.city,
            limit=args.limit,
        ).to_dict()

    if args.json:
        payload["source_mode"] = source_mode
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"查询: {payload['query']} | 状态: {payload['status']} | 版本: {payload['data_version']} ({source_mode})")
    print(f"CFDI 快照 {payload.get('cfdi_snapshot_date') or '未提供'}")
    if payload["status"] == "matched" and payload.get("institution"):
        inst = payload["institution"]
        ma = payload["matched_alias"]
        print(f"  标准名称: {inst['name']}")
        print(f"  机构 ID : {inst['id']}")
        print(f"  备案号  : {inst['filing_number']} ({inst['filing_status']})")
        print(f"  地区    : {inst['province']} {inst['city']}".rstrip())
        campus_txt = f" | 院区: {ma['campus']}" if ma.get("campus") else ""
        print(f"  命中名称: {ma['name']} [{ma['kind']} / 等级 {ma['grade']}]{campus_txt}")
    elif payload.get("candidates"):
        if payload["status"] == "ambiguous":
            label = "歧义候选（请补充省市）"
        elif payload.get("match_reason") == "location_conflict":
            label = "地区冲突（请核对省市，未填标准 ID）"
        elif payload.get("match_reason") == "location_unknown":
            label = "地区无法核实（请补充省市全称，未填标准 ID）"
        else:
            label = "模糊候选（仅供参考，未填标准 ID）"
        print(f"  {label}:")
        for c in payload["candidates"]:
            inst = c["institution"]
            print(f"    - {inst['id']} {inst['name']} ({inst['province']} {inst['city']}) 相似度={c['score']:.2f}")
    else:
        print("  未找到匹配机构。")
    return 0


def _cmd_batch(args: argparse.Namespace) -> int:
    reg = _load_offline_registry(args.data)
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
            f"总计 {summary['total']} 行 | matched={summary['matched']} "
            f"({summary['matched_rate'] * 100:.1f}%) | ambiguous={summary['ambiguous']} | "
            f"suggested={summary['suggested']} | unmatched={summary['unmatched']} | "
            f"版本={summary['data_version']} | CFDI 快照={summary['cfdi_snapshot_date'] or '未提供'}"
        )
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    payload: dict | None = None
    if args.online:
        base_url = (args.api_url or os.environ.get("CNH_API_URL", "")).strip().rstrip("/")
        if base_url:
            try:
                payload = _fetch_online_json(f"{base_url}/v1/institutions/{quote(args.id)}")
            except Exception as exc:
                print(f"[cnh] 联网查询失败（{exc}），已回退至离线数据。", file=sys.stderr)

    if payload is None:
        reg = _load_offline_registry(args.data)
        inst = reg.get(args.id)
        if inst is None:
            print(f"未找到机构: {args.id}", file=sys.stderr)
            return 1
        payload = inst.detail_dict()
        payload["data_version"] = reg.version

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['id']}  {payload['name']} ({payload['province']} {payload['city']})")
        print(f"备案号: {payload['filing_number']} ({payload['filing_status']})")
        for al in payload.get("aliases", []):
            print(f"  - {al['name']} ({al['kind']}, 等级 {al['grade']})")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    reg = _load_offline_registry(args.data)
    info = reg.info()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        st = info["stats"]
        g = st["grades"]
        print(f"cn-hospital-aliases v{info['version']} (CFDI 快照 {info['cfdi_snapshot_date']})")
        print(f"机构: {st['institutions']} | 已审核别名: {st['approved_aliases']} (A={g['A']}, B={g['B']}, C={g['C']})")
    return 0


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="cnh.py", description="WorkBuddy 中国医院别名归一脚本")
    parser.add_argument("--data", type=Path, default=None, help="自定义离线数据包路径")
    parser.add_argument("--api-url", default=None, help="线上 API 地址（也可设置环境变量 CNH_API_URL）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("resolve", help="单条查询")
    p1.add_argument("name")
    p1.add_argument("--province", "-p", default=None)
    p1.add_argument("--city", "-c", default=None)
    p1.add_argument("--limit", type=int, default=5)
    p1.add_argument("--online", action="store_true", help="优先调用线上 API，失败回退离线数据")
    p1.add_argument("--json", action="store_true")
    p1.set_defaults(func=_cmd_resolve)

    p2 = sub.add_parser("batch", help="本地离线批量处理 Excel/CSV")
    p2.add_argument("input", type=Path)
    p2.add_argument("output", type=Path)
    p2.add_argument("--sheet", help="工作表原名（多表 Excel 必填）")
    p2.add_argument("--column", default=None)
    p2.add_argument("--province-column", default=None)
    p2.add_argument("--city-column", default=None)
    p2.add_argument("--json", action="store_true")
    p2.set_defaults(func=_cmd_batch)

    p3 = sub.add_parser("show", help="机构详情")
    p3.add_argument("id")
    p3.add_argument("--online", action="store_true")
    p3.add_argument("--json", action="store_true")
    p3.set_defaults(func=_cmd_show)

    p4 = sub.add_parser("info", help="查看数据版本和统计")
    p4.add_argument("--json", action="store_true")
    p4.set_defaults(func=_cmd_info)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
