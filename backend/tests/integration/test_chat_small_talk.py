"""Small talk in chat (ADR-0050): fixed reply, no retrieval, no model, no verifier."""

import asyncio
from collections.abc import Sequence
from typing import Any

import httpx
import pytest
from chat_helpers import (
    Frame,
    RecordingLLM,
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
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.core.small_talk import match_small_talk
from evidencerag.domain.answer import ABSTAIN_PHRASES
from evidencerag.services.config import ChatSetup, load_chat_config
from evidencerag.services.engine import EngineDeps, answer_once
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

GENERATION_EVENTS = [
    "generation.started",
    "message.delta",
    "message.completed",
    "verification.completed",
]


class NoLLM(RecordingLLM):
    async def stream(self, messages: Any, model: str, **kwargs: Any) -> Any:
        raise AssertionError("the model must not be called")
        yield  # pragma: no cover


class NoEmbedder(FakeEmbedder):
    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        raise AssertionError("the embedder must not be called")


def _say(client: httpx.Client, conv: str, content: str) -> tuple[dict[str, Any], list[Frame]]:
    r = send(client, conv, content)
    assert r.status_code == 202, r.text
    body: dict[str, Any] = r.json()
    return body, read_events(client, body["generation_id"])


def _text(frames: list[Frame]) -> str:
    return "".join(f.data["text"] for f in frames if f.event == "message.delta")


def _reply(message: str) -> str:
    talk = match_small_talk(message)
    assert talk is not None
    return talk.reply


def test_no_retrieval_no_model_and_the_stored_turn(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm=NoLLM(), embedder=NoEmbedder(), verifier="fake") as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        body, frames = _say(client, conv, "hi")
        assert [f.event for f in frames] == GENERATION_EVENTS
        assert _text(frames) == _reply("hi")
        assert frames[-2].data["finish_reason"] == "small_talk"
        gid = body["generation_id"]
        wait_status(migrated_db_url, gid, {"completed"})

        stages = scalar(
            migrated_db_url,
            "SELECT t.stages FROM traces t JOIN generations g ON g.trace_id = t.id WHERE g.id = %s",
            gid,
        )
        assert list(stages) == ["generate"]
        assert stages["generate"]["finish_reason"] == "small_talk"
        assert stages["generate"]["model"] == "none"
        assert stages["generate"].get("seed") is None
        assert scalar(migrated_db_url, "SELECT count(*) FROM llm_calls") == 0
        assert scalar(migrated_db_url, "SELECT count(*) FROM citations") == 0
        assert client.get(f"/conversations/{conv}").json()["title"] is None

        again = client.post(f"/messages/{body['assistant_message_id']}/regenerate")
        assert again.status_code == 202, again.text
        assert _text(read_events(client, again.json()["generation_id"])) == _reply("hi")


def test_next_question_is_a_first_turn_and_titles_the_chat(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM()
    with running(migrated_db_url, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        _say(client, conv, "hi")
        question = "How do path parameters work?"
        body, frames = _say(client, conv, question)
        assert "retrieval.completed" in [f.event for f in frames]
        wait_status(migrated_db_url, body["generation_id"], {"completed"})
        assert client.get(f"/conversations/{conv}").json()["title"] == question
        rewrite = scalar(
            migrated_db_url,
            "SELECT t.stages->'rewrite' FROM traces t JOIN generations g ON g.trace_id = t.id"
            " WHERE g.id = %s",
            body["generation_id"],
        )
        assert rewrite is None or rewrite["skipped"] is True
        prompt = "\n".join(m.content for m in llm.last_messages)
        assert _reply("hi") not in prompt
        assert not any(m.content == "hi" for m in llm.last_messages)


@pytest.mark.parametrize(
    ("earlier", "message"),
    [
        (["নদী কোথায়?", "সিলেটে কোন নদী আছে?"], "hi"),
        (["নদী কোথায়?"], "can you tell me your name"),
        (["How do path parameters work?"], "তোমার নাম কি"),
    ],
)
def test_reply_language_comes_from_the_message_and_is_never_flagged(
    migrated_db_url: str, earlier: list[str], message: str
) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, verifier="fake") as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        for question in earlier:
            body, _ = _say(client, conv, question)
            wait_status(migrated_db_url, body["generation_id"], {"completed"})
        body, frames = _say(client, conv, message)
        expected = _reply(message)
        assert _text(frames) == expected and expected not in ABSTAIN_PHRASES.values()
        final = frames[-1].data
        assert "error" not in final
        assert [s["verdict"] for s in final["sentences"]] == [None] * len(final["sentences"])
        assert all(s["chunk_id"] is None for s in final["sentences"])
        wait_status(migrated_db_url, body["generation_id"], {"completed"})

        shown = client.get(f"/conversations/{conv}/messages").json()["items"][-1]["generation"]
        assert (shown["text"], shown["finish_reason"], shown["citations"]) == (
            expected,
            "small_talk",
            [],
        )
        replay = read_events(client, body["generation_id"], last_event_id=frames[-2].id)
        assert [s["verdict"] for s in replay[-1].data["sentences"]] == [None] * len(
            final["sentences"]
        )


def test_greeting_with_a_question_goes_through_normal_answering(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM()
    with running(migrated_db_url, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        _, frames = _say(client, conv, "hi, which river flows through Sylhet?")
        assert "retrieval.completed" in [f.event for f in frames]
        assert llm.calls == 1


def test_evaluation_still_retrieves_for_a_greeting(migrated_db_url: str) -> None:
    """The check lives in the chat service only: ``answer_once`` treats "hi" as a question."""
    coll = seed_index(migrated_db_url)

    async def go() -> None:
        pool = create_pool(migrated_db_url)
        await pool.open()
        try:
            settings = Settings(database_url=migrated_db_url, embedder="fake")
            config_id = await ChatSetup(pool, settings).ensure()
            async with pool.connection() as conn:
                build = await builds_repo.get_active(conn, coll)
                assert build is not None
                config = await load_chat_config(conn, config_id)
            llm = FakeLLMClient()
            deps = EngineDeps(pool=pool, query_embedder=FakeEmbedder(), llm=llm)
            res = await answer_once(
                deps, origin="eval", config=config, build=build, question="hi", history=()
            )
            assert res.prepared.chunks and llm.calls == 1
            assert res.answered.finish_reason != "small_talk"
        finally:
            await pool.close()

    asyncio.run(go())
    assert rows(migrated_db_url, "SELECT 1 FROM generations") == []
