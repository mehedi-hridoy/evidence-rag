"""Deterministic stratified dev/test split of golden questions (PRD §10 EVAL-3, ADR-0024).

Within each question type, questions are ranked by ``(u(id), id)`` where
``u(id) = sha256(f"{SPLIT_SALT}|{id}")[:8] / 2**64``. The first ``k = (6n + 5) // 10``
(integer round-half-up of 0.6n) are dev, the rest test. Per-type ratios are therefore
exact, independent of input order, machine and process (Python's ``hash()`` is not used).

The split is a function of the golden version, not of each question alone: adding or
removing one question moves at most one existing question, the one at that type's
dev/test boundary. The salt, the 0.6 fraction and the rounding rule are part of the
golden version (EVAL-4); changing any of them requires a version bump.
"""

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from enum import StrEnum

from evidencerag.domain.ids import QuestionId
from evidencerag.domain.question import Question, QuestionType

SPLIT_SALT = "evidencerag-split-v1"


class Split(StrEnum):
    DEV = "dev"
    TEST = "test"


def _unit_interval(key: str) -> float:
    """Map a string to [0, 1) using the first 8 bytes of its sha256."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def assign_splits(questions: Iterable[Question]) -> dict[QuestionId, Split]:
    """Assign every question to dev or test; raises ValueError on duplicate ids."""
    by_type: dict[QuestionType, list[QuestionId]] = defaultdict(list)
    seen: set[QuestionId] = set()
    for q in questions:
        if q.id in seen:
            raise ValueError(f"duplicate question id: {q.id}")
        seen.add(q.id)
        by_type[q.type].append(q.id)

    result: dict[QuestionId, Split] = {}
    for ids in by_type.values():
        ranked = sorted(ids, key=lambda i: (_unit_interval(f"{SPLIT_SALT}|{i}"), i))
        n_dev = (6 * len(ranked) + 5) // 10
        for pos, qid in enumerate(ranked):
            result[qid] = Split.DEV if pos < n_dev else Split.TEST
    return result


def split_report(questions: Iterable[Question]) -> dict[QuestionType, dict[Split, int]]:
    """Per-type dev/test counts (every type and split present, zeros included)."""
    qs = list(questions)
    assigned = assign_splits(qs)
    report = {t: {s: 0 for s in Split} for t in QuestionType}
    for q in qs:
        report[q.type][assigned[q.id]] += 1
    return report
