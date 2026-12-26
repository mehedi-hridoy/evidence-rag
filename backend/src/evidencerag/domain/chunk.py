"""Chunk: a slice of a document's text.

Contract for chunkers: ``text == document.text[start:end]`` exactly.
"""

from dataclasses import dataclass

from evidencerag.domain.document import HeadingPath, _check_heading_path
from evidencerag.domain.ids import DocumentId


@dataclass(frozen=True, slots=True, kw_only=True)
class Chunk:
    document_id: DocumentId
    ord: int
    start: int
    end: int
    token_count: int
    heading_path: HeadingPath
    text: str

    def __post_init__(self) -> None:
        if self.ord < 0:
            raise ValueError("ord must be >= 0")
        if not 0 <= self.start < self.end:
            raise ValueError("start/end must satisfy 0 <= start < end")
        if self.token_count < 1:
            raise ValueError("token_count must be >= 1")
        _check_heading_path(self.heading_path)
        if len(self.text) != self.end - self.start:
            raise ValueError("text length must equal end - start")
