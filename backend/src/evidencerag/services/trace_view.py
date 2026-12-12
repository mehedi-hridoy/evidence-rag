"""Trace view for the workbench: the stored stages plus everything needed to render them."""

import contextlib
from typing import Any
from uuid import UUID

from evidencerag.adapters.storage import traces as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.services.errors import TraceNotFound


def referenced_chunk_ids(stages: Any) -> list[UUID]:
    """Every chunk id any stage mentions (``chunk`` in hits, ``chunks`` lists), in first-seen order.

    Generic on purpose: new stages (bm25, fused, reranked) need no change here.
    """
    seen: dict[UUID, None] = {}

    def add(value: Any) -> None:
        if isinstance(value, str):
            with contextlib.suppress(ValueError):
                seen.setdefault(UUID(value), None)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "chunk":
                    add(value)
                elif key == "chunks" and isinstance(value, list):
                    for item in value:
                        add(item)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(stages)
    return list(seen)


async def get_trace_view(pool: Pool, trace_id: UUID) -> dict[str, Any]:
    async with pool.connection() as conn:
        trace = await repo.get_trace_row(conn, trace_id)
        if trace is None:
            raise TraceNotFound(f"Trace {trace_id} not found")
        infos = await repo.chunk_infos(conn, referenced_chunk_ids(trace.stages))
        calls = await repo.list_llm_calls(conn, trace_id)
        links = await repo.get_trace_links(conn, trace_id)
    return {
        "id": trace.id,
        "origin": trace.origin,
        "created_at": trace.created_at,
        "build_id": trace.build_id,
        "config_hash": trace.config_hash,
        "query": trace.query,
        "rewritten_query": trace.rewritten_query,
        "schema_version": trace.schema_version,
        "stages": trace.stages,
        "chunks": {
            str(i.id): {
                "document_id": i.document_id,
                "filename": i.filename,
                "heading_path": i.heading_path,
                "start": i.start,
                "end": i.end,
                "token_count": i.token_count,
                "preview": i.preview,
            }
            for i in infos.values()
        },
        "llm_calls": [
            {
                "stage": c.stage,
                "model": c.model,
                "input_tokens": c.input_tokens,
                "output_tokens": c.output_tokens,
                "ms": c.ms,
                "cost_usd": c.cost_usd,
                "cache_hit": c.cache_hit,
            }
            for c in calls
        ],
        "links": {
            "run": None
            if links.run is None
            else {"run_id": links.run[0], "question_id": links.run[1]},
            "chat": None
            if links.chat is None
            else {
                "conversation_id": links.chat[0],
                "message_id": links.chat[1],
                "generation_id": links.chat[2],
            },
        },
        "draft_id": links.draft_id,
    }
