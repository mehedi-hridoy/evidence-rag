"""SQL for the embedding cache, keyed by (model, revision, text_hash).

Vectors cross the wire as pgvector text (`[0.1,0.2,...]`); float32 shortest-repr text
round-trips exactly, so no extra dependency is needed. pgvector stores float32: callers
cast the float64 lists returned here (and any they pass in) to float32 before comparing.
"""

from collections.abc import Mapping, Sequence

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

Conn = AsyncConnection[TupleRow]

DIM = 384


def to_text(vector: Sequence[float]) -> str:
    """pgvector text form `[x,y,...]`; float32 values round-trip exactly."""
    if len(vector) != DIM:
        raise ValueError(f"vector must have {DIM} dimensions, got {len(vector)}")
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def _from_text(text: str) -> list[float]:
    return [float(x) for x in text[1:-1].split(",")]


async def insert_many(
    conn: Conn, *, model: str, revision: str, vectors: Mapping[str, Sequence[float]]
) -> int:
    """Insert text_hash -> vector; existing keys are kept (values are pure). Returns new rows."""
    inserted = 0
    for text_hash, vector in vectors.items():
        cur = await conn.execute(
            "INSERT INTO embeddings (model, revision, text_hash, vector)"
            " VALUES (%s, %s, %s, %s::vector) ON CONFLICT DO NOTHING",
            (model, revision, text_hash, to_text(vector)),
        )
        inserted += cur.rowcount
    return inserted


async def get_many(
    conn: Conn, *, model: str, revision: str, text_hashes: Sequence[str]
) -> dict[str, list[float]]:
    """Cached vectors for the given hashes; missing hashes are absent from the result."""
    if not text_hashes:
        return {}
    cur = await conn.execute(
        "SELECT text_hash, vector::text FROM embeddings"
        " WHERE model = %s AND revision = %s AND text_hash = ANY(%s)",
        (model, revision, list(text_hashes)),
    )
    return {row[0]: _from_text(row[1]) for row in await cur.fetchall()}


async def missing(
    conn: Conn, *, model: str, revision: str, text_hashes: Sequence[str]
) -> list[str]:
    """Hashes with no cached vector, in input order, without duplicates."""
    if not text_hashes:
        return []
    cur = await conn.execute(
        "SELECT text_hash FROM embeddings"
        " WHERE model = %s AND revision = %s AND text_hash = ANY(%s)",
        (model, revision, list(text_hashes)),
    )
    found = {row[0] for row in await cur.fetchall()}
    return [h for h in dict.fromkeys(text_hashes) if h not in found]


# Builds hold this shared while they rely on cached vectors; deleting vectors takes it alone.
_VECTOR_LOCK = 727_002


async def lock_shared(conn: AsyncConnection[TupleRow]) -> None:
    """Session lock: released by ``pg_advisory_unlock_all``."""
    await conn.execute("SELECT pg_advisory_lock_shared(%s)", (_VECTOR_LOCK,))


async def try_lock_exclusive(conn: AsyncConnection[TupleRow]) -> bool:
    """Held until the transaction ends."""
    cur = await conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (_VECTOR_LOCK,))
    row = await cur.fetchone()
    return bool(row and row[0])
