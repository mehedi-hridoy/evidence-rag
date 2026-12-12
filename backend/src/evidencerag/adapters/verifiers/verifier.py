"""The Verifier port over a sync entailment scorer: verdict logic runs in a worker thread."""

from collections.abc import Callable, Mapping, Sequence

import anyio.to_thread

from evidencerag.core.verification import DEFAULT_THRESHOLDS, Thresholds, verify_claims
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, Verdict


class EntailmentVerifier:
    def __init__(
        self,
        entail: Callable[[str, str], float],
        *,
        name: str,
        thresholds: Thresholds = DEFAULT_THRESHOLDS,
    ) -> None:
        self._entail = entail
        self._thresholds = thresholds
        self.name = name

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> list[Verdict]:
        return await anyio.to_thread.run_sync(
            lambda: verify_claims(claims, chunks_by_id, self._entail, self._thresholds)
        )
