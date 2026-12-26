"""Lifecycle tests for the in-process index-build registry (services/index_build_jobs.py)."""

import asyncio
import gc
import logging
import time
from collections.abc import Sequence
from typing import Any

import psycopg
import pytest
from fakes import fake_parser
from fastapi.testclient import TestClient

from evidencerag.adapters.embedders.fake import FakeEmbedder
from evidencerag.core.embedding import EmbedKind, Vector
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

pytestmark = pytest.mark.integration

TEXT = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu"


def _settings(url: str, **kw: Any) -> Settings:
    return Settings(database_url=url, embedder="fake", chunk_tokens=5, chunk_overlap_tokens=1, **kw)


def _seed(c: TestClient) -> str:
    cid = str(c.post("/api/v1/collections", json={"name": "c"}).json()["id"])
    r = c.post(f"/api/v1/collections/{cid}/documents", files=[("files", ("a.md", TEXT.encode()))])
    assert r.status_code == 200
    return cid


def _statuses(url: str) -> list[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute("SELECT status FROM index_builds ORDER BY id").fetchall()
    return [r[0] for r in rows]


def _wait(c: TestClient, build_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        body: dict[str, Any] = c.get(f"/api/v1/index-builds/{build_id}").json()
        if body["status"] != "building":
            return body
        time.sleep(0.05)
    raise AssertionError("build did not finish")


def test_shutdown_mid_build_marks_row_failed_and_restart_rebuilds(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        await asyncio.sleep(60)
        raise AssertionError("unreachable")

    with monkeypatch.context() as m:
        m.setattr(FakeEmbedder, "embed", hang)
        with TestClient(create_app(_settings(migrated_db_url), parsers={".md": fake_parser})) as c:
            cid = _seed(c)
            r = c.post(f"/api/v1/collections/{cid}/index-builds")
            assert r.status_code == 202
        # lifespan shutdown cancelled the task
    assert _statuses(migrated_db_url) == ["failed"]

    with TestClient(create_app(_settings(migrated_db_url), parsers={".md": fake_parser})) as c:
        again = c.post(f"/api/v1/collections/{cid}/index-builds")
        assert again.status_code == 202 and again.json()["id"] != r.json()["id"]
        assert _wait(c, again.json()["id"])["status"] == "ready"


def test_hard_crash_leaves_building_row_that_next_start_takes_over(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hang(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        await asyncio.sleep(60)
        raise AssertionError("unreachable")

    with monkeypatch.context() as m:
        m.setattr(FakeEmbedder, "embed", hang)
        with TestClient(create_app(_settings(migrated_db_url), parsers={".md": fake_parser})) as c:
            cid = _seed(c)
            first = c.post(f"/api/v1/collections/{cid}/index-builds").json()
            # Simulate a crash: kill the builder's DB session (lock gone, cleanup impossible).
            with psycopg.connect(migrated_db_url, autocommit=True) as conn:
                conn.execute(
                    "WITH k AS (SELECT hashtextextended(%s::text, 0) AS h)"
                    " SELECT pg_terminate_backend(l.pid) FROM pg_locks l, k"
                    " WHERE l.locktype = 'advisory'"
                    " AND l.objid = (k.h & 4294967295)::oid"
                    " AND l.classid = ((k.h >> 32) & 4294967295)::oid",
                    (first["id"],),
                )
    assert _statuses(migrated_db_url) == ["building"]  # stranded, as after kill -9
    with TestClient(create_app(_settings(migrated_db_url), parsers={".md": fake_parser})) as c:
        again = c.post(f"/api/v1/collections/{cid}/index-builds")
        assert again.status_code == 202
        assert again.json()["id"] != first["id"]
        assert _wait(c, again.json()["id"])["status"] == "ready"
    assert sorted(_statuses(migrated_db_url)) == ["failed", "ready"]


def test_failure_after_start_marks_failed_logs_and_frees_registry(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls = {"n": 0}
    original = FakeEmbedder.embed

    async def flaky(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        calls["n"] += 1
        if calls["n"] == 1:
            await asyncio.sleep(0.1)
            raise RuntimeError("model exploded")
        return await original(self, kind, texts)

    monkeypatch.setattr(FakeEmbedder, "embed", flaky)
    caplog.set_level(logging.ERROR)
    with TestClient(create_app(_settings(migrated_db_url), parsers={".md": fake_parser})) as c:
        cid = _seed(c)
        r = c.post(f"/api/v1/collections/{cid}/index-builds")
        assert r.status_code == 202
        assert _wait(c, r.json()["id"])["status"] == "failed"
        jobs = c.app.state.index_builds  # type: ignore[attr-defined]
        deadline = time.monotonic() + 5
        while jobs._running and time.monotonic() < deadline:
            time.sleep(0.02)
        assert jobs._running == {}
        retry = c.post(f"/api/v1/collections/{cid}/index-builds")
        assert retry.status_code == 202 and retry.json()["id"] != r.json()["id"]
        assert _wait(c, retry.json()["id"])["status"] == "ready"
    gc.collect()
    assert "never retrieved" not in caplog.text
    assert "failed" in caplog.text


def test_two_processes_same_config_share_one_build(
    migrated_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Registry is per process; the DB identity + advisory lock must dedupe across workers."""
    original = FakeEmbedder.embed

    async def slow(self: FakeEmbedder, kind: EmbedKind, texts: Sequence[str]) -> list[Vector]:
        await asyncio.sleep(0.8)
        return await original(self, kind, texts)

    monkeypatch.setattr(FakeEmbedder, "embed", slow)
    app_a = create_app(_settings(migrated_db_url), parsers={".md": fake_parser})
    app_b = create_app(_settings(migrated_db_url), parsers={".md": fake_parser})
    with TestClient(app_a) as a, TestClient(app_b) as b:
        cid = _seed(a)
        ra = a.post(f"/api/v1/collections/{cid}/index-builds")
        rb = b.post(f"/api/v1/collections/{cid}/index-builds")
        assert ra.status_code == 202 and rb.status_code == 202
        assert ra.json()["id"] == rb.json()["id"]
        assert rb.json()["status"] == "building"
        _wait(a, ra.json()["id"])
    assert _statuses(migrated_db_url) == ["ready"]


def test_reused_ready_build_reports_active(migrated_db_url: str) -> None:
    with TestClient(create_app(_settings(migrated_db_url), parsers={".md": fake_parser})) as c:
        cid = _seed(c)
        first = c.post(f"/api/v1/collections/{cid}/index-builds").json()
        _wait(c, first["id"])
        again = c.post(f"/api/v1/collections/{cid}/index-builds")
        assert again.json()["id"] == first["id"]
        assert again.json()["status"] == "ready"
        # The reused build is (re)activated by start(); the response should say so.
        assert again.json()["active"] is True
