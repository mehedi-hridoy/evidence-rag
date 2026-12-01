import re
import time
import uuid

import structlog
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from evidencerag.observability import bind_request_id, clear_request_context

HEADER = "X-Request-ID"
# Client-supplied IDs end up in logs: allow only a short, safe charset.
_VALID_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
log = structlog.get_logger("evidencerag.access")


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
