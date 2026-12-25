"""Tech-lead review fixes: cancel before first step, lazy readiness, failure codes, filter."""

import asyncio
from typing import Any
from uuid import UUID

import psycopg
import pytest
from chat_helpers import (
    RecordingLLM,
    insert_config,
    new_conversation,
    read_events,
    rows,
    running,
    seed_index,
    send,
    wait_status,
)

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage import generations as generations_repo
from evidencerag.adapters.storage.db import create_pool
from evidencerag.core.llm import LLMBadRequestError, LLMError, LLMRateLimitError
from evidencerag.services import conversations as service
from evidencerag.services.config import ChatSetup
from evidencerag.services.engine import EngineDeps
from evidencerag.services.generations import GenerationRegistry
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration


def _service_run(db_url: str, coll: UUID, action: str) -> None:
    """Send through the service layer and Stop/shutdown with no await in between."""

    async def main() -> None:
        settings = Settings(database_url=db_url, embedder="fake", llm_fake_delay_s=0.0)
        pool = create_pool(db_url)
        await pool.open()
        try:
            setup = ChatSetup(pool, settings)
            registry = GenerationRegistry(cancel_wait_s=10.0)
            deps = EngineDeps(pool=pool, query_embedder=FakeEmbedder(), llm=RecordingLLM())
            conv = await service.create_conversation(
                pool,
                visitor=None,
                collection_id=coll,
                pipeline_config_id=None,
                setup=setup,
                title=None,
            )
            res = await service.send_message(
                pool, registry, deps, settings, setup, conv.id, "How do paths work?", None
            )
            if action == "cancel":
                await registry.cancel(res.generation_id)
            else:
                await registry.shutdown(10.0)
            assert not registry.is_live(res.generation_id)
            again = await service.send_message(
                pool, registry, deps, settings, setup, conv.id, "again?", None
            )  # not a 409: the first generation reached a terminal state
            await registry.shutdown(10.0)
            assert again.generation_id != res.generation_id
            row = rows(db_url, "SELECT status, error FROM generations WHERE id = %s",
                       res.generation_id)[0]  # fmt: skip
            expected = ("cancelled", None) if action == "cancel" else ("failed", "interrupted")
            assert tuple(row) == expected
        finally:
            await pool.close()

    asyncio.run(main())


def test_cancel_before_the_task_first_step_persists_cancelled(migrated_db_url: str) -> None:
    _service_run(migrated_db_url, seed_index(migrated_db_url), "cancel")


def test_shutdown_before_the_task_first_step_persists_interrupted(migrated_db_url: str) -> None:
    _service_run(migrated_db_url, seed_index(migrated_db_url), "shutdown")


def test_failed_startup_sweep_runs_on_first_use(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    coll = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        conv = new_conversation(srv.client(), coll)
    with psycopg.connect(migrated_db_url, autocommit=True) as c:
        build = c.execute(
            "SELECT active_build_id FROM collections WHERE id = %s", (coll,)
        ).fetchone()
        assert build is not None
        m = c.execute(
            "INSERT INTO messages (conversation_id, seq, role) VALUES (%s, 1, 'assistant')"
            " RETURNING id", (conv,),
        ).fetchone()  # fmt: skip
        assert m is not None
        g = c.execute(
            "INSERT INTO generations (message_id, conversation_id, build_id) VALUES (%s, %s, %s)"
            " RETURNING id", (m[0], conv, build[0]),
        ).fetchone()  # fmt: skip
        assert g is not None
    real = generations_repo.fail_interrupted
    calls = {"n": 0}

    async def flaky(conn: Any) -> int:
        calls["n"] += 1
        if calls["n"] == 1:
            raise psycopg.OperationalError("injected")
        return await real(conn)

    monkeypatch.setattr(generations_repo, "fail_interrupted", flaky)
    with running(migrated_db_url) as srv:
        assert calls["n"] == 1  # startup attempt failed and was deferred
        status = rows(migrated_db_url, "SELECT status FROM generations WHERE id = %s", g[0])[0][0]
        assert status == "streaming"
        client = srv.client()
        new_conversation(client, coll)  # first use runs the sweep
        assert calls["n"] == 2
        status = rows(migrated_db_url, "SELECT status FROM generations WHERE id = %s", g[0])[0][0]
        assert status == "failed"
        new_conversation(client, coll)
        assert calls["n"] == 2  # ready: not repeated


@pytest.mark.parametrize(
    ("failure", "code", "retryable"),
    [
        (LLMRateLimitError("slow down"), "llm_rate_limited", True),
        (LLMBadRequestError("bad"), "llm_bad_request", False),
        (LLMError("odd"), "llm_error", False),
    ],
)
def test_live_failure_event_equals_replayed_event(
    migrated_db_url: str, failure: LLMError, code: str, retryable: bool
) -> None:
    coll = seed_index(migrated_db_url)
    llm = RecordingLLM(fail_after_tokens=2, failure=failure)
    with running(migrated_db_url, llm=llm) as srv:
        client = srv.client()
        conv = new_conversation(client, coll)
        gid = str(send(client, conv).json()["generation_id"])
        live = read_events(client, gid)[-1]
        wait_status(migrated_db_url, gid, {"failed"})
        replay = read_events(client, gid)
        assert [f.event for f in replay] == ["generation.failed"]
        assert live.data == replay[0].data and live.id == replay[0].id
        assert live.data["code"] == code and live.data["retryable"] is retryable


def test_conversations_filter_by_collection(migrated_db_url: str) -> None:
    c1 = seed_index(migrated_db_url)
    c2 = seed_index(migrated_db_url)
    with running(migrated_db_url) as srv:
        client = srv.client()
        a = [new_conversation(client, c1, title=f"a{i}") for i in range(3)]
        b = [new_conversation(client, c2, title=f"b{i}") for i in range(2)]
        got: list[str] = []
        cursor = None
        while True:
            params: dict[str, Any] = {"collection_id": str(c1), "limit": 2}
            if cursor:
                params["cursor"] = cursor
            page = client.get("/conversations", params=params).json()
            got += [c["id"] for c in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert got == list(reversed(a))
        only_b = client.get("/conversations", params={"collection_id": str(c2)}).json()
        assert [c["id"] for c in only_b["items"]] == list(reversed(b))
        assert len(client.get("/conversations").json()["items"]) == 5
        assert client.get("/conversations", params={"collection_id": "nope"}).status_code == 422


def test_chat_refuses_a_config_with_a_verify_block(migrated_db_url: str) -> None:
    coll = seed_index(migrated_db_url)
    cfg = insert_config(migrated_db_url, "v", {"model": "m", "verify": {"kind": "fake"}})
    with running(migrated_db_url) as srv:
        r = srv.client().post(
            "/conversations", json={"collection_id": str(coll), "pipeline_config_id": str(cfg)}
        )
        assert r.status_code == 422
        err = r.json()["error"]
        assert err["code"] == "invalid_pipeline_config"
        assert err["retryable"] is False
