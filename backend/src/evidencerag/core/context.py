"""History window and prompt rendering (ADR-0032 §4-5). Pure."""

from collections.abc import Callable, Sequence

from evidencerag.core.language import text_language
from evidencerag.core.llm import Message
from evidencerag.domain.answer import ABSTAIN_PHRASES
from evidencerag.domain.conversation import Turn
from evidencerag.domain.retrieval import ContextChunk

_PROMPT_HEAD = (
    "You answer questions using only the numbered context blocks provided by the user. "
    "After every sentence that relies on a block, cite it with its label in square brackets, "
    "for example [c1], placed after the sentence's final punctuation. "
    "Do not use knowledge from outside the context. "
    "Answer in the language of the question. "
)


def abstain_phrase(question: str) -> str:
    """Bangla phrase for a Bangla question, English for anything else (#137)."""
    return ABSTAIN_PHRASES["bn" if text_language(question) == "bn" else "en"]


def system_prompt(question: str) -> str:
    """System prompt naming only the abstain phrase for the question's language (#137)."""
    phrase = abstain_phrase(question)
    return (
        f"{_PROMPT_HEAD}"
        "If the context does not contain the answer, your whole reply must be exactly: "
        f'"{phrase}" Do not explain, apologise or add any other sentence.'
    )


def approx_tokens(text: str) -> int:
    """``ceil(len / 4)``; deterministic and free, used only to cap history."""
    return -(-len(text) // 4)


def window_history(
    turns: Sequence[Turn], *, max_turns: int, max_tokens: int, count: Callable[[str], int]
) -> tuple[list[Turn], int]:
    """Whole turns, newest first, until a limit would be exceeded.

    Returns ``(kept in chronological order, number of dropped turns)``. Stops at the first turn
    that does not fit; an older, smaller turn is never kept across the gap.
    """
    kept: list[Turn] = []
    used = 0
    for turn in reversed(turns):
        cost = count(turn.text)
        if len(kept) >= max_turns or used + cost > max_tokens:
            break
        kept.append(turn)
        used += cost
    kept.reverse()
    return kept, len(turns) - len(kept)


def render_prompt(
    history: Sequence[Turn], chunks: Sequence[ContextChunk], question: str
) -> tuple[Message, ...]:
    """System prompt, history turns, then one user message holding the blocks and the question.

    Each block starts a line with its label: ``[c1] text``.
    """
    blocks = "\n\n".join(f"[{c.marker}] {c.text}" for c in chunks)
    final = f"Context:\n\n{blocks}\n\nQuestion: {question}"
    messages = [Message(role="system", content=system_prompt(question))]
    messages.extend(Message(role=t.role, content=t.text) for t in history)
    messages.append(Message(role="user", content=final))
    return tuple(messages)
