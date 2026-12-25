"""LLM parser, the fake scorer and the verifier wiring."""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest

from evidencerag.adapters.llm.fake import FakeLLMClient
from evidencerag.adapters.verifiers.entailment import (
    FakeEntailment,
    NliEntailment,
)
from evidencerag.adapters.verifiers.factory import make_chat_verifier, resolve_kind
from evidencerag.adapters.verifiers.verifier import EntailmentVerifier
from evidencerag.core.verification import Thresholds
from evidencerag.core.verification_llm import VERIFY_PROMPT_VERSION
from evidencerag.domain.ids import ChunkId
from evidencerag.domain.verification import Claim
from evidencerag.model_pins import NLI_MODEL_ID, NLI_REVISION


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
    assert resolve_kind(None, "gemini") == "llm"  # never the fake for real answers


def test_entailment_verifier_runs_core_in_thread() -> None:
    a = ChunkId(UUID(int=1))
    v = EntailmentVerifier(FakeEntailment(), name="fake")
    claims = [
        Claim(sentence_idx=0, text="cats purr", cited=(a,), marker_count=1),
        Claim(sentence_idx=1, text="dogs bark", cited=(a,), marker_count=1),
        Claim(sentence_idx=2, text="no cite", cited=(), marker_count=0),
    ]
    out = asyncio.run(v.verify(claims, {a: "cats purr softly"}))
    assert out.error is None and out.call is None and out.verdicts is not None
    assert [x.verdict for x in out.verdicts] == ["supported", "unsupported", "uncited"]


def test_make_verifier_names() -> None:
    llm = FakeLLMClient()
    t = Thresholds()
    for kind in ("fake", "llm"):
        assert (
            make_chat_verifier(kind, embedder="fake", llm=llm, llm_model="m", thresholds=t).name
            == kind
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
    torch_mod.float32 = "float32"  # type: ignore[attr-defined]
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
    fake = make_chat_verifier("fake", embedder="fake", llm=llm, llm_model="m", thresholds=t)
    assert fake.identity == {
        "verifier": "fake",
        "model": None,
        "revision": None,
        "window_version": 3,
        "thresholds": {"supported": 0.7, "misattributed": 0.2},
    }
    llm_v = make_chat_verifier("llm", embedder="fake", llm=llm, llm_model="gemma", thresholds=t)
    assert llm_v.identity == {
        "verifier": "llm",
        "model": "gemma",
        "revision": None,
        "prompt_version": VERIFY_PROMPT_VERSION,
    }
    with pytest.raises(TypeError):
        llm_v.identity["model"] = "x"  # type: ignore[index]
    nli = make_chat_verifier("nli", embedder="fake", llm=llm, llm_model="m", thresholds=t)
    assert (nli.identity["model"], nli.identity["revision"]) == (NLI_MODEL_ID, NLI_REVISION)
    other = make_chat_verifier(
        "fake", embedder="fake", llm=llm, llm_model="m", thresholds=Thresholds()
    )
    assert other.identity != fake.identity


def test_mnli_load_pins_revision_cpu_identity_and_reads_label_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from evidencerag.adapters.verifiers.entailment import MnliEntailment
    from evidencerag.model_pins import MNLI_MODEL_ID, MNLI_REVISION

    seen = _patch_st(monkeypatch, {0: "entailment", 1: "neutral", 2: "contradiction"})
    m = MnliEntailment()
    with m._lock:
        m._load()
    assert m._entail_idx == 0 and seen["device"] == "cpu" and seen["revision"] == MNLI_REVISION
    assert seen["model_kwargs"] == {"dtype": "float32"}  # the checkpoint is float16: slow on CPU
    assert isinstance(seen["activation_fn"], seen["Identity"])  # type: ignore[arg-type]
    assert MNLI_MODEL_ID.endswith("nli-2mil7") and len(MNLI_REVISION) == 40


def test_mnli_fails_loudly_on_unexpected_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    from evidencerag.adapters.verifiers.entailment import MnliEntailment

    _patch_st(monkeypatch, {0: "LABEL_0", 1: "LABEL_1", 2: "LABEL_2"})
    with pytest.raises(RuntimeError, match="id2label"):
        MnliEntailment()("p", "h")


def test_multilingual_factory_kinds_and_identity() -> None:
    from evidencerag.adapters.verifiers.factory import (
        make_chat_multilingual_verifier,
        make_multilingual_verifier,
    )
    from evidencerag.domain.pipeline import MultilingualVerifyConfig
    from evidencerag.model_pins import MNLI_MODEL_ID, MNLI_REVISION

    llm = FakeLLMClient()
    t = Thresholds(supported=0.6, misattributed=0.3)
    m = make_multilingual_verifier(
        MultilingualVerifyConfig(kind="mnli", supported_threshold=0.6), llm=llm, default_model="x"
    )
    assert (m.name, m.identity["model"], m.identity["revision"]) == (
        "mnli", MNLI_MODEL_ID, MNLI_REVISION,
    )  # fmt: skip
    assert m.identity["thresholds"]["supported"] == 0.6  # type: ignore[index]
    assert (
        make_multilingual_verifier(
            MultilingualVerifyConfig(kind="llm"), llm=llm, default_model="g"
        ).identity["model"]
        == "g"
    )
    # chat: default is mnli with the models installed, fake otherwise (embedder=fake here)
    assert (
        make_chat_multilingual_verifier(
            None, embedder="fake", llm=llm, llm_model="m", thresholds=t
        ).name
        == "fake"
    )
    assert (
        make_chat_multilingual_verifier(
            "mnli", embedder="fake", llm=llm, llm_model="m", thresholds=t
        ).name
        == "mnli"
    )


@pytest.mark.model
def test_mnli_real_model_bangla_entailment_and_contradiction() -> None:
    from evidencerag.adapters.verifiers.entailment import MnliEntailment

    premise = "পদ্মা সেতু ২০২২ সালের ২৫ জুন যান চলাচলের জন্য খুলে দেওয়া হয়।"
    mnli = MnliEntailment()
    entailed = mnli(premise, "পদ্মা সেতু ২০২২ সালে খুলে দেওয়া হয়।")
    contradicted = mnli(premise, "পদ্মা সেতু ২০২০ সালে খুলে দেওয়া হয়।")
    assert entailed > 0.5 > contradicted
    assert mnli._entail_idx == 0  # id2label of this checkpoint


def test_a_timeout_stops_the_model_calls() -> None:
    calls: list[int] = []

    def slow(premise: str, hypothesis: str) -> float:
        calls.append(1)
        time.sleep(0.05)
        return 0.0

    a = ChunkId(UUID(int=1))
    claims = [Claim(sentence_idx=i, text="x", cited=(a,), marker_count=1) for i in range(40)]

    async def run() -> tuple[int, int]:
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.12):
                await EntailmentVerifier(slow, name="fake").verify(claims, {a: "p"})
        at_timeout = len(calls)
        await asyncio.sleep(0.4)
        return at_timeout, len(calls)

    at_timeout, later = asyncio.run(run())
    assert 0 < at_timeout < 10 and later == at_timeout  # 40 claims would take 2 s
