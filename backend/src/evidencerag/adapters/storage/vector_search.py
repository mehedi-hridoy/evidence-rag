"""Exact (sequential-scan) cosine search over one index build (PRD ADR-004, ADR-0026).

No ANN index exists on `embeddings`; the result must equal the NumPy reference.
The query crosses the wire as pgvector text, so no extra dependency is needed.
"""

from dataclasses import dataclass
from typing import Final
from uuid import UUID

import numpy as np
import numpy.typing as npt
from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage.embeddings import DIM, to_text
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.index_build import BuildStatus, IndexBuild
from evidencerag.domain.retrieval import Hit

Conn = AsyncConnection[TupleRow]

MAX_K: Final = 2**63 - 1  # Postgres LIMIT is a bigint

# Ties on distance resolve by the row key (document_id, ord), unique per build, so the
# order is deterministic and matches a reference matrix built in the same row order.
SEARCH_SQL: Final = """
SELECT c.id, e.vector <=> %(q)s::vector AS distance
FROM chunks c
JOIN embeddings e
  ON e.model = %(model)s AND e.revision = %(revision)s AND e.text_hash = c.text_hash
WHERE c.build_id = %(build_id)s
ORDER BY distance, c.document_id, c.ord
LIMIT %(k)s"""


def _validate(build: IndexBuild, query: npt.NDArray[np.float32], k: int) -> None:
    if build.status != BuildStatus.READY:
        raise ValueError(f"index build must be ready, got {build.status.value}")
    if query.ndim != 1 or query.shape[0] != DIM:
        raise ValueError(f"query must be 1-D with {DIM} dimensions, got shape {query.shape}")
    if query.dtype != np.float32:
        raise ValueError(f"query must be float32, got {query.dtype}")
    if not np.isfinite(query).all():
        raise ValueError("query must be finite")
    if not np.any(query):
        # pgvector returns NaN for a zero vector and sorts it last; fail loudly instead.
        raise ValueError("query must have non-zero norm")
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}")


async def search_build(
    conn: Conn, *, build: IndexBuild, query: npt.NDArray[np.float32], k: int
) -> list[Hit]:
    """Top-``k`` chunks of a ready build by cosine similarity (score = 1 - distance).

    Ranks are 1-based. ``k`` larger than the build returns every chunk; an empty build
    returns ``[]``. Invalid input raises ``ValueError``.

    The caller passes a build read from the DB; a build deleted since then simply
    matches no chunks and returns ``[]``.
    """
    _validate(build, query, k)
    cur = await conn.execute(
        SEARCH_SQL,
        {
            "q": to_text(query.tolist()),
            "model": build.embed_model,
            "revision": build.embed_revision,
            "build_id": build.id,
            "k": k,
        },
    )
    return [
        Hit(chunk_id=ChunkId(row[0]), rank=i + 1, score=1.0 - float(row[1]))
        for i, row in enumerate(await cur.fetchall())
    ]


# Every passage with its similarity, nearest first. Beyond ``near`` rows only each
# ``stride``-th one is returned, so a large build stays drawable.
SIMILARITIES_SQL: Final = """
SELECT id, document_id, filename, score, total FROM (
  SELECT c.id, c.document_id, d.filename, 1 - (e.vector <=> %(q)s::vector) AS score,
         row_number() OVER (ORDER BY e.vector <=> %(q)s::vector, c.document_id, c.ord) AS rn,
         count(*) OVER () AS total
  FROM chunks c
  JOIN documents d ON d.id = c.document_id
  JOIN embeddings e
    ON e.model = %(model)s AND e.revision = %(revision)s AND e.text_hash = c.text_hash
  WHERE c.build_id = %(build_id)s
) ranked
WHERE total <= %(max_points)s
   OR rn <= %(near)s
   OR (rn - %(near)s) %% (1 + (total - %(near)s) / (%(max_points)s - %(near)s)) = 0
ORDER BY rn"""


@dataclass(frozen=True, slots=True)
class PassageScore:
    chunk_id: UUID
    document_id: UUID
    filename: str
    score: float


async def build_similarities(
    conn: Conn,
    *,
    build: IndexBuild,
    query: npt.NDArray[np.float32],
    near: int,
    max_points: int,
) -> tuple[list[PassageScore], int]:
    """Similarity of the build's passages to ``query``, nearest first, and the true count."""
    _validate(build, query, max_points)
    if not 0 <= near < max_points:
        raise ValueError("near must be at least 0 and below max_points")
    cur = await conn.execute(
        SIMILARITIES_SQL,
        {
            "q": to_text(query.tolist()),
            "model": build.embed_model,
            "revision": build.embed_revision,
            "build_id": build.id,
            "near": near,
            "max_points": max_points,
        },
    )
    rows = await cur.fetchall()
    points = [PassageScore(r[0], r[1], r[2], float(r[3])) for r in rows]
    return points, (int(rows[0][4]) if rows else 0)
