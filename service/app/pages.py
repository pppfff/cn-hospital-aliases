"""Server-rendered Jinja2 HTML pages (/, /h/{id}, /batch, /feedback, /about)."""

from __future__ import annotations

from collections import defaultdict
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from cn_hospital_aliases import resolve_bytes
from cn_hospital_aliases.normalize import PROVINCE_BY_CODE

from .feedback import build_issue_payload, submit_github_issue
from .ratelimit import TokenBucketLimiter, client_ip

router = APIRouter()

_web_batch_limiter = TokenBucketLimiter(rate_per_window=10, window_seconds=3600)
_feedback_limiter = TokenBucketLimiter(rate_per_window=5, window_seconds=3600)

MAX_WEB_UPLOAD_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_WEB_BATCH_ROWS = 500

KIND_ZH = {
    "canonical": "备案标准名",
    "official_variant": "官方变体",
    "parallel_name": "并列挂牌名称",
    "short_name": "简称 / 俗称",
    "historical": "曾用名",
    "campus": "院区名称",
    "english": "官方英文名",
    "english_variant": "英文变体",
}

RELATION_ZH = {
    "branch": "独立备案分院",
    "managed": "托管 / 医联体",
    "formerly_part_of": "历史隶属",
}

FILING_ZH = {
    "filed": "已备案 filed",
    "cancelled": "已取消备案 cancelled",
    "missing_pending_review": "本期快照未见，待核实",
}

PROVINCES_LIST = list(PROVINCE_BY_CODE.values())


def _base_ctx(request: Request, **extra) -> dict:
    reg = request.app.state.registry
    return {
        "request": request,
        "info": reg.info(),
        "kind_zh": KIND_ZH,
        "relation_zh": RELATION_ZH,
        "filing_zh": FILING_ZH,
        "provinces": PROVINCES_LIST,
        **extra,
    }


@router.get("/", response_class=HTMLResponse)
def home(
    request: Request,
    q: str = Query(default="", max_length=200),
    province: str = Query(default="", max_length=60),
    city: str = Query(default="", max_length=60),
) -> HTMLResponse:
    reg = request.app.state.registry
    result = None
    if q.strip():
        result = reg.resolve(q.strip(), province=province or None, city=city or None)
    return request.app.state.templates.TemplateResponse(
        request,
        "index.html",
        _base_ctx(request, q=q, province=province, city=city, result=result, nav="search"),
    )


@router.get("/h/{institution_id}", response_class=HTMLResponse)
def institution_detail(request: Request, institution_id: str) -> HTMLResponse:
    reg = request.app.state.registry
    inst = reg.get(institution_id)
    if inst is None:
        raise HTTPException(status_code=404, detail=f"未找到机构 {institution_id}")
    grouped_aliases: dict[str, list] = defaultdict(list)
    for al in inst.aliases:
        grouped_aliases[al.kind].append(al)
    related_items = []
    for rel in inst.related:
        target = reg.get(rel.id)
        related_items.append({"rel": rel, "target": target})
    return request.app.state.templates.TemplateResponse(
        request,
        "detail.html",
        _base_ctx(
            request,
            inst=inst,
            grouped_aliases=dict(grouped_aliases),
            related_items=related_items,
            nav="detail",
        ),
    )


@router.get("/batch", response_class=HTMLResponse)
def batch_page(request: Request) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request,
        "batch.html",
        _base_ctx(request, nav="batch", preview=None, summary=None, error=None),
    )


@router.post("/batch")
async def batch_upload(
    request: Request,
    file: UploadFile = File(...),
    column: str = Form(default=""),
    province_column: str = Form(default=""),
    city_column: str = Form(default=""),
    output_format: str = Form(default="xlsx"),
    mode: str = Form(default="download"),
    sheet: str = Form(default="", max_length=31),
):
    if not _web_batch_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="批量上传限流：每小时最多 10 次。")

    filename = (file.filename or "upload.xlsx").strip()
    if not (filename.lower().endswith(".xlsx") or filename.lower().endswith(".csv")):
        return request.app.state.templates.TemplateResponse(
            request,
            "batch.html",
            _base_ctx(request, nav="batch", error="仅支持 .xlsx 或 .csv 文件。"),
            status_code=400,
        )

    # Bound the application read. Multipart parsing may already have spooled the upload.
    raw = await file.read(MAX_WEB_UPLOAD_BYTES + 1)
    if len(raw) > MAX_WEB_UPLOAD_BYTES:
        return request.app.state.templates.TemplateResponse(
            request,
            "batch.html",
            _base_ctx(request, nav="batch", error="文件超过 2 MB 限制，请拆分或使用 API/离线工具。"),
            status_code=413,
        )

    reg = request.app.state.registry
    fmt = "csv" if output_format.lower() == "csv" else "xlsx"
    form_values = {
        "sheet": sheet,
        "column": column,
        "province_column": province_column,
        "city_column": city_column,
        "output_format": fmt,
    }
    try:
        out_bytes, summary, out_headers, out_rows = resolve_bytes(
            reg,
            raw,
            filename,
            output_format=fmt,
            sheet=sheet or None,
            column=column.strip() or None,
            province_column=province_column.strip() or None,
            city_column=city_column.strip() or None,
            max_rows=MAX_WEB_BATCH_ROWS,
        )
    except ValueError as exc:
        return request.app.state.templates.TemplateResponse(
            request,
            "batch.html",
            _base_ctx(request, nav="batch", error=str(exc), **form_values),
            status_code=400,
        )

    if mode == "preview":
        return request.app.state.templates.TemplateResponse(
            request,
            "batch.html",
            _base_ctx(
                request,
                nav="batch",
                summary=summary,
                preview={"headers": out_headers, "rows": out_rows[:50], "truncated": len(out_rows) > 50},
                error=None,
                **form_values,
            ),
        )

    stem = filename.rsplit(".", 1)[0]
    out_name = f"{stem}_standardized.{fmt}"
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if fmt == "xlsx"
        else "text/csv; charset=utf-8"
    )
    return Response(
        content=out_bytes,
        media_type=media,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(out_name)}",
            "X-CNH-Summary": f"total={summary['total']};matched={summary['matched']};version={summary['data_version']}",
        },
    )


@router.get("/feedback", response_class=HTMLResponse)
def feedback_page(
    request: Request,
    institution: str = Query(default="", max_length=200),
    alias: str = Query(default="", max_length=200),
    type: str = Query(default="alias", max_length=20),
) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request,
        "feedback.html",
        _base_ctx(
            request,
            nav="feedback",
            prefill={"institution": institution, "alias": alias, "type": type},
            outcome=None,
            error=None,
        ),
    )


@router.post("/feedback", response_class=HTMLResponse)
def feedback_submit(
    request: Request,
    feedback_type: str = Form(default="alias"),
    institution: str = Form(..., max_length=200),
    alias: str = Form(default="", max_length=200),
    kind: str = Form(default="short_name", max_length=30),
    campus: str = Form(default="", max_length=100),
    grade: str = Form(default="C", max_length=5),
    evidence: str = Form(default="", max_length=1000),
    note: str = Form(default="", max_length=1500),
    website: str = Form(default=""),  # honeypot field
) -> HTMLResponse:
    # Honeypot anti-spam check
    if website.strip():
        return request.app.state.templates.TemplateResponse(
            request,
            "feedback.html",
            _base_ctx(
                request,
                nav="feedback",
                prefill={},
                outcome={"submitted": True, "message": "已收到提交。"},
                error=None,
            ),
        )

    if not _feedback_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="提交过于频繁（每小时最多 5 次）。")

    if feedback_type == "alias" and not alias.strip():
        return request.app.state.templates.TemplateResponse(
            request,
            "feedback.html",
            _base_ctx(
                request,
                nav="feedback",
                prefill={"institution": institution, "alias": alias, "type": feedback_type},
                error="请填写建议别名。",
                outcome=None,
            ),
            status_code=400,
        )

    title, body, labels = build_issue_payload(
        feedback_type=feedback_type,
        institution=institution.strip(),
        alias=alias.strip(),
        kind=kind.strip(),
        campus=campus.strip(),
        grade=grade.strip(),
        evidence=evidence.strip(),
        note=note.strip(),
    )
    try:
        outcome = submit_github_issue(title, body, labels)
    except Exception as exc:
        return request.app.state.templates.TemplateResponse(
            request,
            "feedback.html",
            _base_ctx(
                request,
                nav="feedback",
                prefill={"institution": institution, "alias": alias, "type": feedback_type},
                error=f"提交 GitHub Issue 失败：{exc}",
                outcome=None,
            ),
            status_code=502,
        )

    return request.app.state.templates.TemplateResponse(
        request,
        "feedback.html",
        _base_ctx(request, nav="feedback", prefill={}, outcome=outcome, error=None),
    )


@router.get("/about", response_class=HTMLResponse)
def about_page(request: Request) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request,
        "about.html",
        _base_ctx(request, nav="about"),
    )
