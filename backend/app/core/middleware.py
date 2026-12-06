from collections import defaultdict, deque
import json
import logging
import threading
import time
import uuid

from fastapi import Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter for staging/production log aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    settings = get_settings()
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=logging.INFO)
    for handler in root.handlers:
        if settings.LOG_FORMAT == "json":
            handler.setFormatter(JsonLogFormatter())
        else:
            handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))


class MetricsRegistry:
    """Thread-safe in-memory HTTP telemetry tracker exposed via GET /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.total_requests = 0
        self.status_4xx = 0
        self.status_5xx = 0
        self._latencies_ms: deque[float] = deque(maxlen=500)

    def record(self, status_code: int, duration_ms: float) -> None:
        with self._lock:
            self.total_requests += 1
            if 400 <= status_code < 500:
                self.status_4xx += 1
            elif status_code >= 500:
                self.status_5xx += 1
            self._latencies_ms.append(duration_ms)

    def snapshot(self) -> dict:
        with self._lock:
            lats = sorted(self._latencies_ms)
            p50 = lats[len(lats) // 2] if lats else 0.0
            p95 = lats[min(len(lats) - 1, int(len(lats) * 0.95))] if lats else 0.0
            return {
                "uptime_seconds": round(time.time() - self.started_at, 1),
                "total_requests": self.total_requests,
                "status_4xx": self.status_4xx,
                "status_5xx": self.status_5xx,
                "latency_p50_ms": round(p50, 2),
                "latency_p95_ms": round(p95, 2),
                "sample_count": len(lats),
            }


_metrics = MetricsRegistry()


def get_metrics_registry() -> MetricsRegistry:
    return _metrics


class SecurityHeadersAndLimitsMiddleware(BaseHTTPMiddleware):
    """
    Enforces trusted hosts, optional HTTPS redirect/HSTS, request-size limits,
    sliding-window IP rate limiting, request-ID correlation, structured telemetry,
    and hardened HTTP security headers.
    """

    def __init__(self, app) -> None:
        super().__init__(app)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        path = request.url.path
        t0 = time.perf_counter()

        # 0. Trusted Host check when explicitly restricted
        trusted = settings.trusted_hosts_list
        if trusted and "*" not in trusted:
            req_host = (request.headers.get("host") or "").split(":", 1)[0].lower()
            if req_host not in trusted:
                return JSONResponse(
                    status_code=400,
                    headers={"X-Request-ID": request_id},
                    content={"detail": "Untrusted Host header", "request_id": request_id},
                )

        # 1. HTTPS enforcement behind TLS-terminating reverse proxy (exempt health probes)
        if settings.FORCE_HTTPS and not path.startswith("/api/health"):
            xf_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip().lower()
            if xf_proto == "http":
                https_url = str(request.url.replace(scheme="https"))
                return RedirectResponse(url=https_url, status_code=308, headers={"X-Request-ID": request_id})

        # 2. Request body size limit
        content_len = request.headers.get("content-length")
        if content_len:
            try:
                if int(content_len) > settings.MAX_REQUEST_BODY_BYTES:
                    _metrics.record(413, (time.perf_counter() - t0) * 1000.0)
                    return JSONResponse(
                        status_code=413,
                        headers={"X-Request-ID": request_id},
                        content={
                            "detail": f"Request payload exceeds maximum allowed size ({settings.MAX_REQUEST_BODY_BYTES} bytes).",
                            "request_id": request_id,
                        },
                    )
            except ValueError:
                pass

        # 3. Sliding-window rate limit (stricter on /api/auth and /api/analysis/*/run*)
        client_ip = request.client.host if request.client else "unknown"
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
                _metrics.record(429, (time.perf_counter() - t0) * 1000.0)
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": "60", "X-Request-ID": request_id},
                    content={"detail": "Rate limit exceeded. Please retry after 60 seconds.", "request_id": request_id},
                )
            dq.append(now)

        try:
            response = await call_next(request)
        except Exception as exc:
            dur_ms = (time.perf_counter() - t0) * 1000.0
            _metrics.record(500, dur_ms)
            logger.exception("Unhandled error request_id=%s path=%s dur_ms=%.2f: %s", request_id, path, dur_ms, exc)
            detail = str(exc) if settings.APP_ENV == "development" else "Internal server error"
            return JSONResponse(
                status_code=500,
                headers={"X-Request-ID": request_id},
                content={"detail": detail, "request_id": request_id},
            )

        dur_ms = (time.perf_counter() - t0) * 1000.0
        _metrics.record(response.status_code, dur_ms)
        logger.info("http_request id=%s method=%s path=%s status=%d dur_ms=%.1f", request_id, request.method, path, response.status_code, dur_ms)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if settings.FORCE_HTTPS:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
