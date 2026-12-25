import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.context import system_prompt
from evidencerag.core.llm import LLMBadRequestError, LLMProviderError, LLMTimeoutError
from evidencerag.domain.pipeline import DEFAULTS, normalized_config_hash
from evidencerag.services import config as config_service
from evidencerag.services import warmup as warmup_service
from evidencerag.services.warmup import warm_up
from evidencerag.settings import Settings


def default_body(monkeypatch: pytest.MonkeyPatch, **overrides: Any) -> dict[str, Any]:
    insert = AsyncMock()
    monkeypatch.setattr(config_service.repo, "insert_or_get", insert)
    settings = Settings(_env_file=None, llm_model="gpt-4o-mini", **overrides)
    pool = MagicMock()
    pool.connection.return_value.__aenter__.return_value = MagicMock()  # .transaction() is sync
    asyncio.run(config_service.ensure_default_chat_config(pool, settings))
    body: dict[str, Any] = insert.await_args.kwargs["body"]
    return body


@pytest.fixture(autouse=True)
def _no_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVIDENCERAG_CHAT_BUDGET_TOKENS", raising=False)
    monkeypatch.delenv("EVIDENCERAG_CHAT_MAX_OUTPUT_TOKENS", raising=False)


def test_default_config_hash_is_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None)
    assert (s.chat_budget_tokens, s.chat_max_output_tokens) == (
        DEFAULTS["budget_tokens"],
        DEFAULTS["max_output_tokens"],
    )
    _, digest = normalized_config_hash(default_body(monkeypatch))
    # Computed from the code before the settings existed.
    assert digest == "dd96b657a1a355c0c42eb6cb4aeaa391a45d03decd19016fd51bedc23310bb53"


def test_settings_reach_the_default_config(monkeypatch: pytest.MonkeyPatch) -> None:
    body = default_body(monkeypatch, chat_budget_tokens=1000, chat_max_output_tokens=300)
    assert (body["budget_tokens"], body["max_output_tokens"]) == (1000, 300)


@pytest.mark.parametrize("field", ["chat_budget_tokens", "chat_max_output_tokens"])
def test_lower_bounds(field: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: 10})  # type: ignore[arg-type]


def test_budget_and_output_must_fit_the_context_window() -> None:
    Settings(_env_file=None, llm_num_ctx=2601)  # 2000 + 600 < 2601
    with pytest.raises(ValidationError, match="must be below EVIDENCERAG_LLM_NUM_CTX"):
        Settings(_env_file=None, llm_num_ctx=2600)


def test_warm_up_retries_until_the_llm_is_up() -> None:
    llm, sleep = AsyncMock(), AsyncMock()
    llm.complete.side_effect = [LLMProviderError("down"), LLMProviderError("down"), None]
    asyncio.run(warm_up(FakeEmbedder(), llm, "m", sleep=sleep))
    assert [c.args[0] for c in sleep.await_args_list] == [2.0, 4.0]
    assert llm.complete.await_count == 3


def test_warm_up_gives_up_after_two_minutes() -> None:
    llm, sleep = AsyncMock(), AsyncMock()
    llm.complete.side_effect = LLMProviderError("down")
    asyncio.run(warm_up(FakeEmbedder(), llm, "m", sleep=sleep))
    assert sum(c.args[0] for c in sleep.await_args_list) == 120


@pytest.mark.parametrize("error", [LLMBadRequestError("no"), LLMTimeoutError("slow")])
def test_warm_up_does_not_retry(error: Exception) -> None:
    llm, sleep = AsyncMock(), AsyncMock()
    llm.complete.side_effect = error
    asyncio.run(warm_up(FakeEmbedder(), llm, "m", sleep=sleep))
    sleep.assert_not_awaited()


def test_llm_warm_up_has_an_overall_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(warmup_service, "_LLM_DEADLINE_S", 0.05)
    llm, local = AsyncMock(), AsyncMock()
    local.name = "mnli"

    async def hang(*args: Any, **kwargs: Any) -> None:
        await asyncio.Event().wait()

    llm.complete.side_effect = hang
    asyncio.run(warm_up(FakeEmbedder(), llm, "m", [local]))
    local.verify.assert_awaited_once()


def test_validation_errors_do_not_print_secrets() -> None:
    with pytest.raises(ValidationError) as raised:
        Settings(_env_file=None, access_keys="s3cret-access-key", llm_num_ctx=2000)
    assert "s3cret-access-key" not in str(raised.value)


def test_warm_up_loads_local_verifiers_after_the_llm() -> None:
    order: list[str] = []
    llm, local, remote = AsyncMock(), AsyncMock(), AsyncMock()
    local.name, remote.name = "mnli", "llm"
    llm.complete.side_effect = lambda *a, **k: order.append("llm")
    local.verify.side_effect = lambda *a: order.append("verifier")
    asyncio.run(warm_up(FakeEmbedder(), llm, "m", [local, remote]))
    assert order == ["llm", "verifier"]
    remote.verify.assert_not_awaited()


def test_warm_up_embeds_and_sends_one_token_with_the_chat_system_prompt() -> None:
    embedder, llm = AsyncMock(), AsyncMock()
    asyncio.run(warm_up(embedder, llm, "m"))
    embedder.embed.assert_awaited_once()
    messages, model = llm.complete.await_args.args
    assert model == "m"
    assert messages[0].content == system_prompt("What is this?")
    assert llm.complete.await_args.kwargs["max_tokens"] == 1


def test_warm_up_swallows_failures_and_still_tries_the_llm() -> None:
    embedder, llm = AsyncMock(), AsyncMock()
    embedder.embed.side_effect = RuntimeError("no model")
    llm.complete.side_effect = RuntimeError("no runtime")
    asyncio.run(warm_up(embedder, llm, "m"))
    llm.complete.assert_awaited_once()


def test_warm_up_without_llm_only_embeds() -> None:
    asyncio.run(warm_up(FakeEmbedder(), None, "m"))
