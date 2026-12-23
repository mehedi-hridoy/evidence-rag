"""SQL for traces, runs, run items and metric values. Callers own the connection/transaction."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb

from evidencerag.adapters.storage.generations import LlmCall, insert_llm_call
from evidencerag.core.language import evidence_language
from evidencerag.domain.canonical import canonical_json, sha256_hex
from evidencerag.domain.ids import IndexBuildId, RunId, TraceId
from evidencerag.domain.question import Question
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
    questions: Sequence[Question],
    mode: str = "retrieval",
) -> RunId:
    """Insert the run and all its pending items atomically (freezes the question list)."""
    async with conn.transaction():
        cur = await conn.execute(
            "INSERT INTO runs"
            " (build_id, config_hash, dataset, dataset_version, split, git_commit, environment,"
            " mode) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                build_id,
                config_hash,
                dataset,
                dataset_version,
                split,
                git_commit,
                Jsonb(environment),
                mode,
            ),
        )
        row = await cur.fetchone()
        assert row is not None
        run_id = RunId(row[0])
        async with conn.cursor() as c:
            await c.executemany(
                "INSERT INTO run_items (run_id, question_id, question_type, answerable,"
                " question_language, question_register, evidence_language)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [
                    (
                        run_id,
                        q.id,
                        q.type.value,
                        q.answerable,
                        q.language,
                        q.register,
                        evidence_language([e.text for e in q.evidence]),
                    )
                    for q in sorted(questions, key=lambda q: q.id)
                ],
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


async def complete_item(
    conn: Conn,
    run_id: RunId,
    question_id: str,
    trace: Trace,
    llm_calls: Sequence[LlmCall] = (),
) -> TraceId:
    """One transaction: insert the trace, its ``llm_calls`` and mark the item done (ADR-0028 §6)."""
    async with conn.transaction():
        trace_id = await insert_trace(conn, trace)
        for call in llm_calls:
            await insert_llm_call(conn, trace_id, call)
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


async def has_metric_value(
    conn: Conn, *, trace_id: UUID, metric: str, metric_version: int, params: dict[str, Any]
) -> bool:
    """Whether the metric row exists (a NULL value counts: it records "not applicable")."""
    cur = await conn.execute(
        "SELECT 1 FROM metric_values WHERE trace_id = %s AND metric = %s"
        " AND metric_version = %s AND params_hash = %s",
        (trace_id, metric, metric_version, sha256_hex(canonical_json(params))),
    )
    return await cur.fetchone() is not None


async def judge_values(
    conn: Conn,
    *,
    metric: str,
    metric_version: int,
    judge_model: str,
    rubric_version: int,
    trace_ids: Sequence[UUID],
) -> dict[UUID, float]:
    """Non-NULL judge values of the given traces for one judge model and rubric version."""
    cur = await conn.execute(
        "SELECT trace_id, value FROM metric_values WHERE metric = %s AND metric_version = %s"
        " AND params->>'judge_model' = %s AND (params->>'rubric_version')::int = %s"
        " AND trace_id = ANY(%s) AND value IS NOT NULL",
        (metric, metric_version, judge_model, rubric_version, list(trace_ids)),
    )
    return {r[0]: float(r[1]) for r in await cur.fetchall()}


async def get_trace_stages(conn: Conn, trace_id: UUID) -> dict[str, Any] | None:
    """The raw ``stages`` JSON of a trace, for readers that need fields newer than ``Trace``."""
    cur = await conn.execute("SELECT stages FROM traces WHERE id = %s", (trace_id,))
    row = await cur.fetchone()
    return None if row is None else dict(row[0])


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
    mode: str = "retrieval"


async def get_run(conn: Conn, run_id: UUID) -> StoredRun | None:
    cur = await conn.execute(
        "SELECT id, build_id, config_hash, dataset, dataset_version, split, git_commit, status,"
        " environment, mode FROM runs WHERE id = %s",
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
        mode=r[9],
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


@dataclass(frozen=True, slots=True, kw_only=True)
class TraceRow:
    """A trace as stored: ``stages`` is the raw JSON, unmodified (ADR-0036 trace view)."""

    id: UUID
    origin: str
    created_at: datetime
    build_id: UUID
    config_hash: str
    query: str
    rewritten_query: str | None
    schema_version: int
    stages: dict[str, Any]


async def get_trace_row(conn: Conn, trace_id: UUID) -> TraceRow | None:
    cur = await conn.execute(
        "SELECT id, origin, created_at, build_id, config_hash, query, rewritten_query,"
        " schema_version, stages FROM traces WHERE id = %s",
        (trace_id,),
    )
    r = await cur.fetchone()
    if r is None:
        return None
    return TraceRow(
        id=r[0],
        origin=r[1],
        created_at=r[2],
        build_id=r[3],
        config_hash=r[4],
        query=r[5],
        rewritten_query=r[6],
        schema_version=r[7],
        stages=r[8],
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class TraceLinks:
    run: tuple[UUID, str] | None  # (run_id, question_id)
    chat: tuple[UUID, UUID, UUID] | None  # (conversation_id, message_id, generation_id)
    answer: str | None  # text of the latest completed generation
    draft_id: UUID | None


async def get_trace_links(conn: Conn, trace_id: UUID) -> TraceLinks:
    cur = await conn.execute(
        "SELECT run_id, question_id FROM run_items WHERE trace_id = %s", (trace_id,)
    )
    run_row = await cur.fetchone()
    cur = await conn.execute(
        "SELECT g.conversation_id, g.message_id, g.id FROM generations g"
        " JOIN conversations c ON c.id = g.conversation_id AND c.deleted_at IS NULL"
        " WHERE g.trace_id = %s"
        " ORDER BY (g.status = 'completed') DESC, g.started_at DESC, g.id DESC"
        " LIMIT 1",
        (trace_id,),
    )
    gen = await cur.fetchone()
    cur = await conn.execute(
        "SELECT text FROM generations WHERE trace_id = %s AND status = 'completed'"
        " ORDER BY started_at DESC, id DESC LIMIT 1",
        (trace_id,),
    )
    done = await cur.fetchone()
    cur = await conn.execute("SELECT id FROM golden_drafts WHERE source_trace_id = %s", (trace_id,))
    draft = await cur.fetchone()
    return TraceLinks(
        run=None if run_row is None else (run_row[0], run_row[1]),
        chat=None if gen is None else (gen[0], gen[1], gen[2]),
        answer=None if done is None else done[0],
        draft_id=None if draft is None else draft[0],
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ChunkInfo:
    id: UUID
    document_id: UUID
    filename: str
    heading_path: list[str]
    start: int
    end: int
    token_count: int
    preview: str


async def chunk_infos(conn: Conn, chunk_ids: Sequence[UUID]) -> dict[UUID, ChunkInfo]:
    if not chunk_ids:
        return {}
    cur = await conn.execute(
        "SELECT c.id, c.document_id, d.filename, c.heading_path, c.start_char, c.end_char,"
        " c.token_count,"
        " substr(d.text || '', c.start_char + 1, LEAST(c.end_char - c.start_char, 300))"
        " FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = ANY(%s)",
        (list(chunk_ids),),
    )
    return {
        r[0]: ChunkInfo(
            id=r[0],
            document_id=r[1],
            filename=r[2],
            heading_path=r[3],
            start=r[4],
            end=r[5],
            token_count=r[6],
            preview=r[7],
        )
        for r in await cur.fetchall()
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class LlmCallRow:
    stage: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    ms: float
    cost_usd: float | None
    cache_hit: bool


async def list_llm_calls(conn: Conn, trace_id: UUID) -> list[LlmCallRow]:
    cur = await conn.execute(
        "SELECT stage, model, input_tokens, output_tokens, ms, cost_usd::float8, cache_hit"
        " FROM llm_calls WHERE trace_id = %s ORDER BY created_at, id",
        (trace_id,),
    )
    return [
        LlmCallRow(
            stage=r[0],
            model=r[1],
            input_tokens=r[2],
            output_tokens=r[3],
            ms=r[4],
            cost_usd=r[5],
            cache_hit=r[6],
        )
        for r in await cur.fetchall()
    ]
