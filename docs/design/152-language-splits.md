# Design brief: document language and golden B splits in run reports (#152, EVAL-2)

Decision records: ADR-0040 §11 (cross-language reporting, Accepted), ADR-0028 (runs, run items), ADR-0036 (workbench read side). No new ADR: every choice below applies ADR-0040 §11 or follows an existing pattern (`run_items.question_type` from 0008). Builds on #142 (`core/language.py`) and #151 (golden `language`/`register`).

## Decisions
1. **Document language = `text_language(document.text)` over the whole text, stored at ingest.** "Dominant" means exactly the shared script rule: `bn` if Bengali letters are >= 30% of all letters, else `en` if Latin letters are > 50%, else `other` (also for letterless text). An English document with one Bangla section stays `en` unless that section reaches 30% of its letters; a document with 40% Bangla letters is `bn`. One rule for queries, chunks, documents and evidence, so a `bn` document is one the verifier routing (ADR-0041 §6) would also treat as Bangla-bearing. No per-chunk column: routing already calls `has_bengali` on chunk text at query time.
2. **The cell's document language is the gold evidence language, not the document's and not the hits'** (ADR-0040 §11: "derived from the evidence spans' text with the same script rule"). `evidence_language(q) = text_language("\n".join(e.text for e in q.evidence))`, `None` when there is no evidence (unanswerable). Why: (a) a Bangla quote inside an English document lands in the `bn` column, which is what cross-language retrieval is about, so mixed documents need no per-chunk language; (b) a stratum must not depend on the retriever: hit-chunk language would put the same question in different cells for two configs and break the paired comparison (ADR-0036). `documents.language` is a document attribute (API, later filtering), not the stratum.
3. **Run items record the strata at `start_run`** (`question_language`, `question_register`, `evidence_language`), like `question_type`. The report reads only the DB; it never loads the golden file. Existing rows stay NULL.
4. **Cell semantics.** Cell key = (question's `language`, its `evidence_language`). The unit is the **question**, never the hit. `n_questions` = run items in the cell (any status, as in `by_type`); per metric `n` = done items with a non-null value (as in `MetricOut`). Untagged items (NULL field) are left out of that table only.
5. **Empty cells are shown.** When splits exist, the grid is always complete: the 4 cells `LANGUAGES x LANGUAGES` (en-en, en-bn, bn-en, bn-bn), the 3 `REGISTERS`, the 2 query languages, in that fixed order; an empty cell has `n_questions: 0`, `mean: null`, `n: 0`. Observed values outside the grid (evidence `other`) are appended after it, sorted.
6. **Old runs show no split.** `splits` is `null` when no item of the run has `question_language` or `question_register` (v1 golden, or runs created before 0010).
7. **Answer metrics by question language.** `by_query_language` lists the retrieval headline plus `answer_refs(row)`, which returns `[]` on dev (no answer metric exists until #124 and the judges land). The answer issue adds its refs there; no API change.
8. **Backfill is a Python step of `evidencerag migrate`, not SQL.** SQL cannot reproduce `str.isalpha` (Postgres `[[:alpha:]]` follows the DB ctype; under C it is ASCII-only), and two implementations of one rule would drift. The SQL migration adds the column; `migrate` then fills `language IS NULL` rows with `text_language`. The Dockerfile already runs `migrate` before uvicorn, so deploys need no extra step. Documented as rule 5 in `migrations/README.md`.

## Migration numbering
origin/dev ends at `0009_regenerate.sql`; no remote branch has a 0010. **#152 takes `0010_language_strata.sql`; #124 (`runs.mode`) must use `0011`.** README rule 4 (append-only) means #152 must merge first. If #124 is ready first, the later PR renumbers to the next free number before merge; devops checks `git ls-tree origin/dev backend/src/evidencerag/adapters/storage/migrations/` at merge time.

```sql
-- 0010_language_strata.sql. Language strata for golden B reporting (ADR-0040 §11, #152).
-- documents.language is filled at ingest; existing rows are backfilled by `evidencerag migrate`
-- right after this file (text_language is Python, see README rule 5). NULL = not computed yet.
ALTER TABLE documents ADD COLUMN language TEXT
    CONSTRAINT ck_documents_language CHECK (language IN ('en', 'bn', 'other'));

-- Frozen at start_run from the golden file; NULL for old rows and v1 golden files.
ALTER TABLE run_items
    ADD COLUMN question_language TEXT
        CONSTRAINT ck_run_items_question_language CHECK (question_language IN ('en', 'bn')),
    ADD COLUMN question_register TEXT
        CONSTRAINT ck_run_items_question_register
        CHECK (question_register IN ('standard', 'colloquial', 'dialect')),
    ADD COLUMN evidence_language TEXT
        CONSTRAINT ck_run_items_evidence_language CHECK (evidence_language IN ('en', 'bn', 'other'));
```
The `run_items_done_is_final` trigger needs no change (the columns are written only at insert).

## Signatures
- `core/language.py`: `def evidence_language(quotes: Sequence[str]) -> Language | None` (None for an empty sequence).
- `core/evaluation/strata.py` (new, pure):
  ```python
  MetricKey = tuple[str, str]  # (metric, params_hash)
  @dataclass(frozen=True, slots=True, kw_only=True)
  class StratumItem:
      query_language: str | None; register: str | None; evidence_language: str | None
      values: Mapping[MetricKey, float | None]  # empty unless the item is done
  @dataclass(frozen=True, slots=True, kw_only=True)
  class Cell:
      key: tuple[str, ...]; n_questions: int
      stats: dict[MetricKey, tuple[float | None, int]]  # (mean, n)
  def has_strata(items: Sequence[StratumItem]) -> bool
  def stratify(items: Sequence[StratumItem], key: Callable[[StratumItem], tuple[str, ...] | None],
               grid: Sequence[tuple[str, ...]], metrics: Sequence[MetricKey]) -> list[Cell]
  ```
  Replaces `services/run_reports.split_by_language_register` (delete it and move its test).
- `adapters/storage/documents.py`: `insert_or_get(..., language: Language)`; `get`/list rows return `language: str | None`.
- `adapters/storage/backfills.py` (new, sync psycopg like `migrate.py`): `def backfill_document_languages(database_url: str, *, batch: int = 50) -> int`. Loop: `SELECT id, text ... WHERE language IS NULL ORDER BY id LIMIT %s`, then `UPDATE documents SET language = v.lang FROM unnest(%s::uuid[], %s::text[]) v(id, lang) WHERE documents.id = v.id AND documents.language IS NULL`, one transaction per batch, until empty. Idempotent, returns the count.
- `services/ingest.py::_prepare`: computes `text_language(parsed.text)` and passes it on.
- `adapters/storage/traces.py::create_run`: inserts the three columns (`q.language`, `q.register`, `evidence_language([e.text for e in q.evidence])`).
- `adapters/storage/runs_read.py`: `async def item_strata(conn, run_id) -> list[StrataRow]` (`question_id, status, trace_id, question_language, question_register, evidence_language`); values come from the existing `values_for_traces`.
- `services/run_reports.py`: `answer_refs(row: RunRow) -> list[MetricRef]` (returns `[]`); `get_run_detail` adds `"splits"`.
- `interfaces/cli.py::migrate`: after `run_migrations`, call the backfill and echo `backfill  documents.language: N`.
- `interfaces/api/schemas.py`: `DocumentOut.language: str | None`; `RunDetailOut.splits: RunSplitsOut | None`.

## API response (`GET /api/runs/{id}?budget&theta`, added field)
```json
"splits": null | {
  "document_language_basis": "evidence",
  "by_language_pair": [{"query_language": "en", "document_language": "bn", "n_questions": 7,
                        "metrics": [{"name": "recall_at_budget", "params": {...}, "mean": 0.62, "n": 6}]}],
  "by_register": [{"register": "dialect", "n_questions": 4, "metrics": [...]}],
  "by_query_language": [{"language": "bn", "n_questions": 25, "metrics": [...headline + answer refs]}]
}
```
`metrics` = the 4 HEADLINE refs at the requested budget/theta (MetricOut shape). No new error codes; budget/theta validation is unchanged.

## Data flow
1. Ingest: parse, then `text_language(text)`, then `documents.language`. `migrate` backfills old rows.
2. `start_run`: the golden question gives the language, register and evidence language, written to `run_items`.
3. `get_run_detail`: `item_strata` + `values_for_traces` -> `StratumItem`s -> `has_strata`? else `splits: null`.
4. `stratify` three times (pair, register, query language) -> schema.

## Out of scope (follow-ups to file)
Showing splits in the web workbench; splits in `compare`; a `--recompute` backfill if `BENGALI_SHARE` ever changes (stored labels would go stale: bump-and-recompute, noted as a risk).

## Work split
One PR, about 350 lines with tests; no split needed. The user waived the core rule on 2026-12-12, so the agent writes `evidence_language` and `stratify`. Both are statistics/core-list code: mentor should quiz them at the gate.

## Tests (qa focus: grid completeness, n semantics, old-run null)
Unit:
- `evidence_language`: en quotes -> en; bn -> bn; one en + one bn quote -> rule on joined text (pin it); digits only -> other; `[]` -> None.
- `text_language` on a document with a 10% Bangla section -> `en`; 40% -> `bn` (pins decision 1).
- `stratify`: full 2x2 grid with an empty cell (`n_questions 0, mean None, n 0`); None value counted in `n_questions`, not `n`; untagged item excluded; `other` appended after the grid; fixed order; `has_strata` false for all-NULL.
Integration (shared Postgres):
- 0010 on a DB with existing documents: NULL, then the backfill sets en/bn/other; a second call returns 0; CHECK rejects `'fr'`.
- Ingest writes `language`; the collection documents list (`routers/collections.py::list_documents`) returns it.
- `create_run` with a golden B fixture writes the three columns; with a v1 fixture they are NULL.
- Run detail: B fixture run with seeded `metric_values` -> correct cells, means and n; v1 run -> `splits: null`; old run (`UPDATE run_items SET question_language = NULL, question_register = NULL`) -> null.
- `answer_refs` monkeypatched to one fake ref with a seeded row -> appears in `by_query_language` only.
Fixtures: extend `backend/tests/run_fixtures.py` (`question(...)`, `write_golden`) with a golden B builder of 8 questions: en-en, en-bn, bn-en, bn-bn, one colloquial, one dialect, one bn unanswerable, one with letterless evidence; plus `en.md`, `bn.md`, `mixed.md` (English with a small Bangla section).
