"""How close every passage of an index build is to one question (ADR-0057). Read only."""

from typing import Any
from uuid import UUID

from evidencerag.adapters.embedders.e5 import InputTooLongError
from evidencerag.adapters.storage import index_builds as builds_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.adapters.storage.vector_search import build_similarities
from evidencerag.core.embedding import Embedder
from evidencerag.domain.index_build import BuildStatus
from evidencerag.services.errors import (
    BuildNotFound,
    BuildNotReady,
    IndexIncompatible,
    InvalidInput,
)

MAX_POINTS = 5000
NEAR = 1000  # always returned one by one; the rest is sampled evenly above MAX_POINTS


async def similarities(
    pool: Pool, embedder: Embedder, build_id: UUID, query: str
) -> dict[str, Any]:
    async with pool.connection() as conn:
        build = await builds_repo.get(conn, build_id)
    if build is None:
        raise BuildNotFound(f"Index build {build_id} not found")
    if build.status != BuildStatus.READY:
        raise BuildNotReady(f"Index build {build_id} is not ready")
    if (build.embed_model, build.embed_revision) != (embedder.model_id, embedder.revision):
        raise IndexIncompatible("This index was built with a different embedder")
    try:
        [vector] = await embedder.embed("query", [query])  # no connection held while embedding
    except InputTooLongError as exc:
        raise InvalidInput("The question is too long to compare") from exc
    async with pool.connection() as conn:
        points, total = await build_similarities(
            conn, build=build, query=vector, near=NEAR, max_points=MAX_POINTS
        )
    index: dict[UUID, int] = {}
    names: list[dict[str, Any]] = []
    for p in points:
        if p.document_id not in index:
            index[p.document_id] = len(names)
            names.append({"id": p.document_id, "filename": p.filename})
    return {
        "total": total,
        "documents": names,
        "chunk_ids": [p.chunk_id for p in points],
        "document_index": [index[p.document_id] for p in points],
        "scores": [round(p.score, 4) for p in points],
    }
