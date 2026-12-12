"""Migration 0003 and the build/chunk/embedding/config repositories on real Postgres."""

import asyncio
import random
import struct
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar
from uuid import UUID

import psycopg
import pytest
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from evidencerag.adapters.storage import chunks, embeddings, index_builds, pipeline_configs
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.ids import DocumentId
from evidencerag.domain.index_build import BuildStatus

pytestmark = pytest.mark.integration

T = TypeVar("T")
H = "a" * 64


def _f32_vec(seed: int) -> list[float]:
    rng = random.Random(seed)
    # Round to float32 so the stored value is exactly representable.
    return [struct.unpack("f", struct.pack("f", rng.uniform(-1, 1)))[0] for _ in range(384)]


def _f32(vec: list[float]) -> list[float]:
    return [struct.unpack("f", struct.pack("f", x))[0] for x in vec]


def run_async(url: str, fn: Callable[[AsyncConnection[Any]], Any]) -> Any:
    async def go() -> Any:
        async with await AsyncConnection.connect(url) as conn:
            return await fn(conn)

    return asyncio.run(go())


@contextmanager
def conn_for(url: str) -> Iterator[psycopg.Connection[Any]]:
    with psycopg.connect(url, autocommit=True) as conn:
        yield conn


def make_collection(url: str, name: str = "c") -> UUID:
    with conn_for(url) as conn:
        row = conn.execute("INSERT INTO collections (name) VALUES (%s) RETURNING id", (name,))
        return row.fetchone()[0]  # type: ignore[index]


def make_document(url: str, collection_id: UUID, content_hash: str = "h1") -> UUID:
    with conn_for(url) as conn:
        row = conn.execute(
            "INSERT INTO documents (collection_id, filename, content_hash, parser_version,"
            " text, sections) VALUES (%s, 'a.md', %s, 'v', %s, %s) RETURNING id",
            (
                collection_id,
                content_hash,
                "x" * 100,
                Jsonb([{"heading_path": [], "start": 0, "end": 100}]),
            ),
        )
        return row.fetchone()[0]  # type: ignore[index]


def make_build(
    url: str, collection_id: UUID, *, doc_set_hash: str = "d1", config_hash: str = "c1"
) -> UUID:
    with conn_for(url) as conn:
        row = conn.execute(
            "INSERT INTO index_builds (collection_id, doc_set_hash, config_hash,"
            " chunker_config, embed_model, embed_revision)"
            " VALUES (%s, %s, %s, '{}', 'm', 'r') RETURNING id",
            (collection_id, doc_set_hash, config_hash),
        )
        return row.fetchone()[0]  # type: ignore[index]


def add_member(url: str, build_id: UUID, document_id: UUID) -> None:
    with conn_for(url) as conn:
        conn.execute(
            "INSERT INTO index_build_documents (build_id, document_id, collection_id)"
            " SELECT %s, %s, collection_id FROM index_builds WHERE id = %s",
            (build_id, document_id, build_id),
        )


def add_chunk(url: str, build_id: UUID, document_id: UUID, ord_: int = 0) -> UUID:
    with conn_for(url) as conn:
        row = conn.execute(
            "INSERT INTO chunks (build_id, document_id, ord, start_char, end_char,"
            " token_count, heading_path, text_hash) VALUES (%s, %s, %s, 0, 5, 2, '[]', %s)"
            " RETURNING id",
            (build_id, document_id, ord_, H),
        )
        return row.fetchone()[0]  # type: ignore[index]


def set_status(url: str, build_id: UUID, status: str) -> None:
    with conn_for(url) as conn:
        conn.execute(
            "UPDATE index_builds SET status = %s, finished_at = NOW() WHERE id = %s",
            (status, build_id),
        )


@pytest.fixture
def world(migrated_db_url: str) -> dict[str, Any]:
    url = migrated_db_url
    coll = make_collection(url)
    doc = make_document(url, coll)
    build = make_build(url, coll)
    add_member(url, build, doc)
    return {"url": url, "coll": coll, "doc": doc, "build": build}


# ---- schema ---------------------------------------------------------------------------------


def test_tables_exist_and_no_ann_index(migrated_db_url: str) -> None:
    with conn_for(migrated_db_url) as conn:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            ).fetchall()
        }
        assert {
            "chunks",
            "index_builds",
            "index_build_documents",
            "embeddings",
            "pipeline_configs",
        } <= tables
        cols = conn.execute(
            "SELECT 1 FROM information_schema.columns"
            " WHERE table_name = 'collections' AND column_name = 'active_build_id'"
        ).fetchone()
        assert cols is not None
        ann = conn.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexdef ~* '(hnsw|ivfflat)'"
        ).fetchall()
        assert ann == []


def test_every_fk_to_collections_has_explicit_on_delete(migrated_db_url: str) -> None:
    with conn_for(migrated_db_url) as conn:
        rows = conn.execute(
            "SELECT conname, confdeltype FROM pg_constraint"
            " WHERE contype = 'f' AND (confrelid = 'collections'::regclass"
            " OR conrelid = 'collections'::regclass)"
        ).fetchall()
    assert rows
    assert all(r[1] != "a" for r in rows), rows  # 'a' is the implicit NO ACTION


# ---- immutability ---------------------------------------------------------------------------


def test_chunks_insert_allowed_while_building(world: dict[str, Any]) -> None:
    add_chunk(world["url"], world["build"], world["doc"])


@pytest.mark.parametrize("final", ["ready", "failed"])
def test_chunks_and_members_frozen_after_finish(world: dict[str, Any], final: str) -> None:
    url, build, doc = world["url"], world["build"], world["doc"]
    chunk_id = add_chunk(url, build, doc)
    set_status(url, build, final)
    doc2 = make_document(url, world["coll"], "h2")
    with conn_for(url) as conn:
        for stmt, params in [
            (
                "INSERT INTO chunks (build_id, document_id, ord, start_char, end_char,"
                " token_count, heading_path, text_hash) VALUES (%s, %s, 1, 0, 5, 2, '[]', 'x')",
                (build, doc),
            ),
            ("UPDATE chunks SET token_count = 9 WHERE id = %s", (chunk_id,)),
            ("DELETE FROM chunks WHERE id = %s", (chunk_id,)),
            (
                "INSERT INTO index_build_documents (build_id, document_id, collection_id)"
                " SELECT %s, %s, collection_id FROM index_builds WHERE id = %s",
                (build, doc2, build),
            ),
            ("DELETE FROM index_build_documents WHERE build_id = %s", (build,)),
            (
                "INSERT INTO chunks (build_id, document_id, ord, start_char, end_char,"
                " token_count, heading_path, text_hash) VALUES (%s, %s, 0, 0, 5, 2, '[]', 'x')"
                " ON CONFLICT (build_id, document_id, ord) DO UPDATE SET token_count = 9",
                (build, doc),
            ),
        ]:
            with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
                conn.execute(stmt, params)  # type: ignore[call-overload]


def test_truncate_is_blocked(world: dict[str, Any]) -> None:
    add_chunk(world["url"], world["build"], world["doc"])
    with conn_for(world["url"]) as conn:
        for table in ("chunks", "index_build_documents", "index_builds"):
            with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
                conn.execute(f"TRUNCATE {table} CASCADE")  # type: ignore[arg-type]


def test_build_identity_columns_are_immutable(world: dict[str, Any]) -> None:
    other = make_collection(world["url"], "other")
    with conn_for(world["url"]) as conn:
        for col, val in [
            ("config_hash", "zz"),
            ("doc_set_hash", "zz"),
            ("collection_id", other),
            ("embed_model", "zz"),
            ("status", "building"),
        ]:
            with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
                conn.execute(
                    f"UPDATE index_builds SET {col} = %s WHERE id = %s",  # type: ignore[arg-type]
                    (val, world["build"]),
                )


def test_build_only_moves_building_to_final(world: dict[str, Any]) -> None:
    url, build = world["url"], world["build"]
    set_status(url, build, "ready")
    with conn_for(url) as conn:
        for target in ("building", "failed", "ready"):
            with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
                conn.execute(
                    "UPDATE index_builds SET status = %s, finished_at = NOW() WHERE id = %s",
                    (target, build),
                )
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            conn.execute("DELETE FROM index_builds WHERE id = %s", (build,))


def test_build_upsert_cannot_modify_finished_build(world: dict[str, Any]) -> None:
    set_status(world["url"], world["build"], "ready")
    with conn_for(world["url"]) as conn, pytest.raises(psycopg.errors.IntegrityConstraintViolation):
        conn.execute(
            "INSERT INTO index_builds (id, collection_id, doc_set_hash, config_hash,"
            " chunker_config, embed_model, embed_revision) VALUES (%s, %s, 'd1', 'c1', '{}',"
            " 'm', 'r') ON CONFLICT (id) DO UPDATE SET config_hash = 'hacked'",
            (world["build"], world["coll"]),
        )


def test_pipeline_config_immutable(migrated_db_url: str) -> None:
    async def go(conn: AsyncConnection[Any]) -> UUID:
        cfg = await pipeline_configs.insert_or_get(conn, name="n", body={"retrieval_k": 5})
        again = await pipeline_configs.insert_or_get(conn, name="n", body={"retrieval_k": 5})
        assert not again.created and again.id == cfg.id
        await conn.commit()
        return cfg.id

    cid = run_async(migrated_db_url, go)
    with (
        conn_for(migrated_db_url) as conn,
        pytest.raises(psycopg.errors.IntegrityConstraintViolation),
    ):
        conn.execute("UPDATE pipeline_configs SET body = '{}' WHERE id = %s", (cid,))


# ---- constraints ----------------------------------------------------------------------------


def test_chunk_document_must_be_member_of_build(world: dict[str, Any]) -> None:
    doc2 = make_document(world["url"], world["coll"], "h2")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        add_chunk(world["url"], world["build"], doc2)


def test_chunk_ord_unique_and_span_check(world: dict[str, Any]) -> None:
    add_chunk(world["url"], world["build"], world["doc"], 0)
    with pytest.raises(psycopg.errors.UniqueViolation):
        add_chunk(world["url"], world["build"], world["doc"], 0)
    with conn_for(world["url"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO chunks (build_id, document_id, ord, start_char, end_char, token_count,"
            " heading_path, text_hash) VALUES (%s, %s, 5, 7, 7, 1, '[]', 'x')",
            (world["build"], world["doc"]),
        )


def test_build_identity_unique_unless_failed(world: dict[str, Any]) -> None:
    url, coll = world["url"], world["coll"]
    with pytest.raises(psycopg.errors.UniqueViolation):
        make_build(url, coll)
    set_status(url, world["build"], "failed")
    make_build(url, coll)


def test_active_build_rules(world: dict[str, Any]) -> None:
    url = world["url"]
    other = make_collection(url, "other")
    other_build = make_build(url, other)
    with conn_for(url) as conn:
        assert conn.execute("SELECT active_build_id FROM collections").fetchone() == (None,)
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(
                "UPDATE collections SET active_build_id = %s WHERE id = %s",
                (other_build, world["coll"]),
            )
        conn.execute(
            "UPDATE collections SET active_build_id = %s WHERE id = %s",
            (world["build"], world["coll"]),
        )


# ---- deletes ---------------------------------------------------------------------------------


def test_delete_collection_with_build_is_restricted(world: dict[str, Any]) -> None:
    # Documents are not what blocks this: remove the build's collection path only.
    other = make_collection(world["url"], "other")
    make_build(world["url"], other)
    with conn_for(world["url"]) as conn, pytest.raises(psycopg.errors.RestrictViolation):
        conn.execute("DELETE FROM collections WHERE id = %s", (other,))


def test_delete_document_used_by_build_is_restricted(world: dict[str, Any]) -> None:
    with conn_for(world["url"]) as conn, pytest.raises(psycopg.errors.RestrictViolation):
        conn.execute("DELETE FROM documents WHERE id = %s", (world["doc"],))


def test_active_build_cannot_be_removed(world: dict[str, Any]) -> None:
    url = world["url"]
    with conn_for(url) as conn:
        conn.execute(
            "UPDATE collections SET active_build_id = %s WHERE id = %s",
            (world["build"], world["coll"]),
        )
        # Fails on the build trigger or the FK; either way the build stays.
        with pytest.raises(psycopg.IntegrityError):
            conn.execute("DELETE FROM index_builds WHERE id = %s", (world["build"],))
        with pytest.raises(psycopg.IntegrityError):
            conn.execute("DELETE FROM collections WHERE id = %s", (world["coll"],))


# ---- repositories ---------------------------------------------------------------------------


def test_build_repository_lifecycle(migrated_db_url: str) -> None:
    url = migrated_db_url
    coll = make_collection(url)
    doc = make_document(url, coll)

    async def go(conn: AsyncConnection[Any]) -> None:
        kw: dict[str, Any] = {
            "collection_id": coll,
            "doc_set_hash": "d",
            "config_hash": "c",
            "chunker_config": {"name": "fixed"},
            "embed_model": "m",
            "embed_revision": "r",
            "environment": {"torch": "1"},
        }
        b = await index_builds.start(conn, **kw)
        again = await index_builds.start(conn, **kw)
        assert b.created and not again.created and again.id == b.id
        assert b.status is BuildStatus.BUILDING and b.chunker_config == {"name": "fixed"}
        await index_builds.add_documents(conn, b.id, [doc])
        assert await index_builds.document_ids(conn, b.id) == [doc]

        pairs = [
            (
                Chunk(
                    document_id=DocumentId(doc),
                    ord=i,
                    start=i * 10,
                    end=i * 10 + 10,
                    token_count=3,
                    heading_path=("A", "B"),
                    text="y" * 10,
                ),
                H,
            )
            for i in range(5)
        ]
        ids = await chunks.insert_many(conn, b.id, pairs)
        assert len(ids) == 5
        assert await chunks.insert_many(conn, b.id, []) == []
        got = await chunks.list_for_build(conn, b.id)
        assert [c.ord for c in got] == [0, 1, 2, 3, 4]
        assert got[0].heading_path == ("A", "B") and got[2].start == 20
        page = await chunks.list_for_build(conn, b.id, after=got[1].id, limit=2)
        assert [c.ord for c in page] == [2, 3]

        with pytest.raises(ValueError):
            await index_builds.set_active(conn, collection_id=coll, build_id=b.id)
        await index_builds.mark_ready(conn, b.id)
        ready = await index_builds.get(conn, b.id)
        assert ready is not None and ready.status is BuildStatus.READY and ready.finished_at
        await index_builds.set_active(conn, collection_id=coll, build_id=b.id)
        active = await index_builds.get_active(conn, coll)
        assert active is not None and active.id == b.id
        await index_builds.set_active(conn, collection_id=coll, build_id=None)
        assert await index_builds.get_active(conn, coll) is None
        await conn.commit()

    run_async(url, go)


def test_embeddings_roundtrip_and_cache_key(migrated_db_url: str) -> None:
    v1, v2 = _f32_vec(1), _f32_vec(2)

    async def go(conn: AsyncConnection[Any]) -> None:
        kw: dict[str, Any] = {"model": "m", "revision": "r1"}
        assert await embeddings.insert_many(conn, vectors={"h1": v1, "h2": v2}, **kw) == 2
        assert await embeddings.insert_many(conn, vectors={"h1": v2}, **kw) == 0  # kept
        got = await embeddings.get_many(conn, text_hashes=["h1", "h2", "nope"], **kw)
        assert {k: _f32(v) for k, v in got.items()} == {"h1": v1, "h2": v2}  # exact float32
        assert await embeddings.get_many(conn, text_hashes=[], **kw) == {}
        assert await embeddings.missing(conn, text_hashes=["nope", "h1", "nope"], **kw) == ["nope"]
        # Same hash under another revision is a different key.
        assert await embeddings.insert_many(conn, model="m", revision="r2", vectors={"h1": v2}) == 1
        other = await embeddings.get_many(conn, model="m", revision="r2", text_hashes=["h1"])
        assert {k: _f32(v) for k, v in other.items()} == {"h1": v2}
        with pytest.raises(ValueError):
            await embeddings.insert_many(conn, vectors={"bad": [0.0] * 383}, **kw)

    run_async(migrated_db_url, go)


def test_embedding_dimension_enforced_by_db(migrated_db_url: str) -> None:
    with conn_for(migrated_db_url) as conn, pytest.raises(psycopg.errors.DataException):
        conn.execute(
            "INSERT INTO embeddings (model, revision, text_hash, vector)"
            " VALUES ('m', 'r', 'h', '[1,2,3]')"
        )


def test_concurrent_start_yields_one_build(migrated_db_url: str) -> None:
    url = migrated_db_url
    coll = make_collection(url)

    async def one(_: int) -> UUID:
        async with await AsyncConnection.connect(url) as conn:
            b = await index_builds.start(
                conn,
                collection_id=coll,
                doc_set_hash="d",
                config_hash="c",
                chunker_config={},
                embed_model="m",
                embed_revision="r",
                environment={},
            )
            await conn.commit()
            return b.id

    async def main() -> list[UUID]:
        return list(await asyncio.gather(*(one(i) for i in range(4))))

    ids = asyncio.run(main())
    assert len(set(ids)) == 1


# ---- QA bug-hunt: known defects (these tests are expected to FAIL until fixed) --------------


def test_chunk_insert_cannot_race_with_mark_ready(world: dict[str, Any]) -> None:
    """A chunk inserted in a tx that read status='building' must not land in a ready build."""
    url, build, doc = world["url"], world["build"], world["doc"]
    with psycopg.connect(url) as writer, psycopg.connect(url, autocommit=True) as finisher:
        writer.execute(
            "INSERT INTO chunks (build_id, document_id, ord, start_char, end_char,"
            " token_count, heading_path, text_hash) VALUES (%s, %s, 0, 0, 5, 2, '[]', 'x')",
            (build, doc),
        )
        try:
            finisher.execute("SET lock_timeout = '500ms'")
            finisher.execute(
                "UPDATE index_builds SET status = 'ready', finished_at = NOW() WHERE id = %s",
                (build,),
            )
        except psycopg.errors.LockNotAvailable:
            return  # build row was locked by the chunk insert: correct
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            writer.commit()
        writer.rollback()
    with conn_for(url) as conn:
        n = conn.execute("SELECT count(*) FROM chunks WHERE build_id = %s", (build,)).fetchone()
    assert n == (0,), "chunk committed into a ready build"


def test_build_member_document_must_belong_to_build_collection(world: dict[str, Any]) -> None:
    url = world["url"]
    other_coll = make_collection(url, "other")
    foreign_doc = make_document(url, other_coll, "hx")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        add_member(url, world["build"], foreign_doc)


def test_truncate_cascade_from_documents_is_blocked(world: dict[str, Any]) -> None:
    url = world["url"]
    add_chunk(url, world["build"], world["doc"])
    set_status(url, world["build"], "ready")
    with conn_for(url) as conn:
        with pytest.raises(psycopg.errors.Error):
            conn.execute("TRUNCATE documents CASCADE")
        n = conn.execute("SELECT count(*) FROM chunks").fetchone()
    assert n == (1,)


def test_pipeline_config_cannot_be_deleted(migrated_db_url: str) -> None:
    with conn_for(migrated_db_url) as conn:
        conn.execute("INSERT INTO pipeline_configs (name, body, config_hash) VALUES ('n','{}','h')")
        with pytest.raises(psycopg.errors.IntegrityConstraintViolation):
            conn.execute("DELETE FROM pipeline_configs WHERE name = 'n'")
