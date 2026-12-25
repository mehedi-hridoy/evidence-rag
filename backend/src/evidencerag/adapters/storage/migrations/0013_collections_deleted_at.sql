-- NULL = present (ADR-0056). Soft delete: documents, builds, runs and traces are kept.
ALTER TABLE collections ADD COLUMN deleted_at TIMESTAMPTZ;
