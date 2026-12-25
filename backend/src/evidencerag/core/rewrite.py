"""Follow-up query rewrite (ADR-015): a pure prompt builder and a model-output parser."""

import re
from collections.abc import Sequence

from evidencerag.core.llm import Message
from evidencerag.domain.conversation import Turn

REWRITE_SYSTEM_PROMPT = (
    "Rewrite the user's follow-up question into one standalone search query that makes sense "
    "without the conversation. Resolve pronouns and omitted subjects using the conversation. "
    "Do not answer the question. Reply with the query only."
)
MAX_TURN_CHARS = 500  # each history turn is clipped in the rewrite prompt
MAX_REWRITE_CHARS = 500

_PREFIX = re.compile(
    r"^(?:(?:standalone\s+)?(?:search\s+)?(?:query|question)|rewritten(?:\s+query)?)\s*:\s*",
    re.IGNORECASE,
)
_QUOTES = "\"'`“”‘’"


def build_rewrite_prompt(history: Sequence[Turn], question: str) -> tuple[Message, ...]:
    """System prompt plus one user message: the recent turns, then the follow-up."""
    lines = [f"{t.role}: {t.text.strip()[:MAX_TURN_CHARS]}" for t in history]
    body = (
        "Conversation:\n"
        + "\n".join(lines)
        + f"\n\nFollow-up question: {question}\n\nStandalone query:"
    )
    return (
        Message(role="system", content=REWRITE_SYSTEM_PROMPT),
        Message(role="user", content=body),
    )


def parse_rewrite(
    output: str, original: str, *, max_chars: int = MAX_REWRITE_CHARS
) -> tuple[str, bool]:
    """``(query, fell_back)``. Strips quotes and a ``Query:`` prefix; an empty, multi-paragraph
    or longer-than-``max_chars`` result falls back to ``original``."""
    text = output.strip().strip(_QUOTES).strip()
    text = _PREFIX.sub("", text, count=1).strip().strip(_QUOTES).strip()
    if not text or len(text) > max_chars or "\n\n" in text:
        return original, True
    return " ".join(text.split()), False


def build_translation_prompt(question: str, target: str) -> tuple[Message, ...]:
    """Ask for the question in the language of the documents, to search with (ADR-0063)."""
    system = (
        f"Translate the user's question into {target}, as one search query. The question may be "
        "Bangla typed in Latin letters. Keep names as they are usually written in "
        f"{target}. Do not answer it. Reply with the {target} question only."
    )
    return (Message(role="system", content=system), Message(role="user", content=question))
