"""A failing verifier never fails the answer (ADR-0038 §7), and Answered.cache_hit is wired."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import replace

import pytest
from chat_helpers import (
    new_conversation,
    read_events,
    rows,
    running,
    scalar,
    seed_index,
    send,
    wait_status,
)

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage.db import create_pool
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, LlmCallRecord, VerifyOutcome
from evidencerag.services.config import ChatSetup, load_chat_config
from evidencerag.services.engine import EngineDeps, answer_once
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

CALL = LlmCallRecord(
    stage="verify", model="m", prompt_hash="h" * 64, input_tokens=1, output_tokens=1,
    ms=1.0, cost_usd=0.0, cache_hit=False,
)  # fmt: skip


class Broken:
    name = "broken"
    identity: Mapping[str, object] = {}

    def __init__(self, outcome: VerifyOutcome | None) -> None:
        self.outcome = outcome

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> VerifyOutcome:
        if self.outcome is None:
            raise RuntimeError("boom")
        return self.outcome


def _run(db_url: str, outcome: VerifyOutcome | None) -> str:
    coll = seed_index(db_url)
    with running(db_url, verifier="fake") as srv:
        deps = srv.app.state.engine_deps
        srv.app.state.engine_deps = replace(deps, verifier=Broken(outcome))
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv, "How do path parameters work?").json()["generation_id"])
        final = read_events(client, gid)[-1]
        assert final.event == "verification.completed"
        assert final.data["error"] == "verifier_unavailable"
        assert wait_status(db_url, gid, {"completed"}) == "completed"
        got = rows(db_url, "SELECT verdict FROM citations WHERE generation_id = %s", gid)
        assert got and all(r[0] is None for r in got)
        return gid


def _verify_stage(db_url: str, gid: str) -> dict[str, object] | None:
    stages = scalar(
        db_url,
        "SELECT t.stages FROM traces t JOIN generations g ON g.trace_id = t.id WHERE g.id = %s",
        gid,
    )
    return stages.get("verify")  # type: ignore[no-any-return]


def test_raising_verifier_completes_the_answer(migrated_db_url: str) -> None:
    gid = _run(migrated_db_url, None)
    n = scalar(
        migrated_db_url,
        "SELECT count(*) FROM llm_calls c JOIN generations g ON g.trace_id = c.trace_id"
        " WHERE g.id = %s AND c.stage = 'verify'",
        gid,
    )
    assert n == 0
    assert _verify_stage(migrated_db_url, gid) is None  # ADR-0046: failure or timeout, no stage


def test_parse_error_completes_and_records_the_verify_call(migrated_db_url: str) -> None:
    gid = _run(migrated_db_url, VerifyOutcome(verdicts=None, error="parse_error", call=CALL))
    n = scalar(
        migrated_db_url,
        "SELECT count(*) FROM llm_calls c JOIN generations g ON g.trace_id = c.trace_id"
        " WHERE g.id = %s AND c.stage = 'verify'",
        gid,
    )
    assert n == 1
    stage = _verify_stage(migrated_db_url, gid)
    assert stage is not None and stage["error"] == "parse_error"  # ADR-0046: a result, so a stage


class ReplayedLLM(FakeLLMClient):
    async def stream(self, messages, model, **kw):  # type: ignore[no-untyped-def]
        async for d in super().stream(messages, model, **kw):
            yield replace(d, cache_hit=True) if d.finish_reason is not None else d


def test_answered_cache_hit_follows_the_final_delta(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)

    async def go(llm: FakeLLMClient) -> bool:
        pool = create_pool(migrated_db_url)
        await pool.open()
        try:
            settings = Settings(database_url=migrated_db_url, embedder="fake")
            config_id = await ChatSetup(pool, settings).ensure()
            async with pool.connection() as conn:
                build = await builds_repo.get_active(conn, coll)
                assert build is not None
                config = await load_chat_config(conn, config_id)
            deps = EngineDeps(pool=pool, query_embedder=FakeEmbedder(), llm=llm)
            res = await answer_once(
                deps, origin="eval", config=config, build=build,
                question="How do path parameters work?", history=(),
            )  # fmt: skip
            assert res.answered.finish_reason != "no_context"
            return res.answered.cache_hit
        finally:
            await pool.close()

    assert asyncio.run(go(ReplayedLLM())) is True
    assert asyncio.run(go(FakeLLMClient())) is False
