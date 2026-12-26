-- NULL = present (ADR-0049). Soft delete: rows, traces and golden drafts are kept.
ALTER TABLE conversations ADD COLUMN deleted_at TIMESTAMPTZ;
