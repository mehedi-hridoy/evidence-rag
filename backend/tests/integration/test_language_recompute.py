"""#161: recompute (not just fill) stored language labels.

Documents: three rows are given WRONG labels (en text labelled bn, bn text labelled en, a
letterless text labelled en); recompute fixes all 3 (changed 3, scanned 3), a second call
changes 0. A correct row is scanned but not changed. Batch size 2 forces two batches.
Run items: golden B run, then the 8 rows are overwritten with wrong labels; recompute from the
golden file restores them (changed 8); a second call changes 0; a run of another dataset is
untouched.
"""

from pathlib import Path

import psycopg
import pytest
from run_fixtures import GOLDEN_B_DOCS, golden_b_rows, write_golden
from test_language_strata import _run  # noqa: PLC2701
from typer.testing import CliRunner

from evidencerag.adapters.golden import load_golden
from evidencerag.adapters.storage.backfills import (
    recompute_document_languages,
    recompute_run_item_languages,
)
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


def test_recompute_run_items(migrated_db_url: str, tmp_path: Path) -> None:
    path = write_golden(tmp_path / "b", golden_b_rows(), dataset="gb")
    rid = _run(migrated_db_url, path, values={})
    golden = load_golden(path)
    other = write_golden(tmp_path / "o", golden_b_rows(), dataset="other")
    oid = _run(migrated_db_url, other, values={})
    with psycopg.connect(migrated_db_url) as conn:
        conn.execute(
            "UPDATE run_items SET question_language = 'en', question_register = 'dialect',"
            " evidence_language = 'other'"
        )
        conn.commit()
    sets = {(golden.dataset, golden.version): golden.questions}
    assert recompute_run_item_languages(migrated_db_url, sets, batch=3) == (8, 8)
    assert recompute_run_item_languages(migrated_db_url, sets, batch=3) == (8, 0)
    with psycopg.connect(migrated_db_url) as conn:
        rows = conn.execute(
            "SELECT question_id, question_language, question_register, evidence_language"
            " FROM run_items WHERE run_id = %s ORDER BY question_id",
            (rid,),
        ).fetchall()
        untouched = conn.execute(
            "SELECT DISTINCT question_language, question_register, evidence_language"
            " FROM run_items WHERE run_id = %s",
            (oid,),
        ).fetchall()
    assert rows[1] == ("gb-2", "en", "standard", "bn")
    assert rows[4] == ("gb-5", "bn", "colloquial", "bn")
    assert rows[6] == ("gb-7", "bn", "standard", None)
    assert rows[7] == ("gb-8", "en", "standard", "other")
    assert untouched == [("en", "dialect", "other")]


def test_cli(migrated_db_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVIDENCERAG_DATABASE_URL", migrated_db_url)
    _docs(migrated_db_url)
    runner = CliRunner()
    r = runner.invoke(app, ["backfill-language", "--recompute"])
    assert r.exit_code == 0, r.output
    assert "documents.language: scanned 4, changed 3" in r.output
    assert "skipped" in r.output
    golden = write_golden(tmp_path, golden_b_rows(), dataset="gb")
    r = runner.invoke(app, ["backfill-language", "--recompute", "--golden", str(golden)])
    assert "documents.language: scanned 4, changed 0" in r.output
    assert "run_items language fields: scanned 0, changed 0" in r.output
