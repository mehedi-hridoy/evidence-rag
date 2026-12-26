"""verification.completed carries per-sentence verdicts; citations persist them (ANS-4/5)."""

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

from evidencerag.adapters.llm.fake import FakeLLMClient

pytestmark = pytest.mark.integration


def test_event_has_verdicts_and_reload_returns_them(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = FakeLLMClient(answer="Path parameters capture values from the [c1].")
    with running(migrated_db_url, verifier="fake", llm=llm) as srv:  # type: ignore[arg-type]
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv, "How do path parameters work?").json()["generation_id"])
        frames = read_events(client, gid)
        final = frames[-1]
        assert final.event == "verification.completed"
        assert final.data["verifier"] == "fake" and "error" not in final.data
        sentences = final.data["sentences"]
        assert sentences and all(s["verdict"] == "supported" for s in sentences)
        assert all(s["chunk_id"] for s in sentences)  # the answer quotes passage c1
        wait_status(migrated_db_url, gid, {"completed"})

        gen = client.get(f"/conversations/{conv}/messages").json()["items"][1]["generation"]
        assert gen["citations"] and {c["verdict"] for c in gen["citations"]} == {"supported"}

        # A late subscriber is replayed the verdicts from the citation rows.
        again = read_events(client, gid, last_event_id=frames[-2].id)
        assert [s["verdict"] for s in again[-1].data["sentences"]] == ["supported"] * len(sentences)

        stages = scalar(
            migrated_db_url,
            "SELECT t.stages FROM traces t JOIN generations g ON g.trace_id = t.id WHERE g.id = %s",
            gid,
        )
        verify = stages["verify"]  # ADR-0046: written once with the trace, never updated
        assert verify["verifier"] == "fake"
        assert verify["language"] == "en" and verify["context_languages"] == ["en"]
        assert "error" not in verify


def test_uncited_sentence_gets_sentinel_row_and_flag(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = FakeLLMClient(answer="Plain claim with no citation.")
    with running(migrated_db_url, verifier="fake", llm=llm) as srv:  # type: ignore[arg-type]
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv, "How do path parameters work?").json()["generation_id"])
        final = read_events(client, gid)[-1]
        assert [s["verdict"] for s in final.data["sentences"]] == ["uncited"]
        wait_status(migrated_db_url, gid, {"completed"})
        got = rows(
            migrated_db_url,
            "SELECT marker, chunk_id, verdict FROM citations WHERE generation_id = %s",
            gid,
        )
        assert got == [("", None, "uncited")]
        gen = client.get(f"/conversations/{conv}/messages").json()["items"][1]["generation"]
        assert gen["citations"][0]["verdict"] == "uncited"


def test_a_forgotten_citation_is_added_and_checked(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = FakeLLMClient(answer="Path parameters capture values from the")  # the file's own words
    with running(migrated_db_url, verifier="fake", llm=llm) as srv:  # type: ignore[arg-type]
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv, "How do path parameters work?").json()["generation_id"])
        frames = read_events(client, gid)
        streamed = "".join(f.data["text"] for f in frames if f.event == "message.delta")
        assert streamed.endswith(" [c1]")
        wait_status(migrated_db_url, gid, {"completed"})
        gen = client.get(f"/conversations/{conv}/messages").json()["items"][1]["generation"]
        assert gen["text"] == streamed
        assert [c["verdict"] for c in gen["citations"]] == ["supported"]
