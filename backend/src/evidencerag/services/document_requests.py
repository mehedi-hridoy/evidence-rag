"""Messages about the documents themselves (ADR-0060, ADR-0061): list them, list the chapters,
tell about a chapter or a whole document. Everything else is a question and is searched."""

from collections.abc import Sequence

from evidencerag.adapters.storage import documents as documents_repo
from evidencerag.adapters.storage.db import Pool
from evidencerag.core.books import (
    Chapter,
    asks_for_contents,
    asks_for_library,
    chapters_of,
    match_chapter,
)
from evidencerag.core.language import text_language
from evidencerag.core.overview import match_overview, name_documents
from evidencerag.domain.ids import DocumentId
from evidencerag.services.engine import OverviewOf

MAX_LISTED = 60


def _bullets(items: Sequence[str]) -> str:
    shown = "\n".join(f"- {item}" for item in items[:MAX_LISTED])
    more = len(items) - MAX_LISTED
    return shown + (f"\n- (+{more})" if more > 0 else "")


def _library_reply(names: Sequence[str], bn: bool) -> str:
    if bn:
        return f"এখানে {len(names)}টি নথি আছে:\n\n{_bullets(names)}"
    documents = "1 document" if len(names) == 1 else f"{len(names)} documents"
    return f"I can answer from {documents} here:\n\n{_bullets(names)}"


def _contents_reply(name: str, chapters: Sequence[Chapter], bn: bool) -> str:
    listed = _bullets([c.title for c in chapters])
    if bn:
        return f"“{name}”-এর অধ্যায়গুলো:\n\n{listed}"
    return f"The parts of “{name}”:\n\n{listed}\n\nAsk “tell me about chapter 1” for any of them."


def _no_chapters_reply(name: str, bn: bool) -> str:
    if bn:
        return (
            f"“{name}” ফাইলে অধ্যায় কোথায় শুরু হয়েছে তা আমি বুঝতে পারিনি।"
            " অধ্যায়ের নম্বরের বদলে এর বিষয় বা শিরোনাম লিখে প্রশ্ন করুন।"
        )
    return (
        f"I cannot tell where the chapters start in “{name}”: the file has no bookmarks or"
        " contents page that I can read. Ask about the chapter's subject or title instead."
    )


def _no_such_chapter_reply(name: str, wanted: int, numbers: Sequence[int], bn: bool) -> str:
    low, high = min(numbers), max(numbers)
    if bn:
        return f"“{name}”-এ আমি অধ্যায় {low} থেকে {high} পেয়েছি, অধ্যায় {wanted} পাইনি।"
    return f"I found chapters {low} to {high} in “{name}”, but no chapter {wanted}."


async def read_request(
    pool: Pool, question: str, documents: Sequence[tuple[DocumentId, str]]
) -> str | OverviewOf | None:
    """A fixed reply, what to give an overview of, or None for a question to search."""
    names = [name for _, name in documents]
    if not names:
        return None
    bn = text_language(question) == "bn"
    if asks_for_library(question):
        return _library_reply(names, bn)

    message, named = name_documents(question, names)
    number = match_chapter(message)
    if number is None and not asks_for_contents(message):
        about = match_overview(question, names)
        return OverviewOf(documents=tuple(documents[i][0] for i in about)) if about else None

    # The file named in the message, else the newest one that has chapters.
    async with pool.connection() as conn:
        found: tuple[str, list[Chapter]] = (names[named[0] if named else 0], [])
        for i in named[:1] or range(len(names)):
            stored = await documents_repo.get_sections(conn, documents[i][0])
            chapters = chapters_of(stored)
            if number is not None and any(c.number == number for c in chapters):
                chapter = next(c for c in chapters if c.number == number)
                return OverviewOf(documents=(documents[i][0],), chapter=chapter)
            if chapters and not found[1]:
                found = (names[i], chapters)
    name, chapters = found
    if number is None and chapters:
        return _contents_reply(name, chapters, bn)
    if not chapters and not name.lower().endswith(".pdf"):
        return None  # a text file without chapters: search it
    numbers = [c.number for c in chapters if c.number is not None]
    if number is not None and numbers:
        return _no_such_chapter_reply(name, number, numbers, bn)
    return _no_chapters_reply(name, bn)
