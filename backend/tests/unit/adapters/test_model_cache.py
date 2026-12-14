import pytest

from evidencerag.adapters import model_cache


def test_pins_come_from_adapter_constants() -> None:
    ids = dict(model_cache.PINNED_MODELS)
    assert ids["intfloat/multilingual-e5-small"] == "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    assert ids["cross-encoder/ms-marco-MiniLM-L6-v2"] == "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    assert ids["cross-encoder/nli-deberta-v3-xsmall"] == "a150876415327c80daeff35ca6f68f5ed8cf5c24"


def test_allow_list_excludes_alternative_formats() -> None:
    assert "model.safetensors" in model_cache.ALLOW_PATTERNS
    for bad in ("onnx/*", "*.bin", "*.onnx", "openvino/*"):
        assert bad in model_cache.IGNORE_PATTERNS


def test_main_rejects_bad_usage() -> None:
    assert model_cache.main([]) == 2
    assert model_cache.main(["nope"]) == 2


@pytest.mark.model
def test_all_models_load_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    model_cache.check_offline()
