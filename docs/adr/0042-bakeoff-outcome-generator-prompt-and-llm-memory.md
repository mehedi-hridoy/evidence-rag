# ADR-0042: Bake-off Outcome: Generator, Abstain Prompt, LLM Memory and Regenerate Seed

- **Status:** Accepted (2026-12-19)
- **Date:** 2026-12-19
- **Supersedes in part:** ADR-0041 §1 (`OLLAMA_MAX_LOADED_MODELS`), §3 (one fixed seed for every request), §4 (Gemma E4B pin, `max_loaded_models`)

## Context

ADR-0041 §7 made the model pins provisional until a bake-off. The bake-off (#137) ran on 2026-12-19. Results and raw-row recomputation are in `docs/experiments/2026-12-19-local-model-bakeoff.md`, and the harness is in `backend/scripts/bakeoff/`.

- **Set:** 40 items (20 EN, 20 BN). 4 of them are cross-language, 8 are unanswerable, and 6 use dialect, colloquial or code-mixed language.
- **Settings:** Ollama 0.40.22, `num_thread=4`, `num_ctx=8192`, temperature 0, seed 42, thinking off.
- **Box:** the dev box, in a Docker VM with **5.6 GB** of RAM.
- **Deviation from ADR-0041 §7:** the set has 4 cross-language items instead of 10, and the 4B answers were checked by hand instead of by an other-family judge. The judge path does not exist yet (ADR-0040 §9).

The prompts were short: a median of 363 and a maximum of 576 evaluated prompt tokens, and answers of 26 tokens median. The speed numbers below therefore do not replace ADR-0041's 2.5k-token chat estimates (about 30 s to first token warm).

With the single-phrase prompt (decision 3):

| | Qwen3.5 2B | Qwen3.5 4B | Gemma 4 E4B |
|---|---|---|---|
| abstention recall / precision (n=8 unanswerable) | 7/8 / 7/8 | 8/8 / 8/8 | 8/8 / 8/10 |
| language match (40) | 100% | 100% | 95% |
| correct, hand-graded (32 answerable) | ungraded | 30/32 | ungraded |
| total s, median (short prompts) | 5.2 | 11.7 | 7.9 |

Three more findings shape the decisions:

- **Qwen3.5 9B:** Q4_K_M plus an 8k context does not fit in 5.6 GB. It decodes at about 2.5 tok/s and takes about 28 s per short answer.
- **Prompt-cache OOM:** llama-server's prompt cache defaults to **8192 MiB**. Each cached 4B prompt is 25-30 MiB because the hybrid architecture stores checkpoints. After about 20 requests the process was OOM-killed and Ollama returned 500.
- **Prompt wording:** with the old prompt, which names both phrases, 4B abstention recall was 5/8. Every miss was an abstention with an added explanation sentence, and two of them used the Bangla phrase for an English question.

## Options considered

**Generator**
- **Qwen3.5 4B (the current pin).** It is the only candidate with no failure on abstention, language or citation, and 30/32 answers were hand-graded correct. Its cost is about 2x the 2B's latency.
- **Qwen3.5 2B.** It is about 2x faster. It answered unanswerable en-15 with an invented, cited fact (and made the same error on en-15 and en-17 with the old prompt). It also falsely abstained on the Sylheti item bn-12. A grounded-answer product cannot ship fabrication on unanswerable questions.
- **Gemma 4 E4B.** It answered both English-over-Bangla-context questions in Bangla, and it falsely abstained on en-11 and on the cross-language item bn-19. That is 3 of 4 cross-language items wrong, and cross-language support is a user requirement (ADR-0040).
- **Qwen3.5 9B.** It does not fit the 5.6 GB VM, and at about 28 s per short answer it is outside the chat budget on this CPU.

**Abstain instruction**
- **Name both phrases with a language rule (current).** This gave 5/8 recall on the 4B, with phrase mixing and added explanations.
- **Name only the phrase for the question's language, with a "whole reply" constraint.** This gave 8/8 recall and 8/8 precision on the 4B, with no loss in language match, citations or correctness.
- **Post-process the output** by stripping explanations around a detected phrase. Rejected: it hides model behaviour that ANS-2 and EVAL-10 must measure.

**Prompt-cache memory**
- **Leave the default.** It OOMs within one eval session.
- **Cap the cache with `LLAMA_ARG_CACHE_RAM`.** This keeps prefix reuse at a bounded cost.
- **Disable the cache.** That loses prefix reuse, the main win for repeated chat prompts (ADR-0041).

## Decision

1. **Generator stays Qwen3.5-4B Q4_K_M.** The pin is unchanged: `unsloth/Qwen3.5-4B-GGUF@e87f176479d0855a907a41277aca2f8ee7a09523`, `Qwen3.5-4B-Q4_K_M.gguf`, sha256 `00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4`. The 2B, Gemma E4B and the 9B are rejected as generators for the reasons above. The 2B and the 9B stay in `models.lock` only as ADR-0041 §9 fallbacks.
2. **Gemma E4B pin corrected; role unchanged.** The repo `ggml-org/gemma-4-E4B-it-GGUF` named in ADR-0041 §4 returns 404. The pin is `unsloth/gemma-4-E4B-it-GGUF@bfc15c382204943c3a8fff0c750b94ae2364d7a3`, file `gemma-4-E4B-it-Q4_K_M.gguf`, 4977171584 bytes, sha256 `85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87`. `deploy/llm/models.lock` already carries this (#149). Gemma remains a candidate for the LLM verifier and judges only. **Follow-up:** before Gemma is chosen as `verify.multilingual` or a judge, measure its JSON validity and speed on the #153 verifier prompt (ADR-0040 §5).
3. **Single abstain phrase in the chat system prompt.** The system prompt names exactly one phrase: `ABSTAIN_PHRASES["bn"]` when `text_language(question) == "bn"`, and `ABSTAIN_PHRASES["en"]` otherwise (that includes `other`). The wording is: `If the context does not contain the answer, your whole reply must be exactly: "<phrase>" Do not explain, apologise or add any other sentence.`
   - The selection is a pure `core` function, so chat and eval share it through `render_prompt` in the shared engine (ADR-0040 §3).
   - The engine's no-context shortcut, which abstains without an LLM call, uses the same selection.
   - `is_abstention` is unchanged: it accepts either phrase. A wrong-language phrase is counted by language match, not hidden.
4. **Runtime memory.**
   - Every Ollama container (dev and prod compose) sets `LLAMA_ARG_CACHE_RAM=512`, which caps the llama-server prompt cache at 512 MiB.
   - `OLLAMA_MAX_LOADED_MODELS=1`, and `models.lock` `max_loaded_models = 1`. Set it to 2 only on a host whose LLM container has room for a second resident model.
   - **Budget:** the 4B resident with the cap, at `num_ctx` 8192, measured about **4.5 GB** for the container. Gemma E4B as a second resident model needs roughly its 5.0 GB file plus KV cache, so about **10-11 GB** for the container with both loaded. That figure is an estimate, not a measurement. ADR-0041's prod minimum of 8 GB still holds for the 4B alone.
5. **Regenerate seed.** Generation attempt *k* of a message uses `seed = LLM_SEED + k` (`domain/answer.py` `attempt_seed`). *k* is the number of earlier `generations` rows for that message, counted under the conversation row lock, so the first answer is 42. Failed and cancelled attempts also count, so they consume a seed. The seed is recorded as `stages.generate.seed`, and it is omitted when unset so older trace hashes stay valid. The seed is in the response-cache key, so each attempt replays exactly. Eval runs are single-attempt and keep `LLM_SEED` (ADR-0041 §3). This matches what #149 implemented.

## Consequences (trade-offs accepted)

- Chat stays on the slower model. On this CPU an answer is about 12 s for short prompts and about 30-60 s for 2.5k-token prompts (ADR-0041). Quality and grounding were chosen over latency.
- The prompt change alters the rendered messages. The LLM cache key and the per-item `generate.prompt_hash` change with it, so old cached answers are not replayed under the new prompt, which is correct. `config_hash` does not change, because prompts are code. Runs are told apart by `git_commit` and `prompt_hash` (ADR-0040 §4).
- The evidence is small. There were only n=8 unanswerable items, and the single-phrase prompt was designed after seeing Result 1 and scored on the same 40 items. The 100% recall shows direction, not a calibrated rate. EVAL-10 on golden set B is the real measurement. The dialect items still need a native speaker's review before Phase 9.
- With one resident model, an answer-level eval with an `llm` verifier swaps the generator and Gemma on every item, and each swap pays a load and a cold prefill. Either raise the dev VM's memory and set `max_loaded_models = 2`, or order the work by stage (generate all items, then verify). Measure this before the first eval with an `llm` verifier.
- The 512 MiB cap evicts older prefixes sooner. Repeated chat prompts beyond the cap pay prefill again.

## Revisit if

- Golden set B (EVAL-10, Phase 9) shows 4B abstention recall well below the bake-off's, or a language-match failure rate above about 5%.
- Gemma's JSON validity on the verifier prompt is poor. In that case choose another other-family verifier or judge (ADR-0041 §9).
- A host with a GPU, or with enough RAM for two resident models, becomes the target.
- Ollama changes llama-server's cache flags, or `LLAMA_ARG_CACHE_RAM` stops being honoured (check for `limits: 512.000 MiB` in the log).
