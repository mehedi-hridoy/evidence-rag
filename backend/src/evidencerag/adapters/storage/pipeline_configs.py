"""SQL for pipeline_configs: named, immutable configs.

`insert_or_get` normalizes the body (ADR-0033), stores the normalized form and hashes it.
`config_hash` is `pipeline_config_hash(normalized body)`, computed here. It is unrelated to
index_builds.config_hash (ADR-0027 §3).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow
from psycopg.types.json import Jsonb

from evidencerag.domain.pipeline import normalized_config_hash

Conn = AsyncConnection[TupleRow]


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineConfig:
    id: UUID
    name: str
    body: dict[str, Any]
    config_hash: str
    created_at: datetime
    created: bool


def _to_config(row: TupleRow, *, created: bool) -> PipelineConfig:
    return PipelineConfig(
        id=row[0], name=row[1], body=row[2], config_hash=row[3], created_at=row[4], created=created
    )


async def insert_or_get(conn: Conn, *, name: str, body: dict[str, Any]) -> PipelineConfig:
    """Raises ValueError for an invalid config body (the single write point, ADR-0033)."""
    body, config_hash = normalized_config_hash(body)
    cur = await conn.execute(
        "INSERT INTO pipeline_configs (name, body, config_hash) VALUES (%s, %s, %s)"
        " ON CONFLICT (name, config_hash) DO NOTHING"
        " RETURNING id, name, body, config_hash, created_at",
        (name, Jsonb(body), config_hash),
    )
    row = await cur.fetchone()
    if row is not None:
        return _to_config(row, created=True)
    cur = await conn.execute(
        "SELECT id, name, body, config_hash, created_at FROM pipeline_configs"
        " WHERE name = %s AND config_hash = %s",
        (name, config_hash),
    )
    existing = await cur.fetchone()
    if existing is None:
        raise RuntimeError("pipeline config vanished")
    return _to_config(existing, created=False)


async def list_by_name(conn: Conn, name: str) -> list[PipelineConfig]:
    cur = await conn.execute(
        "SELECT id, name, body, config_hash, created_at FROM pipeline_configs"
        " WHERE name = %s ORDER BY id",
        (name,),
    )
    return [_to_config(r, created=False) for r in await cur.fetchall()]


async def get(conn: Conn, config_id: UUID) -> PipelineConfig | None:
    cur = await conn.execute(
        "SELECT id, name, body, config_hash, created_at FROM pipeline_configs WHERE id = %s",
        (config_id,),
    )
    row = await cur.fetchone()
    return None if row is None else _to_config(row, created=False)


async def get_by_hash(conn: Conn, config_hash: str) -> PipelineConfig | None:
    """The stored config with this hash (the earliest if several names share it)."""
    cur = await conn.execute(
        "SELECT id, name, body, config_hash, created_at FROM pipeline_configs"
        " WHERE config_hash = %s ORDER BY id LIMIT 1",
        (config_hash,),
    )
    row = await cur.fetchone()
    return None if row is None else _to_config(row, created=False)
