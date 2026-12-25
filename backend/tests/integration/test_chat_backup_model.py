"""A question asked while the first model is full is answered, and recorded, by the backup."""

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

from evidencerag.adapters.llm.fallback import FallbackLLMClient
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
