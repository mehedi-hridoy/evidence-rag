import anyio
from starlette.types import Message, Scope

from evidencerag.interfaces.api.middleware import BodySizeLimitMiddleware


def _run(headers: list[tuple[bytes, bytes]], method: str = "POST") -> tuple[int, bool]:
    """Returns (status, app_was_called)."""
    called = False
    status = 0

    async def app(scope: Scope, receive, send) -> None:  # type: ignore[no-untyped-def]
        nonlocal called, status
        called = True
        status = 204
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]

    scope: Scope = {"type": "http", "method": method, "headers": headers, "path": "/x"}
    anyio.run(BodySizeLimitMiddleware(app, max_bytes=10), scope, receive, send)  # type: ignore[arg-type]
    return status, called


def test_post_with_neither_header_is_bodyless_and_passes() -> None:
    assert _run([]) == (204, True)


def test_chunked_without_content_length_is_411() -> None:
    assert _run([(b"transfer-encoding", b"chunked")]) == (411, False)


def test_declared_length_over_limit_is_413() -> None:
    assert _run([(b"content-length", b"11")]) == (413, False)


def test_declared_length_at_limit_passes() -> None:
    assert _run([(b"content-length", b"10")]) == (204, True)


def test_get_is_never_limited() -> None:
    assert _run([(b"content-length", b"999")], method="GET") == (204, True)
