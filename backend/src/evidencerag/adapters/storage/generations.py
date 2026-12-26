"""SQL for generations, citations and llm_calls (ADR-0030). Callers own the transaction."""

from dataclasses import dataclass
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.core.location import describe_location
from evidencerag.domain.conversation import Citation, Generation, GenerationStatus
from evidencerag.domain.ids import (
    ChunkId,
    ConversationId,
    DocumentId,
    GenerationId,
    IndexBuildId,
    MessageId,
    TraceId,
)

Conn = AsyncConnection[TupleRow]

COLS = (
    "id, message_id, conversation_id, build_id, trace_id, status, text, finish_reason, error,"
    " last_event_seq, started_at, finished_at"
)


def to_generation(row: TupleRow) -> Generation:
    return Generation(
        id=GenerationId(row[0]),
        message_id=MessageId(row[1]),
        conversation_id=ConversationId(row[2]),
        build_id=IndexBuildId(row[3]),
        trace_id=None if row[4] is None else TraceId(row[4]),
        status=GenerationStatus(row[5]),
        text=row[6],
        finish_reason=row[7],
        error=row[8],
        last_event_seq=row[9],
        started_at=row[10],
        finished_at=row[11],
    )


async def insert_streaming(
    conn: Conn,
    *,
    message_id: UUID,
    conversation_id: UUID,
    build_id: UUID,
    idempotency_key: str | None = None,
) -> GenerationId:
    cur = await conn.execute(
        "INSERT INTO generations (message_id, conversation_id, build_id, idempotency_key)"
        " VALUES (%s, %s, %s, %s) RETURNING id",
        (message_id, conversation_id, build_id, idempotency_key),
    )
    row = await cur.fetchone()
    if row is None:
        raise RuntimeError("INSERT ... RETURNING returned no row")
    return GenerationId(row[0])


async def get(conn: Conn, generation_id: UUID) -> Generation | None:
    """None also when its chat is deleted (ADR-0049)."""
    cur = await conn.execute(
        "SELECT " + COLS + " FROM generations WHERE id = %s AND EXISTS (SELECT 1 FROM"
        " conversations c WHERE c.id = generations.conversation_id AND c.deleted_at IS NULL)",
        (generation_id,),
    )
    row = await cur.fetchone()
    return None if row is None else to_generation(row)


async def streaming_id(conn: Conn, conversation_id: UUID) -> UUID | None:
    """The conversation's running generation, if any (at most one, ADR-0030)."""
    cur = await conn.execute(
        "SELECT id FROM generations WHERE conversation_id = %s AND status = 'streaming'",
        (conversation_id,),
    )
    row = await cur.fetchone()
    return None if row is None else UUID(str(row[0]))


async def by_idempotency_key(conn: Conn, message_id: UUID, key: str) -> GenerationId | None:
    cur = await conn.execute(
        "SELECT id FROM generations WHERE message_id = %s AND idempotency_key = %s",
        (message_id, key),
    )
    row = await cur.fetchone()
    return None if row is None else GenerationId(row[0])


async def list_for_message(conn: Conn, message_id: UUID) -> list[Generation]:
    """All generations of a message, newest first."""
    cur = await conn.execute(
        "SELECT " + COLS + " FROM generations WHERE message_id = %s ORDER BY id DESC",
        (message_id,),
    )
    return [to_generation(r) for r in await cur.fetchall()]


async def finish(
    conn: Conn,
    generation_id: UUID,
    *,
    status: GenerationStatus,
    text: str,
    finish_reason: str | None,
    error: str | None,
    trace_id: UUID | None,
    last_event_seq: int,
) -> bool:
    """Conditional terminal transition. False: another path already ended it (ADR-0030 rule 2)."""
    if not status.terminal:
        raise ValueError("finish needs a terminal status")
    cur = await conn.execute(
        "UPDATE generations SET status = %s, text = %s, finish_reason = %s, error = %s,"
        " trace_id = %s, last_event_seq = %s, finished_at = NOW()"
        " WHERE id = %s AND status = 'streaming'",
        (status.value, text, finish_reason, error, trace_id, last_event_seq, generation_id),
    )
    return cur.rowcount == 1


async def fail_interrupted(conn: Conn) -> int:
    """Startup sweep: every generation still streaming becomes failed/interrupted."""
    cur = await conn.execute(
        "UPDATE generations SET status = 'failed', error = 'interrupted', finished_at = NOW()"
        " WHERE status = 'streaming'"
    )
    return cur.rowcount


async def insert_citations(
    conn: Conn, generation_id: UUID, citations: list[Citation] | tuple[Citation, ...]
) -> None:
    if not citations:
        return
    async with conn.cursor() as cur:
        await cur.executemany(
            "INSERT INTO citations (generation_id, sentence_idx, marker, sentence_start,"
            " sentence_end, chunk_id, verdict) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    generation_id,
                    c.sentence_idx,
                    c.marker,
                    c.sentence_start,
                    c.sentence_end,
                    c.chunk_id,
                    c.verdict,
                )
                for c in citations
            ],
        )


CITATION_SELECT = (
    "SELECT ci.generation_id, ci.sentence_idx, ci.sentence_start, ci.sentence_end, ci.marker,"
    " ci.chunk_id, ch.document_id, d.filename, ch.start_char, ch.end_char, ci.verdict,"
    " (SELECT jsonb_agg(s -> 'heading_path' ORDER BY (s ->> 'start')::int)"
    " FROM jsonb_array_elements(d.sections) s"
    " WHERE (s ->> 'start')::int < ch.end_char AND (s ->> 'end')::int > ch.start_char)"
    " FROM citations ci LEFT JOIN chunks ch ON ch.id = ci.chunk_id"
    " LEFT JOIN documents d ON d.id = ch.document_id"
)


def to_citation(row: TupleRow) -> Citation:
    """Maps a ``CITATION_SELECT`` row (``generation_id`` first) to a Citation."""
    return Citation(
        sentence_idx=row[1],
        sentence_start=row[2],
        sentence_end=row[3],
        marker=row[4],
        chunk_id=None if row[5] is None else ChunkId(row[5]),
        document_id=None if row[6] is None else DocumentId(row[6]),
        filename=row[7],
        start_char=row[8],
        end_char=row[9],
        verdict=row[10],
        location=describe_location(row[11] or []),
    )


async def list_citations(conn: Conn, generation_id: UUID) -> list[Citation]:
    cur = await conn.execute(
        CITATION_SELECT + " WHERE ci.generation_id = %s"
        " ORDER BY ci.sentence_idx, NULLIF(substring(ci.marker from 2), '')::numeric",
        (generation_id,),
    )
    return [to_citation(r) for r in await cur.fetchall()]


@dataclass(frozen=True, slots=True, kw_only=True)
class LlmCall:
    stage: str
    provider: str
    model: str
    prompt_hash: str
    input_tokens: int | None
    output_tokens: int | None
    first_token_ms: float | None
    ms: float
    cost_usd: float | None
    cache_hit: bool = False


async def insert_llm_call(conn: Conn, trace_id: UUID, call: LlmCall) -> None:
    await conn.execute(
        "INSERT INTO llm_calls (trace_id, stage, provider, model, prompt_hash, input_tokens,"
        " output_tokens, first_token_ms, ms, cost_usd, cache_hit)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            trace_id,
            call.stage,
            call.provider,
            call.model,
            call.prompt_hash,
            call.input_tokens,
            call.output_tokens,
            call.first_token_ms,
            call.ms,
            call.cost_usd,
            call.cache_hit,
        ),
    )
