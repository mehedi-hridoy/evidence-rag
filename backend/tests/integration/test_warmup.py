import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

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
