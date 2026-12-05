"""Tests for packaging and running the self-contained WorkBuddy skill offline."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools.package_skill import package_skill  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_skill_zip_runs_standalone_offline(tmp_path: Path) -> None:
    zip_path = package_skill(
        version="1.0.0",
        out_dir=tmp_path / "dist",
        data_bundle=ROOT / "src/cn_hospital_aliases/data/cnh-data.json.gz",
    )
    assert zip_path.exists()
    assert zip_path.stat().st_size < 1_000_000  # well under 1 MB

    extract_dir = tmp_path / "workbuddy_skills"
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(extract_dir)

    skill_dir = extract_dir / "cn-hospital-aliases"
    assert (skill_dir / "SKILL.md").exists()
    script = skill_dir / "scripts" / "cnh.py"
    assert script.exists()

    # Run with -I (isolated mode) so it cannot import anything from site-packages or repo
    r_resolve = subprocess.run(
        [sys.executable, "-I", str(script), "resolve", "华西医院", "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(r_resolve.stdout)
    assert res["status"] == "matched"
    assert res["institution"]["id"] == "CNH-51-0011"
    assert res["source_mode"] == "offline"

    # Run offline batch on XLSX
    out_xlsx = tmp_path / "out.xlsx"
    r_batch = subprocess.run(
        [sys.executable, "-I", str(script), "batch", str(FIXTURES / "sites.xlsx"), str(out_xlsx), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(r_batch.stdout)
    assert out_xlsx.exists()
    assert summary["matched"] == 4
