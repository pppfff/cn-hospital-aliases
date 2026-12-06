"""REST API endpoints (/v1/* and /healthz)."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .ratelimit import TokenBucketLimiter, client_ip, verify_api_key

router = APIRouter()

_resolve_limiter = TokenBucketLimiter(rate_per_window=60, window_seconds=60)
_suggest_limiter = TokenBucketLimiter(rate_per_window=120, window_seconds=60)
_inst_limiter = TokenBucketLimiter(rate_per_window=60, window_seconds=60)


class BatchItem(BaseModel):
    query: str = Field(..., max_length=200)
    province: str | None = Field(default=None, max_length=60)
    city: str | None = Field(default=None, max_length=60)


class BatchRequest(BaseModel):
    items: list[BatchItem] = Field(..., min_length=1, max_length=5000)


@router.get("/healthz")
def healthz(request: Request) -> dict:
    reg = request.app.state.registry
    return {
        "status": "ok",
        "version": reg.version,
        "institutions": reg.stats["institutions"],
        "approved_aliases": reg.stats["approved_aliases"],
    }


@router.get("/v1/meta")
def meta(request: Request) -> dict:
    return request.app.state.registry.info()


@router.get("/v1/resolve")
def api_resolve(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200, description="Hospital name or alias"),
    province: str | None = Query(default=None, max_length=60),
    city: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=5, ge=1, le=20),
) -> dict:
    if not _resolve_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Rate limit exceeded (60 req/min).")
    reg = request.app.state.registry
    return reg.resolve(q, province=province, city=city, limit=limit).to_dict()


@router.get("/v1/suggest")
def api_suggest(
    request: Request,
    q: str = Query(..., min_length=1, max_length=100),
    province: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict:
    if not _suggest_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Rate limit exceeded.")
    reg = request.app.state.registry
    return {
        "query": q,
        "items": reg.suggest(q, province=province, limit=limit),
        "data_version": reg.version,
    }


@router.get("/v1/institutions")
def api_list_institutions(
    request: Request,
    province: str | None = Query(default=None, max_length=60),
    city: str | None = Query(default=None, max_length=60),
    status: str | None = Query(default=None, pattern="^(active|inactive|merged)$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict:
    if not _inst_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Rate limit exceeded.")
    reg = request.app.state.registry
    items, total = reg.list_institutions(
        province=province, city=city, status=status, offset=offset, limit=limit
    )
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [inst.summary_dict() for inst in items],
        "data_version": reg.version,
    }


@router.get("/v1/institutions/{institution_id}")
def api_get_institution(request: Request, institution_id: str) -> dict:
    if not _inst_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Rate limit exceeded.")
    reg = request.app.state.registry
    inst = reg.get(institution_id)
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Institution {institution_id} not found.")
    data = inst.detail_dict()
    data["data_version"] = reg.version
    return data


@router.post("/v1/batch")
def api_batch(
    request: Request,
    body: BatchRequest,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> dict:
    verify_api_key(x_api_key)
    reg = request.app.state.registry
    results = [
        reg.resolve(item.query, province=item.province, city=item.city).to_dict()
        for item in body.items
    ]
    counts = {"matched": 0, "ambiguous": 0, "suggested": 0, "unmatched": 0}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {
        "total": len(results),
        "summary": counts,
        "data_version": reg.version,
        "results": results,
    }
