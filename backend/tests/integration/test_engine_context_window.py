"""ADR-0047 in the engine and chat: history trim accounting, overflow, the output reserve."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

import pytest
from chat_helpers import (
    RecordingLLM,
    new_conversation,
    read_events,
    running,
    seed_index,
    send,
    wait_status,
)

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage.db import create_pool
from evidencerag.core.context import GENERATION_RESERVE_TOKENS, prompt_tokens, render_prompt
from evidencerag.domain.conversation import Turn
from evidencerag.services.config import ChatSetup, load_chat_config
from evidencerag.services.engine import EngineDeps, EngineResult, answer_once
from evidencerag.services.errors import ContextWindowExceeded, EngineError
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

QUESTION = "How do path parameters work?"
HISTORY = tuple(
    Turn(role="user" if i % 2 == 0 else "assistant", text=f"{i} " + "x" * 398, id=UUID(int=i + 1))
    for i in range(4)
)  # 4 turns of 400 chars = 100 estimated tokens each, inside the default history cap


def _answer(
    db_url: str,
    coll: UUID,
    llm: RecordingLLM,
    *,
    num_ctx: int,
    history: Sequence[Turn] = HISTORY,
    max_output_tokens: int = 600,
) -> EngineResult:
    async def main() -> EngineResult:
        pool = create_pool(db_url)
        await pool.open()
        try:
            settings = Settings(database_url=db_url, embedder="fake")
            config_id = await ChatSetup(pool, settings).ensure()
            async with pool.connection() as conn:
                build = await builds_repo.get_active(conn, coll)
                assert build is not None
                config = await load_chat_config(conn, config_id)
            deps = EngineDeps(pool=pool, query_embedder=FakeEmbedder(), llm=llm, num_ctx=num_ctx)
            return await answer_once(
                deps,
                origin="eval",
                config=replace(config, max_output_tokens=max_output_tokens, rewrite_enabled=None),
                build=build,
                question=QUESTION,
                history=history,
            )
        finally:
            await pool.close()

    return asyncio.run(main())


def _window_for_two_turns(db_url: str, coll: UUID) -> int:
    """The smallest num_ctx that holds the evidence and the two newest turns."""
    full = _answer(db_url, coll, RecordingLLM(), num_ctx=100_000)
    assert full.prepared.context.history_turns == 4
    prompt = render_prompt(HISTORY[2:], full.prepared.chunks, QUESTION)
    return GENERATION_RESERVE_TOKENS + prompt_tokens(prompt)


def test_small_window_trims_history_and_records_it(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    num_ctx = _window_for_two_turns(migrated_db_url, coll)
    llm = RecordingLLM()

    context = _answer(migrated_db_url, coll, llm, num_ctx=num_ctx).prepared.context

    assert context.history_turns == 2
    assert context.dropped_turns == 2
    assert context.dropped_message_ids == (str(UUID(int=1)), str(UUID(int=2)))
    assert [m.content for m in llm.last_messages[1:-1]] == [t.text for t in HISTORY[2:]]


def test_large_max_output_tokens_widens_the_reserve(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    num_ctx = _window_for_two_turns(migrated_db_url, coll)

    res = _answer(
        migrated_db_url,
        coll,
        RecordingLLM(),
        num_ctx=num_ctx,
        max_output_tokens=GENERATION_RESERVE_TOKENS + 100,  # exactly one 100-token turn more
    )

    assert res.prepared.context.history_turns == 1
    assert res.prepared.context.dropped_turns == 3


def test_evidence_overflow_raises_without_an_llm_call(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM()

    with pytest.raises(ContextWindowExceeded) as raised:
        _answer(migrated_db_url, coll, llm, num_ctx=1025, history=())

    assert isinstance(raised.value, EngineError)
    assert llm.calls == 0


def test_chat_reports_overflow_as_context_overflow(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM()
    small = {"chat_budget_tokens": 256, "chat_max_output_tokens": 64}  # must fit num_ctx
    with running(migrated_db_url, llm=llm, llm_num_ctx=1025, **small) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv, QUESTION).json()["generation_id"])
        live = read_events(client, gid)[-1]
        assert wait_status(migrated_db_url, gid, {"failed"}) == "failed"
        replayed = read_events(client, gid)[-1]
    for event in (live, replayed):
        assert event.event == "generation.failed"
        assert event.data["code"] == "context_overflow"
        assert event.data["retryable"] is False
    assert llm.calls == 0
