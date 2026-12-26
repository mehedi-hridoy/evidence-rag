# Local model bake-off (#137, ADR-0041 §7), 2026-12-19

Question: which pinned local model generates chat answers, given the dev box and the language
requirements (English + Bangla, cross-language, dialect input, exact abstain phrase).

## Setup

- Box: i5-1135G7 (4 cores / 8 threads), no GPU. Docker Desktop VM: **5.6 GB RAM**, 8 vCPU.
- Runtime: `ollama/ollama:0.40.22`, `num_thread=4`, `num_ctx=8192`, thinking off, seed 42,
  native `/api/chat` timings. One model loaded at a time.
- Set: `backend/scripts/bakeoff/questions.jsonl`, 40 items (20 EN, 20 BN; 4 cross-language,
  8 unanswerable, 6 dialect/colloquial/code-mixed). Bangla passages are synthetic and the
  dialect items still need native-speaker review.
- Harness: `backend/scripts/bakeoff/` (README there has the commands). Raw rows are git-ignored.

Errored rows (stream cut off before Ollama's final message) are excluded from every figure. Gemma
bn-07 was truncated in both runs, so Gemma figures cover 39 items.

## Result 1: current chat prompt (`core/context.py` on dev after #150)

| | Qwen3.5 2B | Qwen3.5 4B | Gemma 4 E4B | Qwen3.5 9B |
|---|---|---|---|---|
| total s, median / p90 | 5.7 / 8.4 | 13.3 / 17.3 | 8.2 / 16.8 | 27.1 / 30.1 (3 items) |
| abstention recall | 38% (3/8) | 62% (5/8) | 100% (8/8) | - |
| abstention precision | 100% | 100% | 80% (8/10) | - |
| language match | 95% | 100% | 82% (32/39) | 100% (3/3) |
| citation on answers | 100% | 100% | 97% (28/29) | 100% (3/3) |

The 4B "misses" were all prompt-caused. The model abstained but added an explanation
sentence, and twice used the Bangla phrase for an English question. The prompt names both
phrases ("... when the question is in English, ... when in Bangla").

## Result 2: single-phrase prompt

The system prompt names only the phrase for the question's language (`text_language`) and says
"your whole reply must be exactly: ... Do not explain, apologise or add any other sentence."
The run used `BAKEOFF_PROMPT=single-phrase`.

| | Qwen3.5 2B | **Qwen3.5 4B** | Gemma 4 E4B |
|---|---|---|---|
| prompt tok/s, median | 146 | 60 | 56 |
| decode tok/s, median | 14.5 | 7.0 | 5.9 |
| first token s, median / p90 | 2.5 / 4.0 | 6.2 / 9.7 | 4.8 / 7.0 |
| total s, median / p90 | 5.2 / 7.3 | 11.7 / 13.9 | 7.9 / 13.7 |
| abstention recall | 88% (7/8) | **100% (8/8)** | 100% (8/8) |
| abstention precision | 88% (7/8) | **100% (8/8)** | 80% (8/10) |
| language match | 100% | **100%** | 95% (37/39) |
| citation on answers (valid markers) | 100% | **100%** | 100% (29/29) |
| correct, manual (answerable) | ungraded | **94% (30/32)** | ungraded |

Failures:

- **2B:** answered unanswerable en-15 with an invented fact (cited), and abstained on
  answerable dialect item bn-12.
- **Gemma:**
  - answered English questions en-19 and en-20 in Bangla. Both are cross-language items
    (English question over Bangla context);
  - abstained on answerable en-11 and bn-19 (bn-19 is also cross-language);
  - so it got 3 of the 4 cross-language items wrong, which is its failure mode: it follows
    the context language, not the question language;
  - bn-07 was cut off (truncated stream) and is excluded.
- **4B:**
  - wrong on en-11 (says "yes", then contradicts itself);
  - muddled on bn-20 (route ordering);
  - bn-13 is correct but mirrors the dialect awkwardly.

## Result 3: Qwen3.5 9B does not fit

Q4_K_M weights plus an 8k context exceed the 5.6 GB VM. llama-server is OOM-killed on the
first or second request, at 2.5 tok/s decode before that. On a 16 GB host it would load, but at
about 28 s per answer it is outside the chat budget on this CPU.

## Finding: prompt cache OOM (affects chat, not only the bake-off)

llama-server keeps a prompt cache with a default limit of **8192 MiB**, larger than the VM.
With the 4B, each cached prompt holds 25-30 MiB of state (the hybrid architecture needs
checkpoints). After about 20 requests the process is OOM-killed and Ollama returns 500.
Setting `LLAMA_ARG_CACHE_RAM=512` on the Ollama container caps it; the log then shows
`limits: 512.000 MiB`. With the cap, 4B ran 19 more items with the container at 4.5 / 5.6 GB.
`OLLAMA_MAX_LOADED_MODELS=2` (dev compose) cannot hold the 4B and a second model in 5.6 GB.

## Recommendation

1. Generator: **Qwen3.5 4B Q4_K_M** (pin unchanged). It is the only model with 100% language
   match, 100% abstention precision and recall, and no false abstentions. Its cost on this CPU is
   about 12 s per answer on short prompts (median about 363 prompt tokens, about 26 answer
   tokens), and about 27-30 s to the first token on real chat prompts of about 2.5k tokens
   (earlier measurement). Both figures matter for the chat budget.
2. Change the chat prompt to name a single abstain phrase, picked by `text_language(question)`.
3. Compose: add `LLAMA_ARG_CACHE_RAM=512` and set `OLLAMA_MAX_LOADED_MODELS=1`, or document the
   RAM a second resident model needs.
4. Not measured here: Gemma as the LLM verifier/judge (JSON validity, ADR-0040). PR #153 merged
   after the harness was built; measure it with the verifier prompt before choosing the judge.
5. Before Phase 9, have a native speaker review the dialect items.

## Limits

- Only 8 unanswerable items (4 per language): abstention rates move 12.5 points per item.
- The single-phrase prompt was designed and scored on the same 40 questions. There is no
  held-out set, so its gain is optimistic.
- The Bangla passages are synthetic (written for this test), not real documents.
- The dialect and colloquial items were LLM-written and need native-speaker review.
- One machine (4 cores, 5.6 GB VM), one seed; speed and the 9B memory failure do not transfer.
- Manual correctness grading exists for the 4B only.
