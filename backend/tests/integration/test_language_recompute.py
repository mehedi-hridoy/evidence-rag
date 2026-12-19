"""#161: recompute (not just fill) stored language labels.

Documents: three rows are given WRONG labels (en text labelled bn, bn text labelled en, a
letterless text labelled en); recompute fixes all 3 (changed 3, scanned 3), a second call
changes 0. A correct row is scanned but not changed. Batch size 2 forces two batches.
Run items are deliberately not recomputed (frozen at run start, EVAL-13).
"""

import psycopg
import pytest
from run_fixtures import GOLDEN_B_DOCS
from typer.testing import CliRunner

from evidencerag.adapters.storage.backfills import recompute_document_languages
from evidencerag.interfaces.cli import app

pytestmark = pytest.mark.integration

SECTIONS = '\'[{"heading_path": [], "start": 0, "end": 1}]\'::jsonb'


def _docs(url: str) -> None:
    rows = [
        ("en.md", GOLDEN_B_DOCS["en.md"], "bn"),
        ("bn.md", GOLDEN_B_DOCS["bn.md"], "en"),
        ("n.md", "2024 15", "en"),
        ("ok.md", GOLDEN_B_DOCS["en.md"] + " ", "en"),
    ]
    with psycopg.connect(url) as conn:
        coll = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
        assert coll is not None
        for name, text, lang in rows:
            conn.execute(
                "INSERT INTO documents (collection_id, filename, content_hash, parser_version,"
                f" text, sections, language) VALUES (%s, %s, %s, 'p', %s, {SECTIONS}, %s)",
                (coll[0], name, name, text, lang),
            )
        conn.commit()


def test_recompute_documents(migrated_db_url: str) -> None:
    _docs(migrated_db_url)
    assert recompute_document_languages(migrated_db_url, batch=2) == (4, 3)
    with psycopg.connect(migrated_db_url) as conn:
        got = dict(conn.execute("SELECT filename, language FROM documents").fetchall())  # type: ignore[arg-type]
    assert got == {"en.md": "en", "bn.md": "bn", "n.md": "other", "ok.md": "en"}
    assert recompute_document_languages(migrated_db_url, batch=2) == (4, 0)


def test_cli_both_modes(migrated_db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", migrated_db_url)
    _docs(migrated_db_url)
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute("UPDATE documents SET language = NULL WHERE filename = 'n.md'")
        conn.commit()
    runner = CliRunner()
    # without --recompute only the NULL row is filled; the 2 wrong labels stay wrong
    r = runner.invoke(app, ["backfill-language"])
    assert r.exit_code == 0, r.output
    assert "documents.language: filled 1" in r.output
    with psycopg.connect(migrated_db_url) as conn:
        got = dict(conn.execute("SELECT filename, language FROM documents").fetchall())  # type: ignore[arg-type]
    assert got == {"en.md": "bn", "bn.md": "en", "n.md": "other", "ok.md": "en"}
    r = runner.invoke(app, ["backfill-language", "--recompute"])
    assert r.exit_code == 0, r.output
    assert "documents.language: scanned 4, changed 2" in r.output
    r = runner.invoke(app, ["backfill-language", "--recompute"])
    assert r.exit_code == 0, r.output
    assert "documents.language: scanned 4, changed 0" in r.output
    assert runner.invoke(app, ["backfill-language", "--golden", "x"]).exit_code == 2
