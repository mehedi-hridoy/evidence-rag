# Generator tokens per character, en vs bn (Qwen3.5-4B tokenizer), #189

Follow-up to the e5 measurement (`2026-12-23-bangla-tokens-per-char.md`, PR #185). It measures the tokenizer that decides LLM prompt length and latency, not chunk size.

## Method
- Pin: `models.lock` / ADR-0042 pin the generator as `unsloth/Qwen3.5-4B-GGUF@e87f1764...` (GGUF weights only, no `tokenizer.json`). The tokenizer is the upstream Qwen one: `Qwen/Qwen3.5-4B` at revision `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a` (HEAD on 2026-12-23; the repo has no tag). Only `tokenizer.json` (12.8 MB) and `tokenizer_config.json` were downloaded. The GGUF embeds the same vocabulary, but this was not diffed byte by byte.
- `tokenizers` library, `add_special_tokens=False`, no chat template.
- en (A): first 40 files (sorted path) of corpus A `corpus/fastapi/**/*.md`, same as the e5 report.
- bn / en (B): the first 20 articles (sorted) of `corpus/bangladesh-wiki/bn/` and their `en/` counterparts at commit `f6abbf3` (the #173 merge on `dev`), raw markdown, joined with newlines.
- Reproduce (from `backend/`; `measure.py` is the script below, `$TOK` holds the two downloaded files):

```
uv run --with tokenizers python -I measure.py $TOK ../corpus/fastapi f6abbf3
```

`measure.py` (short): load `$TOK/tokenizer.json`; list `corpus/bangladesh-wiki/bn/*.md` with `git ls-tree` on the ref, take the first 20 that also exist under `en/`; print chars, `len(text.split())`, token count for each sample.

## Results

| Sample | Chars | Words | Tokens | Tokens/char | Chars/token | Tokens/word |
|---|---|---|---|---|---|---|
| en FastAPI docs (40 files) | 198,527 | 28,406 | 48,784 | 0.2457 | 4.07 | 1.72 |
| en corpus B (20 articles) | 628,957 | 98,815 | 142,543 | 0.2266 | 4.41 | 1.44 |
| bn corpus B (20 articles) | 491,715 | 70,258 | 241,153 | 0.4904 | 2.04 | 3.43 |

bn / en ratio, tokens per char: 2.16x against en corpus B, 2.00x against FastAPI docs. Tokens per word: 2.38x against en corpus B. The en and bn corpus B articles are counterparts, not translations of equal length, so per-char is the fair ratio.

Side by side with e5 (`multilingual-e5-small`, from #185; its bn sample was 2,085 synthetic chars, so indicative only):

| Tokenizer | en tokens/char | bn tokens/char | bn/en |
|---|---|---|---|
| e5 (#185) | 0.2880 | 0.3132 | 1.09x |
| Qwen3.5 (this report) | 0.2457 | 0.4904 | 2.00x |

Qwen is a little cheaper than e5 on English and about 1.6x more expensive on Bangla (0.4904 / 0.3132). The e5 caveat in #185 ("likely much higher for the LLM") is confirmed.

## What it means for the chat budget
Constants: `history_max_tokens=1000`, `history_max_turns=6`, `budget_tokens=2000` (`domain/pipeline.py`); `num_ctx=8192` (`deploy/llm/models.lock`, Modelfiles).

1. History window. `core/context.py:approx_tokens` is `ceil(len/4)`, i.e. 0.25 tokens/char. That matches English (0.2457, 2% off) but a Bangla history that "fits" 1000 approx tokens (4,000 chars) is about 1,960 real Qwen tokens: it overflows its cap by about 1.96x. In the worst case, 6 Bangla turns could also use all `history_max_turns`.
2. Context budget. `budget_tokens=2000` is counted in chunk `token_count`, which is e5 tokens. 2,000 e5 tokens are about 6,940 en chars (about 1,700 Qwen tokens) but about 6,390 bn chars (about 3,130 Qwen tokens). Bangla context costs about 1.8x the Qwen tokens of English at the same nominal budget.
3. Total prompt, Bangla worst case. `max_question_chars=4000` allows a question of about 1,960 tokens (4,000 x 0.4904), and `max_output_tokens=600` must also fit in the window.

| Term | Typical chunks | Densest article |
|---|---|---|
| Context (2,000 e5 tokens) | 3,130 | 3,590 |
| History (4,000 chars) | 1,960 | 1,960 |
| Question (4,000 chars) | 1,960 | 1,960 |
| System prompt (Bangla question) | 109 | 109 |
| Prompt | 7,159 | 7,619 |
| Output | 600 | 600 |
| Total, against 8,192 | 7,759 (433 left) | 8,219 (27 over) |

   The densest of the 20 articles has 3,590 Qwen tokens per 2,000 e5 tokens (all 20 together: 3,180). Chat-template and block-label tokens are not counted, so the real margin is smaller. The query-rewrite call also carries history, but clips each turn to 500 characters, so it is far smaller than the answer prompt. Prefill time on the CPU box scales with prompt tokens, so expect Bangla turns to prefill about 1.8-2x slower than English ones at the same settings (not measured here).
4. Typical turns, with a short question, fit `num_ctx`. A maximum-length Bangla question with full history leaves about 400 tokens and can overflow on dense chunks. A larger `budget_tokens` or `history_max_tokens` widens that risk.

## Recommendations (no code changed)
- Make history capping language-aware: replace `approx_tokens` with a script-aware estimate, for example `ceil(len * 0.5)` when the turn is mostly Bengali script (server-computed message language exists since #154) and `len/4` otherwise. Or count with the real tokenizer (adds a dependency to the hot path; the estimate is cheaper and deterministic).
- Keep `budget_tokens=2000` for retrieval comparability (it is an e5-token unit), but add a hard prompt-level check against `num_ctx` using about 0.49 tokens per character of Bangla text (about 0.54 per Bengali-block character, with all other characters at 0.25), so a larger budget cannot silently overflow.
- Re-measure latency per Bangla turn on the CPU box before choosing chat time-outs; the 2x token count is the driver.
- The two rates: 0.49 is the whole-text rate of the bn sample, spaces, digits, Latin and markup included (17% of its characters). An estimator that applies a rate to Bengali-block characters only, and 0.25 to the rest, needs about 0.54.
- Limits: tokenizer revision is upstream HEAD, not tied to the GGUF; articles are raw markdown with wiki markup; one sample per language.
