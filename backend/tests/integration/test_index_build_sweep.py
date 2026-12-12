import asyncio
from collections.abc import Sequence

import psycopg
import pytest
from fakes import fake_parser
from fastapi.testclient import TestClient

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration


def _app(url: str):  # type: ignore[no-untyped-def]
    settings = Settings(database_url=url, embedder="fake", chunk_tokens=5, chunk_overlap_tokens=1)
    return create_app(settings, parsers={".md": fake_parser})


def _statuses(url: str) -> list[str]:
    with psycopg.connect(url) as conn:
        return [r[0] for r in conn.execute("SELECT status FROM index_builds").fetchall()]


def test_startup_fails_orphaned_building_rows_but_not_live_ones(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        await asyncio.sleep(60)
        raise AssertionError("unreachable")

    monkeypatch.setattr(FakeEmbedder, "embed", hang)
    with TestClient(_app(migrated_db_url)) as live:
        cid = live.post("/api/v1/collections", json={"name": "c"}).json()["id"]
        files = [("files", ("a.md", b"one two three four five six"))]
        live.post(f"/api/v1/collections/{cid}/documents", files=files)
        started = live.post(f"/api/v1/collections/{cid}/index-builds")
        assert started.status_code == 202
        # A second process starting now must leave the live builder's row alone.
        with TestClient(_app(migrated_db_url)):
            assert _statuses(migrated_db_url) == ["building"]
        # Crash the live builder's session: the lock is gone, the row stays 'building'.
        with psycopg.connect(migrated_db_url, autocommit=True) as conn:
            conn.execute("SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype='advisory'")
        with TestClient(_app(migrated_db_url)):
            assert _statuses(migrated_db_url) == ["failed"]  # swept at startup
