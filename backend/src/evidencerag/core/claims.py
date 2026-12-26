"""Sentences and ``[cN]`` citations in answer text (ADR-0032 §5). Pure.

Sentence rules: a sentence ends at ``.``/``!``/``?`` or the danda ``।``/``॥`` (runs allowed) when
that is followed, after optional closing quotes and ``[cN]`` groups (which may be separated by
commas or semicolons), by whitespace or the end of the text; so ``3.5`` and ``a.b`` do not split. A
newline always ends a sentence. Markers after the terminal punctuation belong to that sentence.
Offsets are code-point indexes into the
original text.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from evidencerag.core.lexical.tokenize import tokenize
from evidencerag.domain.conversation import Citation
from evidencerag.domain.retrieval import ContextChunk

_GROUP = r"\[c\d+(?:\s*,\s*c\d+)*\]"
_GROUP_RE = re.compile(_GROUP)
# "[c1], [c3]; [c5]": a comma or semicolon between two groups belongs to the citations
_GROUPS = _GROUP + r"(?:[ \t]*[,;][ \t]*" + _GROUP + r")*"
_PRE_GROUP_WS_RE = re.compile(r"[ \t]*" + _GROUPS)
_STRIP_RE = re.compile(r"(?<![ \t])[ \t]*" + _GROUPS)
_NUMBER_RE = re.compile(r"c(\d+)")
_CLOSERS = "\"')”’"
_TERMINALS = ".!?\u0964\u0965"  # plus the danda and double danda


@dataclass(frozen=True, slots=True, kw_only=True)
class CitationRef:
    sentence_idx: int
    sentence_start: int
    sentence_end: int
    marker: str  # "c3"


ResolvedCitation = Citation


def _after_terminal(text: str, j: int) -> int | None:
    """If ``text[j]`` is terminal punctuation closing a sentence, the index just past it.

    The index covers the punctuation run, closing quotes and any following marker groups.
    Returns None when the punctuation is not followed by whitespace or the end (``3.5``).
    """
    n = len(text)
    k = j + 1
    while k < n and text[k] in _TERMINALS:
        k += 1
    while k < n and text[k] in _CLOSERS:
        k += 1
    while True:
        m = _PRE_GROUP_WS_RE.match(text, k)
        if m is None:
            break
        k = m.end()
    if k >= n or text[k].isspace():
        return k
    return None


def split_sentences(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` of each non-blank sentence, trimmed of surrounding whitespace."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        j = i
        end: int | None = None
        while j < n:
            c = text[j]
            if c == "\n":
                end = j
                break
            if c in _TERMINALS:
                k = _after_terminal(text, j)
                if k is not None:
                    end = k
                    break
            j += 1
        if end is None:
            end = n
        stop = end
        while stop > start and text[stop - 1].isspace():
            stop -= 1
        if stop > start:
            spans.append((start, stop))
        i = max(end, start + 1)
    return spans


def parse_citations(text: str) -> list[CitationRef]:
    """Every marker per sentence, in order of first appearance, deduplicated per sentence.

    Handles ``[c3]``, ``[c3][c5]`` and ``[c3, c5]``.
    """
    refs: list[CitationRef] = []
    for idx, (start, end) in enumerate(split_sentences(text)):
        seen: set[str] = set()
        for group in _GROUP_RE.finditer(text, start, end):
            for number in _NUMBER_RE.findall(group.group(0)):
                marker = f"c{int(number)}"
                if marker in seen:
                    continue
                seen.add(marker)
                refs.append(
                    CitationRef(
                        sentence_idx=idx, sentence_start=start, sentence_end=end, marker=marker
                    )
                )
    return refs


def forgotten_citation(text: str, chunks: Sequence[ContextChunk]) -> str | None:
    """The marker of the first passage that holds the last sentence word for word, if that sentence
    has no citation (ADR-0073). Models leave it out now and then. Left alone: short sentences, whose
    words are found anywhere, and a line that is over or a table row, where no marker can follow."""
    spans = split_sentences(text)
    if not spans or text.endswith("\n"):
        return None
    last = text[slice(*spans[-1])]
    if "|" in last or _GROUP_RE.search(last) or len(set(tokenize(last, stopwords="english"))) < 3:
        return None
    words = f" {' '.join(tokenize(last))} "
    return next((c.marker for c in chunks if words in f" {' '.join(tokenize(c.text))} "), None)


def strip_markers(text: str) -> str:
    """Remove ``[cN]`` groups, the commas or semicolons between them and the spaces/tabs before
    them (never a newline); strip the rest."""
    return _STRIP_RE.sub("", text).strip()


def resolve(refs: Sequence[CitationRef], chunks: Sequence[ContextChunk]) -> list[ResolvedCitation]:
    """Map ``cN`` to ``chunks[N-1]``. A marker outside ``1..len(chunks)`` gets ``chunk_id=None``."""
    out: list[ResolvedCitation] = []
    for ref in refs:
        number = int(ref.marker[1:])
        chunk = chunks[number - 1] if 1 <= number <= len(chunks) else None
        out.append(
            Citation(
                sentence_idx=ref.sentence_idx,
                sentence_start=ref.sentence_start,
                sentence_end=ref.sentence_end,
                marker=ref.marker,
                chunk_id=None if chunk is None else chunk.chunk_id,
                document_id=None if chunk is None else chunk.document_id,
                filename=None if chunk is None else chunk.filename,
                start_char=None if chunk is None else chunk.start,
                end_char=None if chunk is None else chunk.end,
            )
        )
    return out


def verification_sentences(
    text: str,
    citations: Sequence[Citation],
    verdicts: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any], ...]:
    """The ``sentences`` array of ``verification.completed``.

    ``verdicts`` are ``{sentence_idx, verdict, chunk_id}`` rows; a sentence without one (verifier
    off or failed) has ``verdict`` null. ``chunk_id`` is the best supporting chunk.

    Without ``verdicts`` the citations are stored rows, possibly written under older sentence
    rules: each goes to the sentence that contains its ``sentence_start``, not to its index.
    """
    spans = split_sentences(text)
    if verdicts is None:
        citations = [
            replace(
                c,
                sentence_idx=next(
                    (i for i, (a, b) in enumerate(spans) if a <= c.sentence_start < b),
                    c.sentence_idx,
                ),
            )
            for c in citations
        ]
    by_verdict = {int(v["sentence_idx"]): v for v in verdicts or ()}
    by_sentence: dict[int, list[dict[str, Any]]] = {}
    sentence_verdict: dict[int, str] = {}
    for c in citations:
        if c.verdict is not None:
            sentence_verdict.setdefault(c.sentence_idx, c.verdict)
        if not c.marker:  # sentinel row of an uncited sentence (ADR-0038 §7)
            continue
        by_sentence.setdefault(c.sentence_idx, []).append(
            {
                "marker": c.marker,
                "chunk_id": None if c.chunk_id is None else str(c.chunk_id),
                "document_id": None if c.document_id is None else str(c.document_id),
                "start_char": c.start_char,
                "end_char": c.end_char,
            }
        )
    # Best supporting chunk: the verifier's pick when live; on reload (not stored) the first
    # resolved citation of a supported sentence.
    best_chunk: dict[int, str | None] = {}
    for idx, row in by_verdict.items():
        best_chunk[idx] = row.get("chunk_id")
    for idx, items in by_sentence.items():
        if sentence_verdict.get(idx) == "supported" and best_chunk.get(idx) is None:
            best_chunk[idx] = next((i["chunk_id"] for i in items if i["chunk_id"]), None)
    return tuple(
        {
            "idx": idx,
            "start": start,
            "end": end,
            "sentence_idx": idx,
            "verdict": by_verdict[idx]["verdict"]
            if idx in by_verdict
            else sentence_verdict.get(idx),
            "chunk_id": best_chunk.get(idx),
            "citations": by_sentence.get(idx, []),
        }
        for idx, (start, end) in enumerate(spans)
    )
