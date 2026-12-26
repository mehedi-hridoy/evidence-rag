# Bangla tokens per character (e5 tokenizer), #143

Purpose: input for the e5 chunk token budget (`docs/design/answer-eval-runs.md`, "Bangla support" item 4). It measures the e5 embedder's tokenizer only; it says nothing about LLM latency (see Scope).

## Method
- Tokenizer: `intfloat/multilingual-e5-small` at the pinned revision (`model_pins.py`), fast tokenizer, `add_special_tokens=False`.
- English sample: first 40 files (sorted path order) of the gitignored corpus A checkout `corpus/fastapi/**/*.md`, joined with newlines: 198,527 chars.
- Bangla sample: the 13 synthetic CC0 passages in `backend/scripts/bakeoff/build_questions.py` joined with spaces: 2,085 chars. Corpus B (real Bangla) is not downloaded yet, so this is a small synthetic sample; re-measure on corpus B.
- Reproduce (from `backend/`, with corpus A checked out under `corpus/fastapi/` and the e5 tokenizer downloadable):

```
uv run python -c "
import sys, pathlib
sys.path.insert(0, 'scripts/bakeoff')
from build_questions import PASSAGES
from transformers import AutoTokenizer
from evidencerag.model_pins import E5_MODEL_ID, E5_REVISION
tok = AutoTokenizer.from_pretrained(E5_MODEL_ID, revision=E5_REVISION, use_fast=True)
files = sorted(pathlib.Path('../corpus/fastapi').rglob('*.md'))[:40]
en = '\\n'.join(f.read_text('utf-8') for f in files)
bn = ' '.join(PASSAGES.values())
for name, t in (('en', en), ('bn', bn)):
    n = len(tok(t, add_special_tokens=False)['input_ids'])
    print(name, len(t), len(t.split()), n, round(n / len(t), 4))
"
```

## Results

| Sample | Chars | Words | Tokens | Tokens/char | Chars/token | Tokens/word |
|---|---|---|---|---|---|---|
| en (FastAPI docs, markdown) | 198,527 | 28,406 | 57,166 | 0.2880 | 3.47 | 2.01 |
| bn (synthetic passages) | 2,085 | 316 | 653 | 0.3132 | 3.19 | 2.07 |

Bangla costs about 1.09x the tokens per character of English markdown (0.3132 / 0.2880), and about 1.03x per word. This ratio is indicative only: the Bangla sample is 2,085 synthetic characters. Per word the two are close; the e5 chunk budget should use ~0.32 tokens/char for Bangla (rounded up) and ~0.29 for English.

## Scope
These numbers are for the e5 embedder's tokenizer and therefore for chunk sizing only. LLM prompt length and latency depend on the generator's tokenizer (Qwen3.5-4B per ADR-0041/ADR-0042), whose Bangla tokens/char is likely much higher than e5's; do not use 0.32 for the LLM context budget. Measuring the generator tokenizer on en vs bn is tracked in #189.

## Side finding: chunk boundaries split grapheme clusters
With the real e5 tokenizer spans on the Bangla sample, 88 of 653 token starts (and 88 ends) fall inside a grapheme cluster (before a vowel sign/hasanta, or right after a hasanta). `chunk_fixed` then yields chunks whose edges split a cluster: at `chunk_tokens=20, overlap=4` 6 of 41 chunks; at 50, 2 of 17; at 100, 0 of 8. Fixed in #186 (chunk edges snap to grapheme clusters); pinned by the tests in `backend/tests/unit/core/test_chunk_grapheme_bangla.py`.
