"""The live view's data (ADR-0057): the richer retrieval event and the similarity map."""

from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from chat_helpers import (
    Server,
    fat_chunker,
    new_conversation,
    read_events,
    rows,
    running,
    scalar,
    seed_index,
    send,
)

from evidencerag.adapters.embedders.e5 import InputTooLongError
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.services import similarity_map

pytestmark = pytest.mark.integration


@pytest.fixture
def srv(migrated_db_url: str) -> Iterator[tuple[Server, UUID, str]]:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as server:
        yield server, coll, migrated_db_url


def retrieval(client: httpx.Client, conv: str, question: str) -> dict[str, Any]:
    gid = send(client, conv, question).json()["generation_id"]
    [data] = [f.data for f in read_events(client, gid) if f.event == "retrieval.completed"]
    return dict(data)


def test_the_event_carries_every_candidate_and_marks_the_chosen_ones(
    srv: tuple[Server, UUID, str],
) -> None:
    server, coll, db = srv
    client = server.client()
    data = retrieval(client, new_conversation(client, coll), "How do path parameters work?")
    candidates = data["candidates"]
    assert [c["rank"] for c in candidates] == list(range(1, len(candidates) + 1))
    chosen = [(c["marker"], c["chunk_id"]) for c in candidates if c["marker"]]
    assert chosen == [(c["marker"], c["chunk_id"]) for c in data["chunks"]]
    assert all(c["preview"] and len(c["preview"]) <= 160 for c in candidates)
    assert data["query"] == "How do path parameters work?"
    assert data["build_id"] == str(scalar(db, "SELECT id FROM index_builds"))
    assert data["rewrite"]["skipped"] is True  # nothing to rewrite on a first question


def test_passages_over_the_budget_are_candidates_without_a_marker(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url, chunker=fat_chunker(20, 900))  # 2,000-token budget: 2 fit
    with running(migrated_db_url) as server:
        client = server.client()
        data = retrieval(client, new_conversation(client, coll), "How do path parameters work?")
    assert len(data["chunks"]) == 2 < len(data["candidates"])
    assert [c["marker"] for c in data["candidates"]].count(None) == len(data["candidates"]) - 2


def test_follow_up_reports_the_text_it_searched_with(srv: tuple[Server, UUID, str]) -> None:
    server, coll, _ = srv
    client = server.client()
    conv = new_conversation(client, coll)
    retrieval(client, conv, "How do path parameters work?")
    data = retrieval(client, conv, "and query ones?")
    assert data["rewrite"]["original"] == "and query ones?"
    assert data["rewrite"]["skipped"] is False
    assert data["query"] == data["rewrite"]["rewritten"]


def test_the_map_scores_every_passage_and_agrees_with_search(
    srv: tuple[Server, UUID, str],
) -> None:
    server, coll, db = srv
    client = server.client()
    data = retrieval(client, new_conversation(client, coll), "How do path parameters work?")
    r = client.post(f"/index-builds/{data['build_id']}/similarities", json={"query": data["query"]})
    assert r.status_code == 200, r.text
    m = r.json()
    in_build = {str(x[0]) for x in rows(db, "SELECT id FROM chunks")}
    assert set(m["chunk_ids"]) == in_build and m["total"] == len(in_build)
    assert len(m["scores"]) == len(m["document_index"]) == len(m["chunk_ids"])
    assert m["scores"] == sorted(m["scores"], reverse=True)
    by_id = dict(zip(m["chunk_ids"], m["scores"], strict=True))
    names = dict(zip(m["chunk_ids"], m["document_index"], strict=True))
    for c in data["candidates"]:
        assert by_id[c["chunk_id"]] == pytest.approx(c["score"], abs=1e-3)
        assert m["documents"][names[c["chunk_id"]]]["filename"] == c["filename"]


def test_a_large_build_is_sampled_but_keeps_the_nearest(
    srv: tuple[Server, UUID, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    server, _, db = srv
    client = server.client()
    url = f"/index-builds/{scalar(db, 'SELECT id FROM index_builds')}/similarities"
    full = client.post(url, json={"query": "path"}).json()
    assert full["total"] > 4
    monkeypatch.setattr(similarity_map, "MAX_POINTS", 4)
    monkeypatch.setattr(similarity_map, "NEAR", 2)
    some = client.post(url, json={"query": "path"}).json()
    assert some["total"] == full["total"]
    assert 2 < len(some["chunk_ids"]) <= 4
    assert some["chunk_ids"][:2] == full["chunk_ids"][:2]


def test_bad_requests_are_refused(srv: tuple[Server, UUID, str]) -> None:
    server, _, db = srv
    client = server.client()
    build = scalar(db, "SELECT id FROM index_builds")
    assert (
        client.post(f"/index-builds/{uuid4()}/similarities", json={"query": "x"}).status_code == 404
    )
    for query in ("", "   ", "a\x00b", "x" * 8001):
        r = client.post(f"/index-builds/{build}/similarities", json={"query": query})
        assert r.status_code == 422, query[:5]


def test_a_build_of_another_embedder_gets_no_scores(
    srv: tuple[Server, UUID, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    server, _, db = srv
    url = f"/index-builds/{scalar(db, 'SELECT id FROM index_builds')}/similarities"
    monkeypatch.setattr(FakeEmbedder, "revision", "another")
    r = server.client().post(url, json={"query": "path"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "index_incompatible")


def test_a_question_too_long_for_the_embedder_is_refused(
    srv: tuple[Server, UUID, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def too_long(*_: object) -> None:
        raise InputTooLongError("600 tokens exceeds 512")

    server, _, db = srv
    url = f"/index-builds/{scalar(db, 'SELECT id FROM index_builds')}/similarities"
    monkeypatch.setattr(FakeEmbedder, "embed", too_long)
    assert server.client().post(url, json={"query": "path"}).status_code == 422
