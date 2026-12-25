import asyncio
import threading
from collections.abc import Sequence
from typing import Any

import anyio.to_thread
import pytest
from fastapi.testclient import TestClient

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.interfaces.api import app as app_module
from evidencerag.settings import Settings


def test_hanging_warm_up_blocks_neither_startup_nor_shutdown(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []

    async def hang(*args: Any) -> None:
        events.append("started")
        try:
            await asyncio.Event().wait()
        finally:
            events.append("cancelled")

    monkeypatch.setattr(app_module, "warm_up", hang)
    app = app_module.create_app(Settings(database_url=migrated_db_url, warmup_enabled=True))
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
    assert events == ["started", "cancelled"]


class BlockingEmbedder(FakeEmbedder):
    """Like a model load: blocks a worker thread that cancellation cannot interrupt."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()
        self.returned = False

    async def embed(self, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        def block() -> None:
            self.entered.set()
            self.release.wait(10)
            self.returned = True

        await anyio.to_thread.run_sync(block)
        return await super().embed(kind, texts)


def test_shutdown_does_not_wait_for_a_blocked_model_load(migrated_db_url: str) -> None:
    embedder = BlockingEmbedder()
    settings = Settings(
        database_url=migrated_db_url, warmup_enabled=True, generation_shutdown_grace_s=0.2
    )
    app = app_module.create_app(settings, query_embedder=embedder)

    async def run() -> bool:
        try:
            async with asyncio.timeout(8):
                async with app.router.lifespan_context(app):
                    await anyio.to_thread.run_sync(embedder.entered.wait, 5)
            return embedder.returned
        finally:
            embedder.release.set()

    assert asyncio.run(run()) is False
