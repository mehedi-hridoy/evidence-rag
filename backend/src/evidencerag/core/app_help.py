"""Fixed replies to questions about using the app (ADR-0065). Pure. Agent-written core (waiver).

Only a whole message matches, so a question about a document's subject is never caught.
"""

import re

_FILE = r"(?:(?:a|an|any|the|my)\s+)?(?:documents?|files?|pdfs?)"
_LEAD = r"(?:(?:so|ok|okay|hey|hi|then|but|and)\s+)*"
_TAIL = r"(?:\s+(?:here|now|first|then|please|to (?:talk|chat|ask)(?:\s+(?:to|with) you)?))*"
_KINDS = r"(?:excel|word|docx?|xlsx?|csv|images?|photos?|pictures?|powerpoint|pptx?|scans?|scanned)"

_NEED_FILE = (
    "To ask about your own material, yes: add a PDF, Markdown or text file with the + button, and I"
    " answer from it and show the source."
)
_NOT_ALWAYS = (
    " Other questions in this chat get a general answer, which has no source and can be wrong."
)

_HELP: tuple[tuple[str, str], ...] = (
    (
        rf"(?:do|did|will) (?:i|we) (?:really )?(?:need|have) (?:to (?:add|upload|give|attach) )?"
        rf"{_FILE}"
        r"|is (?:a |any )?(?:document|file|pdf) (?:needed|required|necessary)",
        _NEED_FILE,
    ),
    (
        rf"can (?:i|you|we) (?:upload|add|attach) (?:a |an |any |my )?{_KINDS}"
        r"(?: (?:files?|documents?|sheets?|pages?))?"
        r"|(?:what|which) (?:kinds? of |types? of |sort of )?(?:documents?|files?)(?: types?)?"
        r" (?:can|could|do|should) (?:i|you|we) (?:upload|add|attach|give|read|support|accept)",
        "You can add PDF, Markdown (.md) and text (.txt) files, up to 50 MB each. I cannot read"
        " Word, Excel or PowerPoint files, photos or scanned pages. Save a Word or Excel file as"
        " PDF first.",
    ),
    (
        r"why (?:are you|is it|is this|r u|are u) (?:so |this |that )?(?:slow|taking so long)"
        r"|why (?:does it|do you) take (?:so|this) long",
        "Before I answer from your files I read the passages that fit your question, which is the"
        " slow part. Asking about one thing at a time helps.",
    ),
)
_PATTERNS = tuple(
    (re.compile(rf"{_LEAD}(?:{pattern}){_TAIL}", re.IGNORECASE), reply) for pattern, reply in _HELP
)


def match_app_help(text: str, *, general: bool) -> str | None:
    """The fixed reply when the whole message asks how to use the app, else None. ``general``: this
    app also gives general answers."""
    message = " ".join(text.strip().rstrip("?!. ").replace(",", " ").split())
    reply = next((reply for pattern, reply in _PATTERNS if pattern.fullmatch(message)), None)
    return reply + _NOT_ALWAYS if general and reply == _NEED_FILE else reply
