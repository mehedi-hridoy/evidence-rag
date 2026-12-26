"""Asking about the documents themselves in chat (ADR-0061)."""

import json
from typing import Any
from uuid import UUID

import psycopg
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

pytestmark = pytest.mark.integration

TITLES = ("Chapter 1: Locks", "Chapter 2: Pins", "Chapter 3: Keys")


def _book(db_url: str) -> UUID:
    """Three chapters. The test chunker decides the passages; each chapter spans several."""
    parts = [f"{title} " + f"about {title[11:].lower()} " * 200 + "\n\n" for title in TITLES]
    coll = seed_index(db_url, docs=["".join(parts).strip()])
    sections, at = [], 0
    total = len("".join(parts).strip())
    for n, (title, part) in enumerate(zip(TITLES, parts, strict=True), start=1):
        end = min(at + len(part), total)
        sections.append({"heading_path": [title, f"Page {n}"], "start": at, "end": end})
        at = end
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE documents SET sections = %s", (json.dumps(sections),))
    return coll


def _ask(db_url: str, coll: UUID, llm: RecordingLLM, *questions: str) -> list[dict[str, Any]]:
    out = []
    with running(db_url, llm=llm) as srv:
        client = srv.client()
        for question in questions:
            r = send(client, new_conversation(client, coll), question)
            assert r.status_code == 202, r.text
            gid = r.json()["generation_id"]
            events = read_events(client, gid)
            wait_status(db_url, gid, {"completed"})
            text = "".join(f.data["text"] for f in events if f.event == "message.delta")
            out.append({"text": text, "frames": {f.event: f.data for f in events}})
    return out


def test_a_chapter_is_read_on_its_own(migrated_db_url: str) -> None:
    llm = RecordingLLM()
    [got] = _ask(migrated_db_url, _book(migrated_db_url), llm, "tell me about chapter 2")
    system, prompt = llm.last_messages[0].content, llm.last_messages[-1].content
    assert "Chapter 2: Pins" in system
    assert "about pins" in prompt and "about locks" not in prompt
    assert got["frames"]["retrieval.completed"]["chunks"]


def test_contents_and_documents_are_listed_without_the_model(migrated_db_url: str) -> None:
    llm = RecordingLLM()
    coll = _book(migrated_db_url)
    contents, library, missing = _ask(
        migrated_db_url, coll, llm, "list the chapters", "what files do you have", "chapter 9"
    )
    assert all(title in contents["text"] for title in TITLES)
    assert "1 document" in library["text"]
    assert "no chapter 9" in missing["text"] and "1 to 3" in missing["text"]
    assert not getattr(llm, "last_messages", None)


def test_a_pdf_without_chapters_says_so(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM()
    _ask(migrated_db_url, coll, llm, "summarise chapter 1")
    assert "summarise chapter 1" in llm.last_messages[-1].content  # a text file is searched
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute("UPDATE documents SET filename = replace(filename, '.md', '.pdf')")
    [got] = _ask(migrated_db_url, coll, RecordingLLM(), "summarise chapter 1")
    assert "cannot tell where the chapters start" in got["text"]


def test_a_stored_citation_names_its_chapter_and_page(migrated_db_url: str) -> None:
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, _book(migrated_db_url))
        gid = send(client, conv, "tell me about chapter 2").json()["generation_id"]
        read_events(client, gid)
        wait_status(migrated_db_url, gid, {"completed"})
        generation = client.get(f"/conversations/{conv}/messages").json()["items"][1]["generation"]
    places = [c["location"] for c in generation["citations"] if c["chunk_id"]]
    assert places
    assert all("Chapter 2: Pins, page 2" in place for place in places)
