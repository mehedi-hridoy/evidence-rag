import asyncio
import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.core.llm import (
    Completion,
    LLMBadRequestError,
    LLMProviderError,
    LLMRateLimitError,
    LLMTimeoutError,
    Message,
)

MSGS = [Message("user", "hi")]


def _sse(*chunks: dict | str) -> bytes:  # type: ignore[type-arg]
    out = ""
    for c in chunks:
        out += f"data: {c if isinstance(c, str) else json.dumps(c)}\n\n"
    return out.encode()


def _tok(text: str) -> dict:  # type: ignore[type-arg]
    return {"choices": [{"delta": {"content": text}, "finish_reason": None}]}


GOOD = _sse(
    _tok("Hel"),
    _tok("lo"),
    {"choices": [{"delta": {}, "finish_reason": "stop"}]},
    {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}},
    "[DONE]",
)


def _client(handler: Callable[[httpx.Request], httpx.Response], **kw) -> OpenAICompatClient:  # type: ignore[no-untyped-def]
    sleeps: list[float] = []

    async def sleep(s: float) -> None:
        sleeps.append(s)

    c = OpenAICompatClient(
        "http://llm/v1", "k", transport=httpx.MockTransport(handler), sleep=sleep, **kw
    )
    c.sleeps = sleeps  # type: ignore[attr-defined]
    return c


async def _collect(c: OpenAICompatClient) -> list[str]:
    return [d.text async for d in c.stream(MSGS, "m") if d.text]


def test_streams_tokens_and_sends_expected_request() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=GOOD)

    c = _client(handler)
    assert asyncio.run(_collect(c)) == ["Hel", "lo"]
    assert seen[0].url.path == "/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer k"
    body = json.loads(seen[0].content)
    assert body["stream"] is True and body["messages"] == [{"role": "user", "content": "hi"}]


def test_complete_joins_text_and_usage() -> None:
    c = _client(lambda r: httpx.Response(200, content=GOOD))
    got = asyncio.run(c.complete(MSGS, "m"))
    assert got.text == "Hello" and got.finish_reason == "stop"
    assert got.usage is not None and got.usage.completion_tokens == 2


def test_retries_before_first_token_with_exponential_backoff() -> None:
    codes = iter([503, 429, 200])

    def handler(req: httpx.Request) -> httpx.Response:
        code = next(codes)
        return httpx.Response(code, content=GOOD if code == 200 else b"nope")

    c = _client(handler, backoff_base_s=1.0)
    assert asyncio.run(_collect(c)) == ["Hel", "lo"]
    assert c.sleeps == [1.0, 2.0]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("status", "exc"),
    [(429, LLMRateLimitError), (500, LLMProviderError), (400, LLMBadRequestError)],
)
def test_error_mapping(status: int, exc: type[Exception]) -> None:
    c = _client(lambda r: httpx.Response(status), max_retries=1)
    with pytest.raises(exc):
        asyncio.run(_collect(c))


def test_bad_request_is_not_retried() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400)

    with pytest.raises(LLMBadRequestError):
        asyncio.run(_collect(_client(handler)))
    assert calls == 1


def test_timeout_maps_and_exhausts_retries() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMTimeoutError):
        asyncio.run(_collect(_client(handler, max_retries=2)))
    assert calls == 3


class _BrokenAfterFirstToken(httpx.AsyncByteStream):
    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield _sse(_tok("Hel"))
        raise httpx.ReadError("connection reset")

    async def aclose(self) -> None:
        self.closed = True


def test_no_retry_after_first_token() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=_BrokenAfterFirstToken())

    c = _client(handler)
    got: list[str] = []

    async def run() -> None:
        async for d in c.stream(MSGS, "m"):
            got.append(d.text)

    with pytest.raises(LLMProviderError):
        asyncio.run(run())
    assert got == ["Hel"] and calls == 1
    assert c.sleeps == []  # type: ignore[attr-defined]


class _Endless(httpx.AsyncByteStream):
    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            yield _sse(_tok("x"))

    async def aclose(self) -> None:
        self.closed = True


def test_cancellation_closes_the_stream() -> None:
    body = _Endless()
    c = _client(lambda r: httpx.Response(200, stream=body))

    async def run() -> None:
        agen = c.stream(MSGS, "m")
        async for _ in agen:
            break
        await agen.aclose()  # type: ignore[attr-defined]

    asyncio.run(run())
    assert body.closed


def test_task_cancellation_closes_the_stream() -> None:
    body = _Endless()
    c = _client(lambda r: httpx.Response(200, stream=body))

    async def run() -> None:
        async def consume() -> None:
            async for _ in c.stream(MSGS, "m"):
                await asyncio.sleep(0)

        t = asyncio.create_task(consume())
        await asyncio.sleep(0.01)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t

    asyncio.run(run())
    assert body.closed


def test_fake_streams_token_by_token_deterministically() -> None:
    f = FakeLLMClient("a b  c")

    async def run() -> list[str]:
        return [d.text async for d in f.stream(MSGS, "m") if d.text]

    assert asyncio.run(run()) == ["a ", "b  ", "c"]
    assert asyncio.run(f.complete(MSGS, "m")).text == "a b  c"


class _MemStore:
    def __init__(self) -> None:
        self.data: dict[str, Completion] = {}

    async def get(self, key: str) -> Completion | None:
        return self.data.get(key)

    async def put(self, key: str, request: object, response: Completion) -> None:
        self.data[key] = response


def test_cache_hit_skips_inner_for_complete_and_stream() -> None:
    fake = FakeLLMClient("one two")
    cached = CachedLLMClient(fake, _MemStore())

    async def run() -> None:
        a = await cached.complete(MSGS, "m")
        b = await cached.complete(MSGS, "m")
        assert a.text == b.text and b.cache_hit and not a.cache_hit and fake.calls == 1
        assert "".join([d.text async for d in cached.stream(MSGS, "m")]) == "one two"
        assert fake.calls == 1
        await cached.complete(MSGS, "m", temperature=0.5)  # different request -> miss
        assert fake.calls == 2

    asyncio.run(run())


def test_final_item_carries_finish_usage_and_cost() -> None:
    c = _client(lambda r: httpx.Response(200, content=GOOD), price_per_mtok=(1.0, 2.0))

    async def run() -> list:  # type: ignore[type-arg]
        return [d async for d in c.stream(MSGS, "m")]

    items = asyncio.run(run())
    assert [d.text for d in items] == ["Hel", "lo", ""]
    last = items[-1]
    assert last.finish_reason == "stop" and last.usage is not None
    assert last.cost_usd == pytest.approx((3 * 1.0 + 2 * 2.0) / 1e6)
    assert all(d.finish_reason is None for d in items[:-1])


def test_fake_cites_first_two_blocks_and_abstains_without_blocks() -> None:
    prompt = [
        Message(
            "user",
            "[c1] Cats purr. They sleep.\n[c2] Dogs bark loudly. Other.\n[c3] Ignored one.\nQ?",
        )
    ]
    f = FakeLLMClient()
    assert asyncio.run(f.complete(prompt, "m")).text == "Cats purr [c1]. Dogs bark loudly [c2]."
    assert asyncio.run(f.complete(MSGS, "m")).text == "I could not find this in your documents."


def test_fake_failure_injection_after_n_tokens() -> None:
    f = FakeLLMClient("a b c d", fail_after_tokens=2)
    got: list[str] = []

    async def run() -> None:
        async for d in f.stream(MSGS, "m"):
            got.append(d.text)

    with pytest.raises(LLMProviderError):
        asyncio.run(run())
    assert got == ["a ", "b "]
