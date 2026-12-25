"""Chat asks a second model when the first is full or down (ADR-0066)."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Coroutine
from functools import wraps
from typing import Any, cast

import pytest
from pydantic import ValidationError

from evidencerag.adapters.llm.factory import make_llm_clients
from evidencerag.adapters.llm.fallback import FallbackLLMClient
from evidencerag.core.llm import (
    Delta,
    LLMBadRequestError,
    LLMError,
    LLMProviderError,
    LLMRateLimitError,
    LLMTimeoutError,
    Message,
)
from evidencerag.settings import Settings

ASK = [Message(role="user", content="hi")]


def in_a_loop(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class Model:
    """Says ``text``, or fails, after ``before`` when given."""

    def __init__(self, text: str, error: LLMError | None = None, before: str = "") -> None:
        self.text, self.error, self.before = text, error, before
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.closed = 0

    async def stream(self, messages: Any, model: str, **options: Any) -> AsyncGenerator[Delta]:
        self.asked.append((model, options))
        try:
            if self.before:
                yield Delta(text=self.before)
            if self.error is not None:
                raise self.error
            yield Delta(text=self.text)
            yield Delta(finish_reason="stop")
        finally:
            self.closed += 1


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def _pair(first: Model, second: Model, clock: Clock | None = None) -> FallbackLLMClient:
    return FallbackLLMClient(
        cast(Any, first), cast(Any, second), "backup-model", clock=clock or Clock()
    )


@in_a_loop
async def test_the_first_model_answers_when_it_can() -> None:
    first, second = Model("one"), Model("two")
    done = await _pair(first, second).complete(ASK, "main")
    assert (done.text, done.model, second.asked) == ("one", "main", [])


@pytest.mark.parametrize("error", [LLMRateLimitError, LLMProviderError, LLMTimeoutError])
@in_a_loop
async def test_the_backup_answers_with_its_own_model(error: type[LLMError]) -> None:
    first, second = Model("one", error("no")), Model("two")
    done = await _pair(first, second).complete(ASK, "main", max_tokens=5)
    assert (done.text, done.model) == ("two", "backup-model")
    assert second.asked == [("backup-model", {"max_tokens": 5})]


@in_a_loop
async def test_a_bad_request_is_not_sent_twice() -> None:
    first, second = Model("one", LLMBadRequestError("no")), Model("two")
    with pytest.raises(LLMBadRequestError):
        await _pair(first, second).complete(ASK, "main")
    assert second.asked == []


@in_a_loop
async def test_an_answer_that_has_begun_is_never_continued_by_another_model() -> None:
    first, second = Model("", LLMProviderError("no"), before="The rent"), Model("two")
    seen = []
    with pytest.raises(LLMProviderError):
        async for delta in _pair(first, second).stream(ASK, "main"):
            seen.append(delta.text)
    assert (seen, second.asked) == (["The rent"], [])


@in_a_loop
async def test_after_a_rate_limit_the_first_model_rests_for_a_while() -> None:
    clock = Clock()
    first, second = Model("one", LLMRateLimitError("full")), Model("two")
    pair = _pair(first, second, clock)
    await pair.complete(ASK, "main")
    clock.now = 59.0
    await pair.complete(ASK, "main")
    assert len(first.asked) == 1
    first.error, clock.now = None, 60.0
    assert (await pair.complete(ASK, "main")).text == "one"


@in_a_loop
async def test_when_both_fail_the_error_of_the_backup_is_raised() -> None:
    pair = _pair(Model("", LLMProviderError("down")), Model("", LLMRateLimitError("full")))
    with pytest.raises(LLMRateLimitError):
        await pair.complete(ASK, "main")


@in_a_loop
async def test_stopping_closes_the_model_that_was_answering() -> None:
    second = Model("two", before="Th")
    stream = _pair(Model("", LLMRateLimitError("full")), second).stream(ASK, "main")
    await anext(stream)
    await stream.aclose()
    assert second.closed == 1


BACKUP: dict[str, Any] = {
    "llm_backup_base_url": "https://backup.example/v1",
    "llm_backup_api_key": "k",
    "llm_backup_model": "small",
}


@in_a_loop
async def test_only_chat_gets_the_backup() -> None:
    settings = Settings(_env_file=None, llm_provider="openai", llm_api_key="k", **BACKUP)
    clients = make_llm_clients(settings, cast(Any, None))
    assert isinstance(clients.raw, FallbackLLMClient)
    assert not isinstance(clients.http, FallbackLLMClient)
    assert cast(Any, clients.cached)._inner is clients.http
    for client in (clients.http, *clients.chat_http):
        assert client is not None
        await client.aclose()


@pytest.mark.parametrize("missing", list(BACKUP))
def test_a_half_configured_backup_is_refused(missing: str) -> None:
    given = {k: v for k, v in BACKUP.items() if k != missing}
    with pytest.raises(ValidationError, match="or none"):
        Settings(_env_file=None, **given)
