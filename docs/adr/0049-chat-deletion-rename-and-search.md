# ADR-0049: Chats Are Soft-Deleted; Search Is a Plain Substring Scan

- **Status:** Accepted (tech-lead, 2026-12-23, under the user's standing delegation)
- **Date:** 2026-12-23

## Context

Issue #219 adds rename, delete and search to chats (CHAT-7 has only create, list and get). Constraints:

- `conversations`, `messages`, `generations` and `citations` are linked with `ON DELETE RESTRICT` (ADR-0030, ADR-0029).
- Traces are immutable and cannot be deleted (ADR-0028). A chat trace holds the question text. Golden drafts reference traces, and promoting a trace reads the answer text from `generations`.
- A generation may be running when its chat is deleted (ADR-0031). Its terminal transaction locks the generation, then the message, then the conversation.
- Search must work for Bangla, where suffixes attach to the word (নদী, নদীর) and where the same letter can be stored as different code points (য় is U+09DF or U+09AF U+09BC).

## Options considered

**Delete**

- **Hard delete** (citations, active-generation link, generations, messages, conversation): frees the rows. But the question text stays in the immutable trace, so it is still not erasure. A trace promoted later would have no answer. It takes locks in the opposite order to the terminal transaction, so it can deadlock with a finishing answer.
- **Soft delete** (`conversations.deleted_at`): one row update, no lock-order problem, traces and answers intact. Every conversation read must filter on it, and storage is not freed. ADR-0029 rejected soft delete for documents because of uniqueness rules and many query sites; chats have no uniqueness rule and few read paths.

**Search**

- **Postgres full-text search:** there is no Bangla configuration, and `simple` matches whole words only, so নদী would miss নদীর.
- **`pg_trgm` with a GIN index:** fast substring search, but a new extension and an expression index for 22 chats and 48 messages (2026-12-23).
- **Sequential scan with `LIKE` on normalised text:** no new objects. Cost grows linearly.

## Decision

1. **Soft delete.** Migration `0012` adds `conversations.deleted_at TIMESTAMPTZ` (NULL = present). There is no undelete and no purge in v1.
2. **A deleted chat is "not found" everywhere in the chat API:** get, list, search, messages, send, regenerate, rename, generation list, and a second delete all give 404 `conversation_not_found` (or `message_not_found` for routes addressed by message). An `Idempotency-Key` replay to a deleted chat is also 404, never a replay.
3. **Running answer.** Delete commits `deleted_at` first, then asks the registry to cancel the live generation and returns without waiting. The task ends through its normal path and still stores its trace and LLM call. An already open event stream receives its terminal event; a new subscription after the task ended gets 404 `generation_not_found`. If a send commits just before the delete and its task is not yet registered, that one answer runs to the end, unseen.
4. **Traces, runs and golden drafts are untouched.** `GET /traces/{id}` keeps working with `links.chat = null` once the chat is deleted. Promotion still works and still copies the answer.
5. **Rename** sets `title` only. It does not change `last_activity_at`, so the list does not reorder. Later sends never overwrite a title (existing `COALESCE`).
6. **Search is `GET /conversations?q=`** with the same response, order (last activity) and cursor as the list. The query is split on whitespace; a chat matches when **all** terms occur in its title, or all occur in one message (user text, or the shown answer). Terms are literal substrings: `%`, `_` and `\` are escaped.
7. **Normalisation, same on both sides:** NFC, lower case, ZWJ and ZWNJ removed. No stemming: substring matching already finds inflected Bangla forms from the stem. The reverse (searching নদীর to find নদী) is not supported.
8. **No index and no extension now.** Measured on this database: 0.6 ms for the present data, and about 1.7 s for 20,000 synthetic texts of about 1,000 characters.

## Consequences (trade-offs accepted)

- Delete hides a chat; it does not erase its text. The UI must say "removed from your chats" and must not claim erasure.
- Deleted chats still pin their collection (it cannot be deleted anyway once built, ADR-0029).
- Every new query on conversations must filter `deleted_at IS NULL`. The tests list each route.
- There are no user accounts (ADR-0037): anyone with an access key sees, renames and deletes every chat.
- Search returns chats, not snippets, so a match inside a message is not highlighted.

## Revisit if

- Chat text must really be erased (privacy). That needs a purge that also covers traces, so it would supersede part of ADR-0028.
- Search takes over 500 ms or messages pass about 5,000. Then add `pg_trgm` with a GIN index on the same normalised expression.
- More than one person uses the deployment.
