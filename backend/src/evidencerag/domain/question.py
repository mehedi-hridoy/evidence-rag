"""Golden questions."""

from dataclasses import dataclass
from enum import StrEnum

from evidencerag.domain.evidence import EvidenceQuote
from evidencerag.domain.ids import QuestionId


class QuestionType(StrEnum):
    DIRECT = "direct"
    MULTI_PASSAGE = "multi_passage"
    CONDITION = "condition"
    UNANSWERABLE = "unanswerable"


@dataclass(frozen=True, slots=True, kw_only=True)
class Question:
    id: QuestionId
    text: str
    type: QuestionType
    paraphrased: bool
    answerable: bool
    reference_answer: str
    evidence: tuple[EvidenceQuote, ...]
    drafted_by: str = "user"  # ADR-0023: "agent" for agent-drafted candidates
    edited: bool = False  # true once the user has rewritten or verified the record

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("id must not be blank")
        if not self.text.strip():
            raise ValueError("text must not be blank")
        if self.drafted_by not in ("user", "agent"):
            raise ValueError("drafted_by must be 'user' or 'agent'")
        if self.answerable != (self.type != QuestionType.UNANSWERABLE):
            raise ValueError("answerable must equal (type != unanswerable)")
        if self.answerable:
            if not self.evidence:
                raise ValueError("evidence must not be empty for answerable questions")
            if not self.reference_answer.strip():
                raise ValueError("reference_answer must not be empty for answerable questions")
        elif self.evidence:
            raise ValueError("evidence must be empty for unanswerable questions")
        if self.type == QuestionType.MULTI_PASSAGE and len(self.evidence) < 2:
            raise ValueError("evidence must have at least 2 quotes for multi_passage")
