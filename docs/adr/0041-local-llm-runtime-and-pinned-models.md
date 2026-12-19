# ADR-0041: Local LLM Runtime and Pinned Models

- **Status:** Accepted (by the user, 2026-12-15); §1 `OLLAMA_MAX_LOADED_MODELS`, the §3 single fixed seed, and the §4 Gemma pin and `max_loaded_models` superseded by ADR-0042
- **Date:** 2026-12-14 (revised 2026-12-15 with measurements from the dev box)

## Context

User decision (2026-12-14): no paid APIs. Every LLM role (generator, LLM verifier, judges) runs on free local models until the project is commercial. Corpus B is English and Bangla, and golden set B includes cross-language questions (EN question over BN documents and the reverse). User decisions (2026-12-15): Ollama is approved; chat is quality-first with the 4B generator. ADR-0040 needs a generator, a JSON-reliable LLM verifier and judges from a model family other than the generator's (EVAL-7, kappa EVAL-8). ADR-009 and EVAL-14 send stochastic stages through the response cache. `adapters/llm/openai_compat.py` speaks the OpenAI chat API via `llm_base_url` and passes `seed`.

**Hardware.** The dev box is an Intel i5-1135G7: **4 physical cores, 8 threads**, AVX-512, 23 GB RAM, CPU-only. The prod VM is "a small CPU-only VM" (ADR-0038). On CPU, prompt processing (prefill) dominates: our RAG prompts are about 2.1-2.5k tokens.

**Measured on the dev box (2026-12-15).** Ollama 0.40.22 in Docker, Qwen3.5-4B Q4_K_M from the pinned GGUF, `num_ctx 8192`, temperature 0, seed 42, four RAG cases:

| | Prompt eval | Decode | First token (2.5k prompt) | Total |
|---|---|---|---|---|
| Warm, `num_thread=4` | 85-93 tok/s | 5.2-6.2 tok/s | 27-30 s | 30-35 s for 20-40-token answers |
| Cold first request | 38 tok/s | - | 55-67 s | - |
| `num_thread=8` (hyperthreads) | 38.6 tok/s | 4.5 tok/s | worse | worse |
| Identical prompt again (prefix reuse) | - | - | 0.4 s | - |

- **Qwen3.5 thinks by default** in this setup. With thinking on, all 160 output tokens went to a "Thinking Process" and no answer came out. With thinking off, answers were short and correct.
- **Quality, n=1 each (indicative only):**
  - English: correct and cited.
  - Bangla: correct and cited.
  - Bangla dialect question (ঢাকা শহরডা কুন গাঙের পাড়ে?): understood and answered correctly.
  - English question over Bangla context: answered correctly in English, with citations.

## Options considered

**Runtime** (each must expose an OpenAI-compatible `/v1/chat/completions`)
- **Ollama.** One endpoint serves several models, selected by `model`. Its OpenAI endpoint documents `seed`, `temperature`, `response_format` and `reasoning_effort`. Models are created from a local GGUF with a Modelfile. It reuses a cached shared prompt prefix. Costs: it wraps its own pinned llama.cpp, and over-long prompts are silently truncated unless `num_ctx` is set.
- **llama.cpp `llama-server`.** The most direct control, with grammar/JSON-schema output. One model per process, so several ports and `base_url` settings.
- **vLLM (CPU).** Heavy, needs a lot of RAM, and gains nothing at batch size 1. Rejected.

**Models.** Fitting 23 GB at Q4_K_M, multilingual, Apache-2.0:
- Qwen3.5-4B: 201 languages.
- Gemma 4 E4B-it: Google, 140+ languages.
- Qwen3.5-9B and Qwen3.5-2B.

There is no reliable published Bangla benchmark for these 2026 models, hence the bake-off in §6.

**Multilingual verifier**
- **mDeBERTa-v3-base-xnli-multilingual-nli-2mil7** (MIT). The model card lists `bn` among its fine-tuning languages, but that data is machine-translated, so quality is unmeasured.
- **LLM verifier** (judge-family model).
- **Fine-tuning BanglaBERT on xnli_bn.** The data is CC-BY-NC, and training is out of scope. Rejected.

## Decision

1. **Runtime: Ollama 0.40.22** in Docker Compose (service `llm`, image pinned by digest at install), through the existing `openai_compat` adapter.
   - Settings: `OLLAMA_NUM_PARALLEL=1` (one generation at a time, numerics independent of load), `OLLAMA_MAX_LOADED_MODELS=2`, and `OLLAMA_KEEP_ALIVE=-1` for the generator so chat never pays the cold start.
   - Models are created from the pinned GGUFs in `deploy/llm/models.lock` (spec below), never from mutable library tags.
   - **`num_thread` = physical cores** (4 on the dev box; hyperthreads measured worse). The setup script writes it into the generated Modelfile from the host, and runs record it in `runs.environment`.
   - Fallback runtime: llama-server with the same GGUFs.
2. **Thinking off for every role, through the OpenAI endpoint.** Every request from `openai_compat` carries `"reasoning_effort": "none"`. Ollama 0.40.22 documents this on `/v1/chat/completions`: for boolean-thinking models `"none"` requests think=false. The value comes from the setting `llm_reasoning_effort` (default `"none"`, `None` for providers that reject the field) and is part of the cache key, included only when set, so earlier keys stay valid.
   - Unit test: the outgoing request body contains `reasoning_effort: "none"` (httpx `MockTransport`), and the cache key includes it.
   - Smoke test (marked `llm`, run against the local runtime): for each pinned model, `/api/show` lists the thinking capability, and a completion returns no `reasoning` content and a non-empty answer.
   - A thinking model would spend hundreds of tokens at about 5 tok/s before the first visible token, which breaks every timeout below.
3. **Determinism and caching.** `temperature=0`, the fixed seed `LLM_SEED = 42` (domain constant, in the cache key), and `response_format` JSON schema for the verifier and judges. Fixed thread count, model file and runtime. Reruns are usually identical on one host but not across hosts, and the response cache is what makes replays exact (ADR-009). The cache namespace is `f"{provider}:{llm_runtime_id}"` (setting, for example `ollama@0.40.22`), not the base URL. Variance mode (ADR-0040 §8) measures the rest.
4. **Pinned models (`deploy/llm/models.lock` spec):**
   ```toml
   [runtime]
   image = "ollama/ollama:0.40.22"   # add @sha256:<digest> at install
   num_parallel = 1
   max_loaded_models = 2
   reasoning_effort = "none"
   seed = 42
   num_ctx = 8192                    # num_thread: physical cores of the host, set by the setup script

   [[model]]  # generator (eval + chat); MEASURED
   name = "erag-qwen3.5-4b-q4km"; family = "qwen"; role = "generator"
   hf_repo = "unsloth/Qwen3.5-4B-GGUF"; revision = "e87f176479d0855a907a41277aca2f8ee7a09523"
   file = "Qwen3.5-4B-Q4_K_M.gguf"; bytes = 2740937888
   sha256 = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"

   [[model]]  # LLM verifier + judges; unmeasured
   name = "erag-gemma4-e4b-q4km"; family = "gemma"; role = "verifier,judge"
   hf_repo = "ggml-org/gemma-4-E4B-it-GGUF"; revision = "bfc15c382204943c3a8fff0c750b94ae2364d7a3"
   file = "gemma-4-E4B-it-Q4_K_M.gguf"; bytes = 4977171584
   sha256 = "85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87"

   [[model]]  # fallback, larger (eval-only generator or judge); unmeasured
   name = "erag-qwen3.5-9b-q4km"; family = "qwen"; role = "fallback"
   hf_repo = "unsloth/Qwen3.5-9B-GGUF"; revision = "3885219b6810b007914f3a7950a8d1b469d598a5"
   file = "Qwen3.5-9B-Q4_K_M.gguf"; bytes = 5680522464
   sha256 = "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8"

   [[model]]  # fallback, small (only if a host cannot run 4B); unmeasured
   name = "erag-qwen3.5-2b-q4km"; family = "qwen"; role = "fallback"
   hf_repo = "unsloth/Qwen3.5-2B-GGUF"; revision = "f6d5376be1edb4d416d56da11e5397a961aca8ae"
   file = "Qwen3.5-2B-Q4_K_M.gguf"; bytes = 1280835840
   sha256 = "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"

   [[hf_model]]  # multilingual NLI verifier (sentence-transformers, CPU fp32, not Ollama)
   id = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7"
   revision = "b5113eb38ab63efdd7f280f8c144ea8b13f978ce"
   ```
   The setup script verifies `bytes` and `sha256` before `ollama create`. Gemma E4B is unmeasured. Scaling by our measured/estimated ratio suggests decode of about 3-5 tok/s; the bake-off measures it.
5. **Families (EVAL-7).** `MODEL_FAMILIES` comes from the lock file. A judge refuses a run whose generator is in its family. Default: Qwen generates; Gemma verifies and judges, so no model grades its own answers.
6. **Language routing for verification (cross-language aware).** The pure `core` function `text_language(text) -> "en" | "bn" | "other"` decides by script (Bengali-block letters at least 30% of the letters means `bn`).
   - An answer goes to the English NLI verifier (ADR-0038) only when the answer **and every context chunk** are `en`.
   - Any `bn` in the answer or the context, including cross-language EN-over-BN, goes to the `verify.multilingual` sub-block (ADR-0040 §2). There is no implicit default (ADR-0040 §2); the eval configs we run set **`kind: "llm"`** (Gemma E4B) until EVAL-9 on about 50 hand-labelled Bangla and cross-language claims shows `mnli` is at least as good.
   - `other` gets `error: "unsupported_language"`.
   - The trace records the answer language, the context languages and the verifier that ran.
7. **Bake-off before freezing (S).** 20 EN, 20 BN and 10 cross-language questions through Qwen3.5-4B, Gemma E4B and Qwen3.5-9B. Score with the other family's judge plus a hand check. Measure Gemma E4B speed at `num_thread = 4`. The pins in §4 are provisional: results go into an "Implementation status" section here, and a changed pin supersedes this ADR (an accepted ADR's decision is not edited).
8. **Timeouts, derived from the measurements.**
   - Worst-case first token is cold prefill at 38 tok/s of a 4k-token prompt (Bangla tokenizes denser than English), about 105 s. With a 1.5x margin, `llm_first_token_timeout_s = 180` for the local runtime.
   - Total: 105 s plus `max_output_tokens` 600 at 5 tok/s (120 s) is about 225 s, so `llm_total_timeout_s = 300`.
   - Chat is quality-first (user decision): 4B with `budget_tokens` 2000. A warm first token takes about 30 s, and a 150-token answer about 55-60 s in total. `budget_tokens` 1000 is the documented lever (about 15 s to first token) if this proves too slow.
   - Chat verification stays within `verifier_timeout_s` 10 s: English NLI, and for Bangla in chat `mnli` (an LLM verification call takes about 1 min). Eval uses `eval_verify_timeout_s` 120 s and may use `llm`.
9. **Fallback if Bangla quality is poor.**
   - (a) Swap families: Gemma E4B generates; Qwen3.5-9B verifies and judges.
   - (b) Qwen3.5-9B as the eval-only generator, accepting about 2x wall time.
   - (c) A Bangla-tuned open model, only with a licence that permits it.
   - If judge kappa is below 0.6 with E4B, judges move to a larger model from the other family.

## Deployment capacity

**Per-request cost, measured on the 4-core dev box** (other components from ADR-0038 estimates):

| Step | Cost |
|---|---|
| e5 query embedding | about 50 ms |
| Retrieval | tens of ms |
| Rerank (if enabled) | 1-2.5 s |
| Prefill, 2.5k tokens | about 28 s warm |
| Decode, 150 tokens | about 25 s |
| English NLI verify | 1-3 s, competing for the same 4 cores |
| **Total** | **about 55-60 s, almost all of it the LLM** |

**Concurrency.** About 1 generation at a time; a second one only splits the same cores. Implied ceiling: **about 60 answers/hour** for short answers, about 45 for 200-token answers.
- Set `max_concurrent_generations = 2` (one running, one queued; the queued user waits up to about 1 min more) and return 503 `busy` beyond that.
- Set the global message rate limit to about 2/min. The current 60/min would only build an unbounded queue.
- Identical repeated prompts are near-instant (prefix cache plus response cache).

**Prod RAM budget:**

| Component | RAM |
|---|---|
| Qwen3.5-4B Q4_K_M weights | 2.7 GB |
| KV cache at 8k context, plus runtime | about 1-1.5 GB |
| API process (Python, torch, e5-small, reranker MiniLM, NLI xsmall) | about 1.5-2 GB |
| mDeBERTa (Bangla chat verification) | +1.1 GB |
| Postgres (small `shared_buffers`) | about 0.5-1 GB |
| OS | about 0.5 GB |
| **Total** | **about 7-9 GB** |

**Minimum 8 GB (tight), comfortable at 12-16 GB, at least 4 physical or dedicated cores.** Disk: about 4 GB of models in prod (generator plus NLI models). Gemma is eval-only and stays on the dev box.

**Hosting options** (all must be measured on the target before launch; first requests there replay nothing from our cache):
- **Free ARM cloud tier** (for example an always-free Ampere-class instance; historically about 4 cores / 24 GB). It may meet the RAM and core needs at no cost.
  - Free-tier terms, capacity availability and idle-reclaim rules change, so **verify the current terms** before relying on it.
  - It needs multi-arch images (arm64 torch and Ollama builds exist).
  - Per-core speed must be re-measured.
- **Cheap dedicated-CPU VM** (4-8 dedicated vCPU, 16 GB). Predictable latency, but it costs money every month, which conflicts with "free until commercial". Shared-vCPU plans are cheaper but give noisy latency.
- **Self-hosting on the user's machine through a tunnel** (for example a free Cloudflare or Tailscale tunnel; verify the terms).
  - Zero cost, and these exact measurements apply.
  - Uptime is the laptop's uptime, it throttles under heat, and it competes with dev work.
  - Exposure is limited to the reverse proxy; ADR-0037 access keys and rate limits are mandatory.
- **A GPU later** (any card with 8 GB or more). First token under 1 s and decode of 50+ tok/s, which makes multi-user chat realistic. It costs money; it is the revisit trigger.

## Consequences (trade-offs accepted)

- Zero API cost. The price is time:
  - First 60-question answer run on the dev box: about 50-60 min of generation, plus verification and judges (Gemma, unmeasured) of roughly 1 h.
  - Replays take seconds.
  - The 200-call cap is about 3 h.
- Chat is single-user-at-a-time with about 30 s to first token. That is acceptable for a free demo; the UI must show honest progress ("reading your documents…").
- Model quality, especially for Bangla and cross-language questions, rests on n=1 checks until the bake-off and golden set B. The pins are provisional.
- Determinism across machines is not promised. Cached replay is.

## Revisit if

- The project becomes commercial (hosted models, a new ADR), or a GPU is available.
- Ollama stops honouring `seed`, `response_format` or `reasoning_effort` on the OpenAI endpoint (switch to llama-server with `--chat-template-kwargs '{"enable_thinking":false}'`).
- The bake-off or EVAL-8/9 contradict the provisional pins, or the prod host's first token exceeds about 45 s warm.
- A new small model family with measured Bangla results appears.
