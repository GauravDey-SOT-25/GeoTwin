from collections import defaultdict, deque
import logging
import threading
import time
import uuid

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class SecurityHeadersAndLimitsMiddleware(BaseHTTPMiddleware):
    """
    Enforces request-size limits, sliding-window IP rate limiting,
    request-ID correlation, and hardened HTTP security headers.
    """

    def __init__(self, app) -> None:
        super().__init__(app)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]

        # 1. Request body size limit
        content_len = request.headers.get("content-length")
        if content_len:
            try:
                if int(content_len) > settings.MAX_REQUEST_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": f"Request payload exceeds maximum allowed size ({settings.MAX_REQUEST_BODY_BYTES} bytes).",
                            "request_id": request_id,
                        },
                    )
            except ValueError:
                pass

        # 2. Sliding-window rate limit (stricter on /api/auth and /api/analysis/*/run*)
        client_ip = request.client.host if request.client else "unknown"
        path = request.url.path
        if path.startswith("/api/auth/"):
            limit = settings.AUTH_RATE_LIMIT_PER_MINUTE
            bucket = f"auth:{client_ip}"
        elif path.startswith("/api/analysis/") and request.method == "POST":
            limit = settings.HEAVY_RATE_LIMIT_PER_MINUTE
            bucket = f"heavy:{client_ip}"
        else:
            limit = settings.RATE_LIMIT_PER_MINUTE
            bucket = f"gen:{client_ip}"

        now = time.monotonic()
        with self._lock:
            dq = self._hits[bucket]
            cutoff = now - 60.0
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": "60", "X-Request-ID": request_id},
                    content={"detail": "Rate limit exceeded. Please retry after 60 seconds.", "request_id": request_id},
                )
            dq.append(now)

        try:
            response = await call_next(request)
        except Exception as exc:
            logger.exception("Unhandled error request_id=%s path=%s: %s", request_id, path, exc)
            detail = str(exc) if settings.APP_ENV == "development" else "Internal server error"
            return JSONResponse(
                status_code=500,
                headers={"X-Request-ID": request_id},
                content={"detail": detail, "request_id": request_id},
            )

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response
