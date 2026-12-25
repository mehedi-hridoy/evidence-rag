"""Overviews of a whole document in chat (ADR-0060): passages in order, no search."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import psycopg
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

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.embedding import EmbedKind, Vector

pytestmark = pytest.mark.integration


class NoEmbedder(FakeEmbedder):
    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        raise AssertionError("an overview must not search")


def _summary(db_url: str, coll: UUID, llm: RecordingLLM, **kwargs: Any) -> dict[str, Any]:
    with running(db_url, llm=llm, embedder=NoEmbedder(), **kwargs) as srv:
        client = srv.client()
        r = send(client, new_conversation(client, coll), "summerize this pdf")
        assert r.status_code == 202, r.text
        gid = r.json()["generation_id"]
        frames = {f.event: f.data for f in read_events(client, gid)}
        wait_status(db_url, gid, {"completed"})
        stages = scalar(
            db_url,
            "SELECT t.stages FROM traces t JOIN generations g ON g.trace_id = t.id WHERE g.id = %s",
            gid,
        )
        return {"frames": frames, "stages": stages}


def test_reads_the_newest_document_in_order_without_searching(migrated_db_url: str) -> None:
    newest = "The lease starts in May.\n\nThe rent is 900.\n\nPets are allowed."
    coll = seed_index(migrated_db_url, docs=["An older note about something else.", newest])
    llm = RecordingLLM()
    got = _summary(migrated_db_url, coll, llm)
    chunks = got["frames"]["retrieval.completed"]["chunks"]
    assert [c["marker"] for c in chunks] == [f"c{i + 1}" for i in range(len(chunks))]
    assert [c["start_char"] for c in chunks] == sorted(c["start_char"] for c in chunks)
    assert len({c["document_id"] for c in chunks}) == 1
    prompt = llm.last_messages[-1].content
    assert "Pets are allowed" in prompt and "older note" not in prompt
    assert "overview" in llm.last_messages[0].content
    assert "vector" not in got["stages"] and "rewrite" not in got["stages"]
    assert got["frames"]["message.completed"]["finish_reason"] == "stop"


def test_a_long_document_is_read_from_start_to_end_and_says_so(migrated_db_url: str) -> None:
    text = (
        "\n\n".join(
            f"Paragraph {i} " + " ".join(f"w{i}x{n}" for n in range(45)) for i in range(150)
        )
        + "The very end."
    )
    coll = seed_index(migrated_db_url, docs=[text], chunker=fat_chunker(330, 80))
    llm = RecordingLLM()
    got = _summary(migrated_db_url, coll, llm)
    assert got["frames"]["message.completed"]["finish_reason"] == "overview_partial"
    prompt = llm.last_messages[-1].content
    assert "Paragraph 0 " in prompt and "The very end." in prompt
    with psycopg.connect(migrated_db_url) as conn:
        [(total,)] = conn.execute("SELECT count(*) FROM chunks").fetchall()
    assert len(got["stages"]["context"]["chunks"]) < total


def test_chats_about_a_test_set_are_not_listed(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        assert [c["id"] for c in client.get("/conversations").json()["items"]] == [conv]
        with psycopg.connect(migrated_db_url) as conn:
            conn.execute("UPDATE collections SET test_data = true WHERE id = %s", (coll,))
        assert client.get("/conversations").json()["items"] == []
        assert client.get(f"/conversations/{conv}").status_code == 200
