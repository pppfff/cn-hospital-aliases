"""Package the self-contained WorkBuddy skill zip with bundled core library and offline data.

Usage:
    python tools/package_skill.py --version 1.0.0 --out-dir dist/release
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cn_hospital_aliases import __version__  # noqa: E402


def package_skill(*, version: str, out_dir: Path, data_bundle: Path) -> Path:
    if not data_bundle.exists():
        raise FileNotFoundError(f"Built data bundle missing: {data_bundle}. Run tools/build.py first.")

    skill_src = ROOT / "skills/workbuddy/cn-hospital-aliases"
    lib_src = ROOT / "src/cn_hospital_aliases"
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"cnh-workbuddy-skill-{version}.zip"

    prefix = "cn-hospital-aliases"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Skill source files (SKILL.md, scripts/cnh.py, references/*)
        for path in sorted(skill_src.rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            rel = path.relative_to(skill_src)
            zf.write(path, f"{prefix}/{rel.as_posix()}")

        # 2. Zero-dependency core library copy under scripts/cn_hospital_aliases/
        for path in sorted(lib_src.glob("*.py")):
            zf.write(path, f"{prefix}/scripts/cn_hospital_aliases/{path.name}")

        # 3. Offline data bundle under data/cnh-data.json.gz
        zf.write(data_bundle, f"{prefix}/data/cnh-data.json.gz")

    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=__version__)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist/release")
    parser.add_argument(
        "--data-bundle",
        type=Path,
        default=ROOT / "src/cn_hospital_aliases/data/cnh-data.json.gz",
    )
    args = parser.parse_args()

    out = package_skill(version=args.version, out_dir=args.out_dir, data_bundle=args.data_bundle)
    print(f"Packaged WorkBuddy skill: {out} ({out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
