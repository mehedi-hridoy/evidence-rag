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
