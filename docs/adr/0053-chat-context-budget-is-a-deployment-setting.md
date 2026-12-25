# ADR-0053: The Chat Context Budget Is a Deployment Setting

- Status: accepted
- Date: 2026-12-25

## Context
On the 4-core CPU dev box (no GPU), Qwen3.5-4B in Ollama reads prompts at about 60 tok/s and writes at about 7 tok/s. With `budget_tokens` 2000, chat prompts are 2,000-3,200 tokens and the first word takes 32-63 s. Retrieval takes 0.1 s warm, 4-6 s on the first question (lazy e5 load). Context size is the main lever.

Stored recall on the golden dev sets (theta 0.5):

| Corpus | Retriever | Budget 1000 | Budget 2000 |
|---|---|---|---|
| FastAPI | fixed | 0.879 | 0.983 |
| FastAPI | fixed + rerank | 0.948 | |
| B (English + Bangla) | fixed | 0.616 | 0.779 |

## Options considered
1. Lower the global default to 1000: faster everywhere, loses recall even where the hardware does not need it.
2. Keep 2000: best recall, too slow on CPU.
3. Make the budget and output cap deployment settings, defaults unchanged.

## Decision
Option 3. `EVIDENCERAG_CHAT_BUDGET_TOKENS` (2000) and `EVIDENCERAG_CHAT_MAX_OUTPUT_TOKENS` (600) fill the default chat config; `deploy/llm/local.env` sets 1000 and 300. A best-effort warm-up after startup (`EVIDENCERAG_WARMUP_ENABLED`) loads e5 and primes the LLM with the chat system prompt.

## Consequences (trade-offs accepted)
- The local profile recalls less, most on corpus B, and cuts answers off at 300 tokens.
- With default values the config body and `config_hash` do not change. Other values create a new `chat-default` row.
- Existing conversations keep their config id, so they stay on the old budget.

## Revisit if
- The deployment gets a GPU or a faster model.
- Reranking is measured fast enough on CPU to enable at budget 1000.
