"""In-memory per-IP token bucket rate limiter and API key verification."""

from __future__ import annotations

import hashlib
import hmac
import os
import time

from fastapi import HTTPException, Request


class TokenBucketLimiter:
    """Simple process-local per-IP token bucket rate limiter."""

    def __init__(self, rate_per_window: int, window_seconds: int) -> None:
        self.capacity = float(rate_per_window)
        self.refill_rate = float(rate_per_window) / float(window_seconds)
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str, cost: float = 1.0) -> bool:
        now = time.monotonic()
        tokens, last = self._buckets.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.refill_rate)
        if tokens < cost:
            self._buckets[key] = (tokens, now)
            return False
        self._buckets[key] = (tokens - cost, now)
        # Bound memory on long-running processes
        if len(self._buckets) > 10_000:
            cutoff = now - 3600
            self._buckets = {k: v for k, v in self._buckets.items() if v[1] >= cutoff}
        return True


def client_ip(request: Request) -> str:
    if os.environ.get("CNH_TRUST_PROXY", "true").lower() == "true":
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip()
        xri = request.headers.get("x-real-ip", "")
        if xri:
            return xri.strip()
    return request.client.host if request.client else "unknown"


def verify_api_key(api_key: str | None) -> None:
    raw_hashes = os.environ.get("CNH_API_KEY_HASHES", "").strip()
    allowed = [h.strip().lower() for h in raw_hashes.split(",") if h.strip()]
    if not allowed:
        raise HTTPException(
            status_code=503,
            detail="Batch API keys are not configured on this server.",
        )
    if not api_key:
        raise HTTPException(status_code=401, detail="Missing X-API-Key header.")
    digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    if not any(hmac.compare_digest(digest, expected) for expected in allowed):
        raise HTTPException(status_code=403, detail="Invalid API key.")
