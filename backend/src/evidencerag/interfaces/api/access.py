"""Launch access control: per-IP rate limits, then optional bearer access keys (ADR-0037).

Pure ASGI (like RequestIdMiddleware) so SSE bodies are not buffered. The key is never logged.
The limiter runs BEFORE the key check so wrong-key guessing is rate limited too.
"""

import hashlib
import hmac
import ipaddress
import re
import time
from collections.abc import Callable, Sequence

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from evidencerag.core.rate_limit import Rate, TokenBucketLimiter, retry_after_seconds
from evidencerag.interfaces.api.errors import envelope

MIN_KEY_LEN = 16
_PREFIX = "/api/v1/"
_PROBES = ("/api/v1/health", "/api/v1/alive")  # no key, no rate limit
_MESSAGES = re.compile(r"/api/v1/(conversations|messages)/[^/]+/(messages|regenerate)")
_UPLOADS = re.compile(r"/api/v1/collections/[^/]+/documents")
_BUILDS = re.compile(r"/api/v1/(collections/[^/]+/index-builds|runs)")

_IPNet = ipaddress.IPv4Network | ipaddress.IPv6Network


def category_for(method: str, path: str) -> str:
    path = path.rstrip("/")
    if method == "POST":
        if _MESSAGES.fullmatch(path):
            return "messages"
        if _UPLOADS.fullmatch(path):
            return "uploads"
        if _BUILDS.fullmatch(path):
            return "builds"
    return "other"


def parse_keys(raw: str) -> list[str]:
    return [k.strip() for k in raw.split(",") if k.strip()]


def parse_networks(cidrs: Sequence[str]) -> list[_IPNet]:
    return [ipaddress.ip_network(c, strict=False) for c in cidrs]


def _is_trusted(ip: str, trusted: Sequence[_IPNet]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in trusted if net.version == addr.version)


def client_network(scope: Scope, trusted: Sequence[_IPNet]) -> str:
    """The caller's IP (IPv6 by /64), from X-Forwarded-For only behind a trusted proxy."""
    peer = scope.get("client")
    ip = str(peer[0]) if peer else "unknown"
    if trusted and _is_trusted(ip, trusted):
        # All lines, in order: a client may send its own line before the one a proxy adds.
        lines = [v.decode("latin-1") for n, v in scope["headers"] if n == b"x-forwarded-for"]
        hops = [h.strip() for h in ",".join(lines).split(",") if h.strip()]
        for hop in reversed(hops):
            if not _is_trusted(hop, trusted):
                ip = hop
                break
    return _group_ipv6(ip)


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


class AccessControlMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        access_keys: Sequence[str],
        rates: dict[str, Rate],
        trusted_proxies: Sequence[str] = (),
        rate_limit_enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self.key_digests = [_digest(k) for k in access_keys]
        self.trusted = parse_networks(trusted_proxies)
        self.limiter = TokenBucketLimiter(rates) if rate_limit_enabled else None
        self.clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        method = scope.get("method", "")
        if (
            scope["type"] != "http"
            or method == "OPTIONS"  # CORS preflight carries no credentials
            or not path.startswith(_PREFIX)
            or (method == "GET" and path in _PROBES)
        ):
            await self.app(scope, receive, send)
            return

        if self.limiter is not None:
            category = category_for(method, path)
            now = self.clock()
            client = client_network(scope, self.trusted)
            wait = self.limiter.acquire(client, category, now)
            if wait == 0.0 and category == "messages":
                wait = self.limiter.acquire("*", "messages_global", now)
            if wait > 0:
                response = JSONResponse(
                    status_code=429,
                    content=envelope("rate_limited", "Too many requests; retry shortly", True),
                    headers={"Retry-After": str(retry_after_seconds(wait))},
                )
                await response(scope, receive, send)
                return

        if self.key_digests and not self._authorized(scope):
            response = JSONResponse(
                status_code=401,
                content=envelope("unauthorized", "Missing or invalid access key"),
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _authorized(self, scope: Scope) -> bool:
        token = None
        for name, value in scope["headers"]:
            if name == b"authorization":
                scheme, _, rest = value.decode("latin-1").partition(" ")
                if scheme.lower() == "bearer" and rest.strip():
                    token = rest.strip()
                break
        if token is None:
            return False
        candidate = _digest(token)
        ok = False
        for digest in self.key_digests:  # no early exit; equal-length digests hide key length
            ok |= hmac.compare_digest(candidate, digest)
        return ok


def _group_ipv6(ip: str) -> str:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return "invalid"  # untrusted garbage shares one bucket
    if addr.version == 6:
        return str(ipaddress.ip_network(f"{addr}/64", strict=False))
    return str(addr)
