"""Chapters and front matter of book-length documents (ADR-0061). Pure. Agent-written core
(waiver).

A PDF section's heading path is ``("Page 5",)``, or ``("Chapter 1: Rough Start", "Page 5")`` when
the parser found the book's chapters.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from evidencerag.core.overview import spread
from evidencerag.domain.document import Section

_WORDS = tuple(
    re.split(
        " ",
        "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen"
        " sixteen seventeen eighteen nineteen twenty",
    )
)
_NUMBER = r"\d{1,2}|" + "|".join(sorted(_WORDS, key=len, reverse=True))

# "Chapter 1: Title", "1: Title", "1 Title", "0x100: Title". Not "1.1 Title".
_NUMBERED = re.compile(
    rf"^(?:chapter\s*(?P<named>{_NUMBER})\b|(?P<bare>\d{{1,2}})(?![\d.]*\d)[\s:.–—-]+(?=\w)"
    r"|0x(?P<hex>[0-9a-f])00\b|অধ্যায়\s*(?P<bn>[০-৯]{1,2}))",
    re.IGNORECASE,
)
_REQUEST = re.compile(
    rf"^(?:(?:hi|hello|hey|please|pls|plz|can|could|would|you|u|me|us|give|write|make|create|show"
    r"|tell|about|explain|describe|summari[sz]e|summary|overview|outline|gist|short|brief|quick|a"
    r"|an|the|of|on|in|for|what|whats|is|are|does|do|happens|happened|say|says|cover|covers|main"
    r"|key|points?|ideas?|whole|entire|all|i|want|need|to|know)\s+)*"
    rf"chapters?\s*(?P<number>{_NUMBER})"
    r"(?:\s+(?:about|please|pls|plz|briefly|quickly|in|short|brief|detail|details|say|says|cover"
    r"|covers|summary|overview|for|me|of|from|this|the|book|pdf|document|file|main|key|points?"
    r"|ideas?))*$"
)
_REQUEST_BN = re.compile(
    r"^(?:(?:এই|বইয়ের|বইটির|আমাকে)\s+)*অধ্যায়\s*(?P<number>[০-৯\d]{1,2})"
    r"(?:\s+(?:এর|নিয়ে|সম্পর্কে|সারাংশ|সংক্ষেপে|দাও|দিন|বলো|বলুন|করো|করুন|কী|কি|আছে))*$"
)
_CONTENTS = re.compile(
    r"^(?:(?:hi|please|pls|plz|can|could|you|u|me|us|give|show|tell|list|name|what|whats|which|are"
    r"|is|the|all|of|a|i|want|to|see|does|do|have|has|how|many)\s+)*"
    r"(?:table of contents|contents page|index page|chapters|chapters? (?:names?|titles?|list)"
    r"|(?:names?|titles?|list) of (?:the |all )?(?:the )?chapters?)"
    r"(?:\s+(?:in|of|are|there|does|do|have|has|this|the|book|pdf|document|file|it|please))*$"
)
_LIBRARY = re.compile(
    r"^(?:(?:hi|please|can|could|you|u|me|us|give|show|tell|list|name|a|what|whats|which|how|many"
    r"|are|is|the|all|of|my|i|to|see)\s+)+"
    r"(?:books?|documents?|docs?|pdfs?|files?)"
    r"(?:\s+(?:do|does|did|have|has|you|u|i|we|are|there|here|in|uploaded|added|loaded"
    r"|know|got|this|chat|collection|please))+$"
    r"|^(?:please )?(?:list|show)(?: me)? (?:all )?(?:my|the|all)"
    r" (?:books|documents|docs|pdfs|files)$"
)


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold().replace("'", "").replace("\u2019", "")
    kept = "".join(ch if unicodedata.category(ch)[0] in "LNM" else " " for ch in text)
    return " ".join(kept.split())


def _to_int(word: str) -> int:
    word = word.casefold()
    return _WORDS.index(word) + 1 if word in _WORDS else int(word)


def chapter_number(title: str) -> int | None:
    m = _NUMBERED.match(title.strip())
    if m is None:
        return None
    if m["hex"]:
        return int(m["hex"], 16)
    return _to_int(m["named"] or m["bare"] or m["bn"])


def match_chapter(text: str) -> int | None:
    """The chapter a message asks to have told or summarised. A question about one thing in a
    chapter ("what does chapter 2 say about ARP") is not such a request: it is searched."""
    message = _normalise(text)
    if message.startswith(("do ", "does ", "is ", "are ")):  # "do I need chapter 2"
        return None
    m = _REQUEST.match(message) or _REQUEST_BN.match(unicodedata.normalize("NFC", message))
    return _to_int(m["number"]) if m else None


def asks_for_contents(text: str) -> bool:
    """ "list the chapters", "table of contents"."""
    return _CONTENTS.match(_normalise(text)) is not None


def asks_for_library(text: str) -> bool:
    """ "what books do you have"."""
    return _LIBRARY.match(_normalise(text)) is not None


@dataclass(frozen=True, slots=True)
class Chapter:
    title: str
    number: int | None
    start: int
    end: int


def _part_title(section: Section) -> str | None:
    path = section.heading_path
    if path and path[-1].startswith("Page "):  # a PDF
        return path[0] if len(path) > 1 else None
    # Markdown: only headings that say "Chapter 2".
    named = (h for h in path if (m := _NUMBERED.match(h)) and (m["named"] or m["bn"]))
    return next(named, None)


def chapters_of(sections: Sequence[Section]) -> list[Chapter]:
    """The parts of a book, in order: runs of sections under the same chapter heading."""
    out: list[Chapter] = []
    for s in sections:
        title = _part_title(s)
        if title is None:
            continue
        if out and out[-1].title == title:
            out[-1] = Chapter(title, out[-1].number, out[-1].start, s.end)
        else:
            out.append(Chapter(title, chapter_number(title), s.start, s.end))
    return out


# --- finding the chapters, used by the PDF parser ------------------------------------------------

_ENTRY = re.compile(
    rf"^(?:chapter\s+)?(?P<number>{_NUMBER})[\s:.–—-]+(?P<title>[^\W\d_].*)$", re.IGNORECASE
)
_PAGE_DIGITS = "0123456789ivxlIVXL"


def _contents_line(line: str) -> tuple[str, str] | None:
    """``("2 Skills", "17")`` for "2 Skills . . . . 17", else None. No regex: a page can be one
    long run of dots."""
    line = line.strip()
    head = line.rstrip(_PAGE_DIGITS)
    page = line[len(head) :]
    title = head.rstrip(" .")
    if not page or head[len(title) :].count(".") < 3:
        return None
    return title, page


_STRAY_DOT = re.compile(r"(?<=[^\W\d_])\.(?=[^\W\d_])")  # "Education of.a.Hacker"
_EDGE_NUMBER = re.compile(r"^(\d{1,4})\b|\b(\d{1,4})$")
MIN_CHAPTERS = 3


def outline_titles(entries: Sequence[tuple[int, str, int]]) -> dict[int, str]:
    """Page number -> title of the part that starts there, from PDF bookmarks
    ``(level, title, page)``. Uses the level that holds the numbered chapters, else the top one."""
    counts = Counter(level for level, title, _ in entries if chapter_number(title) is not None)
    best = max(counts, key=lambda level: (counts[level], -level)) if counts else 0
    if not counts or counts[best] < MIN_CHAPTERS:
        best = min((level for level, _, _ in entries), default=0)
    found = {page: title for level, title, page in entries if level <= best}
    return found if len(found) >= MIN_CHAPTERS else {}


def contents_titles(pages: Sequence[tuple[int, str]]) -> dict[int, str]:
    """The same from a printed table of contents ("2 Prerequisite Skills . . . . 17"), for a PDF
    without bookmarks. The printed page numbers are matched to the PDF's by the number at the top
    or bottom of the pages; without a match nothing is returned."""
    entries: list[tuple[int, str, int]] = []
    for _, text in pages[:40]:
        for line in text.splitlines():
            row = _contents_line(line)
            if row and row[1].isascii() and row[1].isdigit() and (m := _ENTRY.match(row[0])):
                entries.append((_to_int(m["number"]), m["title"].strip(), int(row[1])))
    # Printed number -> how far the PDF's page is ahead of it. Blank pages without text can shift
    # this inside a book, so it is looked up near each chapter, and one-off numbers are dropped.
    seen: dict[int, list[int]] = {}
    votes: Counter[int] = Counter()
    for number, text in pages:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for line in {lines[0], lines[-1]} if lines else ():
            if m := _EDGE_NUMBER.search(line):
                printed = int(m[1] or m[2])
                votes[number - printed] += 1
                seen.setdefault(printed, []).append(number - printed)
    ahead: dict[int, int] = {}
    for printed, shifts in seen.items():
        likeliest = max(shifts, key=lambda by: votes[by])
        if votes[likeliest] >= MIN_CHAPTERS:
            ahead[printed] = likeliest
    # "Contents at a Glance" and "Contents" list the same chapters: keep each number once, and only
    # a rising sequence from chapter 1.
    found: dict[int, str] = {}
    expected = 1
    last_page = 0
    known = {number for number, _ in pages}
    for number, title, page in entries:
        by = next((ahead[page + d] for d in (0, 1, 2, 3) if page + d in ahead), None)
        if number != expected or by is None or not last_page < page + by or page + by not in known:
            continue
        last_page = page + by
        found[last_page] = f"Chapter {number}: {_STRAY_DOT.sub(' ', title)}"
        expected += 1
    return found if len(found) >= MIN_CHAPTERS else {}


# --- what an overview of a long document reads ----------------------------------------------------

_FRONT = re.compile(
    r"^(introduction|preface|prologue|foreword|about this book|ভূমিকা|মুখবন্ধ)\W*$", re.IGNORECASE
)
_FRONT_ORDER = (
    *("introduction", "about this book", "ভূমিকা", "preface", "মুখবন্ধ", "prologue", "foreword"),
)


def introduction(text: str, sections: Sequence[Section]) -> int | None:
    """Where a book introduces itself: the offset of its introduction, preface, prologue or
    foreword, whichever says most about the book. Looks only at the first fifth of the text."""
    found: dict[str, int] = {}
    for chapter in chapters_of(sections):  # "0x100: Introduction"
        if m := _FRONT.match(_NUMBERED.sub("", chapter.title).strip(" :.-–—")):
            found.setdefault(m[1].casefold(), chapter.start)
    for section in sections:
        if section.start > len(text) // 5:
            break
        page = text[section.start : section.end]
        if (
            sum(_contents_line(line) is not None for line in page.splitlines()) >= 3
        ):  # a table of contents
            continue
        at = section.start
        for line in page.splitlines(keepends=True):
            if m := _FRONT.match(line.strip()):
                found.setdefault(m[1].casefold(), at)
            at += len(line)
    return next((found[name] for name in _FRONT_ORDER if name in found), None)


def book_passages(
    passages: Sequence[tuple[int, int]],
    budget: int,
    *,
    introduction: int | None,
    chapters: Sequence[int],
) -> list[int]:
    """Which ``(start, token_count)`` passages of a book to read for an overview, as indexes.

    Up to half the budget goes to the introduction, read without gaps because it says what the book
    is; the rest to chapter openings, or to evenly spaced passages when there are none."""
    head: list[int] = []
    used = 0
    if introduction is not None:
        # The last passage that starts at or before the heading holds it.
        at = max((i for i, (start, _) in enumerate(passages) if start <= introduction), default=0)
        while at < len(passages) and used + passages[at][1] <= budget // 2:
            head.append(at)
            used += passages[at][1]
            at += 1
    after = head[-1] + 1 if head else 0
    # A book with an introduction also has back pages: index, publisher, ISBN.
    end = len(passages) - (len(passages) // 25 if head else 0)
    rest = list(range(after, max(after, end)))
    # The first passage that starts inside each chapter.
    openings = sorted(
        {
            next(i for i in rest if passages[i][0] >= start)
            for start in chapters
            if rest and passages[after][0] <= start <= passages[rest[-1]][0]
        }
    )
    if len(openings) >= MIN_CHAPTERS:
        rest = openings
    picked = spread([passages[i][1] for i in rest], budget - used)
    return head + [rest[i] for i in picked if used + passages[rest[i]][1] <= budget or not head]
