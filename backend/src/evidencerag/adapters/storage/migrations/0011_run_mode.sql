-- Answer-mode evaluation runs (ADR-0040 §1, #124). Existing runs are retrieval-only.
-- Numbered 0011: 0010_language_strata.sql (#152) must merge first.
ALTER TABLE runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'retrieval'
    CONSTRAINT ck_runs_mode CHECK (mode IN ('retrieval', 'answer'));
