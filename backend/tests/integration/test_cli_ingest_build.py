from pathlib import Path

import psycopg
import pytest
from fakes import fake_parser
from typer.testing import CliRunner

from evidencerag.interfaces import cli
from evidencerag.interfaces import parsers as parser_registry

pytestmark = pytest.mark.integration

runner = CliRunner()


@pytest.fixture(autouse=True)
def cli_env(migrated_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", migrated_db_url)
    monkeypatch.setenv("EVIDENCERAG_EMBEDDER", "fake")
    monkeypatch.setenv("EVIDENCERAG_CHUNK_TOKENS", "5")
    monkeypatch.setenv("EVIDENCERAG_CHUNK_OVERLAP_TOKENS", "1")
    monkeypatch.setattr(parser_registry, "PARSERS", {".md": fake_parser})


def _folder(tmp_path: Path) -> Path:
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.md").write_text("one two three four five six seven eight")
    (tmp_path / "sub" / "b.MD").write_text("nine ten eleven twelve")
    (tmp_path / "ignored.txt").write_text("not markdown")
    return tmp_path


def _scalar(url: str, query: str) -> object:
    with psycopg.connect(url) as conn:
        row = conn.execute(query).fetchone()  # type: ignore[call-overload]
    assert row is not None
    return row[0]


def test_ingest_then_build(tmp_path: Path, migrated_db_url: str) -> None:
    folder = _folder(tmp_path)

    first = runner.invoke(cli.app, ["ingest", str(folder), "--collection", "demo"])
    again = runner.invoke(cli.app, ["ingest", str(folder), "--collection", "demo"])
    built = runner.invoke(cli.app, ["build", "--collection", "demo"])
    not_active = _scalar(migrated_db_url, "SELECT active_build_id IS NULL FROM collections")

    assert first.exit_code == 0, first.output
    assert "2 created, 0 duplicate" in first.output
    assert "0 created, 2 duplicate" in again.output  # reuses the collection, idempotent
    assert _scalar(migrated_db_url, "SELECT count(*) FROM collections") == 1
    assert built.exit_code == 0, built.output
    assert "ready (created)" in built.output
    assert not_active is True  # ADR-0027 §7: CLI builds are active only with --activate
    rebuilt = runner.invoke(cli.app, ["build", "--collection", "demo", "--activate"])
    assert "reused existing build" in rebuilt.output
    assert _scalar(migrated_db_url, "SELECT active_build_id IS NOT NULL FROM collections") is True


def test_ingest_marks_a_new_test_set(tmp_path: Path, migrated_db_url: str) -> None:
    folder = str(_folder(tmp_path))
    marked = runner.invoke(cli.app, ["ingest", folder, "--collection", "gold", "--test-set"])
    plain = runner.invoke(cli.app, ["ingest", folder, "--collection", "mine"])
    assert (marked.exit_code, plain.exit_code) == (0, 0), marked.output + plain.output
    flag = "SELECT test_data FROM collections WHERE name = "
    assert _scalar(migrated_db_url, flag + "'gold'") is True
    assert _scalar(migrated_db_url, flag + "'mine'") is False


def test_ingest_skips_hidden_dirs(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "x.md").write_text("hidden")
    (tmp_path / "a.md").write_text("one two three")

    result = runner.invoke(cli.app, ["ingest", str(tmp_path), "--collection", "h"])

    assert "1 created" in result.output


def test_build_unknown_collection_fails(migrated_db_url: str) -> None:
    result = runner.invoke(cli.app, ["build", "--collection", "nope"])

    assert result.exit_code == 1
    assert "not found" in result.output


def test_build_empty_collection_fails(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("nothing")
    runner.invoke(cli.app, ["ingest", str(tmp_path), "--collection", "empty"])

    result = runner.invoke(cli.app, ["build", "--collection", "empty"])

    assert result.exit_code == 1
    assert "no documents" in result.output
