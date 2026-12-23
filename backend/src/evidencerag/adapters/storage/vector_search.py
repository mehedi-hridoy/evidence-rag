"""Exact (sequential-scan) cosine search over one index build (PRD ADR-004, ADR-0026).

No ANN index exists on `embeddings`; the result must equal the NumPy reference.
The query crosses the wire as pgvector text, so no extra dependency is needed.
"""

from typing import Final

import numpy as np
import numpy.typing as npt
from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage.embeddings import DIM, to_text
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.index_build import BuildStatus, IndexBuild
from evidencerag.domain.retrieval import Hit, LabelledHit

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


# ADR-0048 §9: the best k of each document language (NULL is its own group), in score order.
# Same join, distance and tie-break as SEARCH_SQL, so the first k rows are its result.
SEARCH_BY_LANGUAGE_SQL: Final = """
WITH scored AS (
  SELECT c.id, c.document_id, c.ord, d.language, e.vector <=> %(q)s::vector AS distance
  FROM chunks c
  JOIN documents d ON d.id = c.document_id
  JOIN embeddings e
    ON e.model = %(model)s AND e.revision = %(revision)s AND e.text_hash = c.text_hash
  WHERE c.build_id = %(build_id)s
), ranked AS (
  SELECT *, row_number() OVER (PARTITION BY language ORDER BY distance, document_id, ord) AS n
  FROM scored
)
SELECT id, language, distance FROM ranked WHERE n <= %(k)s ORDER BY distance, document_id, ord"""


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


async def search_build_by_language(
    conn: Conn, *, build: IndexBuild, query: npt.NDArray[np.float32], k: int
) -> list[LabelledHit]:
    """The best ``k`` chunks of each document language, merged in score order (ADR-0048).

    Ranks are 1..n over the returned rows, so the first ``k`` equal ``search_build``.
    Invalid input raises ``ValueError``.
    """
    _validate(build, query, k)
    cur = await conn.execute(
        SEARCH_BY_LANGUAGE_SQL,
        {
            "q": to_text(query.tolist()),
            "model": build.embed_model,
            "revision": build.embed_revision,
            "build_id": build.id,
            "k": k,
        },
    )
    return [
        LabelledHit(
            hit=Hit(chunk_id=ChunkId(row[0]), rank=i + 1, score=1.0 - float(row[2])),
            language=row[1],
        )
        for i, row in enumerate(await cur.fetchall())
    ]
