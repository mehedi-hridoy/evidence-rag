"""Before a refusal, chat reads the next passages once (ADR-0062)."""

from typing import Any
from uuid import UUID

import pytest
from chat_helpers import (
    RecordingLLM,
    fat_chunker,
    new_conversation,
    read_events,
    running,
    scalar,
    seed_index,
    send,
    wait_status,
)

from evidencerag.core.llm import Delta, LLMTimeoutError, Usage
from evidencerag.domain.answer import ABSTAIN_PHRASE, ABSTAIN_PHRASES

pytestmark = pytest.mark.integration


class Scripted(RecordingLLM):
    """Answers the nth request with the nth text, a few characters at a time."""

    def __init__(self, *texts: str) -> None:
        super().__init__()
        self.texts = list(texts)
        self.prompts: list[str] = []

    async def stream(self, messages: Any, model: str, **kwargs: Any) -> Any:
        self.last_messages = list(messages)
        self.prompts.append(messages[-1].content)
        text = self.texts[len(self.prompts) - 1]
        for at in range(0, len(text), 5):
            yield Delta(text=text[at : at + 5])
        yield Delta(finish_reason="stop", usage=Usage(100, 10), cost_usd=0.5)


def _collection(db_url: str) -> UUID:
    docs = [f"Note {i}. " + f"word{i} " * 60 for i in range(40)]
    return seed_index(db_url, docs=docs, chunker=fat_chunker(330, 200))


def _ask(db_url: str, llm: Scripted) -> dict[str, Any]:
    with running(db_url, llm=llm) as srv:
        client = srv.client()
        r = send(client, new_conversation(client, _collection(db_url)), "Which note has word7?")
        assert r.status_code == 202, r.text
        gid = r.json()["generation_id"]
        events = read_events(client, gid)
        wait_status(db_url, gid, {"completed"})
    stages = scalar(
        db_url,
        "SELECT t.stages FROM traces t JOIN generations g ON g.trace_id = t.id WHERE g.id = %s",
        gid,
    )
    return {"events": events, "stages": stages}


def _shown(got: dict[str, Any]) -> str:
    return "".join(f.data["text"] for f in got["events"] if f.event == "message.delta")


def test_a_refusal_is_not_shown_when_the_next_passages_answer(migrated_db_url: str) -> None:
    llm = Scripted(ABSTAIN_PHRASE, "It is note 7. [c1]")
    got = _ask(migrated_db_url, llm)
    assert _shown(got) == "It is note 7. [c1]"
    assert len(llm.prompts) == 2
    found = [f.data["chunks"] for f in got["events"] if f.event == "retrieval.completed"]
    first, second = ({c["chunk_id"] for c in chunks} for chunks in found)
    assert first and second and not first & second  # only passages the model has not read
    assert [c["marker"] for c in found[1]] == [f"c{i + 1}" for i in range(len(found[1]))]
    assert {c for c in got["stages"]["context"]["chunks"]} == second
    assert "fused" in got["stages"] and "bm25" in got["stages"]
    done = next(f.data for f in got["events"] if f.event == "message.completed")
    assert done["usage"] == {"input_tokens": 200, "output_tokens": 20}
    assert done["cost_usd"] == 1.0


def test_two_refusals_are_one_refusal(migrated_db_url: str) -> None:
    llm = Scripted(ABSTAIN_PHRASE, ABSTAIN_PHRASE)
    assert _shown(_ask(migrated_db_url, llm)) == ABSTAIN_PHRASE
    assert len(llm.prompts) == 2


def test_an_answer_is_streamed_whole_and_asked_once(migrated_db_url: str) -> None:
    llm = Scripted("I could not say more than this. [c1]")  # starts like the refusal
    assert _shown(_ask(migrated_db_url, llm)) == "I could not say more than this. [c1]"
    assert len(llm.prompts) == 1


def test_a_model_that_repeats_itself_is_stopped(migrated_db_url: str) -> None:
    got = _ask(migrated_db_url, Scripted("In January 2003. " * 200))
    assert len(_shown(got)) < 200
    done = next(f.data for f in got["events"] if f.event == "message.completed")
    assert done["finish_reason"] == "length"


def _chat(db_url: str, coll: UUID, llm: Scripted, question: str) -> dict[str, Any]:
    with running(db_url, llm=llm) as srv:
        client = srv.client()
        r = send(client, new_conversation(client, coll), question)
        gid = r.json()["generation_id"]
        events = read_events(client, gid)
        wait_status(db_url, gid, {"completed"})
    return {"events": events}


def test_a_question_in_another_language_is_translated_to_search_again(
    migrated_db_url: str,
) -> None:
    llm = Scripted(ABSTAIN_PHRASES["bn"], "Which note has word7?", "সাত নম্বর নোট। [c1]")
    got = _chat(migrated_db_url, _collection(migrated_db_url), llm, "কোন নোটে সাত আছে?")
    assert _shown(got) == "সাত নম্বর নোট। [c1]"
    second = [f.data for f in got["events"] if f.event == "retrieval.completed"][1]
    assert second["query"] == "Which note has word7?"
    previews = [c["preview"][:40] for c in second["candidates"]]
    assert any("word7 " in p for p in previews), previews  # the fake embedder ranks at random
    assert "কোন নোটে সাত আছে?" in llm.prompts[2]  # answered in the person's own words


def test_passages_name_their_file_when_there_are_several(migrated_db_url: str) -> None:
    llm = Scripted("It is there. [c1]")
    _chat(migrated_db_url, _collection(migrated_db_url), llm, "Which note has word7?")
    assert '[c1] (from "' in llm.prompts[0]
    one = seed_index(migrated_db_url, docs=["Only one file about locks."])
    llm = Scripted("It is there. [c1]")
    _chat(migrated_db_url, one, llm, "What is it about, exactly?")
    assert "(from " not in llm.prompts[0]


def test_a_failing_second_look_keeps_the_refusal(migrated_db_url: str) -> None:
    class Failing(Scripted):
        async def stream(self, messages: Any, model: str, **kwargs: Any) -> Any:
            if self.prompts:
                raise LLMTimeoutError("gone")
            async for delta in super().stream(messages, model, **kwargs):
                yield delta

    got = _ask(migrated_db_url, Failing(ABSTAIN_PHRASE))
    assert _shown(got) == ABSTAIN_PHRASE
    assert "fused" not in got["stages"]  # the trace is of the look that answered


def test_bangla_in_latin_letters_is_translated_first(migrated_db_url: str) -> None:
    llm = Scripted("Which note has word7?", "সাত নম্বর নোট। [c1]")
    got = _chat(migrated_db_url, _collection(migrated_db_url), llm, "word7 kon note e ache bolo")
    assert _shown(got) == "সাত নম্বর নোট। [c1]"
    found = [f.data for f in got["events"] if f.event == "retrieval.completed"]
    assert [f["query"] for f in found] == ["Which note has word7?"]
    assert "word7 kon note e ache bolo\n(It means: Which note has word7?)" in llm.prompts[1]
    assert "in Bangla script" in llm.last_messages[0].content
