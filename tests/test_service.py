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

from cn_hospital_aliases.xlsx import read_xlsx_bytes  # noqa: E402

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
    assert body["institutions"] == 2039

    m = client.get("/v1/meta")
    assert m.status_code == 200
    assert m.json()["version"] == "1.0.0"


def test_api_resolve_suggest_and_institutions(client: TestClient) -> None:
    r = client.get("/v1/resolve", params={"q": "华西医院"})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "matched"
    assert d["institution"]["id"] == "CNH-51-0011"
    assert d["matched_alias"]["grade"] == "A"

    s = client.get("/v1/suggest", params={"q": "协和"})
    assert s.status_code == 200
    assert len(s.json()["items"]) >= 1

    inst = client.get("/v1/institutions/CNH-11-0038")
    assert inst.status_code == 200
    assert inst.json()["name"] == "中国医学科学院北京协和医院"

    lst = client.get("/v1/institutions", params={"province": "北京", "limit": 5})
    assert lst.status_code == 200
    assert lst.json()["total"] == 97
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
    parsed = read_xlsx_bytes(dl.content)
    assert len(parsed) == 7  # header + 6 rows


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
