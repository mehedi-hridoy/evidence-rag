"""A message that is not about the files gets a general answer (ADR-0065)."""

import json
from typing import Any

import pytest
from chat_helpers import (
    new_conversation,
    read_events,
    running,
    scalar,
    seed_index,
    send,
    wait_status,
)
from test_chat_second_look import Scripted, _shown

from evidencerag.core.llm import LLMTimeoutError
from evidencerag.domain.answer import ABSTAIN_PHRASE

pytestmark = pytest.mark.integration


def _ask(
    db_url: str, monkeypatch: pytest.MonkeyPatch, llm: Scripted, *questions: str, below: str = "1"
) -> dict[str, Any]:
    """The fake embedder ranks at random, so ``below`` 1 always asks the router and 0 never."""
    monkeypatch.setenv("EVIDENCERAG_GENERAL_BELOW", below)
    coll = seed_index(db_url, docs=["The lease ends in May. The rent is 900 euros."])
    with running(db_url, llm=llm) as srv:
        client = srv.client()
        conversation = new_conversation(client, coll)
        for question in questions:
            gid = send(client, conversation, question).json()["generation_id"]
            events = read_events(client, gid)
            wait_status(db_url, gid, {"completed"})
    stages = scalar(
        db_url,
        "SELECT t.stages FROM traces t JOIN generations g ON g.trace_id = t.id WHERE g.id = %s",
        gid,
    )
    return {"events": events, "stages": stages}


def _event(got: dict[str, Any], name: str) -> dict[str, Any]:
    return next(f.data for f in got["events"] if f.event == name)


def test_a_general_message_is_answered_without_passages(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("GENERAL", "Paris is the capital of France.")
    got = _ask(migrated_db_url, monkeypatch, llm, "What is the capital of France?")
    assert _shown(got) == "Paris is the capital of France."
    assert _event(got, "message.completed")["finish_reason"] == "general"
    assert _event(got, "retrieval.completed")["chunks"] == []
    assert got["stages"]["context"]["chunks"] == []
    assert "verify" not in got["stages"]
    assert "rent" not in json.dumps([m.content for m in llm.last_messages])
    checked = _event(got, "verification.completed")["sentences"]
    assert all(s["verdict"] in (None, "uncited") for s in checked)


@pytest.mark.parametrize("verdict", ["FILES", "no idea"])
def test_otherwise_the_files_are_searched(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    llm = Scripted(verdict, "It ends in May. [c1]")
    got = _ask(migrated_db_url, monkeypatch, llm, "When does the lease end?")
    assert _event(got, "message.completed")["finish_reason"] == "stop"
    assert len(_event(got, "retrieval.completed")["chunks"]) > 0


def test_a_good_match_does_not_ask_the_router(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("It ends in May. [c1]")
    got = _ask(migrated_db_url, monkeypatch, llm, "When does the lease end?", below="0")
    assert _shown(got) == "It ends in May. [c1]"


def test_a_failing_router_searches_the_files(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Failing(Scripted):
        async def complete(self, *args: Any, **kwargs: Any) -> Any:
            raise LLMTimeoutError("no answer")

    got = _ask(migrated_db_url, monkeypatch, Failing("It ends in May. [c1]"), "When does it end?")
    assert _shown(got) == "It ends in May. [c1]"


def test_a_follow_up_sees_the_general_answer(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("GENERAL", "Ada was a mathematician.", "GENERAL", "In 1815.")
    got = _ask(migrated_db_url, monkeypatch, llm, "Who was Ada?", "when was she born")
    assert _shown(got) == "In 1815."
    assert [m.content for m in llm.last_messages[1:]] == [
        "Who was Ada?",
        "Ada was a mathematician.",
        "when was she born",
    ]


def test_a_word_of_the_files_outweighs_the_router(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("GENERAL", "It is 900 euros. [c1]")
    got = _ask(migrated_db_url, monkeypatch, llm, "What is the rent?")
    assert _event(got, "message.completed")["finish_reason"] == "stop"


def test_when_the_files_then_have_nothing_the_answer_is_general(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("GENERAL", ABSTAIN_PHRASE, "Rent is money paid for the use of something.")
    got = _ask(migrated_db_url, monkeypatch, llm, "What is rent?")
    assert _shown(got) == "Rent is money paid for the use of something."
    searches = [f.data["general"] for f in got["events"] if f.event == "retrieval.completed"]
    assert searches == [False, True]
    assert _event(got, "message.completed")["finish_reason"] == "general"


def test_general_answers_are_not_shown_beside_passages(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("GENERAL", "Ada was a mathematician.", "FILES", "It ends in May. [c1]")
    got = _ask(migrated_db_url, monkeypatch, llm, "Who was Ada?", "When does the lease end?")
    assert "Ada" not in json.dumps([m.content for m in llm.last_messages])
    assert got["stages"]["context"]["dropped_turns"] == 2


def test_a_failed_general_answer_is_still_marked(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Failing(Scripted):
        async def stream(self, messages: Any, model: str, **kwargs: Any) -> Any:
            async for delta in super().stream(messages, model, **kwargs):
                if len(self.prompts) == 2 and delta.finish_reason is not None:
                    raise LLMTimeoutError("no answer")
                yield delta

    monkeypatch.setenv("EVIDENCERAG_GENERAL_BELOW", "1")
    coll = seed_index(migrated_db_url, docs=["The lease ends in May."])
    with running(migrated_db_url, llm=Failing("GENERAL", "Paris is")) as srv:
        client = srv.client()
        gid = send(client, new_conversation(client, coll), "Capital of France?").json()[
            "generation_id"
        ]
        read_events(client, gid)
        wait_status(migrated_db_url, gid, {"failed"})
    reason = scalar(migrated_db_url, "SELECT finish_reason FROM generations WHERE id = %s", gid)
    assert reason == "general"


def test_the_router_decides_about_a_bare_name(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted("GENERAL", "Ada Lovelace was a mathematician.")
    got = _ask(migrated_db_url, monkeypatch, llm, "ada lovelace")
    assert _event(got, "message.completed")["finish_reason"] == "general"


@pytest.mark.parametrize(
    "question", ["pets allowed", "pets allowed?", "কুকুর রাখা যাবে?", "can I keep a dog?"]
)
def test_when_the_router_says_files_a_refusal_stands(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch, question: str
) -> None:
    llm = Scripted("FILES", *[ABSTAIN_PHRASE] * 3)
    got = _ask(migrated_db_url, monkeypatch, llm, question)
    assert _event(got, "message.completed")["finish_reason"] == "stop"
    assert all(not f.data["general"] for f in got["events"] if f.event == "retrieval.completed")


def test_with_routing_off_a_bare_name_is_only_searched(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = Scripted(ABSTAIN_PHRASE, ABSTAIN_PHRASE)
    got = _ask(migrated_db_url, monkeypatch, llm, "ada lovelace", below="0")
    assert _shown(got) == ABSTAIN_PHRASE
