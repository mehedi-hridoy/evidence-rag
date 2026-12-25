import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from fakes import fake_parser
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from evidencerag.adapters.storage.migrate import run_migrations
from evidencerag.interfaces.api.app import create_app
from evidencerag.settings import Settings

# The default embedder is e5 (needs the `model` extra); tests use the fake one.
os.environ.setdefault("EVIDENCERAG_EMBEDDER", "fake")
os.environ.setdefault("EVIDENCERAG_RATE_LIMIT_ENABLED", "false")  # limiter tests opt in
os.environ.setdefault("EVIDENCERAG_WARMUP_ENABLED", "false")  # no network calls; tests opt in
# Plain CLI output in every environment (CI sets colour-forcing variables).
os.environ["NO_COLOR"] = "1"
os.environ["TERM"] = "dumb"
os.environ.pop("FORCE_COLOR", None)


@pytest.fixture
def empty_db_url() -> Iterator[str]:
    """A brand-new database per test, dropped afterwards."""
    admin_url = Settings().database_url
    name = f"evidencerag_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(admin_url, dbname=name)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def migrated_db_url(empty_db_url: str) -> str:
    """A fresh database with all migrations applied."""
    run_migrations(empty_db_url)
    return empty_db_url


@pytest.fixture
def client(migrated_db_url: str) -> Iterator[TestClient]:
    app = create_app(Settings(database_url=migrated_db_url), parsers={".md": fake_parser})
    with TestClient(app) as test_client:
        yield test_client
