"""Resolve quoted gold evidence to character offsets (PRD EVAL-1, ADR-007).

Evidence is stored as verbatim quoted text; offsets are derived at load time against
the current parse, so a parser change never silently invalidates gold data.

Decisions the implementer owns (defaults chosen here, change deliberately):
- Markdown emphasis/links are NOT normalised. Offsets must point at real text in
  ``document_text``; a quote containing ``**bold**`` must be quoted verbatim.
- Ambiguity is rejected, never guessed (no "first match wins").
- The quote is stripped of leading/trailing whitespace before any matching, so
  edge whitespace never leaks into the span. ``EvidenceQuote.text`` stays verbatim.
- Case is significant. No fuzzy or semantic matching (out of scope).
"""

from evidencerag.domain.evidence import EvidenceQuote, EvidenceSpan
from evidencerag.domain.ids import DocumentId, QuestionId


class EvidenceNotFound(ValueError):
    """The quote occurs nowhere in the document, exactly or whitespace-normalised.

    The message must contain question_id, the quote's doc, and a passage prefix (<= 60 chars).
    """


class AmbiguousEvidence(ValueError):
    """The quote matches more than once. Message carries question_id, doc, prefix (<= 60)."""


def resolve(
    quote: EvidenceQuote,
    document_text: str,
    *,
    document_id: DocumentId,
    question_id: QuestionId,
) -> EvidenceSpan:
    """Locate ``quote.text`` in ``document_text`` and return its span.

    Contract:
    1. The quote is stripped of leading/trailing whitespace. If nothing remains,
       raise ValueError (not EvidenceNotFound).
    2. Exact match first. Exactly one occurrence -> return it. If exact finds
       several -> AmbiguousEvidence. Exact wins even if the normalised search
       would be ambiguous. Occurrences are counted overlapping ('aXa' in
       'aXaXa' is 2 -> AmbiguousEvidence).
    3. Only if exact finds nothing: whitespace-normalised match. Runs of
       whitespace (spaces, tabs, newlines) collapse to a single space on BOTH the
       quote and the document; the match is then mapped back to offsets in the
       ORIGINAL ``document_text``. Several normalised matches (counted
       overlapping) -> AmbiguousEvidence. Whitespace = ``str.isspace()`` (same
       set as re ``\\s``, incl. NBSP). Leading/trailing whitespace in the document
       collapses to one space; it is not stripped, and the index map must stay
       correct. Substring match, no word boundaries.
    4. No match -> EvidenceNotFound.
    5. Offsets are code-point offsets (Python ``str`` indices) into ``document_text``,
       the parser's already-normalised text (see domain ParsedDocument).
    6. Postcondition: ``document_text[span.start:span.end]`` is the matched ORIGINAL
       substring, starting and ending on non-whitespace, and its whitespace-normalised
       form equals the whitespace-normalised quote.
    """
    raise NotImplementedError
