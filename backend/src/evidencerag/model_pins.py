"""Pinned HF models (ADR-0026, ADR-0038): the single source of IDs, revisions and the download
allow-list. Stdlib-only at import so the Docker build can run ``python -m evidencerag.model_pins``
with just this file; ``huggingface_hub`` is imported lazily.
"""

import sys

E5_MODEL_ID = "intfloat/multilingual-e5-small"
E5_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
RERANKER_MODEL_ID = "cross-encoder/ms-marco-MiniLM-L6-v2"
RERANKER_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"  # ADR-0038; scores are raw logits
NLI_MODEL_ID = "cross-encoder/nli-deberta-v3-xsmall"
NLI_REVISION = "a150876415327c80daeff35ca6f68f5ed8cf5c24"

PINNED_MODELS: tuple[tuple[str, str], ...] = (
    (E5_MODEL_ID, E5_REVISION),
    (RERANKER_MODEL_ID, RERANKER_REVISION),
    (NLI_MODEL_ID, NLI_REVISION),
)

# Allow-list (ADR-0026): config, tokenizer, safetensors weights, sentence-transformers pooling.
ALLOW_PATTERNS: tuple[str, ...] = ("*.json", "*.txt", "model.safetensors", "1_Pooling/*")
# Alternative formats that must never be fetched, even if a pattern above would match them.
IGNORE_PATTERNS: tuple[str, ...] = (
    "onnx/*",
    "openvino/*",
    "*.onnx",
    "*.bin",
    "*.h5",
    "*.msgpack",
    "*.ot",
)


def prefetch() -> None:
    """Download every pinned model into HF_HOME at its pinned revision."""
    from huggingface_hub import snapshot_download

    for model_id, revision in PINNED_MODELS:
        path = snapshot_download(
            model_id,
            revision=revision,
            allow_patterns=list(ALLOW_PATTERNS),
            ignore_patterns=list(IGNORE_PATTERNS),
        )
        print(f"prefetched {model_id}@{revision} -> {path}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] != ["prefetch"]:
        print("usage: python -m evidencerag.model_pins prefetch", file=sys.stderr)
        raise SystemExit(2)
    prefetch()
