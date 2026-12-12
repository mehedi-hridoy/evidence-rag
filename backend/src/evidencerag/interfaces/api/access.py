"""Launch access control: optional bearer access keys and per-client rate limits (ADR-0037).

Pure ASGI (like RequestIdMiddleware) so SSE bodies are not buffered. The key is never logged.
"""

import hashlib
import hmac
import re
import time
from collections.abc import Callable, Sequence
from urllib.parse import parse_qs

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from evidencerag.core.ratelimit import Rate, TokenBucketLimiter, retry_after_seconds
from evidencerag.interfaces.api.errors import envelope

_PREFIX = "/api/v1/"
_HEALTH = "/api/v1/health"
_EVENTS = re.compile(r"/api/v1/generations/[^/]+/events")
_MESSAGES = re.compile(r"/api/v1/conversations/[^/]+/messages")
_UPLOADS = re.compile(r"/api/v1/collections/[^/]+/documents")
_BUILDS = re.compile(r"/api/v1/collections/[^/]+/index-builds")


def category_for(method: str, path: str) -> str:
    if method == "POST":
        if _MESSAGES.fullmatch(path):
            return "messages"
        if _UPLOADS.fullmatch(path):
            return "uploads"
        if _BUILDS.fullmatch(path):
            return "index_builds"
    return "default"


def parse_keys(raw: str) -> list[bytes]:
    return [k.strip().encode() for k in raw.split(",") if k.strip()]


def _matches(token: str, keys: Sequence[bytes]) -> bool:
    candidate = token.encode()
    ok = False
    for key in keys:  # no early exit: timing does not reveal which key matched
        ok |= hmac.compare_digest(candidate, key)
    return ok


class AccessControlMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        access_keys: Sequence[bytes],
        rates: dict[str, Rate],
        trust_proxy: bool,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self.keys = list(access_keys)
        self.trust_proxy = trust_proxy
        self.limiter = TokenBucketLimiter(rates, clock)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        method = scope.get("method", "")
        if (
            scope["type"] != "http"
            or method == "OPTIONS"  # CORS preflight carries no credentials
            or not path.startswith(_PREFIX)
            or (method == "GET" and path == _HEALTH)
        ):
            await self.app(scope, receive, send)
            return

        client: str
        if self.keys:
            token = self._token(scope, method, path)
            if token is None or not _matches(token, self.keys):
                response = JSONResponse(
                    status_code=401,
                    content=envelope("unauthorized", "Missing or invalid access key"),
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
            client = "k:" + hashlib.sha256(token.encode()).hexdigest()[:16]
        else:
            client = "ip:" + self._ip(scope)

        wait = self.limiter.acquire(client, category_for(method, path))
        if wait > 0:
            response = JSONResponse(
                status_code=429,
                content=envelope("rate_limited", "Too many requests; retry shortly", True),
                headers={"Retry-After": str(retry_after_seconds(wait))},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    @staticmethod
    def _token(scope: Scope, method: str, path: str) -> str | None:
        for name, value in scope["headers"]:
            if name == b"authorization":
                scheme, _, rest = value.decode("latin-1").partition(" ")
                if scheme.lower() == "bearer" and rest.strip():
                    return str(rest.strip())
                return None
        if method == "GET" and _EVENTS.fullmatch(path):  # EventSource cannot set headers
            values = parse_qs(scope.get("query_string", b"").decode("latin-1")).get("access_key")
            if values and values[0]:
                return str(values[0])
        return None

    def _ip(self, scope: Scope) -> str:
        if self.trust_proxy:
            for name, value in scope["headers"]:
                if name == b"x-forwarded-for":
                    # Rightmost entry is the one our own proxy appended; the rest is spoofable.
                    last = value.decode("latin-1").split(",")[-1].strip()
                    if last:
                        return str(last)
        client = scope.get("client")
        return str(client[0]) if client else "unknown"
