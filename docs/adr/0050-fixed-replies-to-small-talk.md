# ADR-0050: Fixed Replies to Small Talk in Chat

- **Status:** Accepted (tech-lead, 2026-12-23, under the user's standing delegation)
- **Date:** 2026-12-23

## Context

"hi" took 62 s with the local model (#220): a 2,879-token prompt of passages it did not need, and a Bangla reply to an English greeting because the passages were Bangla. In the same Bangla chat, the claim verifier flagged a greeting as "not supported by the sources", and "can you tell me your name" got "I could not find this in your documents." Greetings, thanks and "who are you" need no documents and no model. The answer engine is shared with evaluation runs (ADR-0032), whose `det_hash` values and abstention metrics (ADR-0040) must not change.

## Options considered

- **Classify with the LLM:** covers any wording, but adds a slow model call to every message.
- **Similarity threshold on retrieval or embeddings:** no phrase list, but it needs tuning, still runs the embedder, and can swallow real questions.
- **Whole-message match against a fixed phrase list:** instant, deterministic and explainable. It misses unlisted wordings, which then get today's slow answer.

And where the check sits: in the **engine** (one place, but evaluation would see it), or in the **chat service** (evaluation cannot reach it).

## Decision

1. **Whole-message phrase match,** in a pure module `core/small_talk.py`. The message is normalised: NFC, casefold, apostrophes and ZWJ/ZWNJ removed, punctuation and emoji turned into spaces, whitespace collapsed. A stretched spelling counts as the listed word ("hii", "helllo"): same letters in the same order, none fewer. It matches only if it consists entirely of listed phrases, optionally followed by listed extra words ("there", "please", "ভাই"). Identity phrases include lead-ins such as "can you tell me your name". Anything else, such as "hi, which river flows through Sylhet?", goes to the engine unchanged. Normalised text over 80 characters never matches, and neither does a message with marks of code or a command line (`help()`, `--help`, `help` in backticks, underscores). The list covers common spellings ("who r u", "thank u", "ok thanks") and, in Bangla and romanised Bangla, "how are you" with or without the pronoun.
2. **Three kinds:** greeting, thanks, identity ("who are you", "what is your name", "what can you do"). If several occur, identity wins, then thanks, then greeting.
3. **Languages:** English, Bangla, and common romanised Bangla ("kemon acho", "dhonnobad", "tumi ke"). The language comes from the message alone, never from earlier turns or documents: Bangla if any matched phrase or extra word is Bangla in either script, else English. Romanised Bangla gets a reply in Bangla script. "salam" and "assalamu alaikum" count as Bangla.
4. **Reply texts** (fixed; none may equal an abstain phrase):

   | Kind | English | Bangla |
   |---|---|---|
   | greeting | Hello! I answer questions from your documents and show the source of each answer. What would you like to know? | হ্যালো! আমি আপনার নথি থেকে প্রশ্নের উত্তর দিই এবং প্রতিটি উত্তরের উৎস দেখাই। আপনি কী জানতে চান? |
   | thanks | You're welcome! I answer questions from your documents and show the sources. What else would you like to know? | আপনাকেও ধন্যবাদ! আমি আপনার নথি থেকে উৎসসহ প্রশ্নের উত্তর দিই। আর কী জানতে চান? |
   | identity | I am EvidenceRAG. I answer questions from your documents, show the source of each answer, and tell you when the documents do not contain it. What would you like to know? | আমি EvidenceRAG। আমি আপনার নথি থেকে প্রশ্নের উত্তর দিই, প্রতিটি উত্তরের উৎস দেখাই, আর নথিতে উত্তর না থাকলে তা জানিয়ে দিই। আপনি কী জানতে চান? |

5. **The check sits in the chat task body** (`services/conversations.run_generation`), before history, rewrite and retrieval. The engine and the evaluation executor do not import the module.
6. **Stored like any other turn:** user message, assistant message, completed generation, and a chat trace. The generation and the trace's `generate` stage have `finish_reason = "small_talk"`; the stage has `model = "none"` and no seed. There are no rewrite, retrieval, context or verify stages, no citations and no `llm_calls` row. The claim verifier never runs on it, so it cannot get an unsupported-statement warning. The absent stages plus `small_talk` show why nothing was retrieved. The trace schema version is unchanged.
7. **Events:** `generation.started`, one `message.delta`, `message.completed`, `verification.completed`. There is no `retrieval.completed`, because none ran.
8. **Later turns do not see small talk.** History leaves out both messages of a `small_talk` turn, so a first real question after "hi" is a first turn (no rewrite call), and "thanks" does not use up a history slot.
9. **Title:** small talk does not title a chat. The first real question does; until then the sidebar shows "New chat".
10. **UI:** a plain answer: no citations, no "Not found" label, no unsupported-statement warning, no Regenerate button. Copy and Trace stay. The regenerate API still works and returns the same text.

## Consequences (trade-offs accepted)

- Reply time is two short transactions instead of about a minute.
- The phrase list is maintained by hand. A miss is slow, not wrong.
- A one-word message that is also a name ("সালাম", a Language Movement martyr) is treated as a greeting. "Who was Salam?" is not.
- The chat still needs an indexed collection, because a generation pins a build (ADR-0030).
- Small-talk turns take a generation slot for a few milliseconds and count against the message rate limit.

## Revisit if

- Traces show frequent small talk that the list misses.
- A real question is ever caught by the list. Remove the phrase first, then reconsider the approach.
