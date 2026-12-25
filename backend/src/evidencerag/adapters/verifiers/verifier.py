"""The Verifier port over a sync entailment scorer: verdict logic runs in a worker thread."""

from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

import anyio.to_thread

from evidencerag.core.passage_windows import WINDOW_VERSION
from evidencerag.core.verification import DEFAULT_THRESHOLDS, Thresholds, verify_claims
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim, VerifyOutcome


class EntailmentVerifier:
    def __init__(
        self,
        entail: Callable[[str, str], float],
        *,
        name: str,
        thresholds: Thresholds = DEFAULT_THRESHOLDS,
        model: str | None = None,
        revision: str | None = None,
    ) -> None:
        self._entail = entail
        self._thresholds = thresholds
        self.name = name
        self.identity: Mapping[str, Any] = MappingProxyType(
            {
                "verifier": name,
                "model": model,
                "revision": revision,
                "window_version": WINDOW_VERSION,
                "thresholds": MappingProxyType(
                    {"supported": thresholds.supported, "misattributed": thresholds.misattributed}
                ),
            }
        )

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> VerifyOutcome:
        verdicts = await anyio.to_thread.run_sync(
            lambda: verify_claims(claims, chunks_by_id, self._entail, self._thresholds)
        )
        return VerifyOutcome(verdicts=tuple(verdicts))
