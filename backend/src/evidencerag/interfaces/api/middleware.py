import re
import time
import uuid

import structlog
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from evidencerag.interfaces.api.errors import envelope
from evidencerag.observability import bind_request_id, clear_request_context

HEADER = "X-Request-ID"
# Client-supplied IDs end up in logs: allow only a short, safe charset.
_VALID_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
log = structlog.get_logger("evidencerag.access")
_ALIVE = "/api/v1/alive"


def resolve_request_id(raw: str | None) -> str:
    if raw is not None and _VALID_ID.fullmatch(raw):
        return raw
    return uuid.uuid4().hex


class RequestIdMiddleware:
    """Bind a request ID to the log context and echo it in the response header.

    Pure ASGI rather than BaseHTTPMiddleware: BaseHTTPMiddleware runs the app in a separate
    task (contextvars set downstream do not propagate cleanly) and wraps/buffers streaming
    bodies, which would hurt the SSE endpoints coming in phase 3.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw = None
        for name, value in scope["headers"]:
            if name == b"x-request-id":
                raw = value.decode("latin-1")
                break
        request_id = resolve_request_id(raw)
        # Also on scope state so handlers running outside this middleware (the 500 handler in
        # ServerErrorMiddleware) can still set the header.
        scope.setdefault("state", {})["request_id"] = request_id
        bind_request_id(request_id)
        status = 500
        start = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception("unhandled error", **_fields(scope, 500, start))
            raise
        else:
            # A successful keep-awake call every few minutes would only fill the log.
            if not (scope["path"] == _ALIVE and status == 200):
                log.info("request completed", **_fields(scope, status, start))
        finally:
            clear_request_context()


def _fields(scope: Scope, status: int, start: float) -> dict[str, object]:
    return {
        "method": scope["method"],
        "path": scope["path"],
        "status": status,
        "duration_ms": round((time.perf_counter() - start) * 1000, 2),
    }


_BODY_METHODS = {"POST", "PUT", "PATCH"}


class BodySizeLimitMiddleware:
    """Reject oversized request bodies before they are buffered (413), and chunked bodies
    without a Content-Length (411). Pure ASGI, like RequestIdMiddleware.

    Only the declared Content-Length is checked: the HTTP server enforces it (a body that
    disagrees with it is cut off or rejected), so counting streamed bytes here would add
    nothing. A request with neither Content-Length nor Transfer-Encoding has no body and
    passes through.
    """

    def __init__(
        self, app: ASGIApp, max_bytes: int, *, code: str = "payload_too_large", message: str = ""
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.code = code
        self.message = message or (
            f"Request body exceeds the {max_bytes / (1024 * 1024):g} MiB limit"
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _BODY_METHODS:
            await self.app(scope, receive, send)
            return

        headers = dict(scope["headers"])
        raw = headers.get(b"content-length")
        if raw is None:
            if b"transfer-encoding" in headers:
                await self._reject(
                    scope, receive, send, 411, "length_required", "Content-Length required"
                )
                return
            await self.app(scope, receive, send)
            return
        try:
            declared = int(raw)
        except ValueError:
            declared = -1
        if declared < 0:
            await self._reject(
                scope, receive, send, 400, "bad_request", "Invalid Content-Length header"
            )
            return
        if declared > self.max_bytes:
            await self._reject(scope, receive, send, 413, self.code, self.message)
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(
        scope: Scope, receive: Receive, send: Send, status: int, code: str, message: str
    ) -> None:
        response = JSONResponse(status_code=status, content=envelope(code, message))
        await response(scope, receive, send)


_API_PREFIX = "/api/"


class ApiHardeningHeadersMiddleware:
    """nosniff, no-referrer and no-store on /api responses. Pure ASGI (streams untouched).

    Headers the app already set are kept, so SSE keeps its own Cache-Control.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(_API_PREFIX):
            await self.app(scope, receive, send)
            return

        async def send_hardened(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                if "cache-control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_hardened)


class EnvelopeCORSMiddleware(CORSMiddleware):
    """CORSMiddleware whose preflight rejection is the JSON error envelope, not text/plain."""

    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code < 400:
            return response
        return JSONResponse(
            status_code=response.status_code,
            content=envelope(
                "cors_rejected", "CORS preflight not allowed for this origin or request"
            ),
            headers={k: v for k, v in response.headers.items() if k.startswith("access-control")},
        )
