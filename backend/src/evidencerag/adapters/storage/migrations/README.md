# Migrations

## Rules

1. Files are named `NNNN_name.sql` (four-digit version, unique).
2. Never edit an applied file. The runner stores a checksum and fails on any change.
3. No transaction control (`BEGIN`, `COMMIT`, `ROLLBACK`, `ABORT`, `START TRANSACTION`,
   `SAVEPOINT`, `END`, `PREPARE TRANSACTION`). Write function bodies with `$$ ... $$`;
   SQL-standard `BEGIN ATOMIC ... END` bodies are rejected. The runner wraps each migration in its own transaction. Statements that cannot run in a
   transaction (e.g. `CREATE INDEX CONCURRENTLY`) need an ADR first.
4. Append-only ordering: a new file must have a version higher than every applied one. Never
   delete an applied file, and never add a version lower than the highest applied.
5. Data that needs Python logic is not backfilled in SQL (SQL cannot reproduce Python's
   `str.isalpha`, and two implementations of one rule drift). The SQL file adds a nullable
   column; a step in `adapters/storage/backfills.py` fills it, and `evidencerag migrate` runs
   those steps right after the SQL migrations. Backfills are idempotent, batched, and only
   touch rows where the column is NULL.
