"""Tests for the FastAPI web service (HTML pages, REST API, auth, batch upload, feedback)."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "service"))

from app.main import create_app  # noqa: E402

from cn_hospital_aliases import Registry, __version__  # noqa: E402
from cn_hospital_aliases.xlsx import read_xlsx_bytes, write_xlsx_bytes  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    key_hash = hashlib.sha256(b"test-secret-key").hexdigest()
    monkeypatch.setenv("CNH_API_KEY_HASHES", key_hash)
    monkeypatch.delenv("CNH_FEEDBACK_GITHUB_TOKEN", raising=False)
    app = create_app()
    return TestClient(app)


def test_healthz_and_meta(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["institutions"] == len(Registry.load_default().institutions) >= 2039

    m = client.get("/v1/meta")
    assert m.status_code == 200
    assert m.json()["version"] == __version__


def test_api_resolve_suggest_and_institutions(client: TestClient) -> None:
    r = client.get("/v1/resolve", params={"q": "华西医院"})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "matched"
    assert d["institution"]["id"] == "CNH-51-0011"
    assert d["matched_alias"]["grade"] == "A"
    assert d["match_reason"] == "exact_alias"
    assert d["location_check"] == "not_provided"
    assert d["cfdi_snapshot_date"] == client.get("/v1/meta").json()["cfdi_snapshot_date"]

    s = client.get("/v1/suggest", params={"q": "协和"})
    assert s.status_code == 200
    assert len(s.json()["items"]) >= 1

    inst = client.get("/v1/institutions/CNH-11-0038")
    assert inst.status_code == 200
    assert inst.json()["name"] == "中国医学科学院北京协和医院"

    lst = client.get("/v1/institutions", params={"province": "北京", "limit": 5})
    assert lst.status_code == 200
    beijing = sum(i.province == "北京市" for i in Registry.load_default().institutions)
    assert lst.json()["total"] == beijing >= 97
    assert len(lst.json()["items"]) == 5

    missing = client.get("/v1/institutions/CNH-99-9999")
    assert missing.status_code == 404


def test_api_batch_requires_api_key(client: TestClient) -> None:
    payload = {"items": [{"query": "华西医院"}, {"query": "PUMCH"}, {"query": "火星不存在医院"}]}
    assert client.post("/v1/batch", json=payload).status_code == 401
    assert client.post("/v1/batch", json=payload, headers={"X-API-Key": "wrong"}).status_code == 403

    ok = client.post("/v1/batch", json=payload, headers={"X-API-Key": "test-secret-key"})
    assert ok.status_code == 200
    body = ok.json()
    assert body["total"] == 3
    assert body["summary"]["matched"] == 2
    assert body["summary"]["unmatched"] == 1
    assert body["results"][0]["match_reason"] == "exact_alias"
    assert body["results"][0]["location_check"] == "not_provided"
    assert body["results"][2]["match_reason"] == "no_match"


def test_web_pages_and_in_memory_batch_upload(client: TestClient) -> None:
    assert "中国医院名称与别名标准化查询" in client.get("/").text
    assert "四川大学华西医院" in client.get("/", params={"q": "华西医院"}).text
    assert "中国医学科学院北京协和医院" in client.get("/h/CNH-11-0038").text
    assert "数据口径" in client.get("/about").text

    xlsx_bytes = (FIXTURES / "sites.xlsx").read_bytes()
    # Preview mode
    prev = client.post(
        "/batch",
        data={"output_format": "xlsx", "mode": "preview"},
        files={"file": ("sites.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert prev.status_code == 200
    assert "本次处理统计" in prev.text
    assert "CNH-51-0011" in prev.text

    # Download mode
    dl = client.post(
        "/batch",
        data={"output_format": "xlsx", "mode": "download"},
        files={"file": ("sites.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert dl.status_code == 200
    assert "attachment;" in dl.headers["content-disposition"]
    parsed = read_xlsx_bytes(dl.content, sheet="归一化结果")
    assert len(parsed) == 7  # header + 6 rows


def test_batch_sheet_selection_and_preview(client: TestClient) -> None:
    assert 'name="sheet"' in client.get("/batch").text
    workbook = write_xlsx_bytes([
        ("说明", [["请勿处理这张表"]]),
        ("中心清单", [["机构列", "城市列"], ["华西医院", "上海市"]]),
    ])
    files = {"file": ("list.xlsx", workbook)}
    form = {"column": "机构列", "city_column": "城市列"}
    for data in (form, {**form, "sheet": "不存在"}):
        fail = client.post("/batch", files=files, data=data)
        assert fail.status_code == 400
        assert "--sheet" in fail.text
    form["sheet"] = "中心清单"
    preview = client.post("/batch", files=files, data={**form, "mode": "preview"})
    assert preview.status_code == 200
    assert 'value="中心清单"' in preview.text
    assert 'value="机构列"' in preview.text
    assert "请勿处理这张表" not in preview.text
    assert "location_conflict" in preview.text
    download = client.post("/batch", files=files, data=form)
    assert download.status_code == 200
    headers, record = read_xlsx_bytes(download.content, sheet="归一化结果")
    row = dict(zip(headers, record, strict=True))
    assert row["cnh_status"] == "suggested"
    assert row["cnh_id"] == ""
    assert row["cnh_location_check"] == "conflict"
    assert row["cnh_match_reason"] == "location_conflict"
    assert row["cnh_snapshot_date"] == client.get("/v1/meta").json()["cfdi_snapshot_date"]


def test_pending_and_location_messages() -> None:
    reg = Registry.from_dict({
        "cfdi_snapshot_date": "2026-09-05",
        "institutions": [{
            "id": "CNH-13-9999", "name": "模拟机构", "province": "河北省", "city": "",
            "filing_status": "missing_pending_review",
        }],
    })
    with TestClient(create_app(registry=reg)) as client:
        for page in (client.get("/", params={"q": "模拟机构"}), client.get("/h/CNH-13-9999")):
            assert page.status_code == 200
            assert "本期快照未见，待核实" in page.text
            assert "已备案 filed" not in page.text
            assert "已取消备案 cancelled" not in page.text
        for fields, check, message in (
            ({"city": "石家庄市"}, "unknown", "无法核实地区"),
            ({"province": "北京市"}, "conflict", "输入地区与机构记录冲突"),
        ):
            params = {"q": "模拟机构", **fields}
            data = client.get("/v1/resolve", params=params).json()
            assert data["status"] == "suggested"
            assert data["institution"] is None
            assert data["location_check"] == check
            assert data["match_reason"] == f"location_{check}"
            html = client.get("/", params=params).text
            assert message in html
            assert "提交为该机构别名" not in html
            assert "相似度" not in html


def test_feedback_manual_fallback_and_honeypot(client: TestClient) -> None:
    # Normal submission without GitHub token falls back cleanly to prefilled GitHub link
    r = client.post(
        "/feedback",
        data={
            "feedback_type": "alias",
            "institution": "CNH-43-0017",
            "alias": "湘雅二院",
            "kind": "short_name",
            "grade": "C",
            "website": "",
        },
    )
    assert r.status_code == 200
    assert "github.com/pppfff/cn-hospital-aliases/issues/new" in r.text

    # Honeypot filled silently drops spam without creating issue
    spam = client.post(
        "/feedback",
        data={
            "feedback_type": "alias",
            "institution": "CNH-43-0017",
            "alias": "spam",
            "website": "http://spam.example",
        },
    )
    assert spam.status_code == 200
    assert "已收到提交" in spam.text
