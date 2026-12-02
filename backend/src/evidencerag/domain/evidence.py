"""Gold evidence: verbatim quotes and resolved character spans."""

from dataclasses import dataclass

from evidencerag.domain.ids import DocumentId


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceQuote:
    doc: str
    text: str  # kept verbatim, never stripped

    def __post_init__(self) -> None:
        if not self.doc:
            raise ValueError("doc must not be empty")
        if not self.text:
            raise ValueError("text must not be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceSpan:
    document_id: DocumentId
    start: int
    end: int

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise ValueError("start/end must satisfy 0 <= start < end")
