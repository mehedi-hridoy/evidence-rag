"""Python data backfills run by ``evidencerag migrate`` after the SQL migrations.

Sync psycopg, like ``migrate.py``. Each step is idempotent and works in batches, one
transaction per batch (migrations/README.md rule 5).
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

import psycopg

from evidencerag.core.language import evidence_language, text_language
from evidencerag.domain.question import Question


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


def recompute_document_languages(database_url: str, *, batch: int = 50) -> tuple[int, int]:
    """Recompute ``documents.language`` for ALL rows (after ``text_language`` thresholds change).

    Keyset-batched on ``id``, one transaction per batch, and only rows whose label differs are
    written, so a second call changes nothing. Returns ``(scanned, changed)``.
    """
    scanned = changed = 0
    last: object = None
    with psycopg.connect(database_url) as conn:
        while True:
            with conn.transaction():
                rows = conn.execute(
                    "SELECT id, text FROM documents WHERE (%s::uuid IS NULL OR id > %s::uuid)"
                    " ORDER BY id LIMIT %s",
                    (last, last, batch),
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


def recompute_run_item_languages(
    database_url: str,
    goldens: Mapping[tuple[str, str], Sequence[Question]],
    *,
    batch: int = 200,
) -> tuple[int, int]:
    """Recompute the three language columns of ``run_items`` from golden files.

    ``goldens`` maps ``(dataset, dataset_version)`` to that file's questions: the strata come
    from the golden question (language, register, language of its evidence), which the database
    does not hold. Items of runs with no golden entry, or whose question id is absent from it,
    are left alone. Keyset-batched on ``(run_id, question_id)``; only differing rows are
    written. Returns ``(scanned, changed)``.
    """
    scanned = changed = 0
    with psycopg.connect(database_url) as conn:
        for (dataset, version), questions in sorted(goldens.items()):
            want = {
                q.id: (q.language, q.register, evidence_language([e.text for e in q.evidence]))
                for q in questions
            }
            last: tuple[UUID, str] = (UUID(int=0), "")
            while True:
                with conn.transaction():
                    rows = conn.execute(
                        "SELECT ri.run_id, ri.question_id FROM run_items ri"
                        " JOIN runs r ON r.id = ri.run_id"
                        " WHERE r.dataset = %s AND r.dataset_version = %s"
                        " AND (ri.run_id, ri.question_id) > (%s::uuid, %s)"
                        " ORDER BY ri.run_id, ri.question_id LIMIT %s",
                        (dataset, version, last[0], last[1], batch),
                    ).fetchall()
                    if not rows:
                        break
                    known = [r for r in rows if r[1] in want]
                    if known:
                        cur = conn.execute(
                            "UPDATE run_items ri SET question_language = v.ql,"
                            " question_register = v.qr, evidence_language = v.el"
                            " FROM unnest(%s::uuid[], %s::text[], %s::text[], %s::text[],"
                            " %s::text[]) v(run_id, question_id, ql, qr, el)"
                            " WHERE ri.run_id = v.run_id AND ri.question_id = v.question_id"
                            " AND (ri.question_language, ri.question_register,"
                            " ri.evidence_language) IS DISTINCT FROM (v.ql, v.qr, v.el)",
                            (
                                [r[0] for r in known],
                                [r[1] for r in known],
                                [want[r[1]][0] for r in known],
                                [want[r[1]][1] for r in known],
                                [want[r[1]][2] for r in known],
                            ),
                        )
                        changed += cur.rowcount
                scanned += len(rows)
                last = (rows[-1][0], rows[-1][1])
    return scanned, changed
