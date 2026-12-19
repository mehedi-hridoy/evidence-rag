"""Python data backfills: ``evidencerag migrate`` runs them after the SQL migrations, and
``evidencerag backfill-language --recompute`` re-runs the language one over every row.

Sync psycopg, like ``migrate.py``. Each step is idempotent and works in batches, one
transaction per batch (migrations/README.md rule 5).
"""

from uuid import UUID

import psycopg

from evidencerag.core.language import text_language

_NIL = UUID(int=0)  # sorts before every id; a plain keyset start keeps the id index usable


def _label_documents(database_url: str, *, batch: int, only_null: bool) -> tuple[int, int]:
    """Keyset-batched on ``id``; writes only rows whose label differs. ``(scanned, changed)``."""
    scanned = changed = 0
    last = _NIL
    with psycopg.connect(database_url) as conn:
        while True:
            with conn.transaction():
                rows = conn.execute(
                    "SELECT id, text FROM documents WHERE id > %s"
                    " AND (NOT %s OR language IS NULL) ORDER BY id LIMIT %s",
                    (last, only_null, batch),
                ).fetchall()
                if not rows:
                    return scanned, changed
                cur = conn.execute(
                    "UPDATE documents SET language = v.lang"
                    " FROM unnest(%s::uuid[], %s::text[]) v(id, lang)"
                    " WHERE documents.id = v.id AND documents.language IS DISTINCT FROM v.lang",
                    ([r[0] for r in rows], [text_language(r[1]) for r in rows]),
                )
                changed += cur.rowcount
            scanned += len(rows)
            last = rows[-1][0]


def backfill_document_languages(database_url: str, *, batch: int = 50) -> int:
    """Set ``documents.language`` where NULL; returns the number of rows filled."""
    return _label_documents(database_url, batch=batch, only_null=True)[1]


def recompute_document_languages(database_url: str, *, batch: int = 50) -> tuple[int, int]:
    """Recompute ``documents.language`` for ALL rows (after ``text_language`` thresholds change).

    Returns ``(scanned, changed)``; a second call changes 0. Run items are deliberately not
    recomputed: their strata are frozen when the run starts, and rewriting them would change a
    past report while its ``git_commit`` and ``config_hash`` stay the same (EVAL-13).
    """
    return _label_documents(database_url, batch=batch, only_null=False)
