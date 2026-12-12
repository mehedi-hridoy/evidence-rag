"""Security audit MED fixes: bounded offsets, sane chunk size, global generation cap."""

import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from chat_helpers import new_conversation, running, scalar, seed_index, send
from fastapi.testclient import TestClient

from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

API = "/api/v1"


@pytest.mark.parametrize("value", [2**63, 10**30, 2**31])
def test_passage_offsets_beyond_bound_are_422(migrated_db_url: str, value: int) -> None:
    app = create_app(Settings(database_url=migrated_db_url, embedder="fake"))
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get(f"{API}/documents/{uuid4()}/passages", params={"start": value, "end": value})
    assert r.status_code == 422, r.text


def test_global_generation_cap_503_busy_and_slots_are_released(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url, llm_fake_delay_s=0.3, max_concurrent_generations=3) as srv:
        client = srv.client()
        convs = [new_conversation(client, coll) for _ in range(8)]

        def go(conv: str) -> httpx.Response:
            return send(srv.client(), conv)

        with ThreadPoolExecutor(8) as ex:
            results = list(ex.map(go, convs))
        codes = sorted(r.status_code for r in results)
        assert codes.count(202) == 3 and codes.count(503) == 5, codes
        busy = next(r for r in results if r.status_code == 503)
        assert busy.json()["error"] == {
            "code": "busy",
            "message": busy.json()["error"]["message"],
            "retryable": True,
        }
        assert busy.headers["Retry-After"] == "5"
        # Every terminal path frees its slot: once the three finish, new sends are accepted.
        deadline = time.monotonic() + 30
        while scalar(migrated_db_url, "SELECT count(*) FROM generations WHERE status='streaming'"):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        time.sleep(0.2)
        again = [send(srv.client(), c) for c in convs[:3]]
        assert [r.status_code for r in again] == [202, 202, 202]
