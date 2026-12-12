-- Workbench (ADR-0036): per-item question facts for grouping, and golden drafts promoted from traces.

ALTER TABLE run_items ADD COLUMN question_type TEXT, ADD COLUMN answerable BOOLEAN; -- NULL for old rows

CREATE TABLE golden_drafts (
  id UUID PRIMARY KEY DEFAULT uuidv7(),
  source_trace_id UUID NOT NULL UNIQUE REFERENCES traces (id) ON DELETE RESTRICT,
  question TEXT NOT NULL, original_query TEXT NOT NULL, answer TEXT,
  status TEXT NOT NULL DEFAULT 'draft', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT ck_golden_drafts_status CHECK (status IN ('draft', 'exported', 'discarded')));
