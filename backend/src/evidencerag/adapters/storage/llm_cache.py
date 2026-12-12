"""Postgres store for the LLM response cache."""

from typing import Any

from psycopg.types.json import Jsonb

from evidencerag.adapters.storage.db import Pool
from evidencerag.core.llm import Completion, Usage


class PgLLMCacheStore:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def get(self, key: str) -> Completion | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT response_text, model, prompt_tokens, completion_tokens, finish_reason "
                "FROM llm_cache WHERE key = %s",
                (key,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        text, model, pt, ct, finish = row
        usage = Usage(pt, ct) if pt is not None and ct is not None else None
        return Completion(text, model, usage, finish)

    async def put(self, key: str, request: Any, response: Completion) -> None:
        u = response.usage
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO llm_cache (key, request, response_text, model, prompt_tokens, "
                "completion_tokens, finish_reason) VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (key) DO NOTHING",
                (
                    key,
                    Jsonb(request),
                    response.text,
                    response.model,
                    u.prompt_tokens if u else None,
                    u.completion_tokens if u else None,
                    response.finish_reason,
                ),
            )
