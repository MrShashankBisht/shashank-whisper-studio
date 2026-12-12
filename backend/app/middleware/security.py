"""Request ID, security headers, and sliding-window rate limiting middleware."""

from __future__ import annotations

import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse

from backend.app.core.config import get_settings


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Attach X-Request-ID, baseline security headers, and per-IP rate limiting."""

    def __init__(self, app) -> None:
        super().__init__(app)
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        settings = get_settings()
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id

        # Skip rate limit for liveness/readiness probes
        path = request.url.path
        if not path.endswith("/health") and not path.endswith("/health/ready"):
            client_ip = request.client.host if request.client else "unknown"
            now = time.monotonic()
            window_sec = 60.0
            limit = max(10, settings.rate_limit_requests_per_minute)
            with self._lock:
                bucket = self._hits[client_ip]
                while bucket and (now - bucket[0]) > window_sec:
                    bucket.popleft()
                if len(bucket) >= limit:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "Rate limit exceeded. Try again shortly."},
                        headers={"X-Request-ID": request_id, "Retry-After": "60"},
                    )
                bucket.append(now)

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response
