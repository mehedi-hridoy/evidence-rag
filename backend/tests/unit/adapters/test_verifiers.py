"""LLM parser, the fake scorer and the verifier wiring."""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import anyio.to_thread
import pytest

from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.verifiers.entailment import (
    FakeEntailment,
    LlmEntailment,
    NliEntailment,
    parse_yes_no,
)
from evidencerag.adapters.verifiers.factory import make_verifier, resolve_kind
from evidencerag.adapters.verifiers.verifier import EntailmentVerifier
from evidencerag.core.verification import Thresholds
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim
from evidencerag.model_pins import NLI_MODEL_ID, NLI_REVISION


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("yes", True),
        ("Yes.", True),
        ("  NO \n", False),
        ("no.", False),
        ("yes, because", None),
        ("", None),
        ("maybe", None),
        ("yes no", None),
    ],
)
def test_parse_yes_no_is_strict(reply: str, expected: bool | None) -> None:
    assert parse_yes_no(reply) is expected


def test_llm_entailment_maps_reply_to_score_and_uses_rubric() -> None:
    seen: list[list[object]] = []

    class Llm(FakeLLMClient):
        async def complete(self, messages, model, **kw):  # type: ignore[no-untyped-def]
            seen.append(list(messages))
            return await super().complete(messages, model, **kw)

    yes = LlmEntailment(Llm(answer="Yes."), "m")
    no = LlmEntailment(Llm(answer="garbled"), "m")
    assert asyncio.run(yes.ask("p", "h")) == 1.0
    assert asyncio.run(no.ask("p", "h")) == 0.0  # unparseable counts as not entailed
    assert "Passage:\np" in seen[0][1].content and "Claim:\nh" in seen[0][1].content  # type: ignore[attr-defined]


def test_llm_entailment_callable_from_worker_thread() -> None:
    entail = LlmEntailment(FakeLLMClient(answer="yes"), "m")

    async def main() -> float:
        return await anyio.to_thread.run_sync(entail, "p", "h")

    assert asyncio.run(main()) == 1.0


def test_fake_entailment_token_overlap() -> None:
    f = FakeEntailment()
    # claim content tokens {cats, purr}; passage has both -> 1.0; one of two -> 0.5
    assert f("Cats purr loudly", "The cats purr") == 1.0
    assert f("cats sleep", "cats purr") == 0.5
    assert f("anything", "the of") == 0.0


def test_nli_entailment_uses_injected_model_entailment_column() -> None:
    class Model:
        def predict(self, pairs, apply_softmax, batch_size):  # type: ignore[no-untyped-def]
            assert apply_softmax and pairs == [("p", "h")]
            return [[0.1, 0.7, 0.2]]  # contradiction, entailment, neutral

    assert NliEntailment(Model())("p", "h") == pytest.approx(0.7)


def test_resolve_kind_default_follows_embedder() -> None:
    assert resolve_kind("llm", "e5") == "llm"
    assert resolve_kind(None, "fake") == "fake"


def test_entailment_verifier_runs_core_in_thread() -> None:
    a = ChunkId(UUID(int=1))
    v = EntailmentVerifier(FakeEntailment(), name="fake")
    claims = [
        Claim(sentence_idx=0, text="cats purr", cited=(a,), marker_count=1),
        Claim(sentence_idx=1, text="dogs bark", cited=(a,), marker_count=1),
        Claim(sentence_idx=2, text="no cite", cited=(), marker_count=0),
    ]
    out = asyncio.run(v.verify(claims, {a: "cats purr softly"}))
    assert [x.verdict for x in out] == ["supported", "unsupported", "uncited"]


def test_make_verifier_names() -> None:
    llm = FakeLLMClient()
    t = Thresholds()
    for kind in ("fake", "llm"):
        assert (
            make_verifier(kind, embedder="fake", llm=llm, llm_model="m", thresholds=t).name == kind
        )  # type: ignore[arg-type]


def test_nli_entailment_serialises_concurrent_inference() -> None:
    class Model:
        def __init__(self) -> None:
            self.guard = threading.Lock()
            self.inside = 0
            self.kwargs: dict[str, object] = {}

        def predict(self, pairs, **kwargs):  # type: ignore[no-untyped-def]
            self.kwargs = kwargs
            with self.guard:
                self.inside += 1
                entered = self.inside
            try:
                if entered > 1:
                    raise RuntimeError("Already borrowed")
                time.sleep(0.01)
                return [[0.1, 0.7, 0.2]]
            finally:
                with self.guard:
                    self.inside -= 1

    model = Model()
    nli = NliEntailment(model)
    with ThreadPoolExecutor(8) as pool:
        out = list(pool.map(lambda _: nli("p", "h"), range(16)))
    assert out == [pytest.approx(0.7)] * 16
    assert model.kwargs == {"apply_softmax": True, "batch_size": 1}


def _patch_st(monkeypatch: pytest.MonkeyPatch, id2label: dict[int, str]) -> dict[str, object]:
    import sys
    import types

    seen: dict[str, object] = {}

    class FakeCE:
        def __init__(self, model_id: str, **kwargs: object) -> None:
            seen.update(kwargs)
            self.config = types.SimpleNamespace(id2label=id2label)

    class Identity:
        pass

    torch_mod = types.ModuleType("torch")
    torch_mod.nn = types.SimpleNamespace(Identity=Identity)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    seen["Identity"] = Identity
    st_mod = types.ModuleType("sentence_transformers")
    st_mod.CrossEncoder = FakeCE  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", st_mod)
    monkeypatch.setattr("evidencerag.adapters.embedders.e5._configure_torch", lambda: None)
    return seen


def test_nli_load_reads_entailment_index_and_pins_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _patch_st(monkeypatch, {0: "contradiction", 1: "neutral", 2: "Entailment"})
    nli = NliEntailment()
    with nli._lock:
        nli._load()
    assert nli._entail_idx == 2 and seen["device"] == "cpu"
    assert isinstance(seen["activation_fn"], seen["Identity"])  # type: ignore[arg-type]


def test_nli_load_fails_loudly_on_unexpected_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_st(monkeypatch, {0: "LABEL_0", 1: "LABEL_1", 2: "LABEL_2"})
    with pytest.raises(RuntimeError, match="id2label"):
        NliEntailment()("p", "h")


def test_identity_includes_thresholds_and_pins() -> None:
    llm = FakeLLMClient()
    t = Thresholds(supported=0.7, misattributed=0.2)
    fake = make_verifier("fake", embedder="fake", llm=llm, llm_model="m", thresholds=t)
    assert fake.identity == {
        "verifier": "fake",
        "model": None,
        "revision": None,
        "thresholds": {"supported": 0.7, "misattributed": 0.2},
    }
    llm_v = make_verifier("llm", embedder="fake", llm=llm, llm_model="gemma", thresholds=t)
    assert llm_v.identity["model"] == "gemma"
    nli = make_verifier("nli", embedder="fake", llm=llm, llm_model="m", thresholds=t)
    assert (nli.identity["model"], nli.identity["revision"]) == (NLI_MODEL_ID, NLI_REVISION)
    other = make_verifier("fake", embedder="fake", llm=llm, llm_model="m", thresholds=Thresholds())
    assert other.identity != fake.identity
