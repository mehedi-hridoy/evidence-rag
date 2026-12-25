"""History window and prompt rendering (ADR-0032 §4-5, ADR-0047). Pure."""

from collections.abc import Callable, Sequence

from evidencerag.core.language import is_banglish, text_language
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
    bangla = text_language(question) == "bn" or is_banglish(question)
    return ABSTAIN_PHRASES["bn" if bangla else "en"]


def system_prompt(question: str) -> str:
    """System prompt naming only the abstain phrase for the question's language (#137)."""
    phrase = abstain_phrase(question)
    # A small model asked in Latin-letter Bangla otherwise copies the style and loses its thread.
    script = (
        "The question is Bangla typed in Latin letters: answer in Bangla, in Bangla script. "
        if is_banglish(question)
        else ""
    )
    return (
        f"{_PROMPT_HEAD}{script}"
        "If the context does not contain the answer, your whole reply must be exactly: "
        f'"{phrase}" Do not explain, apologise or add any other sentence.'
    )


def overview_prompt(*, sample: bool = False, chapter: str | None = None) -> str:
    """System prompt for an overview of a whole document or one chapter (ADR-0060, ADR-0061).

    ``sample``: the blocks are only part of it. A small model otherwise joins far-apart passages
    into a story that is not in the book."""
    of = "one or more documents" if chapter is None else f'"{chapter}", a chapter of a book'
    what = "document" if chapter is None else "chapter"
    care = (
        "The blocks are a small sample, with most of the text between them left out. Write each "
        "point from one block only. Never connect events from different blocks, and never state "
        "that something happened to a person unless a block says so plainly. "
        if sample
        else ""
    )
    return (
        f"{_PROMPT_HEAD}"
        f"The blocks are passages of {of}, in reading order. {care}Give an overview of "
        f"them: first one sentence that says what the {what} is about, then "
        "three to six short bullet points with its most important facts, one sentence each. "
        f"The overview describes the {what}, so it can always be written from the blocks. "
        "End the first sentence and every bullet point with the label of its block, like [c2]."
    )


# Qwen3.5-4B tokens per character (#189, docs/experiments/2026-12-23-generator-tokens-per-char.md):
# en 0.2457 (FastAPI docs) / 0.2266 (corpus B), bn 0.4904 over whole Bangla text. Only 83% of that
# text is Bengali-block characters, so with the rest at 0.25 the Bengali rate that fits the corpus
# is 0.540; 0.51 keeps every test sample within 15% and is 5% low on the corpus (ADR-0047). Stored
# as tokens per 1000 chars so the arithmetic is integer: 250 reproduces ``ceil(len / 4)`` exactly.
OTHER_MILLI_TOKENS_PER_CHAR = 250
BENGALI_MILLI_TOKENS_PER_CHAR = 510
# Output room kept free inside num_ctx for the generated answer.
GENERATION_RESERVE_TOKENS = 1024


def _is_bengali(ch: str) -> bool:
    return "\u0980" <= ch <= "\u09ff"


def approx_tokens(text: str) -> int:
    """Script-aware generator-token estimate: Bengali block at 0.51/char, the rest at 0.25/char.

    Rounded up. Deterministic and free; for text without Bengali it equals ``ceil(len / 4)``.
    """
    bn = sum(1 for ch in text if _is_bengali(ch))
    milli = bn * BENGALI_MILLI_TOKENS_PER_CHAR + (len(text) - bn) * OTHER_MILLI_TOKENS_PER_CHAR
    return -(-milli // 1000)


def prompt_tokens(messages: Sequence[Message]) -> int:
    """Estimated tokens of a whole rendered prompt."""
    return sum(approx_tokens(m.content) for m in messages)


def file_title(filename: str) -> str:
    """A file's name without its extension, cut to about 60 characters at a word."""
    title = " ".join(filename.rsplit(".", 1)[0].replace("_", " ").split()).replace('"', "'")
    return title if len(title) <= 60 else title[:60].rsplit(" ", 1)[0]


class ContextOverflow(Exception):
    """The evidence, system prompt and question alone exceed the context window."""


def fit_history(
    history: Sequence[Turn],
    chunks: Sequence[ContextChunk],
    question: str,
    *,
    num_ctx: int,
    reserve: int = GENERATION_RESERVE_TOKENS,
    overview: bool = False,
    sample: bool = False,
    chapter: str | None = None,
    name_files: bool = False,
    translation: str | None = None,
) -> list[Turn]:
    """Drop the oldest history turns until the whole prompt fits ``num_ctx - reserve``.

    The evidence is never trimmed: if it does not fit with no history, raises ``ContextOverflow``.
    """
    limit = num_ctx - reserve
    kept = list(history)
    while True:
        messages = render_prompt(
            kept,
            chunks,
            question,
            overview=overview,
            sample=sample,
            chapter=chapter,
            name_files=name_files,
            translation=translation,
        )
        if prompt_tokens(messages) <= limit:
            return kept
        if not kept:
            raise ContextOverflow(f"evidence and question exceed the context window ({limit})")
        kept.pop(0)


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
    history: Sequence[Turn],
    chunks: Sequence[ContextChunk],
    question: str,
    *,
    overview: bool = False,
    sample: bool = False,
    chapter: str | None = None,
    name_files: bool = False,
    translation: str | None = None,
) -> tuple[Message, ...]:
    """System prompt, history turns, then one user message holding the blocks and the question.

    Each block starts a line with its label: ``[c1] text``. ``name_files``: each also says
    which file it is from: ``[c1] (from "Gray Hat Python") text``. ``translation``: the question in
    the language of the blocks, shown next to the original.
    """
    blocks = "\n\n".join(
        f"[{c.marker}] " + (f'(from "{file_title(c.filename)}") ' if name_files else "") + c.text
        for c in chunks
    )
    asked = question if translation is None else f"{question}\n(It means: {translation})"
    final = f"Context:\n\n{blocks}\n\nQuestion: {asked}"
    system = (
        overview_prompt(sample=sample, chapter=chapter) if overview else system_prompt(question)
    )
    messages = [Message(role="system", content=system)]
    messages.extend(Message(role=t.role, content=t.text) for t in history)
    messages.append(Message(role="user", content=final))
    return tuple(messages)
