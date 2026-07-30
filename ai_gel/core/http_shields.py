"""Production HTTP shields: security headers, body-size cap, token-bucket rate
limiting. Config section `security` (see config/ai_gel.example.yaml); env
overrides AI_GEL_RATE_LIMIT_RPM / AI_GEL_MAX_BODY_MB.

The in-memory bucket is per-(bearer-token|client-IP); with multiple uvicorn
workers each worker has its own bucket — for strict global limits put Redis in
front (documented in docs/ru/PRODUCTION_RU.md).
"""
from __future__ import annotations

import time
from collections import defaultdict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        resp = await call_next(request)
        for k, v in _SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp


class BodyLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_bytes: int):
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next):
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > self.max_bytes:
            return JSONResponse({"detail": f"request body exceeds {self.max_bytes} bytes"}, 413)
        return await call_next(request)


class TokenBucketMiddleware(BaseHTTPMiddleware):
    """Requests/minute bucket applied to mutating methods only (POST/PUT/DELETE).
    Reads (GET) stay unthrottled so polling UI/MCP clients are never hurt."""

    def __init__(self, app, rpm: int):
        super().__init__(app)
        self.rpm = rpm
        self.buckets: dict[str, list[float]] = defaultdict(list)

    def _client_key(self, request: Request) -> str:
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            return "tok:" + auth[7:23]
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return "ip:" + fwd.split(",")[0].strip()
        return "ip:" + (request.client.host if request.client else "?")

    async def dispatch(self, request: Request, call_next):
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            now = time.monotonic()
            key = self._client_key(request)
            win = self.buckets[key]
            while win and now - win[0] > 60:
                win.pop(0)
            if len(win) >= self.rpm:
                return JSONResponse({"detail": f"rate limit: {self.rpm} mutating requests/min"},
                                    429, headers={"Retry-After": "60"})
            win.append(now)
            if len(self.buckets) > 10000:                  # memory guard
                self.buckets.clear()
        return await call_next(request)


def install_shields(app, cfg: dict) -> dict:
    """Register middleware per config.security(); returns what got enabled."""
    enabled = {"headers": False, "body_limit_mb": None, "rate_limit_rpm": None}
    if cfg.get("headers", True):
        app.add_middleware(SecurityHeadersMiddleware)
        enabled["headers"] = True
    app.add_middleware(BodyLimitMiddleware, max_bytes=int(cfg.get("max_body_mb", 25)) * 1024 * 1024)
    enabled["body_limit_mb"] = int(cfg.get("max_body_mb", 25))
    if int(cfg.get("rate_limit_rpm", 0)) > 0:
        app.add_middleware(TokenBucketMiddleware, rpm=int(cfg["rate_limit_rpm"]))
        enabled["rate_limit_rpm"] = int(cfg["rate_limit_rpm"])
    return enabled
