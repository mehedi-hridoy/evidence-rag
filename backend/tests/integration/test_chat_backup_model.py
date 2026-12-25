"""A question asked while the first model is full is answered, and recorded, by the backup."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from chat_helpers import (
    RecordingLLM,
    new_conversation,
    read_events,
    rows,
    running,
    seed_index,
    send,
)

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.llm.fallback import FallbackLLMClient
from evidencerag.core.embedding import EmbeddingServiceError, EmbedKind, Vector
from evidencerag.core.llm import LLMRateLimitError

pytestmark = pytest.mark.integration


class FullLLM(RecordingLLM):
    async def stream(self, messages: Any, model: str, **kwargs: Any) -> Any:
        raise LLMRateLimitError("full")
        yield  # pragma: no cover


def test_the_record_names_the_model_that_answered(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm: Any = FallbackLLMClient(FullLLM(), RecordingLLM(), "backup-model")
    with running(migrated_db_url, llm=llm, verifier="fake") as srv:
        client = srv.client()
        r = send(client, new_conversation(client, coll))
        assert r.status_code == 202, r.text
        events = [f.event for f in read_events(client, r.json()["generation_id"])]
    assert "message.completed" in events
    assert rows(migrated_db_url, "SELECT stage, model FROM llm_calls") == [
        ("generate", "backup-model")
    ]


class Unseeded(RecordingLLM):
    async def stream(self, messages: Any, model: str, **kwargs: Any) -> Any:
        async for delta in super().stream(messages, model, **kwargs):
            yield replace(delta, unseeded=True)


@pytest.mark.parametrize(("llm", "recorded"), [(RecordingLLM, True), (Unseeded, False)])
def test_the_trace_holds_a_seed_only_when_one_was_sent(
    migrated_db_url: str, llm: type[RecordingLLM], recorded: bool
) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm=llm(), verifier="fake") as srv:
        client = srv.client()
        r = send(client, new_conversation(client, coll))
        read_events(client, r.json()["generation_id"])
    [(stage,)] = rows(migrated_db_url, "SELECT stages->'generate' FROM traces")
    assert ("seed" in stage) is recorded


class DownEmbedder(FakeEmbedder):
    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        raise EmbeddingServiceError("the embedding service returned 503")


def test_when_search_is_down_the_message_says_to_try_again(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(
        migrated_db_url, llm=RecordingLLM(), embedder=DownEmbedder(), verifier="fake"
    ) as srv:
        client = srv.client()
        r = send(client, new_conversation(client, coll))
        last = read_events(client, r.json()["generation_id"])[-1]
    assert "search_unavailable" in str(last.data)
    assert "'retryable': True" in str(last.data)
