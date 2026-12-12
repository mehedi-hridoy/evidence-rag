"""SQL for traces, runs, run items and metric values. Callers own the connection/transaction."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb

from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import IndexBuildId, RunId, TraceId
from evidencerag.domain.trace import Trace

Conn = AsyncConnection[TupleRow]


async def insert_trace(conn: Conn, trace: Trace) -> TraceId:
    cur = await conn.execute(
        "INSERT INTO traces"
        " (origin, build_id, config_hash, query, rewritten_query, stages, schema_version, det_hash)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            trace.origin,
            trace.build_id,
            trace.config_hash,
            trace.query,
            trace.rewritten_query,
            Jsonb(trace.stages_to_json()),
            trace.schema_version,
            trace.det_hash(),
        ),
    )
    row = await cur.fetchone()
    assert row is not None
    return TraceId(row[0])


async def get_trace(conn: Conn, trace_id: TraceId) -> Trace | None:
    cur = await conn.execute(
        "SELECT origin, build_id, config_hash, query, rewritten_query, stages, schema_version"
        " FROM traces WHERE id = %s",
        (trace_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return Trace.from_columns(
        origin=row[0],
        build_id=IndexBuildId(row[1]),
        config_hash=row[2],
        query=row[3],
        rewritten_query=row[4],
        stages=row[5],
        schema_version=row[6],
    )


async def get_det_hash(conn: Conn, trace_id: TraceId) -> str | None:
    cur = await conn.execute("SELECT det_hash FROM traces WHERE id = %s", (trace_id,))
    row = await cur.fetchone()
    return None if row is None else str(row[0])


async def create_run(
    conn: Conn,
    *,
    build_id: IndexBuildId,
    config_hash: str,
    dataset: str,
    dataset_version: str,
    split: str,
    git_commit: str,
    environment: dict[str, Any],
    question_ids: Sequence[str],
) -> RunId:
    """Insert the run and all its pending items atomically (freezes the question list)."""
    async with conn.transaction():
        cur = await conn.execute(
            "INSERT INTO runs"
            " (build_id, config_hash, dataset, dataset_version, split, git_commit, environment)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                build_id,
                config_hash,
                dataset,
                dataset_version,
                split,
                git_commit,
                Jsonb(environment),
            ),
        )
        row = await cur.fetchone()
        assert row is not None
        run_id = RunId(row[0])
        async with conn.cursor() as c:
            await c.executemany(
                "INSERT INTO run_items (run_id, question_id) VALUES (%s, %s)",
                [(run_id, q) for q in sorted(question_ids)],
            )
    return run_id


async def pending_question_ids(conn: Conn, run_id: RunId, *, include_failed: bool) -> list[str]:
    statuses = ["pending", "failed"] if include_failed else ["pending"]
    cur = await conn.execute(
        "SELECT question_id FROM run_items WHERE run_id = %s AND status = ANY(%s)"
        ' ORDER BY question_id COLLATE "C"',
        (run_id, statuses),
    )
    return [r[0] for r in await cur.fetchall()]


async def complete_item(conn: Conn, run_id: RunId, question_id: str, trace: Trace) -> TraceId:
    """One transaction: insert the trace and mark the item done (ADR-0028 §6)."""
    async with conn.transaction():
        trace_id = await insert_trace(conn, trace)
        cur = await conn.execute(
            "UPDATE run_items SET status = 'done', trace_id = %s, error = NULL"
            " WHERE run_id = %s AND question_id = %s AND status <> 'done'",
            (trace_id, run_id, question_id),
        )
        if cur.rowcount != 1:
            raise LookupError(f"no run item ({run_id}, {question_id})")
    return trace_id


async def fail_item(conn: Conn, run_id: RunId, question_id: str, error: str) -> None:
    cur = await conn.execute(
        "UPDATE run_items SET status = 'failed', error = %s"
        " WHERE run_id = %s AND question_id = %s AND status <> 'done'",
        (error, run_id, question_id),
    )
    if cur.rowcount != 1:
        raise LookupError(f"no run item ({run_id}, {question_id})")


async def finish_run(conn: Conn, run_id: RunId, status: str) -> None:
    await conn.execute(
        "UPDATE runs SET status = %s, finished_at = NOW() WHERE id = %s", (status, run_id)
    )


async def put_metric_value(
    conn: Conn,
    *,
    trace_id: TraceId,
    metric: str,
    metric_version: int,
    params: dict[str, Any],
    value: float | None,
) -> bool:
    """Insert once; returns False if the key already existed (values are pure, ADR-0028 §7)."""
    if value is not None and not math.isfinite(value):
        raise ValueError("metric value must be finite or None")
    params_hash = sha256_hex(canonical_json(params))
    cur = await conn.execute(
        "INSERT INTO metric_values (trace_id, metric, metric_version, params_hash, params, value)"
        " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (trace_id, metric, metric_version, params_hash, Jsonb(params), value),
    )
    return cur.rowcount == 1


async def get_metric_values(conn: Conn, trace_id: UUID) -> list[tuple[str, int, str, float | None]]:
    cur = await conn.execute(
        "SELECT metric, metric_version, params_hash, value FROM metric_values"
        " WHERE trace_id = %s ORDER BY metric, metric_version, params_hash",
        (trace_id,),
    )
    return [(r[0], r[1], r[2], r[3]) for r in await cur.fetchall()]


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredRun:
    id: RunId
    build_id: IndexBuildId
    config_hash: str
    dataset: str
    dataset_version: str
    split: str
    git_commit: str
    status: str
    environment: dict[str, Any]


async def get_run(conn: Conn, run_id: UUID) -> StoredRun | None:
    cur = await conn.execute(
        "SELECT id, build_id, config_hash, dataset, dataset_version, split, git_commit, status,"
        " environment FROM runs WHERE id = %s",
        (run_id,),
    )
    r = await cur.fetchone()
    if r is None:
        return None
    return StoredRun(
        id=RunId(r[0]),
        build_id=IndexBuildId(r[1]),
        config_hash=r[2],
        dataset=r[3],
        dataset_version=r[4],
        split=r[5],
        git_commit=r[6],
        status=r[7],
        environment=r[8],
    )


async def set_run_running(conn: Conn, run_id: RunId) -> None:
    await conn.execute(
        "UPDATE runs SET status = 'running', finished_at = NULL WHERE id = %s", (run_id,)
    )


async def try_lock_run(conn: Conn, run_id: UUID) -> bool:
    """Session-level advisory lock: one runner per run; dies with the connection."""
    cur = await conn.execute(
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 1))", ("run:" + str(run_id),)
    )
    row = await cur.fetchone()
    return bool(row and row[0])


async def unlock_all(conn: Conn) -> None:
    await conn.execute("SELECT pg_advisory_unlock_all()")


async def count_unfinished(conn: Conn, run_id: UUID) -> int:
    """Items that are not ``done`` (pending or failed)."""
    cur = await conn.execute(
        "SELECT count(*) FROM run_items WHERE run_id = %s AND status <> 'done'", (run_id,)
    )
    row = await cur.fetchone()
    return int(row[0]) if row else 0


async def done_items(conn: Conn, run_id: UUID) -> list[tuple[str, TraceId]]:
    """(question_id, trace_id) of finished items in question_id order."""
    cur = await conn.execute(
        "SELECT question_id, trace_id FROM run_items"
        " WHERE run_id = %s AND status = 'done' ORDER BY question_id COLLATE \"C\"",
        (run_id,),
    )
    return [(r[0], TraceId(r[1])) for r in await cur.fetchall()]


async def list_run_ids(conn: Conn) -> list[RunId]:
    cur = await conn.execute("SELECT id FROM runs ORDER BY id")
    return [RunId(r[0]) for r in await cur.fetchall()]
