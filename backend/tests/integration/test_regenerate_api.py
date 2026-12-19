"""Regenerate (CHAT-6): a new generation on the same assistant message; history is kept."""

import httpx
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

pytestmark = pytest.mark.integration


def _regen(client: httpx.Client, message_id: str, **headers: str) -> httpx.Response:
    return client.post(f"/messages/{message_id}/regenerate", headers=headers)


def test_regenerate_adds_a_generation_and_keeps_the_old_one(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = send(client, conv).json()
        wait_status(migrated_db_url, first["generation_id"], {"completed"})
        aid = first["assistant_message_id"]

        r = _regen(client, aid)
        assert r.status_code == 202, r.text
        body = r.json()
        assert body["assistant_message_id"] == aid
        assert body["generation_id"] != first["generation_id"]
        assert body["events_url"].endswith(f"/generations/{body['generation_id']}/events")
        frames = read_events(client, body["generation_id"])
        assert frames[-1].event == "verification.completed"
        wait_status(migrated_db_url, body["generation_id"], {"completed"})

        assert scalar(migrated_db_url, "SELECT count(*) FROM messages") == 2  # no new message
        items = client.get(f"/conversations/{conv}/messages").json()["items"]
        assistant = items[1]
        assert assistant["generation_count"] == 2
        assert assistant["generation"]["id"] == body["generation_id"]  # latest success shown
        assert items[0]["generation_count"] == 0

        listed = client.get(f"/messages/{aid}/generations").json()["items"]
        assert [g["id"] for g in listed] == [body["generation_id"], first["generation_id"]]
        assert all(g["status"] == "completed" for g in listed)


def test_regenerate_409_when_not_last_message(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = send(client, conv).json()
        wait_status(migrated_db_url, first["generation_id"], {"completed"})
        second = send(client, conv, "Another question?").json()
        wait_status(migrated_db_url, second["generation_id"], {"completed"})
        r = _regen(client, first["assistant_message_id"])
        assert (r.status_code, r.json()["error"]["code"]) == (409, "conflict")
        # The user message is not an assistant message; an unknown id is a 404.
        user_id = client.get(f"/conversations/{conv}/messages").json()["items"][0]["id"]
        assert _regen(client, user_id).status_code == 404
        unknown = _regen(client, "00000000-0000-7000-8000-000000000000")
        assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "message_not_found")


def test_regenerate_409_while_a_generation_is_active(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.2) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = send(client, conv).json()
        # still streaming
        r = _regen(client, first["assistant_message_id"])
        assert (r.status_code, r.json()["error"]["code"]) == (409, "generation_in_progress")
        wait_status(migrated_db_url, first["generation_id"], {"completed"})
        ok = _regen(client, first["assistant_message_id"])
        assert ok.status_code == 202
        busy = _regen(client, first["assistant_message_id"])
        assert (busy.status_code, busy.json()["error"]["code"]) == (409, "generation_in_progress")
        wait_status(migrated_db_url, ok.json()["generation_id"], {"completed"})


def test_regenerate_idempotency_key_replays(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = send(client, conv).json()
        wait_status(migrated_db_url, first["generation_id"], {"completed"})
        aid = first["assistant_message_id"]
        a = _regen(client, aid, **{"Idempotency-Key": "r1"})
        b = _regen(client, aid, **{"Idempotency-Key": "r1"})
        assert (a.status_code, b.status_code) == (202, 202)
        assert a.json()["generation_id"] == b.json()["generation_id"]
        wait_status(migrated_db_url, a.json()["generation_id"], {"completed"})
        assert scalar(migrated_db_url, "SELECT count(*) FROM generations") == 2
        again = _regen(client, aid, **{"Idempotency-Key": "r1"})  # replay after completion
        assert again.json()["generation_id"] == a.json()["generation_id"]
        assert rows(migrated_db_url, "SELECT 1 FROM generations WHERE idempotency_key = 'r1'")


def test_regenerate_counts_against_the_global_generation_cap(migrated_db_url: str) -> None:
    """A regenerate takes a global slot like a send: 503 busy at the cap, released after."""
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.3, max_concurrent_generations=1) as srv:
        client = srv.client()
        conv_a = new_conversation(client, coll)
        first = send(client, conv_a).json()
        wait_status(migrated_db_url, first["generation_id"], {"completed"})

        conv_b = new_conversation(client, coll)
        busy_holder = send(client, conv_b).json()  # takes the only slot (slow fake LLM)
        r = _regen(client, first["assistant_message_id"])
        assert r.status_code == 503, r.text
        assert r.json()["error"]["code"] == "busy"
        assert r.headers["Retry-After"] == "5"

        wait_status(migrated_db_url, busy_holder["generation_id"], {"completed"})
        r = _regen(client, first["assistant_message_id"])  # slot released: allowed now
        assert r.status_code == 202, r.text
        wait_status(migrated_db_url, r.json()["generation_id"], {"completed"})


def test_regenerates_send_distinct_seeds_and_record_them(migrated_db_url: str) -> None:
    from evidencerag.domain.answer import LLM_SEED

    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        first = send(client, conv).json()
        wait_status(migrated_db_url, first["generation_id"], {"completed"})
        aid = first["assistant_message_id"]
        gens = [first["generation_id"]]
        for _ in range(2):
            body = _regen(client, aid).json()
            wait_status(migrated_db_url, body["generation_id"], {"completed"})
            gens.append(body["generation_id"])
        assert srv.llm.seeds == [LLM_SEED, LLM_SEED + 1, LLM_SEED + 2]
        recorded = [
            scalar(
                migrated_db_url,
                "SELECT (t.stages->'generate'->>'seed')::int FROM generations g"
                " JOIN traces t ON t.id = g.trace_id WHERE g.id = %s",
                g,
            )
            for g in gens
        ]
        assert recorded == [LLM_SEED, LLM_SEED + 1, LLM_SEED + 2]
