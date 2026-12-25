"""One lock order for chat writes (ADR-0059): sends racing answers that are just finishing."""

from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from chat_helpers import new_conversation, rows, running, seed_index, send, wait_status

pytestmark = pytest.mark.integration

CHATS = 3
CLIENTS = 6  # two per chat, so one client's send meets the other's finishing answer
ATTEMPTS = 40


def test_sends_and_regenerates_racing_finishing_answers(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, max_concurrent_generations=CLIENTS * 2) as srv:
        setup = srv.client()
        chats = [new_conversation(setup, coll) for _ in range(CHATS)]
        clients = [srv.client() for _ in range(CLIENTS)]
        for c in clients:  # a 500 closes its socket; reuse would hide the status behind a reset
            c.headers["Connection"] = "close"

        def hammer(n: int) -> list[httpx.Response]:
            client, chat = clients[n], chats[n % CHATS]
            out: list[httpx.Response] = []
            last: str | None = None
            for i in range(ATTEMPTS):
                if last is not None and i % 4 == 3:  # 409 when another message came after it
                    r = client.post(f"/messages/{last}/regenerate")
                else:
                    r = send(client, chat)
                if r.status_code == 202:
                    last = r.json()["assistant_message_id"]
                out.append(r)
            return out

        with ThreadPoolExecutor(CLIENTS) as pool:
            responses = [r for batch in pool.map(hammer, range(CLIENTS)) for r in batch]

        accepted = [r.json()["generation_id"] for r in responses if r.status_code == 202]
        for generation_id in accepted:
            wait_status(migrated_db_url, generation_id, {"completed", "failed", "cancelled"})

    assert sorted({r.status_code for r in responses} - {202, 409}) == []  # no 500
    lost = rows(
        migrated_db_url, "SELECT status, error FROM generations WHERE status <> 'completed'"
    )
    assert lost == []  # a deadlocked terminal transaction stores failed/internal_error
    stored = {str(r[0]) for r in rows(migrated_db_url, "SELECT id FROM generations")}
    assert stored == set(accepted)
