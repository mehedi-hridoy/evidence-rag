"""pgvector exact search against the NumPy reference, and the no-ANN-index guarantee (#44).

Float32 (pgvector) versus float64 (reference) accumulation can reorder candidates whose
scores differ by ~1e-7, so ranks are compared exactly except inside runs of consecutive
reference hits closer than GAP; those runs are compared as sets.
"""

import asyncio
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import numpy as np
import numpy.typing as npt
import psycopg
import pytest
from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from evidencerag.adapters.storage import chunks, embeddings, index_builds
from evidencerag.adapters.storage.migrate import run_migrations
from evidencerag.adapters.storage.vector_search import SEARCH_SQL, search_build
from evidencerag.core.retrieval.vector_reference import exact_cosine_top_k
from evidencerag.domain.chunk import Chunk
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.index_build import IndexBuild
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

DIM = 384
N_DOCS = 20
PER_DOC = 150
N = N_DOCS * PER_DOC  # 3000 chunks
N_DUP_GROUPS = 3
DUP_HASH_BASE = 100  # hash index of the first duplicated text
N_CLUSTERS = 10  # clusters of 3 near-identical vectors at hash indexes 0..29
GAP = 1e-5
MODEL, REVISION = "test-model", "r1"

Vec = npt.NDArray[np.float32]


def _unit(a: npt.NDArray[Any]) -> Vec:
    out: Vec = (a / np.linalg.norm(a, axis=-1, keepdims=True)).astype(np.float32)
    return out


@dataclass
class World:
    url: str
    build: IndexBuild
    ids: list[ChunkId]  # row-key order: (document_id, ord)
    matrix: npt.NDArray[np.float32]  # same row order
    dup_groups: list[list[ChunkId]]  # chunk ids per duplicated text, in row-key order
    queries: list[Vec]
    dup_queries: dict[int, int]  # query index -> duplicate group, for exact-duplicate queries


def _hash(i: int) -> str:
    return f"{i:064x}"


def _vectors(rng: np.random.Generator) -> npt.NDArray[np.float32]:
    n_vec = N - 2 * N_DUP_GROUPS
    vecs = _unit(rng.standard_normal((n_vec, DIM)))
    for c in range(N_CLUSTERS):  # near-duplicates: score gap ~1e-7
        for j in (1, 2):
            vecs[3 * c + j] = _unit(vecs[3 * c] + 1e-7 * rng.standard_normal(DIM))
    return vecs


async def _seed(url: str) -> tuple[IndexBuild, Vec]:
    rng = np.random.default_rng(20260101)
    vecs = _vectors(rng)
    # chunk i -> hash i, except the last 2 * N_DUP_GROUPS chunks, which repeat hashes 100...
    hash_of = list(range(len(vecs))) + [
        DUP_HASH_BASE + g for g in range(N_DUP_GROUPS) for _ in range(2)
    ]
    assert len(hash_of) == N
    async with await AsyncConnection.connect(url) as conn:
        cur = await conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id")
        row = await cur.fetchone()
        assert row is not None
        coll: UUID = row[0]
        doc_ids: list[UUID] = []
        for d in range(N_DOCS):
            cur = await conn.execute(
                "INSERT INTO documents (collection_id, filename, content_hash, parser_version,"
                " text, sections) VALUES (%s, %s, %s, 'v', %s, %s) RETURNING id",
                (
                    coll,
                    f"d{d}.md",
                    f"h{d}",
                    "x" * 100,
                    Jsonb([{"heading_path": [], "start": 0, "end": 100}]),
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            doc_ids.append(row[0])
        build = await index_builds.start(
            conn,
            collection_id=coll,
            doc_set_hash="d",
            config_hash="c",
            chunker_config={},
            embed_model=MODEL,
            embed_revision=REVISION,
            environment={},
        )
        await index_builds.add_documents(conn, build.id, doc_ids)
        pairs = [
            (
                Chunk(
                    document_id=DocumentId(doc_ids[i // PER_DOC]),
                    ord=i % PER_DOC,
                    start=0,
                    end=5,
                    token_count=2,
                    heading_path=(),
                    text="xxxxx",
                ),
                _hash(hash_of[i]),
            )
            for i in range(N)
        ]
        await chunks.insert_many(conn, build.id, pairs)
        await embeddings.insert_many(
            conn,
            model=MODEL,
            revision=REVISION,
            vectors={_hash(i): v.tolist() for i, v in enumerate(vecs)},
        )
        await index_builds.refresh_statistics(conn)  # as the build service does (#214)
        await index_builds.mark_ready(conn, build.id)
        ready = await index_builds.get(conn, build.id)
        await conn.commit()
    assert ready is not None
    return ready, vecs


async def _load(url: str, build: IndexBuild) -> tuple[list[ChunkId], Vec, list[list[ChunkId]]]:
    async with await AsyncConnection.connect(url) as conn:
        cur = await conn.execute(
            "SELECT c.id, e.vector::text, c.text_hash FROM chunks c JOIN embeddings e"
            " ON e.model = %s AND e.revision = %s AND e.text_hash = c.text_hash"
            " WHERE c.build_id = %s ORDER BY c.document_id, c.ord",
            (MODEL, REVISION, build.id),
        )
        rows = await cur.fetchall()
    ids = [ChunkId(r[0]) for r in rows]
    matrix = np.array([[float(x) for x in r[1][1:-1].split(",")] for r in rows], dtype=np.float32)
    dup_hashes = [_hash(DUP_HASH_BASE + g) for g in range(N_DUP_GROUPS)]
    groups = [[ChunkId(r[0]) for r in rows if r[2] == h] for h in dup_hashes]
    return ids, matrix, groups


@pytest.fixture(scope="module")
def seeded_db_url() -> Iterator[str]:
    """One migrated database for the module; tests are read-only, use their own builds, or
    roll back."""
    admin_url = Settings().database_url
    name = f"evidencerag_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        url = make_conninfo(admin_url, dbname=name)
        run_migrations(url)
        yield url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="module")
def world(seeded_db_url: str) -> World:
    migrated_db_url = seeded_db_url
    build, vecs = asyncio.run(_seed(migrated_db_url))
    ids, matrix, groups = asyncio.run(_load(migrated_db_url, build))
    rng = np.random.default_rng(99)
    queries: list[Vec] = [_unit(rng.standard_normal(DIM)) for _ in range(170)]
    for c in range(N_CLUSTERS):  # at a cluster: its exact base, then a slightly moved one
        queries.append(vecs[3 * c])
        queries.append(_unit(vecs[3 * c] + 1e-3 * rng.standard_normal(DIM)))
    dup_queries: dict[int, int] = {}
    for g in range(N_DUP_GROUPS):  # exactly a duplicated text: its copies tie at the top
        dup_queries[len(queries)] = g
        queries.append(vecs[DUP_HASH_BASE + g])
    for j in range(7):
        base = vecs[DUP_HASH_BASE + j % N_DUP_GROUPS]
        queries.append(_unit(base + 1e-3 * rng.standard_normal(DIM)))
    assert len(queries) == 200
    # No zero vectors anywhere (pgvector gives NaN, the reference raises).
    assert (np.linalg.norm(matrix.astype(np.float64), axis=1) > 0).all()
    assert all(np.linalg.norm(q.astype(np.float64)) > 0 for q in queries)
    assert all(len(g) == 3 for g in groups)
    return World(migrated_db_url, build, ids, matrix, groups, queries, dup_queries)


async def _search_all(
    w: World, ks: list[int], n_queries: int = 200, indices: list[int] | None = None
) -> dict[tuple[int, int], list[Any]]:
    out: dict[tuple[int, int], list[Any]] = {}
    async with await AsyncConnection.connect(w.url) as conn:
        for qi in indices if indices is not None else range(n_queries):
            q = w.queries[qi]
            for k in ks:
                out[(qi, k)] = await search_build(conn, build=w.build, query=q, k=k)
    return out


def _runs(scores: list[float]) -> list[tuple[int, int]]:
    """Maximal [a, b) ranges of consecutive hits less than GAP apart (singletons included)."""
    out: list[tuple[int, int]] = []
    a = 0
    for i in range(1, len(scores) + 1):
        if i == len(scores) or abs(scores[i] - scores[i - 1]) >= GAP:
            out.append((a, i))
            a = i
    return out


def _check_equivalent(
    w: World, topk: Callable[..., list[Any]], q: Vec, k: int, pg: list[Any]
) -> None:
    ref = topk(q, w.matrix, k + 5)
    assert len(pg) == min(k, len(w.ids))
    for i, hit in enumerate(pg):
        assert hit.rank == i + 1
        assert hit.score == pytest.approx(ref[i].score, abs=GAP)
    for a, b in _runs([r.score for r in ref]):
        if a >= len(pg):
            break
        ref_set = {w.ids[r.index] for r in ref[a:b]}
        if b <= len(pg):
            assert {h.chunk_id for h in pg[a:b]} == ref_set
        else:  # run straddles the top-k cut-off
            assert {h.chunk_id for h in pg[a:]} <= ref_set


def test_pgvector_matches_numpy_reference(world: World) -> None:
    topk = exact_cosine_top_k
    results = asyncio.run(_search_all(world, [1, 10, 50]))
    results.update(asyncio.run(_search_all(world, [N + 10], n_queries=5)))  # k > n
    exact_ranks = total_ranks = 0
    for (qi, k), pg in results.items():
        q = world.queries[qi]
        _check_equivalent(world, topk, q, k, pg)
        if k == 10:
            ref = topk(q, world.matrix, k + 5)
            runs = _runs([r.score for r in ref])
            if qi < 170:  # random queries: ranks mostly one-for-one
                total_ranks += k
                exact_ranks += sum(1 for a, b in runs if b - a == 1 and a < k)
            if qi >= 170:  # cluster and duplicate queries must really exercise the set rule
                assert any(b - a > 1 for a, b in runs), qi
    # The 170 random queries are checked mostly one-for-one (measured 98.4%; the rest are
    # cluster members in their top-k plus a few chance near-ties (within GAP) between
    # unrelated random vectors; both legitimately form near-tie runs). The 30 adversarial
    # cluster/duplicate queries are excluded: they diluted this ratio to ~0.94 and are covered
    # by the set rule.
    assert exact_ranks / total_ranks > 0.97


def test_duplicate_texts_come_back_in_row_key_order(world: World) -> None:
    results = asyncio.run(_search_all(world, [10], indices=list(world.dup_queries)))
    for qi, g in world.dup_queries.items():
        hits = results[(qi, 10)]
        assert [h.chunk_id for h in hits[:3]] == world.dup_groups[g]
        ref = exact_cosine_top_k(world.queries[qi], world.matrix, 3)
        assert [world.ids[r.index] for r in ref] == world.dup_groups[g]
        assert [h.score for h in hits[:3]] == [pytest.approx(1.0, abs=1e-6)] * 3


def test_result_types_and_k_bounds(world: World) -> None:
    results = asyncio.run(_search_all(world, [5, N + 10], n_queries=1))
    hits = results[(0, 5)]
    assert [h.rank for h in hits] == [1, 2, 3, 4, 5]
    assert all(type(h.rank) is int and type(h.score) is float for h in hits)
    assert all(isinstance(h.chunk_id, UUID) for h in hits)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert len(results[(0, N + 10)]) == N


def test_empty_ready_build_returns_nothing(world: World) -> None:
    async def go() -> list[Any]:
        async with await AsyncConnection.connect(world.url) as conn:
            empty = await index_builds.start(
                conn,
                collection_id=world.build.collection_id,
                doc_set_hash="empty",
                config_hash="c",
                chunker_config={},
                embed_model=MODEL,
                embed_revision=REVISION,
                environment={},
            )
            await index_builds.mark_ready(conn, empty.id)
            ready = await index_builds.get(conn, empty.id)
            assert ready is not None
            return await search_build(conn, build=ready, query=world.queries[0], k=5)

    assert asyncio.run(go()) == []


# --- EXPLAIN: the shipped statement must never use an ANN index -------------------------


def _index_names(node: dict[str, Any]) -> list[str]:
    names = [node["Index Name"]] if "Index Name" in node else []
    for child in node.get("Plans", []):
        names.extend(_index_names(child))
    return names


def _ann_indexes_in_plan(conn: psycopg.Connection[Any], plan_sql: str, params: Any) -> list[str]:
    """Names of hnsw/ivfflat indexes the plan of `plan_sql` uses."""
    row = conn.execute("EXPLAIN (FORMAT JSON) " + plan_sql, params).fetchone()
    assert row is not None
    names = _index_names(row[0][0]["Plan"])
    if not names:
        return []
    found = conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_am a ON a.oid = c.relam"
        " WHERE c.relname = ANY(%s) AND a.amname IN ('hnsw', 'ivfflat')",
        (names,),
    ).fetchall()
    return [r[0] for r in found]


def test_search_plan_uses_no_ann_index(world: World) -> None:
    params = {
        "q": "[" + ",".join(["0.05"] * DIM) + "]",
        "model": MODEL,
        "revision": REVISION,
        "build_id": world.build.id,
        "k": 10,
    }
    with psycopg.connect(world.url) as conn:
        assert _ann_indexes_in_plan(conn, SEARCH_SQL, params) == []


def test_explain_checker_flags_an_hnsw_index(world: World) -> None:
    """Negative control: with an HNSW index present and forced, the checker must notice."""
    q = "[" + ",".join(["0.05"] * DIM) + "]"
    with psycopg.connect(world.url) as conn:
        conn.execute("CREATE INDEX ix_ctl ON embeddings USING hnsw (vector vector_cosine_ops)")
        conn.execute("SET LOCAL enable_seqscan = off")
        flagged = _ann_indexes_in_plan(
            conn, "SELECT 1 FROM embeddings ORDER BY vector <=> %s::vector LIMIT 5", (q,)
        )
        conn.rollback()
    assert flagged == ["ix_ctl"]
    with psycopg.connect(world.url) as conn:  # the rollback removed the control index
        assert (
            conn.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_ctl'").fetchone() is None
        )


# --- break-it (QA) ----------------------------------------------------------------------


def _search_one(w: World, q: Vec, k: int = 5) -> list[Any]:
    async def go() -> list[Any]:
        async with await AsyncConnection.connect(w.url) as conn:
            return await search_build(conn, build=w.build, query=q, k=k)

    return asyncio.run(go())


@pytest.mark.parametrize("scale", [1e-30, 1e-20, 1e30])
def test_extreme_magnitude_query_scores_are_finite(world: World, scale: float) -> None:
    """Direction is what matters: a tiny/huge but non-zero query must not yield NaN scores."""
    q = (world.queries[0] * np.float32(scale)).astype(np.float32)
    assert np.isfinite(q).all() and q.any()
    hits = _search_one(world, q)
    assert hits and all(np.isfinite(h.score) for h in hits)


def test_scores_stay_within_cosine_range(world: World) -> None:
    """An exact-duplicate query must not score above 1.0 (1 - float32 distance can overshoot)."""
    hits = _search_one(world, world.queries[170], k=10)
    assert all(-1.0 <= h.score <= 1.0 for h in hits)


def test_huge_k_rejected_as_value_error(world: World) -> None:
    with pytest.raises(ValueError, match="k"):
        _search_one(world, world.queries[0], k=2**63)
