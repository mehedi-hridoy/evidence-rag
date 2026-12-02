---
name: testing-strategy
description: Plan tests for an EvidenceRAG feature or requirement — what to test at which layer, which fixtures and fakes to use, and what acceptance criteria prove it works. Trigger with "how should I test", "test plan for", "what tests do I need", or before starting an issue.
---

# Testing Strategy (EvidenceRAG)

Produce a test plan. Do **not** write the tests for core logic. The user writes them (PRD §3, rule 3). You may write fixtures and boilerplate when asked.

## Layers and how each one is tested

| Layer | Test type | How |
|---|---|---|
| `domain/` | Unit | Dataclass invariants, validation, equality. |
| `core/` (pure) | Unit, many and fast | Plain inputs and outputs, no DB or network. Table-driven with `pytest.mark.parametrize`. Property-style checks where useful (offsets round-trip, scores sorted, BM25 IDF ≥ 0). |
| `adapters/` | Integration (`@pytest.mark.integration`) | Real Postgres through the `empty_db_url` fixture in `tests/conftest.py` (a fresh database per test). Never mock SQL. |
| `services/` | Integration | Real DB plus fakes for slow or external parts: fake `Embedder`, fake `LLMClient` (PLT-1). |
| `interfaces/` (API, CLI) | Integration | FastAPI test client: status codes, the error envelope shape, pagination. Typer `CliRunner` for the CLI. |
| Retrieval quality | Evaluation | Golden set A with fixed metrics (Recall@B, …), compared as paired runs. CI runs a small fixed subset and fails on regression (WB-8). |

## Rules specific to this project

- **Reference tests:** pgvector exact search must give the same rankings as the hand-written NumPy reference (RET-1). Hand-written algorithms (BM25, RRF, chunkers) get small cases worked out by hand, with the expected numbers derived in a comment.
- **Determinism:** seed all randomness, pin model revisions, and give evaluation runs reproducible outputs (ADR-009). Use the response cache for LLM replay in evaluation only.
- **Offsets are sacred:** for parsers and chunkers, assert that `text[start_char:end_char]` equals the chunk text. Citations depend on it.
- **Real files:** parser tests use a few pinned files from corpus A (FastAPI docs) under `tests/fixtures/`, plus edge cases: empty file, headings only, non-ASCII text, very long lines.
- **Failure paths count:** duplicate upload (unique content hash, ADR-0020), a bad file type (422), a missing collection (404), and a migration checksum mismatch.
- **No sleeping:** do not use `time.sleep` in tests. Inject the clock or poll with a timeout.

## Output

For the feature or issue in question:

1. **Acceptance criteria:** observable statements that prove it works, suitable for pasting into the GitHub issue.
2. **Test list:** each test named `test_<behaviour>`, with its layer, its type, and what it asserts.
3. **Fixtures and fakes needed:** reuse what is already in `tests/conftest.py` before adding new ones.
4. **Gaps:** existing behaviour the change affects that has no test yet.

Run commands: `uv run pytest` for everything, `uv run pytest -m "not integration"` for the fast set. Integration tests need `docker compose up -d db`.
