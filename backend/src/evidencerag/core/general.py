"""Messages that are not about the documents (ADR-0065). Pure. Agent-written core (waiver)."""

from collections.abc import Sequence

from evidencerag.core.context import file_title
from evidencerag.core.language import is_banglish
from evidencerag.core.lexical.bm25 import QUESTION_WORDS
from evidencerag.core.lexical.tokenize import tokenize
from evidencerag.core.llm import Message
from evidencerag.domain.conversation import Turn

GENERAL = "general"  # finish_reason of an answer from the model's own knowledge
MAX_TITLES = 20
MAX_TOPIC_WORDS = 4

_ROUTE_PROMPT = (
    "A person is chatting with an assistant that can read their files. Decide what their message "
    "needs.\n"
    "FILES: it asks about something the files could contain, given their titles, or about a "
    "person, thing or event that seems to be in them. If you are not sure, choose FILES.\n"
    "GENERAL: it is general knowledge that has nothing to do with the titles, everyday talk, a "
    "writing or maths task, or a question about using the assistant itself: whether a file is "
    "needed, what can be uploaded, how it works.\n"
    "Reply with one word: FILES or GENERAL."
)
_BARE_HINT = (
    "\nThe message is only a name or topic, not a sentence. Choose GENERAL if it is a well-known "
    "person, place, event or subject that has nothing to do with the titles. Choose FILES if it "
    "could be a rule, a payment, a right or a detail in one of the files."
)
_GENERAL_PROMPT = (
    "You are EvidenceRAG, a helpful assistant. People add files (PDF, Markdown or text) and you "
    "answer questions about them with sources; you also answer general questions, for which no "
    "file is needed. This message is not about their files, so answer it from your own knowledge. "
    "Never say that you need a file for it. Reply in at most four short sentences, or do the "
    "writing task you are given, in the language of the message. Only state facts you are certain "
    "of. If you are not certain, or it is about today's news, prices or weather, say so. For a "
    "living person, an office holder or a record, say that your knowledge is a few years old and "
    "may be out of date."
)


def build_route_prompt(
    message: str, filenames: Sequence[str], *, bare: bool = False
) -> tuple[Message, ...]:
    """Ask whether ``message`` is about the files, knowing only their titles. ``bare``: it is only
    a name or topic, for which "if you are not sure, choose FILES" decides too much (ADR-0068)."""
    titles = "; ".join(file_title(name) for name in filenames[:MAX_TITLES])
    return (
        Message(role="system", content=_ROUTE_PROMPT + (_BARE_HINT if bare else "")),
        Message(role="user", content=f"File titles: {titles}\nMessage: {message}"),
    )


def is_general(output: str) -> bool:
    """The router's verdict: its first line. Anything but a plain GENERAL means the files are
    searched."""
    return output.strip().split("\n", 1)[0].strip().strip("\"'*.").upper() == "GENERAL"


def is_bare_topic(text: str) -> bool:
    """Probably only a name or topic ("sheikh hasina", "photosynthesis"). A guess from a word
    list, so it may only change how the router is asked, never what is done."""
    if text.rstrip().endswith("?") or is_banglish(text):
        return False
    words = tokenize(text)
    return (
        0 < len(words) <= MAX_TOPIC_WORDS
        and words == tokenize(text, stopwords="english")
        and not any(w in QUESTION_WORDS or any(c.isdigit() for c in w) for w in words)
    )


def build_general_prompt(message: str, history: Sequence[Turn]) -> tuple[Message, ...]:
    script = (
        " The message is Bangla typed in Latin letters: reply in Bangla, in Bangla script."
        if is_banglish(message)
        else ""
    )
    return (
        Message(role="system", content=_GENERAL_PROMPT + script),
        *(Message(role=t.role, content=t.text) for t in history),
        Message(role="user", content=message),
    )
