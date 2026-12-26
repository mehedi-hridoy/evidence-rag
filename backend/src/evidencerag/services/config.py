"""Chat pipeline config: the default row and loading by id."""

import asyncio
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import TupleRow

from evidencerag.adapters.storage import generations as generations_repo
from evidencerag.adapters.storage import pipeline_configs as repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.domain.pipeline import DEFAULTS, ChatConfig
from evidencerag.services.errors import (
    InvalidInput,
    InvalidPipelineConfig,
    PipelineConfigNotFound,
)
from evidencerag.settings import Settings

DEFAULT_CONFIG_NAME = "chat-default"


async def ensure_default_chat_config(pool: Pool, settings: Settings) -> repo.PipelineConfig:
    body = {
        "model": settings.llm_model,
        **DEFAULTS,
        "budget_tokens": settings.chat_budget_tokens,
        "max_output_tokens": settings.chat_max_output_tokens,
        "rewrite": {"enabled": True},
    }  # insert_or_get normalizes (ADR-0033)
    async with pool.connection(timeout=settings.db_timeout_s) as conn, conn.transaction():
        return await repo.insert_or_get(conn, name=DEFAULT_CONFIG_NAME, body=body)


class ChatSetup:
    """Lazy, idempotent chat readiness (ADR-0031 §8): the interrupted-generation sweep plus the
    default config. Run at startup (best effort) and before the first conversation or send."""

    def __init__(self, pool: Pool, settings: Settings) -> None:
        self._pool = pool
        self._settings = settings
        self._lock = asyncio.Lock()
        self._ready = False
        self._default_config_id: UUID | None = None

    @property
    def ready(self) -> bool:
        return self._ready

    async def ensure(self) -> UUID:
        """The default config id; runs the sweep first if it has not succeeded yet.

        A generation can only start after this succeeds, so the sweep never touches a live one.
        """
        if self._ready and self._default_config_id is not None:
            return self._default_config_id
        async with self._lock:
            if self._ready and self._default_config_id is not None:
                return self._default_config_id
            async with (
                self._pool.connection(timeout=self._settings.db_timeout_s) as conn,
                conn.transaction(),
            ):
                await generations_repo.fail_interrupted(conn)
            config = await ensure_default_chat_config(self._pool, self._settings)
            self._default_config_id = config.id
            self._ready = True
            return config.id


async def load_chat_config(conn: AsyncConnection[TupleRow], config_id: UUID) -> ChatConfig:
    row = await repo.get(conn, config_id)
    if row is None:
        raise PipelineConfigNotFound(f"Pipeline config {config_id} not found")
    try:
        config = ChatConfig.from_body(row.body, row.config_hash)
    except ValueError as exc:
        raise InvalidInput(f"Pipeline config {config_id} is not a chat config: {exc}") from exc
    if config.verify is not None:  # ADR-0040 §2: chat selects its verifier from env, not config
        raise InvalidPipelineConfig(
            f"Pipeline config {config_id} has a 'verify' block, which chat does not honour yet"
        )
    return config
