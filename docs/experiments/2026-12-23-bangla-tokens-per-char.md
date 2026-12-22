# Bangla tokens per character (e5 tokenizer), #143

Purpose: input for the latency budget (`docs/design/answer-eval-runs.md`, "Bangla support" item 4).

## Method
- Tokenizer: `intfloat/multilingual-e5-small` at the pinned revision (`model_pins.py`), fast tokenizer, `add_special_tokens=False`.
- English sample: first 40 files (sorted path order) of the gitignored corpus A checkout `corpus/fastapi/**/*.md`, joined with newlines: 198,527 chars.
- Bangla sample: the 13 synthetic CC0 passages in `backend/scripts/bakeoff/build_questions.py` joined with spaces: 2,085 chars. Corpus B (real Bangla) is not downloaded yet, so this is a small synthetic sample; re-measure on corpus B.

## Results

| Sample | Chars | Words | Tokens | Tokens/char | Chars/token | Tokens/word |
|---|---|---|---|---|---|---|
| en (FastAPI docs, markdown) | 198,527 | 28,406 | 57,166 | 0.2880 | 3.47 | 2.01 |
| bn (synthetic passages) | 2,085 | 316 | 653 | 0.3132 | 3.19 | 2.07 |

Bangla costs about 1.09x the tokens per character of English markdown (0.3132 / 0.2880), and about 1.03x per word. Per word the two are close; the budget should use ~0.32 tokens/char for Bangla (rounded up) and ~0.29 for English.

## Side finding: chunk boundaries split grapheme clusters
With the real e5 tokenizer spans on the Bangla sample, 88 of 653 token starts (and 88 ends) fall inside a grapheme cluster (before a vowel sign/hasanta, or right after a hasanta). `chunk_fixed` then yields chunks whose edges split a cluster: at `chunk_tokens=20, overlap=4` 6 of 41 chunks; at 50, 2 of 17; at 100, 0 of 8. Not fixed here; see the xfail tests in `backend/tests/unit/core/test_chunk_grapheme_bangla.py`.
