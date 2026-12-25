# ADR-0059: One Lock Order for Chat Writes

- **Status:** Accepted (2026-12-25, under the user's standing delegation)
- **Date:** 2026-12-25
- **Relates to:** ADR-0030 (changes the order in rule 3), ADR-0031, ADR-0049 (its context describes the old order)

## Context

A send or regenerate locks the conversation row, then inserts a `streaming` generation. If the previous answer is just ending, the insert waits on `uq_generations_one_streaming` for that transaction. The transaction that ends an answer updated the generation first and the conversation last, so each waited for the other. Postgres aborted one: the sender got a 500, or the finished answer was stored as `failed / internal_error`.

## Options considered

- **Conversation first everywhere:** one statement moves in the terminal transaction.
- **Generation first everywhere:** a send has no generation row to lock before it inserts one, and the conversation lock is what makes `seq` allocation safe (ADR-0030 rule 1).
- **Retry on deadlock:** keeps the cycle, adds a retry loop to two paths, and each deadlock still costs the one-second detection wait.

## Decision

1. A transaction that locks both rows of one chat locks the **conversation first, then the generation**.
2. The terminal transaction bumps `conversations.last_activity_at` as its first statement. That update is the lock. The rest of ADR-0030 rule 3 is unchanged: trace, `llm_calls`, generation, citations.
3. The other writers already comply or lock one side only. Send and regenerate take `FOR UPDATE` on the conversation first. Delete and collection removal lock conversations and only read generations. The fallback after a failed terminal transaction and the startup sweep lock generations only and never ask for a conversation. Cancel only signals the task, which ends through the terminal transaction.

## Consequences (trade-offs accepted)

- A send that arrives while an answer is being stored now waits for that commit and is then accepted, where it could get 409 or deadlock.
- The conversation row stays locked for the whole terminal transaction. It holds database writes only; the model and the verifier run before it.
- If another path already ended the generation, the bump is rolled back with the rest.

## Revisit if

- A new writer must lock a generation before its conversation.
