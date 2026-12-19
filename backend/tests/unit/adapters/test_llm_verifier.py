"""LlmVerifier: one call per answer, through the cache, no retry."""

import asyncio
import json
from uuid import UUID

from evidencerag.adapters.llm.cache import CachedLLMClient
from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.verifiers.factory import make_verifier
from evidencerag.adapters.verifiers.llm_verifier import LlmVerifier
from evidencerag.core.llm import Completion, Usage
from evidencerag.core.verification_llm import VERIFY_RESPONSE_FORMAT
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.pipeline import VerifyConfig
from evidencerag.domain.verification import Claim

A, B = ChunkId(UUID(int=1)), ChunkId(UUID(int=2))
TEXTS = {A: "cats purr", B: "dogs bark"}
GOOD = json.dumps(
    {
        "verdicts": [
            {"id": 0, "label": "supported", "evidence": "c1"},
            {"id": 2, "label": "unsupported", "evidence": None},
        ]
    }
)
CLAIMS = [
    Claim(sentence_idx=0, text="cats purr", cited=(A,), marker_count=1),
    Claim(sentence_idx=1, text="free text", cited=(), marker_count=0),
    Claim(sentence_idx=2, text="fish fly", cited=(B,), marker_count=1),
]


class Recording(FakeLLMClient):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text
        self.calls: list[dict[str, object]] = []

    async def complete(self, messages, model, **kw):  # type: ignore[no-untyped-def]
        self.calls.append({"messages": messages, "model": model, **kw})
        return Completion(self.text, model, Usage(10, 5), "stop", 0.001)


class MemStore:
    def __init__(self) -> None:
        self.d: dict[str, Completion] = {}

    async def get(self, key: str) -> Completion | None:
        return self.d.get(key)

    async def put(self, key: str, request: object, response: Completion) -> None:
        self.d[key] = response


def test_one_call_with_schema_and_temperature_zero() -> None:
    llm = Recording(GOOD)
    out = asyncio.run(LlmVerifier(llm, "m").verify(CLAIMS, TEXTS))
    assert len(llm.calls) == 1
    assert llm.calls[0]["temperature"] == 0.0
    assert llm.calls[0]["response_format"] == VERIFY_RESPONSE_FORMAT
    assert out.error is None and out.verdicts is not None
    assert [v.verdict for v in out.verdicts] == ["supported", "uncited", "unsupported"]
    call = out.call
    assert call is not None
    assert (call.stage, call.model, call.input_tokens, call.output_tokens) == ("verify", "m", 10, 5)
    assert call.cache_hit is False and len(call.prompt_hash) == 64


def test_no_cited_sentence_or_abstention_makes_no_call() -> None:
    llm = Recording(GOOD)
    v = LlmVerifier(llm, "m")
    uncited = [Claim(sentence_idx=0, text="x", cited=(), marker_count=0)]
    out = asyncio.run(v.verify(uncited, TEXTS))
    assert out.call is None and out.verdicts is not None and out.verdicts[0].verdict == "uncited"
    assert asyncio.run(v.verify([], TEXTS)).verdicts == ()  # abstention: no claims
    assert llm.calls == []


def test_bad_reply_is_parse_error_without_retry() -> None:
    llm = Recording("```json\n" + GOOD + "\n```")
    out = asyncio.run(LlmVerifier(llm, "m").verify(CLAIMS, TEXTS))
    assert (out.verdicts, out.error) == (None, "parse_error")
    assert out.call is not None and len(llm.calls) == 1


def test_second_run_is_a_cache_hit() -> None:
    inner = Recording(GOOD)
    v = LlmVerifier(CachedLLMClient(inner, MemStore()), "m")
    first = asyncio.run(v.verify(CLAIMS, TEXTS))
    second = asyncio.run(v.verify(CLAIMS, TEXTS))
    assert len(inner.calls) == 1
    assert first.call is not None and second.call is not None
    assert (first.call.cache_hit, second.call.cache_hit) == (False, True)
    assert first.verdicts == second.verdicts
    assert first.call.prompt_hash == second.call.prompt_hash


def test_identity_has_prompt_version_not_thresholds_and_is_immutable() -> None:
    v = make_verifier(
        VerifyConfig(kind="llm", model="gemma"), llm=Recording(GOOD), default_model="d"
    )
    assert set(v.identity) == {"verifier", "model", "revision", "prompt_version"}
    assert v.identity["model"] == "gemma"
    d = make_verifier(VerifyConfig(kind="llm"), llm=Recording(GOOD), default_model="d")
    assert d.identity["model"] == "d"
    try:
        v.identity["model"] = "x"  # type: ignore[index]
    except TypeError:
        pass
    else:
        raise AssertionError("identity must be immutable")


def test_chat_verifier_never_uses_the_replay_cache() -> None:
    import inspect

    from evidencerag.interfaces.api import app as app_mod

    src = inspect.getsource(app_mod)
    start = src.index("verifier=make_chat_verifier(")
    assert "cached_llm" not in src[start : start + 400]
