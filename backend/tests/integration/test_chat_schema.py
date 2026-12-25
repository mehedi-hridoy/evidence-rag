"""Migration 0006 constraints, seq allocation, substr == Python slice (ADR-0030)."""

import asyncio
from typing import Any
from uuid import UUID

import psycopg
import pytest
from chat_helpers import scalar
from fakes import FakeTokenizer, content_hash, fake_chunker, fake_parser
from psycopg import errors

from evidencerag.adapters.embedders.cache import CachedEmbedder
from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.adapters.storage import chunks as chunks_repo
from evidencerag.adapters.storage import collections as collections_repo
from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage import messages as messages_repo
from evidencerag.adapters.storage.db import create_pool
from evidencerag.adapters.storage.embedding_cache import PgEmbeddingCache
from evidencerag.domain.retrieval import Hit
from evidencerag.services import index_build as index_service

pytestmark = pytest.mark.integration


def _conversation(conn: psycopg.Connection[Any]) -> tuple[UUID, UUID, UUID]:
    """(conversation_id, build_id, user message id) with a seeded build."""
    coll = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
    assert coll is not None
    cfg = conn.execute(
        "INSERT INTO pipeline_configs (name, body, config_hash) VALUES ('n', '{}', 'h')"
        " RETURNING id"
    ).fetchone()
    build = conn.execute(
        "INSERT INTO index_builds (collection_id, doc_set_hash, config_hash, chunker_config,"
        " embed_model, embed_revision, environment, status, finished_at)"
        " VALUES (%s, 'd', 'c', '{}', 'm', 'r',"
        " '{}', 'ready', NOW()) RETURNING id",
        (coll[0],),
    ).fetchone()
    conv = conn.execute(
        "INSERT INTO conversations (collection_id, pipeline_config_id) VALUES (%s, %s)"
        " RETURNING id",
        (coll[0], cfg[0] if cfg else None),
    ).fetchone()
    assert conv is not None and build is not None
    return conv[0], build[0], coll[0]


def _message(conn: psycopg.Connection[Any], conv: UUID, seq: int, role: str) -> UUID:
    content = "q" if role == "user" else None
    row = conn.execute(
        "INSERT INTO messages (conversation_id, seq, role, content) VALUES (%s, %s, %s, %s)"
        " RETURNING id",
        (conv, seq, role, content),
    ).fetchone()
    assert row is not None
    return row[0]


def _generation(conn: psycopg.Connection[Any], conv: UUID, msg: UUID, build: UUID) -> UUID:
    row = conn.execute(
        "INSERT INTO generations (message_id, conversation_id, build_id) VALUES (%s, %s, %s)"
        " RETURNING id",
        (msg, conv, build),
    ).fetchone()
    assert row is not None
    return row[0]


def test_two_streaming_generations_in_one_conversation_are_rejected(migrated_db_url: str) -> None:
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conv, build, _ = _conversation(conn)
        a = _message(conn, conv, 1, "assistant")
        b = _message(conn, conv, 2, "assistant")
        _generation(conn, conv, a, build)
        with pytest.raises(errors.UniqueViolation) as exc:
            _generation(conn, conv, b, build)
        assert exc.value.diag.constraint_name == "uq_generations_one_streaming"


def test_active_generation_must_belong_to_the_message(migrated_db_url: str) -> None:
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conv, build, _ = _conversation(conn)
        a = _message(conn, conv, 1, "assistant")
        b = _message(conn, conv, 2, "assistant")
        gen = _generation(conn, conv, a, build)
        with pytest.raises(errors.ForeignKeyViolation):
            conn.execute("UPDATE messages SET active_generation_id = %s WHERE id = %s", (gen, b))
        conn.execute("UPDATE messages SET active_generation_id = %s WHERE id = %s", (gen, a))


def test_completed_generation_requires_a_trace_and_finish_reason(migrated_db_url: str) -> None:
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conv, build, _ = _conversation(conn)
        a = _message(conn, conv, 1, "assistant")
        gen = _generation(conn, conv, a, build)
        with pytest.raises(errors.CheckViolation):
            conn.execute(
                "UPDATE generations SET status = 'completed', finished_at = NOW() WHERE id = %s",
                (gen,),
            )
        with pytest.raises(errors.CheckViolation):  # failed needs an error code
            conn.execute(
                "UPDATE generations SET status = 'failed', finished_at = NOW() WHERE id = %s",
                (gen,),
            )
        with pytest.raises(errors.CheckViolation):  # streaming iff no finished_at
            conn.execute("UPDATE generations SET finished_at = NOW() WHERE id = %s", (gen,))


def test_message_constraints(migrated_db_url: str) -> None:
    with psycopg.connect(migrated_db_url, autocommit=True) as conn:
        conv, _, _ = _conversation(conn)
        _message(conn, conv, 1, "user")
        with pytest.raises(errors.UniqueViolation):  # seq unique per conversation
            _message(conn, conv, 1, "assistant")
        with pytest.raises(errors.CheckViolation):  # user turns need content
            conn.execute(
                "INSERT INTO messages (conversation_id, seq, role) VALUES (%s, 5, 'user')", (conv,)
            )
        with pytest.raises(errors.CheckViolation):  # seq >= 1
            _message(conn, conv, 0, "assistant")


def test_next_seq_is_gap_free(migrated_db_url: str) -> None:
    async def main() -> list[int]:
        pool = create_pool(migrated_db_url)
        await pool.open()
        try:
            with psycopg.connect(migrated_db_url, autocommit=True) as sync:
                conv, _, _ = _conversation(sync)
            seen = []
            async with pool.connection() as conn:
                for _ in range(3):
                    seq = await messages_repo.next_seq(conn, conv)
                    await messages_repo.insert_user(
                        conn, conversation_id=conv, seq=seq, content="x", idempotency_key=None
                    )
                    await conn.commit()
                    seen.append(seq)
            return seen
        finally:
            await pool.close()

    assert asyncio.run(main()) == [1, 2, 3]


def test_sql_substr_equals_python_slice_on_astral_text(migrated_db_url: str) -> None:
    text = "a\U0001f600b\U0001f600c é中文 end"  # astral plane + accents + CJK

    async def main() -> list[str]:
        pool = create_pool(migrated_db_url)
        await pool.open()
        try:
            async with pool.connection() as conn, conn.transaction():
                coll = await collections_repo.insert(conn, "c", owner=None)
                await documents_repo.insert_or_get(
                    conn,
                    collection_id=coll.id,
                    filename="a.md",
                    content_hash=content_hash(text),
                    parsed=fake_parser(text.encode()),
                    language="en",
                )
            outcome = await index_service.build_index(
                pool,
                collection_id=coll.id,
                chunker=fake_chunker(3),
                tokenizer=FakeTokenizer(),
                embedder=CachedEmbedder(FakeEmbedder(), PgEmbeddingCache(pool)),
                activate=True,
            )
            async with pool.connection() as conn:
                stored = await chunks_repo.list_for_build(conn, outcome.build.id)
                hits = [Hit(chunk_id=c.id, rank=i + 1, score=0.0) for i, c in enumerate(stored)]
                loaded = await chunks_repo.load_context(conn, hits)
            assert [c.text for c in loaded] == [text[c.start : c.end] for c in stored]
            assert [c.marker for c in loaded] == [f"c{i + 1}" for i in range(len(stored))]
            return [c.text for c in loaded]
        finally:
            await pool.close()

    texts = asyncio.run(main())
    assert "".join(texts) == text
    assert scalar(migrated_db_url, "SELECT count(*) FROM chunks") == len(texts)
