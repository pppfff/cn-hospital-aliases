"""Web feedback form -> GitHub Issue creator (with honeypot anti-spam)."""

from __future__ import annotations

import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen

KIND_LABELS = {
    "short_name": "short_name（简称/俗称）",
    "campus": "campus（院区名称）",
    "historical": "historical（曾用名）",
    "official_variant": "official_variant（官方变体）",
    "parallel_name": "parallel_name（并列挂牌名称）",
    "english": "english（官方英文名）",
    "english_variant": "english_variant（常见英文变体）",
}

GRADE_LABELS = {
    "A": "A（官方来源：医院官网/备案/卫健委）",
    "B": "B（公开可查证：公众号/媒体/论文/CTG）",
    "C": "C（行业通用口语：需维护者确认）",
}


def build_issue_payload(
    *,
    feedback_type: str,
    institution: str,
    alias: str = "",
    kind: str = "short_name",
    campus: str = "",
    grade: str = "C",
    evidence: str = "",
    note: str = "",
) -> tuple[str, str, list[str]]:
    if feedback_type == "alias":
        title = f"[别名] {institution} ← {alias}"
        body = (
            f"### 所属机构（ID 或完整备案名称）\n\n{institution}\n\n"
            f"### 建议别名\n\n{alias}\n\n"
            f"### 别名类型\n\n{KIND_LABELS.get(kind, kind)}\n\n"
            f"### 院区标签（仅类型为 campus 时填写）\n\n{campus or '_No response_'}\n\n"
            f"### 建议证据等级\n\n{GRADE_LABELS.get(grade, grade)}\n\n"
            f"### 证据链接（A/B 级必填）\n\n{evidence or '_No response_'}\n\n"
            f"### 补充说明\n\n{note or '_No response_'}\n"
        )
        labels = ["from-web", "alias-proposal"]
    else:
        title = f"[纠错] {institution}"
        body = (
            f"### 涉及机构（ID 或名称）\n\n{institution}\n\n"
            f"### 问题类型\n\n网页纠错反馈\n\n"
            f"### 详细说明\n\n{note or alias}\n\n"
            f"### 佐证链接（可选）\n\n{evidence or '_No response_'}\n"
        )
        labels = ["from-web", "data-correction"]
    return title[:180], body, labels


def submit_github_issue(title: str, body: str, labels: list[str]) -> dict:
    repo = os.environ.get("CNH_GITHUB_REPO", "pppfff/cn-hospital-aliases").strip()
    token = os.environ.get("CNH_FEEDBACK_GITHUB_TOKEN", "").strip()
    if not token:
        prefill = (
            f"https://github.com/{repo}/issues/new"
            f"?title={quote(title)}&body={quote(body)}"
        )
        return {
            "submitted": False,
            "mode": "manual_link",
            "issue_url": prefill,
            "message": "服务器暂未配置自动提交令牌，请点击链接直接前往 GitHub 提交。",
        }

    payload = json.dumps({"title": title, "body": body, "labels": labels}).encode("utf-8")
    req = Request(
        f"https://api.github.com/repos/{repo}/issues",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "cn-hospital-aliases-web",
        },
    )
    with urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return {
        "submitted": True,
        "mode": "github_issue",
        "issue_number": data["number"],
        "issue_url": data["html_url"],
        "message": f"感谢反馈！已创建 Issue #{data['number']}，维护者审核后将自动合入数据库。",
    }
