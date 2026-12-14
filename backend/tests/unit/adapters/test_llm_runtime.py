"""ADR-0041: reasoning_effort, response_format and the fixed seed through adapter and cache."""

import asyncio
import json
from typing import Any

import httpx

from evidencerag.adapters.llm.cache import CachedLLMClient, request_key
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.llm.openai_compat import OpenAICompatClient
from evidencerag.core.llm import Completion, Message
from evidencerag.domain.answer import LLM_SEED

MSGS = [Message("user", "hi")]
SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "v", "schema": {"type": "object"}},
}
_OK = (
    b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":null}]}\n\n'
    b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
    b"data: [DONE]\n\n"
)

# Keys computed with the code before these fields existed (git 7a06b6c). They must not move.
LEGACY_KEY_FULL = "b1092bc81bca9aa8414cb6470315f35680e2bf0150853353b0b39a594d46a067"
LEGACY_KEY_MIN = "008f7cc04c52b393f27e5b97188f5e6a3c571ffb681301306d5f6bef2f2fcd08"


def _bodies(**kw: Any) -> tuple[list[dict[str, Any]], OpenAICompatClient]:
    seen: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(json.loads(req.content))
        return httpx.Response(200, content=_OK)

    c = OpenAICompatClient("http://llm/v1", "k", transport=httpx.MockTransport(handler), **kw)
    return seen, c


def test_request_body_carries_reasoning_effort_and_seed() -> None:
    seen, c = _bodies(reasoning_effort="none")
    asyncio.run(c.complete(MSGS, "m", response_format=SCHEMA))
    assert seen[0]["reasoning_effort"] == "none"
    assert seen[0]["seed"] == LLM_SEED == 42
    assert seen[0]["response_format"] == SCHEMA


def test_body_omits_unset_fields() -> None:
    seen, c = _bodies()
    asyncio.run(c.complete(MSGS, "m"))
    assert "reasoning_effort" not in seen[0] and "response_format" not in seen[0]


def test_explicit_seed_wins() -> None:
    seen, c = _bodies()
    asyncio.run(c.complete(MSGS, "m", seed=7))
    assert seen[0]["seed"] == 7


def test_cache_keys_unchanged_when_new_fields_unset() -> None:
    msgs = [Message("system", "s"), Message("user", "hi")]
    full, _ = request_key(msgs, "m", 0.0, 120, 42, "openai:http://x/v1")
    assert full == LEGACY_KEY_FULL
    assert request_key(MSGS, "m", 0.0, None, None)[0] == LEGACY_KEY_MIN


def test_cache_keys_change_when_fields_set() -> None:
    base = request_key(MSGS, "m", 0.0, None, None)[0]
    with_rf = request_key(MSGS, "m", 0.0, None, None, response_format=SCHEMA)[0]
    with_re = request_key(MSGS, "m", 0.0, None, None, reasoning_effort="none")[0]
    assert len({base, with_rf, with_re}) == 3


class _Store:
    def __init__(self) -> None:
        self.d: dict[str, Completion] = {}

    async def get(self, key: str) -> Completion | None:
        return self.d.get(key)

    async def put(self, key: str, request: Any, response: Completion) -> None:
        self.d[key] = response


def test_cached_client_separates_response_formats() -> None:
    inner = FakeLLMClient("a")
    cached = CachedLLMClient(inner, _Store(), reasoning_effort="none")

    async def go() -> list[bool]:
        r = [
            await cached.complete(MSGS, "m"),
            await cached.complete(MSGS, "m"),
            await cached.complete(MSGS, "m", response_format=SCHEMA),
        ]
        return [x.cache_hit for x in r]

    assert asyncio.run(go()) == [False, True, False]


def test_reasoning_effort_is_part_of_the_cache_identity() -> None:
    k_none = request_key(MSGS, "m", 0.0, None, None, reasoning_effort="none")[0]
    k_low = request_key(MSGS, "m", 0.0, None, None, reasoning_effort="low")[0]
    assert k_none != k_low

    store = _Store()  # a thinking-on response must not be replayed to a thinking-off client
    on = CachedLLMClient(FakeLLMClient("thought"), store, reasoning_effort="low")
    off = CachedLLMClient(FakeLLMClient("direct"), store, reasoning_effort="none")

    async def go() -> tuple[str, bool]:
        await on.complete(MSGS, "m")
        r = await off.complete(MSGS, "m")
        return r.text, r.cache_hit

    assert asyncio.run(go()) == ("direct", False)
