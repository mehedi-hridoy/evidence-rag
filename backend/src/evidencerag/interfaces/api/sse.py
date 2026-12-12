"""Server-sent events: wire encoding and the heartbeat-aware stream (ADR-0031)."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from evidencerag.core.events import Event

HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def encode(seq: int | None, type: str, payload: dict[str, Any]) -> bytes:
    """One SSE frame. ``seq=None`` (heartbeat) writes no ``id:`` line and no ``seq`` field."""
    body = payload if seq is None else {"seq": seq, **payload}
    data = json.dumps(body, separators=(",", ":"))  # ASCII-only: never a raw newline
    head = "" if seq is None else f"id: {seq}\n"
    return f"{head}event: {type}\ndata: {data}\n\n".encode("ascii")


def heartbeat() -> bytes:
    return encode(None, "heartbeat", {})


async def _next(it: AsyncIterator[tuple[int, Event]]) -> tuple[int, Event] | None:
    try:
        return await anext(it)
    except StopAsyncIteration:
        return None


async def event_stream(
    events: AsyncIterator[tuple[int, Event]], heartbeat_s: float
) -> AsyncIterator[bytes]:
    """Frames for ``events``; a heartbeat whenever nothing arrives for ``heartbeat_s``.

    The pending read is never cancelled by the heartbeat timer (that would kill the source
    generator); it is only cancelled when the client goes away.
    """
    pending: asyncio.Task[tuple[int, Event] | None] | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.create_task(_next(events))
            done, _ = await asyncio.wait({pending}, timeout=heartbeat_s)
            if not done:
                yield heartbeat()
                continue
            item = pending.result()
            pending = None
            if item is None:
                return
            seq, event = item
            yield encode(seq, event.type, event.payload())
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        aclose = getattr(events, "aclose", None)
        if aclose is not None:
            await aclose()


async def single(seq: int, event: Event) -> AsyncIterator[tuple[int, Event]]:
    yield seq, event


async def empty() -> AsyncIterator[tuple[int, Event]]:
    return
    yield
