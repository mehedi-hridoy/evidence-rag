"""Documents, their heading sections, and the parser result type."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from evidencerag.domain.ids import CollectionId, DocumentId

# () means before or without a heading; each element is non-empty after strip().
HeadingPath = tuple[str, ...]

_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def _check_heading_path(path: HeadingPath) -> None:
    for element in path:
        if not element.strip():
            raise ValueError("heading_path must not contain blank elements")


def _check_sections(text: str, sections: Sequence["Section"]) -> None:
    if not text:
        raise ValueError("text must not be empty")
    if not sections:
        raise ValueError("sections must not be empty")
    if sections[0].start != 0:
        raise ValueError("sections must start at 0")
    for prev, nxt in zip(sections, sections[1:], strict=False):
        if prev.end != nxt.start:
            raise ValueError("sections must tile the text without gaps or overlaps")
    if sections[-1].end != len(text):
        raise ValueError("sections must end at len(text)")


@dataclass(frozen=True, slots=True, kw_only=True)
class Section:
    """Half-open character range under one heading path (includes the heading line)."""

    heading_path: HeadingPath
    start: int
    end: int

    def __post_init__(self) -> None:
        _check_heading_path(self.heading_path)
        if not 0 <= self.start < self.end:
            raise ValueError("start/end must satisfy 0 <= start < end")


@dataclass(frozen=True, slots=True, kw_only=True)
class ParsedDocument:
    """What parsers return: normalised text plus sections tiling it."""

    text: str
    sections: tuple[Section, ...]
    parser_version: str

    def __post_init__(self) -> None:
        if not self.parser_version:
            raise ValueError("parser_version must not be empty")
        _check_sections(self.text, self.sections)


# A parser turns raw file bytes into normalised text plus sections. It raises on bad input.
class ParseRejected(ValueError):
    """Bad input whose message is safe to show the client (no internals)."""


class LegacyBangla(ParseRejected):
    """The Bangla text is in a legacy ASCII-mapped encoding (Bijoy/SutonnyMJ), not Unicode."""


class TooManyPages(ParseRejected):
    """The PDF has more pages than the limit."""


Parser = Callable[[bytes], ParsedDocument]


@dataclass(frozen=True, slots=True, kw_only=True)
class Document:
    id: DocumentId
    collection_id: CollectionId
    filename: str  # may contain "/"
    content_hash: str  # lowercase sha256 hex
    parser_version: str
    text: str
    sections: tuple[Section, ...]
    created_at: datetime

    def __post_init__(self) -> None:
        if not self.filename:
            raise ValueError("filename must not be empty")
        if not _SHA256_HEX.fullmatch(self.content_hash):
            raise ValueError("content_hash must be 64 lowercase hex characters")
        if not self.parser_version:
            raise ValueError("parser_version must not be empty")
        _check_sections(self.text, self.sections)
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
