# ADR-0053: The Chat Context Budget Is a Deployment Setting

- Status: accepted
- Date: 2026-12-25

## Context
On the 4-core CPU dev box (no GPU), Qwen3.5-4B in Ollama reads prompts at about 60 tok/s and writes at about 7 tok/s. With `budget_tokens` 2000, chat prompts are 2,000-3,200 tokens and the first word takes 32-63 s. Retrieval takes 0.1 s warm, 4-6 s on the first question (lazy e5 load). Context size is the main lever.

Stored recall on the golden dev sets (theta 0.5):

| Corpus | Retriever | Budget 1000 | Budget 2000 |
|---|---|---|---|
| FastAPI | fixed | 0.879 | 0.983 |
| FastAPI | fixed + rerank | 0.948 (no detectable difference from 0.879) | |
| B (English + Bangla) | fixed | 0.616 | 0.779 |
| B (English + Bangla) | fixed + rerank | 0.407 (0.616 without rerank) | |

Live latency on the dev box, 4B model, budget 2000 -> 1000. One run per question, so indicative only. The 1000 runs also capped output at 300 tokens.

| Question | Time to first token | Full answer |
|---|---|---|
| "optional query parameter" | 32.1 -> 14.0 s | 56.9 -> 29.3 s |
| "capital of Mongolia" | 32.4 -> 14.2 s | 33.8 -> 15.4 s |
| "Liberation War end" | 36.9 -> 19.4 s | 44.3 -> 25.1 s |

With other heavy processes on the CPU, a 897-token prompt took about 40 s to first token, so a small or shared server will be slower. Reranking took about 1.4 s median per query.

## Options considered
1. Lower the global default to 1000: faster everywhere, loses recall even where the hardware does not need it.
2. Keep 2000: best recall, too slow on CPU.
3. Make the budget and output cap deployment settings, defaults unchanged.

## Decision
Option 3. `EVIDENCERAG_CHAT_BUDGET_TOKENS` (2000) and `EVIDENCERAG_CHAT_MAX_OUTPUT_TOKENS` (600) fill the default chat config; `deploy/llm/local.env` sets 1000 and 300. A best-effort warm-up after startup (`EVIDENCERAG_WARMUP_ENABLED`) loads e5, primes the LLM with the chat system prompt (retrying while the runtime is unreachable, not after a timeout, within one 120 s deadline) and loads the claim verifiers. Startup fails if the budget plus the output cap does not fit in `EVIDENCERAG_LLM_NUM_CTX`.

The local profile's global message rate goes from 2 to 6 per minute (`EVIDENCERAG_RATE_LIMIT_MESSAGES_GLOBAL_PER_MIN`), because 2 refused a second quick message from anyone. `EVIDENCERAG_MAX_CONCURRENT_GENERATIONS` stays 2.

The local profile and the production compose file set the claim-check limit (`EVIDENCERAG_VERIFIER_TIMEOUT_S`) to 5 s instead of 10. The check runs before `message.completed`, so it holds the Send button. Past the limit the answer is shown unchecked; long Bangla answers will often reach it.

## Consequences (trade-offs accepted)
- The local profile recalls less, most on corpus B, and cuts answers off at 300 tokens.
- With default values the config body and `config_hash` do not change. Other values create a new `chat-default` row.
- Existing conversations keep their config id, so they stay on the old budget.
- With warm-up on, mDeBERTa (about 1.1 GB, ADR-0041) is resident from startup, not from the first Bangla answer.

## Revisit if
- The deployment gets a GPU or a faster model.
- A multilingual reranker is available.
