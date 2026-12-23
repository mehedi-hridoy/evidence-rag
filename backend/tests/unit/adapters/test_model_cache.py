import pytest

from evidencerag import model_pins
from evidencerag.adapters import model_cache
from evidencerag.adapters.embedders import e5
from evidencerag.adapters.rerankers import cross_encoder
from evidencerag.adapters.verifiers import entailment
from evidencerag.domain.pipeline import RERANKER_MODEL


def test_pins_match_adapter_constants() -> None:
    assert dict(model_pins.PINNED_MODELS) == {
        e5.MODEL_ID: e5.REVISION,
        cross_encoder.MODEL_ID: cross_encoder.REVISION,
        entailment.NLI_MODEL_ID: entailment.NLI_REVISION,
        entailment.MNLI_MODEL_ID: entailment.MNLI_REVISION,
    }
    assert RERANKER_MODEL == cross_encoder.MODEL_ID


def test_allow_list_excludes_alternative_formats() -> None:
    assert "model.safetensors" in model_pins.ALLOW_PATTERNS
    assert "*.model" not in model_pins.ALLOW_PATTERNS
    for bad in ("onnx/*", "*.bin", "*.onnx", "openvino/*"):
        assert bad in model_pins.IGNORE_PATTERNS


def test_main_rejects_bad_usage() -> None:
    assert model_cache.main([]) == 2
    assert model_cache.main(["prefetch"]) == 2


@pytest.mark.model
def test_all_models_load_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    model_cache.check_offline()
