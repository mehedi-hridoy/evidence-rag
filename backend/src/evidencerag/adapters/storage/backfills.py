"""Python data backfills run by ``evidencerag migrate`` after the SQL migrations.

Sync psycopg, like ``migrate.py``. Each step is idempotent and works in batches, one
transaction per batch (migrations/README.md rule 5).
"""

import psycopg

from evidencerag.core.language import text_language


def backfill_document_languages(database_url: str, *, batch: int = 50) -> int:
    """Set ``documents.language`` where NULL; returns the number of rows filled."""
    total = 0
    with psycopg.connect(database_url) as conn:
        while True:
            with conn.transaction():
                rows = conn.execute(
                    "SELECT id, text FROM documents WHERE language IS NULL ORDER BY id LIMIT %s",
                    (batch,),
                ).fetchall()
                if not rows:
                    return total
                cur = conn.execute(
                    "UPDATE documents SET language = v.lang"
                    " FROM unnest(%s::uuid[], %s::text[]) v(id, lang)"
                    " WHERE documents.id = v.id AND documents.language IS NULL",
                    ([r[0] for r in rows], [text_language(r[1]) for r in rows]),
                )
            total += cur.rowcount
