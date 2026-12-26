"""Claim verification types and the Verifier port (PRD ANS-4, ADR-008)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from evidencerag.domain.ids import ChunkId

VerdictLabel = Literal["supported", "misattributed", "unsupported", "uncited"]
VERDICT_LABELS: tuple[VerdictLabel, ...] = ("supported", "misattributed", "unsupported", "uncited")


@dataclass(frozen=True, slots=True, kw_only=True)
class Claim:
    """One answer sentence: its text without ``[cN]`` markers and the chunks it cites."""

    sentence_idx: int
    text: str
    cited: tuple[ChunkId, ...] = ()  # resolved citations, in marker order
    marker_count: int = 0  # markers written, resolved or not; 0 means uncited
    start: int = 0  # sentence span in the answer text
    end: int = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class Verdict:
    sentence_idx: int
    verdict: VerdictLabel
    chunk_id: ChunkId | None = None  # best supporting chunk; None for unsupported/uncited
    score: float = 0.0
    start: int = 0
    end: int = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class LlmCallRecord:
    """One LLM call made by a verifier, for ``llm_calls`` (stage ``verify``)."""

    stage: str
    model: str
    prompt_hash: str
    input_tokens: int | None
    output_tokens: int | None
    ms: float
    cost_usd: float | None
    cache_hit: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyOutcome:
    """``verdicts`` is None exactly when ``error`` is set (for example ``parse_error``)."""

    verdicts: tuple[Verdict, ...] | None
    error: str | None = None
    call: LlmCallRecord | None = None


class Verifier(Protocol):
    """Judges each claim against the chunks it cites and the other retrieved chunks."""

    name: str
    # {verifier, model, revision, thresholds | prompt_version}: what a run records (ADR-0040 §2).
    # Thresholds (nli/fake) or the prompt version (llm) are part of it. Immutable.
    identity: Mapping[str, Any]

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> VerifyOutcome: ...
