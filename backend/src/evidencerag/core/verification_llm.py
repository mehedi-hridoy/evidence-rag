"""Single-call LLM claim verification: prompt builder and strict parser. Pure (ADR-0040 §5).

CORE LOGIC (claim/citation logic): written by the agent under the 2026-12-12 waiver; the user
may take it over.

One call judges every cited sentence of an answer. The reply is JSON, one verdict per sentence id:
``supported`` (a cited chunk entails it), ``misattributed`` (only a chunk it does not cite does),
``unsupported`` (no chunk does), each with the chunk that shows it. Validation is all-or-nothing:
any deviation raises ``VerifyParseError`` and the whole answer gets ``parse_error``. Chunks are
named ``c1``.. by position, the same numbers as the ``[cN]`` markers in the answer.

Changing the prompt, the schema or the parser rules requires bumping ``VERIFY_PROMPT_VERSION``
(a pin test fails otherwise).
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evidencerag.core.llm import Message
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, Verdict

VERIFY_PROMPT_VERSION = 1

_LABELS = ("supported", "misattributed", "unsupported")

VERIFY_RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "claim_verdicts",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "verdicts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "integer"},
                            "verdict": {"type": "string", "enum": list(_LABELS)},
                            "evidence": {"type": ["string", "null"]},
                        },
                        "required": ["id", "verdict", "evidence"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["verdicts"],
            "additionalProperties": False,
        },
    },
}

_SYSTEM = (
    "You check the sentences of an answer against numbered passages. For every sentence id "
    "listed under Sentences, decide one verdict:\n"
    "- supported: a passage the sentence cites states or directly implies the whole sentence. "
    "evidence is that passage's label, for example c1.\n"
    "- misattributed: no cited passage does, but another passage does. evidence is that "
    "passage's label.\n"
    "- unsupported: no passage does. evidence is null.\n"
    "Judge only from the passages. Reply with JSON only: "
    '{"verdicts": [{"id": <sentence id>, "verdict": "...", "evidence": "cN" or null}]} '
    "with exactly one entry per listed id and no other keys."
)


class VerifyParseError(ValueError):
    """The reply is not a valid verdict set for this answer."""


def _label(index: int) -> str:
    return f"c{index + 1}"


def build_verify_prompt(
    claims: Sequence[Claim],
    chunk_ids: Sequence[ChunkId],
    texts: Mapping[ChunkId, str],
) -> tuple[Message, ...]:
    """The two-message prompt. Only cited sentences (``marker_count > 0``) are listed."""
    passages = "\n".join(f"[{_label(i)}] {texts.get(cid, '')}" for i, cid in enumerate(chunk_ids))
    position = {cid: i for i, cid in enumerate(chunk_ids)}
    lines: list[str] = []
    for claim in claims:
        if claim.marker_count == 0:
            continue
        cites = ", ".join(_label(position[c]) for c in claim.cited if c in position)
        lines.append(f"{claim.sentence_idx}: {claim.text} (cites: {cites or 'none'})")
    user = f"Passages:\n{passages}\n\nSentences:\n" + "\n".join(lines)
    return (Message("system", _SYSTEM), Message("user", user))


def parse_verify_response(
    text: str, claims: Sequence[Claim], chunk_ids: Sequence[ChunkId]
) -> list[Verdict]:
    """Strict parse of the reply into one verdict per cited sentence, in sentence order.

    Uncited claims are not in the reply; the caller adds their ``uncited`` verdicts. Raises
    ``VerifyParseError`` on non-JSON (a ```json fence counts), extra or missing keys, an id set
    that differs from the cited sentences, a label outside the three, or bad evidence: supported
    needs one of the sentence's cited chunks, misattributed one that is not cited, unsupported
    null.
    """
    try:
        doc = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise VerifyParseError("reply is not JSON") from exc
    if (
        not isinstance(doc, dict)
        or set(doc) != {"verdicts"}
        or not isinstance(doc["verdicts"], list)
    ):
        raise VerifyParseError("reply must be an object with exactly the key 'verdicts'")
    by_idx = {c.sentence_idx: c for c in claims if c.marker_count > 0}
    position = {cid: i for i, cid in enumerate(chunk_ids)}
    seen: dict[int, Verdict] = {}
    for entry in doc["verdicts"]:
        if not isinstance(entry, dict) or set(entry) != {"id", "verdict", "evidence"}:
            raise VerifyParseError("each verdict needs exactly id, verdict, evidence")
        idx, label, evidence = entry["id"], entry["verdict"], entry["evidence"]
        if isinstance(idx, bool) or not isinstance(idx, int) or idx not in by_idx:
            raise VerifyParseError(f"unknown sentence id {idx!r}")
        if idx in seen:
            raise VerifyParseError(f"duplicate sentence id {idx}")
        if label not in _LABELS:
            raise VerifyParseError(f"bad verdict {label!r}")
        claim = by_idx[idx]
        chunk: ChunkId | None = None
        if label == "unsupported":
            if evidence is not None:
                raise VerifyParseError("unsupported needs evidence null")
        else:
            if not isinstance(evidence, str):
                raise VerifyParseError(f"{label} needs a chunk label as evidence")
            matches = [cid for cid in chunk_ids if _label(position[cid]) == evidence]
            if not matches:
                raise VerifyParseError(f"unknown evidence {evidence!r}")
            chunk = matches[0]
            if (label == "supported") != (chunk in claim.cited):
                raise VerifyParseError(f"evidence {evidence!r} does not fit {label}")
        seen[idx] = Verdict(
            sentence_idx=idx, verdict=label, chunk_id=chunk, start=claim.start, end=claim.end
        )
    if set(seen) != set(by_idx):
        raise VerifyParseError("verdicts do not cover exactly the cited sentences")
    return [seen[i] for i in sorted(seen)]
