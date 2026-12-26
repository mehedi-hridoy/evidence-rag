# ADR-0066: A Backup Model for Chat

- Status: Accepted (2026-12-25)
- Date: 2026-12-25
- Relates to: ADR-0041 (model runtime), ADR-0053 (deployment settings)

## Context

The public demo will use the free tier of a hosted model (#250). Free tiers have limits per minute and per day, and when one is reached every question fails. The user chose Gemini first and Groq when Gemini is full.

## Options considered

- **Only retry.** Helps with a limit per minute, not per day.
- **A gateway service that switches providers.** One more account and one more company that sees the text.
- **Switch in the app.** Both services speak the format the app already uses. Chosen.

## Decision

1. `EVIDENCERAG_LLM_BACKUP_BASE_URL`, `_API_KEY` and `_MODEL` name a second provider. All three or none. `_REASONING_EFFORT` is separate, because the accepted values differ per model.
2. Chat asks the first provider once, without retries. If it is rate-limited, down, too slow, or refuses the key or the model (401, 403, 404), and has sent no text, the same request goes to the backup. An answer that has begun is never continued by another model. Any other rejected request (4xx) is not sent again.
3. After any of these failures the first provider rests for 60 s: a rate-limit error does not say which limit was reached, and a hanging provider would make every step of every question wait. Rewriting and routing give up after 10 to 15 s and cancel the call, so a call cancelled after 8 s without text counts as a failure too. That one step is lost; the next goes to the backup.
4. The trace and the usage record name the model that answered.
5. Evaluation never uses the backup: a run must be of one model.

## Consequences (trade-offs accepted)

- Text may go to two outside services instead of one. The note to visitors must name both.
- Answers of the two models differ in style and quality. Neither has been measured on the golden sets yet.
- A person who presses stop after 8 s without text also starts the rest. Harmless: the backup answers for a minute.
- Token limits are small: 4 (route), 120 (rewrite, translate), 600 (answer). If a provider counts thinking in them, a model that cannot turn thinking off may return no text. The client treats that as success, so the backup is not asked. Must be tested with real keys before the demo.
- When the daily limit is reached, one request a minute is still tried in vain.
- An answer that is stopped or fails is recorded under the first model, whichever was writing.
- Groq lists 8,000 tokens a minute for the models it documents limits for (https://console.groq.com/docs/rate-limits, read 2026-12-25), so the backup may carry only one or two long questions a minute. To be measured with a real key.
- The backup covers answers only. If the embedding service is full, search fails.
