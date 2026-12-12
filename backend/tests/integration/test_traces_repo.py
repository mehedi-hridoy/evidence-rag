"""Repository tests against real Postgres, with a real index build."""

import contextlib
from typing import Any
from uuid import UUID

import anyio
import psycopg
import pytest
from psycopg import AsyncConnection

from evidencerag.adapters.storage import traces as repo
from evidencerag.domain.ids import ChunkId, IndexBuildId, QuestionId
from evidencerag.domain.question import Question, QuestionType
from evidencerag.domain.trace import ContextStage, Hit, Trace, VectorStage

pytestmark = pytest.mark.integration

B = IndexBuildId(UUID("00000000-0000-7000-8000-0000000000b1"))
C1 = ChunkId(UUID("00000000-0000-7000-8000-0000000000c1"))


@pytest.fixture(autouse=True)
def _index_build(migrated_db_url: str) -> None:
    """Insert the index build that B points at (traces and runs reference it)."""
    with psycopg.connect(migrated_db_url) as conn:
        row = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
        assert row is not None
        conn.execute(
            "INSERT INTO index_builds"
            " (id, collection_id, doc_set_hash, config_hash, chunker_config,"
            "  embed_model, embed_revision)"
            " VALUES (%s, %s, 'd', 'c', '{}'::jsonb, 'm', 'r')",
            (B, row[0]),
        )


def qs(ids: list[str]) -> list[Question]:
    return [
        Question(
            id=QuestionId(i),
            text=f"text {i}",
            type=QuestionType.UNANSWERABLE,
            paraphrased=False,
            answerable=False,
            reference_answer="",
            evidence=(),
        )
        for i in ids
    ]


RUN_KW: dict[str, Any] = {
    "build_id": B,
    "config_hash": "h",
    "dataset": "fa",
    "dataset_version": "1",
    "split": "dev",
    "git_commit": "abc-dirty",
    "environment": {"python": "3.13"},
}


def make(ms: float = 14.0, query: str = "q", score: float = 0.1 + 0.2) -> Trace:
    return Trace(
        origin="eval",
        build_id=B,
        config_hash="h",
        query=query,
        vector=VectorStage(hits=(Hit(chunk=C1, rank=1, score=score),), ms=ms),
        context=ContextStage(chunks=(C1,), history_turns=0, dropped_turns=0, tokens=7),
    )


def run_db(url: str, fn: Any) -> Any:
    async def main() -> Any:
        async with await AsyncConnection.connect(url, autocommit=True) as conn:
            return await fn(conn)

    return anyio.run(main)


@pytest.mark.parametrize(
    "score", [0.1 + 0.2, 1e-9, 1 / 3, 123456789.123456789, 5e-324, -0.0, 1e20, 1e15]
)
def test_trace_round_trip_via_jsonb_is_exact(migrated_db_url: str, score: float) -> None:
    async def go(conn: Any) -> Any:
        return await repo.get_trace(conn, await repo.insert_trace(conn, make(score=score)))

    assert run_db(migrated_db_url, go) == make(score=score)


@pytest.mark.parametrize("score", [-0.0, 1e20])
def test_stored_det_hash_is_the_write_time_hash(migrated_db_url: str, score: float) -> None:
    async def go(conn: Any) -> Any:
        t = await repo.insert_trace(conn, make(score=score))
        return await repo.get_det_hash(conn, t)

    assert run_db(migrated_db_url, go) == make(score=score).det_hash()
    assert make(score=-0.0).det_hash() == make(score=0.0).det_hash()


def test_det_hash_stored_and_ignores_timings(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        a = await repo.insert_trace(conn, make(ms=1.0))
        b = await repo.insert_trace(conn, make(ms=500.0))
        c = await repo.insert_trace(conn, make(query="other"))
        return [await repo.get_det_hash(conn, t) for t in (a, b, c)]

    ha, hb, hc = run_db(migrated_db_url, go)
    assert ha == hb == make().det_hash()
    assert hc != ha


def test_get_missing_trace(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        return await repo.get_trace(conn, UUID(int=0))  # type: ignore[arg-type]

    assert run_db(migrated_db_url, go) is None


@pytest.mark.parametrize("stmt", ["UPDATE traces SET query = 'x'", "DELETE FROM traces"])
def test_traces_are_immutable(migrated_db_url: str, stmt: str) -> None:
    async def go(conn: Any) -> None:
        await repo.insert_trace(conn, make())
        await conn.execute(stmt)

    with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
        run_db(migrated_db_url, go)


def test_unknown_schema_version_in_db_fails_loudly(migrated_db_url: str) -> None:
    async def go(conn: Any) -> None:
        t = await repo.insert_trace(conn, make())
        await conn.execute("ALTER TABLE traces DISABLE TRIGGER trg_traces_immutable")
        await conn.execute("UPDATE traces SET schema_version = 99 WHERE id = %s", (t,))
        await repo.get_trace(conn, t)

    with pytest.raises(ValueError, match="schema_version"):
        run_db(migrated_db_url, go)


def test_run_lifecycle(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        run = await repo.create_run(conn, questions=qs(["q2", "q1", "q3"]), **RUN_KW)
        first = await repo.pending_question_ids(conn, run, include_failed=False)
        await repo.complete_item(conn, run, "q1", make())
        await repo.fail_item(conn, run, "q2", "boom")
        plain = await repo.pending_question_ids(conn, run, include_failed=False)
        retry = await repo.pending_question_ids(conn, run, include_failed=True)
        await repo.finish_run(conn, run, "incomplete")
        return first, plain, retry

    first, plain, retry = run_db(migrated_db_url, go)
    assert first == ["q1", "q2", "q3"]
    assert plain == ["q3"]
    assert retry == ["q2", "q3"]


def test_create_run_stores_question_facts(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        run = await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        cur = await conn.execute(
            "SELECT question_type, answerable FROM run_items WHERE run_id = %s", (run,)
        )
        return await cur.fetchall()

    assert run_db(migrated_db_url, go) == [("unanswerable", False)]


def test_create_run_is_atomic(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        with pytest.raises(psycopg.errors.UniqueViolation):
            await repo.create_run(conn, questions=qs(["q1", "q1"]), **RUN_KW)
        cur = await conn.execute("SELECT count(*) FROM runs")
        return (await cur.fetchone())[0]

    assert run_db(migrated_db_url, go) == 0


def test_complete_item_is_atomic(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        run = await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        with pytest.raises(LookupError):
            await repo.complete_item(conn, run, "missing", make())  # trace insert rolled back
        cur = await conn.execute("SELECT count(*) FROM traces")
        return (await cur.fetchone())[0]

    assert run_db(migrated_db_url, go) == 0


def test_run_item_pk_and_status_checks(migrated_db_url: str) -> None:
    async def go(conn: Any) -> None:
        run = await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        await conn.execute("INSERT INTO run_items (run_id, question_id) VALUES (%s, 'q1')", (run,))

    with pytest.raises(psycopg.errors.UniqueViolation):
        run_db(migrated_db_url, go)


@pytest.mark.parametrize(
    ("stmt", "constraint"),
    [
        ("UPDATE run_items SET status = 'done'", "ck_run_items_done_has_trace"),
        ("UPDATE run_items SET status = 'weird'", "ck_run_items_status"),
        ("UPDATE runs SET status = 'weird'", "ck_runs_status"),
    ],
)
def test_status_checks(migrated_db_url: str, stmt: str, constraint: str) -> None:
    async def go(conn: Any) -> None:
        await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        await conn.execute(stmt)

    with pytest.raises(psycopg.errors.CheckViolation, match=constraint):
        run_db(migrated_db_url, go)


def test_run_with_items_cannot_be_deleted(
    migrated_db_url: str,
) -> None:
    async def go(conn: Any) -> None:
        run = await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        await conn.execute("DELETE FROM runs WHERE id = %s", (run,))

    with pytest.raises(psycopg.errors.RestrictViolation, match="fk_run_items_run"):
        run_db(migrated_db_url, go)


def test_metric_values_keyed_by_params_and_do_nothing_on_conflict(migrated_db_url: str) -> None:
    async def go(conn: Any) -> Any:
        t = await repo.insert_trace(conn, make())
        kw: dict[str, Any] = {"trace_id": t, "metric": "recall", "metric_version": 1}
        v1 = {"k": 5, "dataset_version": "1"}
        first = await repo.put_metric_value(conn, params=v1, value=0.5, **kw)
        again = await repo.put_metric_value(conn, params=v1, value=0.9, **kw)
        await repo.put_metric_value(conn, params={"k": 5, "dataset_version": "2"}, value=None, **kw)
        await repo.put_metric_value(conn, params=v1, value=0.7, **{**kw, "metric_version": 2})
        return first, again, await repo.get_metric_values(conn, t)

    first, again, rows = run_db(migrated_db_url, go)
    assert (first, again) == (True, False)
    assert len(rows) == 3
    assert sorted(r[3] for r in rows if r[3] is not None) == [0.5, 0.7]
    assert sum(r[3] is None for r in rows) == 1  # NULL = not applicable, kept distinct


# --- QA bug hunt (#45): each test below is expected to FAIL until the defect is fixed ---


def test_truncate_cannot_bypass_trace_immutability(migrated_db_url: str) -> None:
    async def go(conn: Any) -> None:
        await repo.insert_trace(conn, make())
        await conn.execute("TRUNCATE traces CASCADE")

    with pytest.raises(psycopg.errors.RestrictViolation, match="immutable"):
        run_db(migrated_db_url, go)


def test_metric_params_hash_ignores_negative_zero_and_int_float(migrated_db_url: str) -> None:
    async def go(conn: Any) -> bool:
        tid = await repo.insert_trace(conn, make())
        kw: dict[str, Any] = {"trace_id": tid, "metric": "m", "metric_version": 1, "value": 1.0}
        await repo.put_metric_value(conn, params={"x": 0.0, "k": 1.0}, **kw)
        return await repo.put_metric_value(conn, params={"x": -0.0, "k": 1}, **kw)

    # Same stored JSONB params -> must be treated as the same key (insert returns False).
    assert run_db(migrated_db_url, go) is False


def test_complete_item_twice_does_not_orphan_first_trace(migrated_db_url: str) -> None:
    async def go(conn: Any) -> int:
        run = await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        await repo.complete_item(conn, run, "q1", make())
        with contextlib.suppress(LookupError):
            await repo.complete_item(conn, run, "q1", make())
        cur = await conn.execute("SELECT count(*) FROM traces")
        row = await cur.fetchone()
        return int(row[0])

    assert run_db(migrated_db_url, go) == 1


def test_fail_item_cannot_overwrite_done_item(migrated_db_url: str) -> None:
    async def go(conn: Any) -> None:
        run = await repo.create_run(conn, questions=qs(["q1"]), **RUN_KW)
        await repo.complete_item(conn, run, "q1", make())
        await repo.fail_item(conn, run, "q1", "boom")

    with pytest.raises(LookupError):
        run_db(migrated_db_url, go)


def test_build_with_traces_cannot_be_deleted(migrated_db_url: str) -> None:
    async def go(conn: Any) -> None:
        await repo.insert_trace(conn, make())
        await conn.execute("DELETE FROM index_builds WHERE id = %s", (B,))

    with pytest.raises(psycopg.errors.RestrictViolation, match="traces_build_id_fkey"):
        run_db(migrated_db_url, go)


def test_build_with_runs_cannot_be_deleted(migrated_db_url: str) -> None:
    async def go(conn: Any) -> None:
        await repo.create_run(conn, questions=qs([]), **RUN_KW)
        await conn.execute("DELETE FROM index_builds WHERE id = %s", (B,))

    with pytest.raises(psycopg.errors.RestrictViolation, match="runs_build_id_fkey"):
        run_db(migrated_db_url, go)
