"""The evaluation cache keys on the seed only when one is sent (ADR-0067)."""

import asyncio
from typing import Any

import pytest

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.core.llm import Completion, Delta, Message
from evidencerag.domain.answer import LLM_SEED

ASK = [Message(role="user", content="hi")]


class Store:
    def __init__(self) -> None:
        self.saved: dict[str, tuple[Any, Completion]] = {}

    async def get(self, key: str) -> Completion | None:
        found = self.saved.get(key)
        return found and found[1]

    async def put(self, key: str, request: Any, response: Completion) -> None:
        self.saved[key] = (request, response)


@pytest.mark.parametrize("suffix", ["", "repeat"])
@pytest.mark.parametrize(("send_seed", "keyed"), [(True, LLM_SEED), (False, None)])
def test_the_key_holds_what_was_sent(suffix: str, send_seed: bool, keyed: int | None) -> None:
    store = Store()
    client = CachedLLMClient(FakeLLMClient(), store, send_seed=send_seed)
    if suffix:
        client = client.with_namespace_suffix(suffix)

    async def twice() -> list[Delta]:
        await client.complete(ASK, "m")
        return [d async for d in client.stream(ASK, "m")]

    replayed = asyncio.run(twice())
    assert [request["seed"] for request, _ in store.saved.values()] == [keyed]
    assert replayed[-1].cache_hit
    assert {d.unseeded for d in replayed} == {not send_seed}
