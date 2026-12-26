import shutil
from pathlib import Path

import psycopg
import pytest
from typer.testing import CliRunner

from evidencerag.adapters.storage.migrate import (
    DEFAULT_DIR,
    ChecksumMismatchError,
    MigrationError,
    run_migrations,
)
from evidencerag.interfaces.cli import app

pytestmark = pytest.mark.integration


def _write(directory: Path, name: str, body: str) -> Path:
    path = directory / name
    path.write_text(body)
    return path


def _tables(url: str) -> set[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()
    return {r[0] for r in rows}


def _versions(url: str) -> list[int]:
    with psycopg.connect(url) as conn:
        rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    return [r[0] for r in rows]


def test_applies_migrations_in_version_order(empty_db_url: str, tmp_path: Path) -> None:
    # Written out of order on purpose; 0002 depends on 0001's table.
    _write(tmp_path, "0002_add_col.sql", "ALTER TABLE a ADD COLUMN y INT;")
    _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT);")

    results = run_migrations(empty_db_url, tmp_path)

    assert [(r.version, r.name, r.status) for r in results] == [
        (1, "a", "applied"),
        (2, "add_col", "applied"),
    ]
    assert _versions(empty_db_url) == [1, 2]


def test_applies_real_migrations_on_empty_db(empty_db_url: str) -> None:
    results = run_migrations(empty_db_url)

    assert results
    assert all(r.status == "applied" for r in results)
    assert {"collections", "documents", "schema_migrations"} <= _tables(empty_db_url)


def test_second_run_is_a_noop(empty_db_url: str, tmp_path: Path) -> None:
    _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT);")
    run_migrations(empty_db_url, tmp_path)

    second = run_migrations(empty_db_url, tmp_path)

    assert [(r.version, r.status) for r in second] == [(1, "skipped")]
    assert _versions(empty_db_url) == [1]


def test_new_migration_applies_after_earlier_ones_skipped(
    empty_db_url: str, tmp_path: Path
) -> None:
    _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT);")
    run_migrations(empty_db_url, tmp_path)
    _write(tmp_path, "0002_b.sql", "CREATE TABLE b (x INT);")

    results = run_migrations(empty_db_url, tmp_path)

    assert [(r.version, r.status) for r in results] == [(1, "skipped"), (2, "applied")]


def test_edited_applied_migration_raises_checksum_mismatch(
    empty_db_url: str, tmp_path: Path
) -> None:
    path = _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT);")
    run_migrations(empty_db_url, tmp_path)
    path.write_text("CREATE TABLE a (x INT, y INT);")

    with pytest.raises(ChecksumMismatchError, match="0001_a.sql"):
        run_migrations(empty_db_url, tmp_path)


def test_failing_migration_rolls_back_with_no_partial_state(
    empty_db_url: str, tmp_path: Path
) -> None:
    _write(tmp_path, "0001_ok.sql", "CREATE TABLE ok (x INT);")
    _write(
        tmp_path,
        "0002_bad.sql",
        "CREATE TABLE partial (x INT);\nINSERT INTO does_not_exist VALUES (1);",
    )

    with pytest.raises(psycopg.Error):
        run_migrations(empty_db_url, tmp_path)

    tables = _tables(empty_db_url)
    assert "partial" not in tables
    assert "ok" in tables  # earlier, successful migration stays applied
    assert _versions(empty_db_url) == [1]


def test_failed_migration_can_be_retried_after_fix(empty_db_url: str, tmp_path: Path) -> None:
    bad = _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT); SELECT * FROM nope;")
    with pytest.raises(psycopg.Error):
        run_migrations(empty_db_url, tmp_path)

    bad.write_text("CREATE TABLE a (x INT);")
    results = run_migrations(empty_db_url, tmp_path)

    assert [(r.version, r.status) for r in results] == [(1, "applied")]


# Smoke check only: it shows the lock is not left held after a failure, not that the lock
# serialises concurrent runners.
def test_advisory_lock_is_released_after_failure(empty_db_url: str, tmp_path: Path) -> None:
    _write(tmp_path, "0001_bad.sql", "SELECT * FROM nope;")
    with pytest.raises(psycopg.Error):
        run_migrations(empty_db_url, tmp_path)

    with psycopg.connect(empty_db_url) as conn:
        row = conn.execute(
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = 727001 "
            "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
        ).fetchone()
    assert row == (0,)


def test_invalid_filename_is_rejected_before_touching_db(empty_db_url: str, tmp_path: Path) -> None:
    _write(tmp_path, "1_bad.sql", "SELECT 1;")

    with pytest.raises(MigrationError, match="Invalid migration filename"):
        run_migrations(empty_db_url, tmp_path)

    assert "schema_migrations" not in _tables(empty_db_url)


def test_duplicate_version_is_rejected(empty_db_url: str, tmp_path: Path) -> None:
    _write(tmp_path, "0001_a.sql", "SELECT 1;")
    _write(tmp_path, "0001_b.sql", "SELECT 1;")

    with pytest.raises(MigrationError, match="Duplicate migration version 1"):
        run_migrations(empty_db_url, tmp_path)


def test_cli_migrate_applies_then_reports_skipped(
    empty_db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", empty_db_url)
    runner = CliRunner()

    first = runner.invoke(app, ["migrate"])
    second = runner.invoke(app, ["migrate"])

    assert first.exit_code == 0, first.output
    assert "applied  0001_init" in first.output
    assert second.exit_code == 0, second.output
    assert "skipped  0001_init" in second.output


@pytest.mark.parametrize(
    "body",
    [
        "BEGIN;\nCREATE TABLE a (x INT);\nCOMMIT;",
        "create table a (x int); commit;",
        "ROLLBACK;",
        "start   transaction;",
        "SAVEPOINT s1;",
        "CREATE TABLE a (x INT);\nEND;",
        "CREATE TABLE a (x TEXT DEFAULT E'\\'');\nBEGIN;\nCOMMIT;",
        "CREATE TABLE a$b$ (x int); COMMIT; CREATE TABLE c$b$ (y int);",
        "PREPARE TRANSACTION 'x';",
        "ABORT;",
    ],
)
def test_transaction_control_is_rejected_before_touching_db(
    empty_db_url: str, tmp_path: Path, body: str
) -> None:
    _write(tmp_path, "0001_tx.sql", body)

    with pytest.raises(MigrationError, match="0001_tx.sql"):
        run_migrations(empty_db_url, tmp_path)

    assert "schema_migrations" not in _tables(empty_db_url)


def test_transaction_words_in_comments_strings_and_function_bodies_are_allowed(
    empty_db_url: str, tmp_path: Path
) -> None:
    _write(
        tmp_path,
        "0001_ok.sql",
        """-- BEGIN; COMMIT;
/* ROLLBACK; /* nested BEGIN; */ END; */
CREATE TABLE a (note TEXT DEFAULT 'BEGIN; COMMIT;');
CREATE FUNCTION f() RETURNS int AS $$
BEGIN
    RETURN 1;
END
$$ LANGUAGE plpgsql;
CREATE TABLE e (note TEXT DEFAULT E'it\\'s; commit');
CREATE TABLE f$b$ (x int);
PREPARE p AS SELECT 1;
CREATE FUNCTION g() RETURNS int AS $body$
BEGIN
    RETURN 2;
END
$body$ LANGUAGE plpgsql;
""",
    )

    results = run_migrations(empty_db_url, tmp_path)

    assert [(r.version, r.status) for r in results] == [(1, "applied")]


def test_applied_migration_with_missing_file_is_rejected(empty_db_url: str, tmp_path: Path) -> None:
    _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT);")
    gone = _write(tmp_path, "0002_b.sql", "CREATE TABLE b (x INT);")
    run_migrations(empty_db_url, tmp_path)
    gone.unlink()

    with pytest.raises(
        MigrationError,
        match=r"\[2\].*older than the database.*--profile app up -d --build.*docs/deploy.md",
    ):
        run_migrations(empty_db_url, tmp_path)


def test_unapplied_version_lower_than_max_applied_is_rejected(
    empty_db_url: str, tmp_path: Path
) -> None:
    _write(tmp_path, "0001_a.sql", "CREATE TABLE a (x INT);")
    _write(tmp_path, "0003_c.sql", "CREATE TABLE c (x INT);")
    run_migrations(empty_db_url, tmp_path)
    _write(tmp_path, "0002_b.sql", "CREATE TABLE b (x INT);")

    with pytest.raises(MigrationError, match="0002_b.sql.*out of order"):
        run_migrations(empty_db_url, tmp_path)

    assert "b" not in _tables(empty_db_url)
    assert _versions(empty_db_url) == [1, 3]


def test_non_utf8_migration_is_rejected_naming_file(empty_db_url: str, tmp_path: Path) -> None:
    (tmp_path / "0001_bin.sql").write_bytes(b"SELECT '\xff';")

    with pytest.raises(MigrationError, match="0001_bin.sql"):
        run_migrations(empty_db_url, tmp_path)


def test_0014_marks_only_collections_with_a_test_run(empty_db_url: str, tmp_path: Path) -> None:
    for path in sorted(DEFAULT_DIR.glob("*.sql")):
        if path.name < "0014":
            shutil.copy(path, tmp_path)
    run_migrations(empty_db_url, tmp_path)
    with psycopg.connect(empty_db_url) as conn:
        for name in ("tested", "mine"):
            conn.execute(
                "WITH c AS (INSERT INTO collections (name) VALUES (%s) RETURNING id)"
                " INSERT INTO index_builds (collection_id, doc_set_hash, config_hash,"
                " chunker_config, embed_model, embed_revision)"
                " SELECT id, 'd', 'c', '{}', 'm', 'r' FROM c",
                (name,),
            )
        conn.execute(
            "INSERT INTO runs (build_id, config_hash, dataset, dataset_version, split, git_commit)"
            " SELECT b.id, 'c', 'd', 'v1', 'dev', 'g' FROM index_builds b"
            " JOIN collections c ON c.id = b.collection_id WHERE c.name = 'tested'"
        )
    shutil.copy(DEFAULT_DIR / "0014_collections_test_data.sql", tmp_path)
    run_migrations(empty_db_url, tmp_path)
    with psycopg.connect(empty_db_url) as conn:
        rows = conn.execute("SELECT name, test_data FROM collections ORDER BY name").fetchall()
    assert rows == [("mine", False), ("tested", True)]
