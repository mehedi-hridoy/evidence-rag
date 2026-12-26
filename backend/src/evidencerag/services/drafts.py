"""Promote a chat trace to a draft golden question (idempotent: one draft per trace)."""

from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import golden_drafts as drafts_repo
from evidencerag.adapters.storage import traces as traces_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.services.errors import TraceNotFound, TraceNotPromotable


async def promote_trace(pool: Pool, trace_id: UUID) -> tuple[dict[str, Any], bool]:
    """Returns the draft and whether it was just created."""
    async with pool.connection() as conn, conn.transaction():
        trace = await traces_repo.get_trace_row(conn, trace_id)
        if trace is None:
            raise TraceNotFound(f"Trace {trace_id} not found")
        if trace.origin != "chat":
            raise TraceNotPromotable("Only chat traces can be promoted to a golden draft")
        links = await traces_repo.get_trace_links(conn, trace_id)
        draft = await drafts_repo.insert_or_get(
            conn,
            source_trace_id=trace_id,
            question=trace.rewritten_query or trace.query,
            original_query=trace.query,
            answer=links.answer,
        )
    return (
        {
            "id": draft.id,
            "source_trace_id": draft.source_trace_id,
            "question": draft.question,
            "original_query": draft.original_query,
            "answer": draft.answer,
            "status": draft.status,
            "created_at": draft.created_at,
        },
        draft.created,
    )
