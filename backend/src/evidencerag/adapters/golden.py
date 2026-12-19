"""Load a golden set from ``golden/<corpus>/v<N>.jsonl`` (PRD EVAL-4)."""

import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evidencerag.core.evaluation.split import Split, assign_splits
from evidencerag.domain.canonical import sha256_hex
from evidencerag.domain.evidence import EvidenceQuote
from evidencerag.domain.ids import QuestionId
from evidencerag.domain.question import Question, QuestionType


class GoldenFormatError(ValueError):
    pass


@dataclass(frozen=True, slots=True, kw_only=True)
class GoldenSet:
    dataset: str  # the corpus directory name
    version: str  # the file stem, e.g. "v1"
    questions: tuple[Question, ...]  # sorted by id
    sha256: str = ""  # of the file bytes; recorded in runs.environment

    def split(self, split: Split) -> list[Question]:
        assigned = assign_splits(self.questions)
        return [q for q in self.questions if assigned[q.id] == split]


def _nfc(text: str) -> str:
    """Parsers store NFC text (it decomposes য়, ড়, ঢ়), so quotes must be NFC to match."""
    return unicodedata.normalize("NFC", text)


def _question(line_no: int, raw: dict[str, Any]) -> Question:
    try:
        for key in ("id", "question", "type"):
            if not isinstance(raw[key], str):
                raise TypeError(f"{key} must be a string")
        for key in ("paraphrased", "answerable"):
            if not isinstance(raw[key], bool):
                raise TypeError(f"{key} must be true or false")
        drafted_by = raw.get("drafted_by", "user")
        edited = raw.get("edited", False)
        if not isinstance(drafted_by, str) or not isinstance(edited, bool):
            raise TypeError("drafted_by must be a string and edited true or false")
        language = raw.get("language")
        register = raw.get("register")
        for key, value in (("language", language), ("register", register)):
            if value is not None and not isinstance(value, str):
                raise TypeError(f"{key} must be a string")
        reference = raw.get("reference_answer", "")
        evidence = raw.get("evidence", [])
        if not isinstance(reference, str) or not isinstance(evidence, list):
            raise TypeError("reference_answer must be a string and evidence a list")
        if not all(
            isinstance(e, dict) and isinstance(e.get("doc"), str) and isinstance(e.get("text"), str)
            for e in evidence
        ):
            raise TypeError("each evidence item needs string doc and text")
        return Question(
            id=QuestionId(raw["id"]),
            text=_nfc(raw["question"]),
            type=QuestionType(raw["type"]),
            paraphrased=raw["paraphrased"],
            answerable=raw["answerable"],
            reference_answer=reference,
            evidence=tuple(EvidenceQuote(doc=e["doc"], text=_nfc(e["text"])) for e in evidence),
            drafted_by=drafted_by,
            edited=edited,
            language=language,
            register=register,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise GoldenFormatError(f"line {line_no}: invalid question: {exc!r}") from exc


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def load_golden(path: Path) -> GoldenSet:
    """Parse the file; fails loudly on bad JSON, invalid questions or duplicate ids."""
    data = path.read_bytes()
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise GoldenFormatError(f"{path}: not valid UTF-8: {exc}") from exc
    questions: list[Question] = []
    # Split on "\n" only: str.splitlines() would also cut at U+2028, U+0085, U+000C.
    for line_no, line in enumerate(content.split("\n"), start=1):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        try:
            raw = json.loads(line, parse_constant=_reject_constant)
        except ValueError as exc:
            raise GoldenFormatError(f"line {line_no}: invalid JSON: {exc}") from exc
        if not isinstance(raw, dict):
            raise GoldenFormatError(f"line {line_no}: expected a JSON object")
        questions.append(_question(line_no, raw))
    if not questions:
        raise GoldenFormatError(f"{path}: no questions")
    ids = [q.id for q in questions]
    if len(set(ids)) != len(ids):
        raise GoldenFormatError(f"{path}: duplicate question ids")
    return GoldenSet(
        dataset=path.resolve().parent.name,
        version=path.stem,
        questions=tuple(sorted(questions, key=lambda q: q.id)),
        sha256=sha256_hex(data),
    )
