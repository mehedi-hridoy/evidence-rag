"""verify_answer: the path chat and eval runs share."""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any
from uuid import UUID

import pytest

from evidencerag.domain.answer import ABSTAIN_PHRASES
from evidencerag.domain.ids import ChunkId, DocumentId
from evidencerag.domain.retrieval import ContextChunk
from evidencerag.domain.verification import (
    Claim,
    LlmCallRecord,
    Verdict,
    VerifyOutcome,
)
from evidencerag.services import verify as verify_mod
from evidencerag.services.errors import VerifierUnavailable
from evidencerag.services.verify import to_llm_call, verify_answer

A = ChunkId(UUID(int=1))
CHUNKS = [
    ContextChunk(
        marker="c1", chunk_id=A, document_id=DocumentId(UUID(int=9)), filename="f.md",
        heading_path=(), start=0, end=9, token_count=3, rank=1, score=1.0, text="cats purr",
    )
]  # fmt: skip
CALL = LlmCallRecord(
    stage="verify", model="m", prompt_hash="h" * 64, input_tokens=3, output_tokens=2,
    ms=4.0, cost_usd=0.5, cache_hit=True,
)  # fmt: skip


class Stub:
    name = "stub"
    identity: Mapping[str, Any] = MappingProxyType({"model": "m", "revision": "r1"})

    def __init__(self, outcome: VerifyOutcome | None = None, *, exc: BaseException | None = None):
        self.outcome = outcome
        self.exc = exc
        self.calls = 0

    async def verify(
        self, claims: Sequence[Claim], chunks_by_id: Mapping[ChunkId, str]
    ) -> VerifyOutcome:
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        assert self.outcome is not None
        return self.outcome


def run(v: Stub, text: str, chunks: Sequence[ContextChunk] = CHUNKS, **kw: Any):  # type: ignore[no-untyped-def]
    return asyncio.run(verify_answer(v, text, chunks, timeout_s=kw.pop("timeout_s", 1.0), **kw))


def test_returns_stage_verdicts_and_call() -> None:
    verdict = Verdict(sentence_idx=0, verdict="supported", chunk_id=A)
    v = Stub(VerifyOutcome(verdicts=(verdict,), call=CALL))
    r = run(v, "Cats purr [c1].")
    assert r.verdicts == (verdict,) and r.call is CALL and r.error is None
    assert (r.stage.verifier, r.stage.claims, r.stage.model, r.stage.revision) == (
        "stub", 1, "m", "r1",
    )  # fmt: skip


def test_no_chunks_or_empty_text_short_circuits_without_a_call() -> None:
    v = Stub(VerifyOutcome(verdicts=()))
    for text, chunks in (("Cats purr.", []), ("", CHUNKS)):
        r = run(v, text, chunks)
        assert (r.stage.claims, r.verdicts, r.call) == (0, (), None)
    assert v.calls == 0


@pytest.mark.parametrize("phrase", list(ABSTAIN_PHRASES.values()))
def test_abstention_in_any_language_makes_no_claims_and_no_call(phrase: str) -> None:
    v = Stub(VerifyOutcome(verdicts=(Verdict(sentence_idx=0, verdict="uncited"),)))
    for text in (phrase, f"{phrase} [c1]"):
        r = run(v, text)
        assert (r.stage.claims, r.verdicts, r.call) == (0, (), None)
    assert v.calls == 0


def test_build_claims_failure_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(text: str, chunks: Sequence[ContextChunk]) -> list[Claim]:
        raise ValueError("bad")

    monkeypatch.setattr(verify_mod, "build_claims", boom)
    with pytest.raises(VerifierUnavailable):
        run(Stub(VerifyOutcome(verdicts=())), "Cats purr [c1].")


def test_parse_error_is_a_result_with_the_call_kept() -> None:
    r = run(Stub(VerifyOutcome(verdicts=None, error="parse_error", call=CALL)), "Cats purr [c1].")
    assert (r.verdicts, r.error, r.call) == (None, "parse_error", CALL)


def test_parse_error_logs_a_warning_with_generation_id(caplog: pytest.LogCaptureFixture) -> None:
    v = Stub(VerifyOutcome(verdicts=None, error="parse_error", call=CALL))
    with caplog.at_level(logging.WARNING):
        run(v, "Cats purr [c1].", log_extra={"generation_id": "g-1"})
    rec = next(r for r in caplog.records if "failed" in r.getMessage())
    assert rec.generation_id == "g-1"  # type: ignore[attr-defined]


def test_exception_raises_unavailable() -> None:
    with pytest.raises(VerifierUnavailable):
        run(Stub(exc=RuntimeError("boom")), "Cats purr [c1].")


def test_timeout_raises_unavailable_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    class Slow(Stub):
        async def verify(self, claims, chunks_by_id):  # type: ignore[no-untyped-def]
            await asyncio.sleep(5)
            raise AssertionError

    with caplog.at_level(logging.WARNING), pytest.raises(VerifierUnavailable):
        run(Slow(), "Cats purr [c1].", timeout_s=0.01, log_extra={"generation_id": "g-2"})
    rec = next(r for r in caplog.records if "timed out" in r.getMessage())
    assert rec.generation_id == "g-2"  # type: ignore[attr-defined]


def test_cancellation_reraises_cancelled_error(caplog: pytest.LogCaptureFixture) -> None:
    started = asyncio.Event()

    class Hang(Stub):
        async def verify(self, claims, chunks_by_id):  # type: ignore[no-untyped-def]
            started.set()
            await asyncio.sleep(60)
            raise AssertionError

    async def main() -> None:
        task = asyncio.create_task(
            verify_answer(
                Hang(), "Cats purr [c1].", CHUNKS, timeout_s=30, log_extra={"generation_id": "g-3"}
            )
        )
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with caplog.at_level(logging.WARNING):
        asyncio.run(main())
    assert any("cancelled" in r.getMessage() for r in caplog.records)


def test_to_llm_call_maps_every_field() -> None:
    row = to_llm_call(CALL, "ollama")
    assert (row.stage, row.provider, row.model, row.prompt_hash) == (
        "verify",
        "ollama",
        "m",
        "h" * 64,
    )
    assert (row.input_tokens, row.output_tokens, row.first_token_ms) == (3, 2, None)
    assert (row.ms, row.cost_usd, row.cache_hit) == (4.0, 0.5, True)


# --- language routing (#145) ---


def _chunk(text: str, n: int = 1) -> ContextChunk:
    return ContextChunk(
        marker=f"c{n}", chunk_id=ChunkId(UUID(int=n)), document_id=DocumentId(UUID(int=9)),
        filename="f.md", heading_path=(), start=0, end=9, token_count=3, rank=n, score=1.0,
        text=text,
    )  # fmt: skip


class Named(Stub):
    def __init__(self, name: str, outcome: VerifyOutcome | None = None):
        super().__init__(outcome or VerifyOutcome(verdicts=()))
        self.name = name
        self.identity = MappingProxyType({"verifier": name, "model": name, "revision": "r"})


def _route(text: str, chunks: Sequence[ContextChunk], *, multi: bool = True):  # type: ignore[no-untyped-def]
    en, bn = Named("nli"), Named("mnli")
    r = run(en, text, chunks, multilingual=bn if multi else None)
    return r, en, bn


def test_english_goes_to_english_verifier() -> None:
    r, en, bn = _route("Cats purr [c1].", CHUNKS)
    assert (en.calls, bn.calls) == (1, 0)
    assert (r.stage.verifier, r.stage.language, r.stage.context_languages) == ("nli", "en", ("en",))


def test_bangla_answer_never_reaches_english_nli() -> None:
    r, en, bn = _route("বিড়াল ঘুমায় [c1].", CHUNKS)
    assert (en.calls, bn.calls) == (0, 1)
    assert (r.stage.verifier, r.stage.language) == ("mnli", "bn")


def test_bangla_context_with_english_answer_is_routed_to_multilingual() -> None:
    r, en, bn = _route("Cats sleep [c1].", [_chunk("বিড়াল ঘুমায়")])
    assert (en.calls, bn.calls) == (0, 1)
    assert (r.stage.language, r.stage.context_languages) == ("en", ("bn",))


def test_one_bangla_chunk_among_english_routes_multilingual() -> None:
    _, en, bn = _route("Cats purr [c1].", [*CHUNKS, _chunk("বিড়াল ঘুমায়", 2)])
    assert (en.calls, bn.calls) == (0, 1)


def test_letterless_chunk_is_ignored_for_routing() -> None:
    r, en, bn = _route("Cats purr [c1].", [*CHUNKS, _chunk("12 | 34 | 5.6", 2)])
    assert (en.calls, bn.calls) == (1, 0)
    assert r.stage.context_languages == ("en",)


def test_bangla_without_multilingual_is_unsupported_for_nli() -> None:
    r, en, bn = _route("বিড়াল ঘুমায় [c1].", CHUNKS, multi=False)
    assert (en.calls, bn.calls) == (0, 0)
    assert r.error == "unsupported_language" and r.verdicts is None and r.stage.claims == 1


def test_other_script_routes_to_multilingual_when_present() -> None:
    r, en, bn = _route("Кошки спят [c1].", CHUNKS)
    assert (en.calls, bn.calls) == (0, 1) and r.error is None


def test_other_script_without_multilingual_is_unsupported_for_nli() -> None:
    r, en, _ = _route("Кошки спят [c1].", CHUNKS, multi=False)
    assert en.calls == 0 and r.error == "unsupported_language"


def test_language_agnostic_verifier_handles_bangla_without_multilingual() -> None:
    llm = Named("llm")
    r = run(llm, "বিড়াল ঘুমায় [c1].", CHUNKS)
    assert llm.calls == 1 and r.error is None


def test_bangla_abstain_makes_no_claims_so_no_routing_error() -> None:
    r, en, bn = _route(ABSTAIN_PHRASES["bn"], [_chunk("বিড়াল ঘুমায়")], multi=False)
    assert r.error is None and r.stage.claims == 0 and (en.calls, bn.calls) == (0, 0)
