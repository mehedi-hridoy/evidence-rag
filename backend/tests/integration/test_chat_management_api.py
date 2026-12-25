"""Rename, delete and search chats (ADR-0049)."""

import shutil
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from chat_helpers import (
    Frame,
    new_conversation,
    read_events,
    rows,
    running,
    scalar,
    seed_index,
    send,
    wait_status,
)

from evidencerag.adapters.storage.migrate import DEFAULT_DIR, run_migrations

pytestmark = pytest.mark.integration

QUESTION = "How do path parameters work?"


def _turn(client: httpx.Client, db: str, conv: str, content: str = QUESTION,
          **headers: str) -> dict[str, Any]:  # fmt: skip
    r = send(client, conv, content, **headers)
    assert r.status_code == 202, r.text
    body: dict[str, Any] = r.json()
    wait_status(db, body["generation_id"], {"completed", "cancelled", "failed"})
    return body


def _ids(client: httpx.Client, **params: str) -> list[str]:
    r = client.get("/conversations", params=params)
    assert r.status_code == 200, r.text
    return [c["id"] for c in r.json()["items"]]


def _code(r: httpx.Response) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


def _trace_of(db: str, gid: str) -> str:
    return str(scalar(db, "SELECT trace_id FROM generations WHERE id = %s", gid))


def test_delete_hides_the_chat_everywhere_and_keeps_traces(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = _turn(client, migrated_db_url, conv, **{"Idempotency-Key": "k1"})
        aid, gid = first["assistant_message_id"], first["generation_id"]
        regen = client.post(f"/messages/{aid}/regenerate", headers={"Idempotency-Key": "r1"})
        wait_status(migrated_db_url, regen.json()["generation_id"], {"completed"})
        trace = _trace_of(migrated_db_url, gid)
        promoted = _trace_of(migrated_db_url, regen.json()["generation_id"])
        draft = client.post(f"/traces/{promoted}/promote")
        assert draft.status_code == 201, draft.text

        r = client.delete(f"/conversations/{conv}")
        assert (r.status_code, r.content) == (204, b"")

        gone = (404, "conversation_not_found")
        assert _code(client.delete(f"/conversations/{conv}")) == gone
        assert _code(client.get(f"/conversations/{conv}")) == gone
        assert _code(client.get(f"/conversations/{conv}/messages")) == gone
        assert _code(client.patch(f"/conversations/{conv}", json={"title": "x"})) == gone
        assert _code(send(client, conv)) == gone
        assert _code(send(client, conv, **{"Idempotency-Key": "k1"})) == gone
        no_message = (404, "message_not_found")
        assert _code(client.post(f"/messages/{aid}/regenerate")) == no_message
        replay = client.post(f"/messages/{aid}/regenerate", headers={"Idempotency-Key": "r1"})
        assert _code(replay) == no_message
        assert _code(client.get(f"/messages/{aid}/generations")) == no_message
        no_generation = (404, "generation_not_found")
        assert _code(client.get(f"/generations/{gid}/events")) == no_generation
        assert _code(client.post(f"/generations/{gid}/cancel")) == no_generation
        assert _ids(client) == [] and _ids(client, q="path") == []

        view = client.get(f"/traces/{trace}")
        assert view.status_code == 200 and view.json()["links"]["chat"] is None
        again = client.post(f"/traces/{promoted}/promote")
        assert again.status_code == 200 and again.json() == draft.json()
        later = client.post(f"/traces/{trace}/promote")  # promoted only after the delete
        assert later.status_code == 201 and later.json()["answer"]
        assert scalar(migrated_db_url, "SELECT count(*) FROM generations") == 2


def test_delete_while_streaming_cancels_without_waiting(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.3) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv).json()["generation_id"])
        frames: list[Frame] = []
        reader = threading.Thread(
            target=lambda: frames.extend(read_events(srv.client(), gid)), daemon=True
        )
        reader.start()
        time.sleep(0.8)  # subscribed and streaming
        started = time.monotonic()
        assert srv.client().delete(f"/conversations/{conv}").status_code == 204
        assert time.monotonic() - started < 2.0
        reader.join(timeout=20)
        assert frames[-1].event == "generation.cancelled"
        assert wait_status(migrated_db_url, gid, {"cancelled"}) == "cancelled"
        assert scalar(migrated_db_url, "SELECT trace_id FROM generations WHERE id = %s", gid)


def test_rename_keeps_order_and_survives_a_later_send(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        older = new_conversation(client, coll)
        newer = new_conversation(client, coll)
        before = client.get(f"/conversations/{older}").json()
        r = client.patch(f"/conversations/{older}", json={"title": "  Leave rules  "})
        assert r.status_code == 200, r.text
        assert r.json()["title"] == "Leave rules"
        assert r.json()["last_activity_at"] == before["last_activity_at"]
        assert _ids(client) == [newer, older]
        _turn(client, migrated_db_url, older)
        assert client.get(f"/conversations/{older}").json()["title"] == "Leave rules"
        for bad in ({"title": "   "}, {"title": "x" * 201}, {"title": "a\nb"}, {}):
            got = client.patch(f"/conversations/{older}", json=bad)
            assert _code(got) == (422, "validation_error"), bad


def test_search_titles_and_messages(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        titled = new_conversation(client, coll, title="Annual LEAVE policy 100% paid")
        river = new_conversation(client, coll, title="ভূগোল")
        _turn(client, migrated_db_url, river, "সিলেটের নদীর নাম কী?")
        code = new_conversation(client, coll, title="code")
        _turn(client, migrated_db_url, code)

        assert _ids(client, q="leave") == [titled]
        assert _ids(client, q="paid annual") == [titled]  # all terms, any order
        assert _ids(client, q="annual sylhet") == []
        assert _ids(client, q="নদী") == [river]  # the stem finds নদীর
        assert _ids(client, q="নদী\u200d") == [river]
        assert _ids(client, q="parameters work") == [code]  # message text
        assert _ids(client, q="query question mark") == []
        assert _ids(client, q="100%") == [titled]
        assert _ids(client, q="1%0") == []  # literal, not a wildcard
        assert _ids(client, q="_") == []
        # The shown answer is searchable; a superseded generation is not.
        answer = str(
            scalar(
                migrated_db_url,
                "SELECT g.text FROM generations g WHERE g.conversation_id = %s",
                code,
            )
        )
        term = answer.split()[0]
        assert code in _ids(client, q=term)
        with psycopg.connect(migrated_db_url) as conn:
            conn.execute(
                "UPDATE generations SET text = 'zzsuperseded' WHERE conversation_id = %s", (code,)
            )
        assert _ids(client, q="zzsuperseded") == [code]
        with psycopg.connect(migrated_db_url) as conn:
            conn.execute(
                "UPDATE messages SET active_generation_id = NULL WHERE conversation_id = %s",
                (code,),
            )
        assert _ids(client, q="zzsuperseded") == []

        invisible = ("\u200d", "\u200c \u200d", "\u200b\ufeff")
        for bad in ("", "   ", "x" * 201, "a\x00b", "a\nb", *invisible):
            got = client.get("/conversations", params={"q": bad})
            assert _code(got) == (422, "validation_error"), repr(bad)

        client.delete(f"/conversations/{titled}")
        assert _ids(client, q="leave") == []


def test_search_pages_have_no_repeats(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        made = [new_conversation(client, coll, title=f"report {n}") for n in range(3)]
        new_conversation(client, coll, title="other")
        one = client.get("/conversations", params={"q": "report", "limit": 2}).json()
        two = client.get(
            "/conversations", params={"q": "report", "limit": 2, "cursor": one["next_cursor"]}
        ).json()
        assert [c["id"] for c in one["items"] + two["items"]] == made[::-1]
        assert two["next_cursor"] is None


def test_new_routes_require_the_access_key(migrated_db_url: str) -> None:
    with running(migrated_db_url, access_keys="test-access-key-0123456789") as srv:
        client = srv.client()
        url = "/conversations/00000000-0000-7000-8000-000000000000"
        assert client.patch(url, json={"title": "x"}).status_code == 401
        assert client.delete(url).status_code == 401
        assert client.get("/conversations", params={"q": "a"}).status_code == 401


def test_0012_and_0013_apply_on_a_database_with_chats(empty_db_url: str, tmp_path: Path) -> None:
    for path in DEFAULT_DIR.glob("*.sql"):
        if path.name < "0012":
            shutil.copy(path, tmp_path / path.name)
    run_migrations(empty_db_url, tmp_path)
    # Plain SQL: today's code expects the newest columns.
    with psycopg.connect(empty_db_url) as conn:
        coll = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
        assert coll is not None
        config = conn.execute(
            "INSERT INTO pipeline_configs (name, body, config_hash)"
            " VALUES ('m', '{}', 'h') RETURNING id"
        ).fetchone()
        assert config is not None
        conn.execute(
            "INSERT INTO conversations (collection_id, pipeline_config_id) VALUES (%s, %s)",
            (coll[0], config[0]),
        )
    run_migrations(empty_db_url)
    assert rows(empty_db_url, "SELECT deleted_at FROM conversations") == [(None,)]
    assert rows(empty_db_url, "SELECT deleted_at FROM collections") == [(None,)]


def test_remove_collection_with_contents_hides_it_and_its_chats(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        other = client.post("/collections", json={"name": "other"}).json()["id"]
        conv = new_conversation(client, coll)
        trace = _trace_of(migrated_db_url, _turn(client, migrated_db_url, conv)["generation_id"])
        counts = "SELECT (SELECT count(*) FROM documents), (SELECT count(*) FROM chunks)"
        before = rows(migrated_db_url, counts)

        refused = client.delete(f"/collections/{coll}")  # the default still refuses
        assert _code(refused) == (409, "collection_not_empty")
        assert _ids(client) == [conv]

        r = client.delete(f"/collections/{coll}", params={"with_contents": "true"})
        assert (r.status_code, r.content) == (204, b"")

        assert [c["id"] for c in client.get("/collections").json()["items"]] == [other]
        assert _ids(client) == []
        gone = (404, "collection_not_found")
        assert _code(client.delete(f"/collections/{coll}?with_contents=true")) == gone
        assert _code(client.delete(f"/collections/{coll}")) == gone
        assert _code(client.patch(f"/collections/{coll}", json={"name": "x"})) == gone
        assert _code(client.get(f"/collections/{coll}/documents")) == gone
        files = {"files": ("a.md", b"text", "text/markdown")}
        assert _code(client.post(f"/collections/{coll}/documents", files=files)) == gone
        assert _code(client.post(f"/collections/{coll}/index-builds")) == gone
        assert _code(client.post("/conversations", json={"collection_id": str(coll)})) == gone

        doc = scalar(migrated_db_url, "SELECT id FROM documents LIMIT 1")
        assert _code(client.delete(f"/collections/{coll}/documents/{doc}")) == gone

        assert rows(migrated_db_url, counts) == before
        assert client.get(f"/traces/{trace}").status_code == 200


def test_remove_collection_stops_a_running_answer(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.3) as srv:
        client = srv.client()
        gid = str(send(client, new_conversation(client, coll)).json()["generation_id"])
        time.sleep(0.8)
        assert client.delete(f"/collections/{coll}?with_contents=true").status_code == 204
        assert wait_status(migrated_db_url, gid, {"cancelled"}) == "cancelled"
