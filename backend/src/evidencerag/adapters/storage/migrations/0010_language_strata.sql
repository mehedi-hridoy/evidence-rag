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
