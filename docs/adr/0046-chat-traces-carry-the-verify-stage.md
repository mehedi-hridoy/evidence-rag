# ADR-0046: Chat Traces Carry the `verify` Stage

- **Status:** Proposed
- **Date:** 2026-12-23
- **Supersedes:** ADR-0038 §7, in part (the sentence "the trace stays immutable" is kept; "chat traces carry no `verify` stage" is replaced)

## Context

ADR-0038 §7 said that for chat the `citations` table is the record and the chat trace has no `verify` stage, while evaluation traces carry `verify {...}`. ADR-0045 adds a multilingual verifier. Which verifier ran, and the language routing that chose it (`language`, `context_languages`), must be reproducible from the trace, and the chat path now verifies before it writes the trace anyway (`_terminal_transaction`).

## Decision

1. A chat trace carries a `verify` stage with `verifier`, `ms`, `claims`, `model`, `revision`, and the routing fields `language` and `context_languages`. `error` is present when the verifier returned a result carrying one (for example `parse_error` or `unsupported_language`).
2. The stage is built after verification and written once, in the same terminal transaction that inserts the trace. The trace is never updated, so ADR-0028 and ADR-0030 rule 2 hold.
3. The `citations` table stays the per-sentence record of verdicts. The stage holds no per-sentence verdicts for chat.
4. When the verifier fails or times out (`VerifierUnavailable`), there is no verify result, so the trace has no `verify` stage. The user-facing signal is the `verification.completed` event with `error: verifier_unavailable`, and the answer still completes. Silence in the trace means "verification did not produce a result".

## Consequences

- New chat traces hash differently from before, since the stage is part of the hash. Existing traces are not rewritten.
- The trace viewer and promote read `verify` if present and tolerate its absence (old traces, no verifier, failed verifier).
- Evaluation traces are unchanged.
