"""Read-only SQL for the workbench: runs, their items and aggregated metric values (ADR-0036)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage.pipeline_configs import PipelineConfig

Conn = AsyncConnection[TupleRow]
MetricKey = tuple[str, str]  # (metric, params_hash)

UNKNOWN_TYPE = "unknown"


@dataclass(frozen=True, slots=True, kw_only=True)
class RunRow:
    id: UUID
    status: str
    created_at: datetime
    finished_at: datetime | None
    collection_id: UUID
    collection_name: str
    build_id: UUID
    config_hash: str
    config_name: str | None
    config_body: dict[str, Any] | None
    dataset: str
    dataset_version: str
    split: str
    git_commit: str
    environment: dict[str, Any]
    total: int
    done: int
    failed: int
    pending: int
    mode: str = "retrieval"


_RUN_SELECT = """
SELECT r.id, r.status, r.created_at, r.finished_at, c.id, c.name, r.build_id, r.config_hash,
       pc.name, pc.body, r.dataset, r.dataset_version, r.split, r.git_commit, r.environment,
       COALESCE(s.total, 0), COALESCE(s.done, 0), COALESCE(s.failed, 0), COALESCE(s.pending, 0),
       r.mode
FROM runs r
JOIN index_builds b ON b.id = r.build_id
JOIN collections c ON c.id = b.collection_id
LEFT JOIN LATERAL (
    SELECT name, body FROM pipeline_configs WHERE config_hash = r.config_hash ORDER BY id LIMIT 1
) pc ON TRUE
LEFT JOIN LATERAL (
    SELECT count(*) AS total,
           count(*) FILTER (WHERE status = 'done') AS done,
           count(*) FILTER (WHERE status = 'failed') AS failed,
           count(*) FILTER (WHERE status = 'pending') AS pending
    FROM run_items WHERE run_id = r.id
) s ON TRUE
"""


def _run_row(r: TupleRow) -> RunRow:
    return RunRow(
        id=r[0],
        status=r[1],
        created_at=r[2],
        finished_at=r[3],
        collection_id=r[4],
        collection_name=r[5],
        build_id=r[6],
        config_hash=r[7],
        config_name=r[8],
        config_body=r[9],
        dataset=r[10],
        dataset_version=r[11],
        split=r[12],
        git_commit=r[13],
        environment=r[14],
        total=r[15],
        done=r[16],
        failed=r[17],
        pending=r[18],
        mode=r[19],
    )


async def get_run_row(conn: Conn, run_id: UUID) -> RunRow | None:
    cur = await conn.execute(_RUN_SELECT + " WHERE r.id = %s", (run_id,))
    row = await cur.fetchone()
    return None if row is None else _run_row(row)


async def list_run_rows(
    conn: Conn, *, after: tuple[datetime, UUID] | None, limit: int
) -> list[RunRow]:
    """Newest first, keyset on ``(created_at, id)``."""
    if after is None:
        cur = await conn.execute(
            _RUN_SELECT + " ORDER BY r.created_at DESC, r.id DESC LIMIT %s", (limit,)
        )
    else:
        cur = await conn.execute(
            _RUN_SELECT + " WHERE (r.created_at, r.id) < (%s, %s)"
            " ORDER BY r.created_at DESC, r.id DESC LIMIT %s",
            (after[0], after[1], limit),
        )
    return [_run_row(r) for r in await cur.fetchall()]


@dataclass(frozen=True, slots=True)
class Aggregate:
    mean: float | None
    n: int  # non-null values


async def metric_aggregates(
    conn: Conn,
    wanted: Sequence[tuple[UUID, str, str]],
    *,
    metric_version: int,
    by_type: bool = False,
) -> dict[tuple[UUID, str | None, str, str], Aggregate]:
    """Mean and n per ``(run_id, type, metric, params_hash)`` over the run's done items.

    ``wanted`` is a list of ``(run_id, metric, params_hash)``. ``type`` is None unless
    ``by_type`` (then NULL question types are reported as ``unknown``). Absent keys have no rows.
    """
    if not wanted:
        return {}
    type_expr = "COALESCE(ri.question_type, %s::text)" if by_type else "NULL::text"
    type_params: tuple[str, ...] = (UNKNOWN_TYPE,) if by_type else ()
    cur = await conn.execute(
        f"SELECT ri.run_id, {type_expr}, mv.metric, mv.params_hash, avg(mv.value),"  # noqa: S608
        " count(mv.value)"
        " FROM run_items ri JOIN metric_values mv ON mv.trace_id = ri.trace_id"
        " WHERE ri.status = 'done' AND mv.metric_version = %s"
        " AND (ri.run_id, mv.metric, mv.params_hash) IN"
        "   (SELECT * FROM unnest(%s::uuid[], %s::text[], %s::text[]))"
        " GROUP BY 1, 2, 3, 4",
        (
            *type_params,
            metric_version,
            [w[0] for w in wanted],
            [w[1] for w in wanted],
            [w[2] for w in wanted],
        ),
    )
    return {(r[0], r[1], r[2], r[3]): Aggregate(mean=r[4], n=r[5]) for r in await cur.fetchall()}


async def type_counts(conn: Conn, run_id: UUID) -> dict[str, int]:
    cur = await conn.execute(
        f"SELECT COALESCE(question_type, '{UNKNOWN_TYPE}'), count(*) FROM run_items"  # noqa: S608
        " WHERE run_id = %s GROUP BY 1",
        (run_id,),
    )
    return {r[0]: r[1] for r in await cur.fetchall()}


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemRow:
    question_id: str
    question_type: str | None
    answerable: bool | None
    status: str
    error: str | None
    trace_id: UUID | None
    query: str | None


async def list_item_rows(
    conn: Conn, run_id: UUID, *, after: str | None, limit: int
) -> list[ItemRow]:
    """Items ordered by ``question_id`` (byte order), keyset on it."""
    cur = await conn.execute(
        "SELECT ri.question_id, ri.question_type, ri.answerable, ri.status, ri.error,"
        " ri.trace_id, t.query FROM run_items ri LEFT JOIN traces t ON t.id = ri.trace_id"
        ' WHERE ri.run_id = %s AND (%s::text IS NULL OR ri.question_id COLLATE "C" > %s::text)'
        ' ORDER BY ri.question_id COLLATE "C" LIMIT %s',
        (run_id, after, after, limit),
    )
    return [
        ItemRow(
            question_id=r[0],
            question_type=r[1],
            answerable=r[2],
            status=r[3],
            error=r[4],
            trace_id=r[5],
            query=r[6],
        )
        for r in await cur.fetchall()
    ]


async def values_for_traces(
    conn: Conn, trace_ids: Sequence[UUID], keys: Sequence[MetricKey], *, metric_version: int
) -> dict[tuple[UUID, str, str], float | None]:
    """Stored values per ``(trace_id, metric, params_hash)``; missing rows are absent."""
    if not trace_ids or not keys:
        return {}
    cur = await conn.execute(
        "SELECT trace_id, metric, params_hash, value FROM metric_values"
        " WHERE trace_id = ANY(%s) AND metric_version = %s AND (metric, params_hash) IN"
        "   (SELECT * FROM unnest(%s::text[], %s::text[]))",
        (list(trace_ids), metric_version, [k[0] for k in keys], [k[1] for k in keys]),
    )
    return {(r[0], r[1], r[2]): r[3] for r in await cur.fetchall()}


@dataclass(frozen=True, slots=True, kw_only=True)
class DoneItem:
    question_type: str | None
    trace_id: UUID
    values: dict[MetricKey, float | None]


async def done_item_values(
    conn: Conn, run_id: UUID, keys: Sequence[MetricKey], *, metric_version: int
) -> dict[str, DoneItem]:
    """Per question: the done item with the stored values of ``keys`` (None if null or absent)."""
    cur = await conn.execute(
        "SELECT question_id, question_type, trace_id FROM run_items"
        " WHERE run_id = %s AND status = 'done'",
        (run_id,),
    )
    items = await cur.fetchall()
    values = await values_for_traces(
        conn, [r[2] for r in items], keys, metric_version=metric_version
    )
    return {
        r[0]: DoneItem(
            question_type=r[1],
            trace_id=r[2],
            values={k: values.get((r[2], k[0], k[1])) for k in keys},
        )
        for r in items
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class StrataRow:
    question_id: str
    status: str
    trace_id: UUID | None
    question_language: str | None
    question_register: str | None
    evidence_language: str | None


async def item_strata(conn: Conn, run_id: UUID) -> list[StrataRow]:
    """Every item of the run with its frozen language strata, ordered by ``question_id``."""
    cur = await conn.execute(
        "SELECT question_id, status, trace_id, question_language, question_register,"
        " evidence_language FROM run_items WHERE run_id = %s"
        ' ORDER BY question_id COLLATE "C"',
        (run_id,),
    )
    return [
        StrataRow(
            question_id=r[0],
            status=r[1],
            trace_id=r[2],
            question_language=r[3],
            question_register=r[4],
            evidence_language=r[5],
        )
        for r in await cur.fetchall()
    ]


async def list_pipeline_configs(conn: Conn, *, limit: int) -> list[PipelineConfig]:
    """Newest first."""
    cur = await conn.execute(
        "SELECT id, name, body, config_hash, created_at FROM pipeline_configs"
        " ORDER BY created_at DESC, id DESC LIMIT %s",
        (limit,),
    )
    return [
        PipelineConfig(
            id=r[0], name=r[1], body=r[2], config_hash=r[3], created_at=r[4], created=False
        )
        for r in await cur.fetchall()
    ]


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerItem:
    question_id: str
    answerable: bool | None
    finish_reason: str | None  # generate stage, e.g. ``length``
    values: dict[str, float | None]  # answer metric name -> stored value (absent = not computed)


async def answer_items(
    conn: Conn, run_id: UUID, *, metric_version: int, params_hash: str
) -> list[AnswerItem]:
    """Done items of an answer run with their stored answer values, ordered by question id."""
    cur = await conn.execute(
        "SELECT ri.question_id, ri.answerable, t.stages -> 'generate' ->> 'finish_reason',"
        " mv.metric, mv.value"
        " FROM run_items ri JOIN traces t ON t.id = ri.trace_id"
        " LEFT JOIN metric_values mv ON mv.trace_id = ri.trace_id"
        "  AND mv.metric_version = %s AND mv.params_hash = %s"
        " WHERE ri.run_id = %s AND ri.status = 'done'"
        ' ORDER BY ri.question_id COLLATE "C"',
        (metric_version, params_hash, run_id),
    )
    by_q: dict[str, AnswerItem] = {}
    for qid, answerable, finish, metric, value in await cur.fetchall():
        item = by_q.setdefault(
            qid,
            AnswerItem(question_id=qid, answerable=answerable, finish_reason=finish, values={}),
        )
        if metric is not None:
            item.values[metric] = value
    return list(by_q.values())


async def build_chunkers(conn: Conn, build_ids: Sequence[UUID]) -> dict[UUID, dict[str, Any]]:
    cur = await conn.execute(
        "SELECT id, chunker_config FROM index_builds WHERE id = ANY(%s)", (list(build_ids),)
    )
    return {r[0]: r[1] for r in await cur.fetchall()}


@dataclass(frozen=True, slots=True)
class GradedRow:
    question_id: str
    answerable: bool | None
    abstained: bool | None  # None: answer metrics not computed yet
    grades: dict[str, float | None]  # judge model -> correctness (0, 0.5 or 1)


async def graded_rows(
    conn: Conn,
    run_id: UUID,
    *,
    answer_version: int,
    answer_params_hash: str,
    judge_metric: str,
    judge_version: int,
    rubric_version: int,
) -> list[GradedRow]:
    """Done items of an answer run with the stored refusal flag and the judges' grades."""
    cur = await conn.execute(
        "SELECT ri.question_id, ri.answerable, ab.value,"
        " jsonb_object_agg(jc.params ->> 'judge_model', jc.value)"
        "   FILTER (WHERE jc.trace_id IS NOT NULL)"
        " FROM run_items ri"
        " LEFT JOIN metric_values ab ON ab.trace_id = ri.trace_id AND ab.metric = 'abstained'"
        "  AND ab.metric_version = %s AND ab.params_hash = %s"
        " LEFT JOIN metric_values jc ON jc.trace_id = ri.trace_id AND jc.metric = %s"
        "  AND jc.metric_version = %s AND (jc.params ->> 'rubric_version')::int = %s"
        " WHERE ri.run_id = %s AND ri.status = 'done'"
        " GROUP BY ri.question_id, ri.answerable, ab.value ORDER BY ri.question_id",
        (answer_version, answer_params_hash, judge_metric, judge_version, rubric_version, run_id),
    )
    return [
        GradedRow(r[0], r[1], None if r[2] is None else r[2] > 0, r[3] or {})
        for r in await cur.fetchall()
    ]


@dataclass(frozen=True, slots=True)
class StepTimes:
    n: int
    search_ms: float | None
    first_word_ms: float | None
    writing_ms: float | None
    check_ms: float | None


async def median_step_times(conn: Conn, run_id: UUID) -> StepTimes:
    """Median time of each step over the run's answers. Replayed (cached) answers are left out:
    their times say nothing about the model."""
    cur = await conn.execute(
        """
SELECT count(*),
       percentile_cont(0.5) WITHIN GROUP (ORDER BY search),
       percentile_cont(0.5) WITHIN GROUP (ORDER BY first_token),
       percentile_cont(0.5) WITHIN GROUP (ORDER BY total - first_token),
       percentile_cont(0.5) WITHIN GROUP (ORDER BY checking)
FROM (
  SELECT COALESCE((t.stages #>> '{vector,ms}')::float8, 0)
       + COALESCE((t.stages #>> '{bm25,ms}')::float8, 0)
       + COALESCE((t.stages #>> '{fused,ms}')::float8, 0)
       + COALESCE((t.stages #>> '{reranked,ms}')::float8, 0) AS search,
         (t.stages #>> '{generate,first_token_ms}')::float8 AS first_token,
         (t.stages #>> '{generate,total_ms}')::float8 AS total,
         (t.stages #>> '{verify,ms}')::float8 AS checking
  FROM run_items ri JOIN traces t ON t.id = ri.trace_id
  WHERE ri.run_id = %s AND ri.status = 'done' AND t.stages #>> '{generate,first_token_ms}' <> ''
    AND NOT EXISTS (SELECT 1 FROM llm_calls c
                    WHERE c.trace_id = t.id AND c.stage = 'generate' AND c.cache_hit)
) s""",
        (run_id,),
    )
    row = await cur.fetchone()
    assert row is not None
    return StepTimes(*row)
