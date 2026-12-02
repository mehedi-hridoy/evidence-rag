import psycopg
import pytest
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.integration


def _insert_document(url: str, sections: object) -> None:
    with psycopg.connect(url) as conn:
        collection_id = conn.execute(
            "INSERT INTO collections (name) VALUES ('c') RETURNING id"
        ).fetchone()
        assert collection_id is not None
        conn.execute(
            "INSERT INTO documents"
            " (collection_id, filename, content_hash, parser_version, text, sections)"
            " VALUES (%s, 'a.md', 'h', 'v', 't', %s)",
            (collection_id[0], Jsonb(sections)),
        )


def test_valid_sections_are_accepted(migrated_db_url: str) -> None:
    _insert_document(migrated_db_url, [{"heading_path": [], "start": 0, "end": 1}])


@pytest.mark.parametrize("bad", [[], {"heading_path": []}, "x", 1, None])
def test_check_rejects_non_array_or_empty(migrated_db_url: str, bad: object) -> None:
    with pytest.raises(psycopg.errors.CheckViolation, match="ck_documents_sections_nonempty"):
        _insert_document(migrated_db_url, bad)


def test_sections_is_required(migrated_db_url: str) -> None:
    with psycopg.connect(migrated_db_url) as conn:
        row = conn.execute("INSERT INTO collections (name) VALUES ('c') RETURNING id").fetchone()
        assert row is not None
        with pytest.raises(psycopg.errors.NotNullViolation):
            conn.execute(
                "INSERT INTO documents"
                " (collection_id, filename, content_hash, parser_version, text)"
                " VALUES (%s, 'a.md', 'h', 'v', 't')",
                (row[0],),
            )
