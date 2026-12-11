"""Tech-lead review probes for PLT-1 (#70). Tests named ``test_defect_*`` fail until fixed."""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx
import pytest

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.core.llm import (
    Completion,
    LLMError,
    LLMProviderError,
    LLMTimeoutError,
    Message,
)

MSGS = [Message("user", "hi")]


async def _nosleep(_: float) -> None:
    return None


def _tok(text: str) -> str:
    return json.dumps({"choices": [{"delta": {"content": text}, "finish_reason": None}]})


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, *chunks: bytes, endless: bool = False) -> None:
        self.chunks = chunks
        self.endless = endless
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for c in self.chunks:
            yield c
        while self.endless:
            yield f"data: {_tok('x')}\n\n".encode()

    async def aclose(self) -> None:
        self.closed = True


def _client(stream: httpx.AsyncByteStream) -> OpenAICompatClient:
    return OpenAICompatClient(
        "http://llm/v1",
        "sk-secret",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=stream)),
        sleep=_nosleep,
    )


async def _texts(c: OpenAICompatClient) -> list[str]:
    return [d.text async for d in c.stream(MSGS, "m") if d.text]


class _MemStore:
    def __init__(self) -> None:
        self.data: dict[str, Completion] = {}

    async def get(self, key: str) -> Completion | None:
        return self.data.get(key)

    async def put(self, key: str, request: object, response: Completion) -> None:
        self.data[key] = response


# --- SSE parsing probes (expected to pass) -------------------------------------------


def test_sse_lines_split_across_chunks_keepalive_and_done() -> None:
    raw = (
        f": keep-alive\n\ndata: {_tok('Hel')}\n\ndata: {_tok('lo')}\n\n"
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        f"data: {_tok('AFTER')}\n\n"
    ).encode()
    pieces = [raw[i : i + 7] for i in range(0, len(raw), 7)]
    assert asyncio.run(_texts(_client(_Chunks(*pieces)))) == ["Hel", "lo"]


def test_multi_choice_chunk_uses_first_choice_only() -> None:
    two = json.dumps(
        {
            "choices": [
                {"index": 0, "delta": {"content": "A"}, "finish_reason": None},
                {"index": 1, "delta": {"content": "B"}, "finish_reason": None},
            ]
        }
    )
    raw = f"data: {two}\n\ndata: [DONE]\n\n".encode()
    assert asyncio.run(_texts(_client(_Chunks(raw)))) == ["A"]


# --- Defects -----------------------------------------------------------------------


def test_defect_cached_stream_aclose_closes_provider_stream() -> None:
    """ADR-0032 §1: aclose() of the stream must close the provider HTTP stream.
    In production (provider=openai) every call goes through CachedLLMClient."""
    body = _Chunks(endless=True)
    cached = CachedLLMClient(_client(body), _MemStore())

    async def run() -> bool:
        agen = cached.stream(MSGS, "m")
        async for _ in agen:  # type: ignore[attr-defined]
            break
        await agen.aclose()  # type: ignore[attr-defined]
        return body.closed  # checked before the loop runs finalizer tasks

    assert asyncio.run(run())


def test_defect_eof_without_done_or_finish_is_an_error_and_not_cached() -> None:
    """A connection closed cleanly mid-answer is a partial stream, not a success."""
    raw = f"data: {_tok('Hel')}\n\n".encode()
    store = _MemStore()
    cached = CachedLLMClient(_client(_Chunks(raw)), store)

    async def run() -> None:
        async for _ in cached.stream(MSGS, "m"):
            pass

    with pytest.raises(LLMError):
        asyncio.run(run())
    assert store.data == {}


def test_defect_in_stream_error_object_raises() -> None:
    """OpenAI-compatible servers report mid-stream failures as ``data: {"error": ...}``."""
    raw = (f'data: {_tok("Hel")}\n\ndata: {{"error": {{"message": "overloaded"}}}}\n\n').encode()
    with pytest.raises(LLMProviderError):
        asyncio.run(_texts(_client(_Chunks(raw))))


def test_defect_cache_write_failure_does_not_fail_a_finished_stream() -> None:
    class _BrokenStore(_MemStore):
        async def put(self, key: str, request: object, response: Completion) -> None:
            raise RuntimeError("db down")

    cached = CachedLLMClient(FakeLLMClient("a b"), _BrokenStore())

    async def run() -> str:
        return "".join([d.text async for d in cached.stream(MSGS, "m")])

    assert asyncio.run(run()) == "a b"


# --- Fix-round probes ----------------------------------------------------------------


class _KeepAliveForever(httpx.AsyncByteStream):
    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            await asyncio.sleep(0.005)
            yield b": keep-alive\n\n"

    async def aclose(self) -> None:
        self.closed = True


def test_first_token_deadline_is_not_reset_by_keepalives_and_closes_stream() -> None:
    bodies: list[_KeepAliveForever] = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(_KeepAliveForever())
        return httpx.Response(200, stream=bodies[-1])

    c = OpenAICompatClient(
        "http://llm/v1",
        "k",
        transport=httpx.MockTransport(handler),
        sleep=_nosleep,
        first_token_timeout_s=0.05,
        max_retries=1,
    )
    with pytest.raises(LLMTimeoutError):
        asyncio.run(_texts(c))
    assert len(bodies) == 2 and all(b.closed for b in bodies)


def test_non_dict_chunk_is_a_typed_error() -> None:
    raw = b"data: [1, 2]\n\n"
    with pytest.raises(LLMError):
        asyncio.run(_texts(_client(_Chunks(raw))))
