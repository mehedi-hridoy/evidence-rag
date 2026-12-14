"""Prefetch and offline-check the pinned HF models (ADR-0026, ADR-0038 §3).

IDs and revisions come from the adapter constants (single source of truth); the Dockerfile only
runs ``python -m evidencerag.adapters.model_cache prefetch|check``. Heavy imports are lazy.
"""

import sys

from evidencerag.adapters.embedders.e5 import MODEL_ID as E5_MODEL_ID
from evidencerag.adapters.embedders.e5 import REVISION as E5_REVISION
from evidencerag.adapters.rerankers.cross_encoder import MODEL_ID as RERANKER_MODEL_ID
from evidencerag.adapters.rerankers.cross_encoder import REVISION as RERANKER_REVISION
from evidencerag.adapters.verifiers.entailment import NLI_MODEL_ID, NLI_REVISION

PINNED_MODELS: tuple[tuple[str, str], ...] = (
    (E5_MODEL_ID, E5_REVISION),
    (RERANKER_MODEL_ID, RERANKER_REVISION),
    (NLI_MODEL_ID, NLI_REVISION),
)

# Allow-list: config, tokenizer, safetensors weights, sentence-transformers module/pooling files.
ALLOW_PATTERNS: tuple[str, ...] = (
    "*.json",
    "*.txt",
    "*.model",
    "model.safetensors",
    "1_Pooling/*",
)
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


def check_offline() -> None:
    """Load all three models through the real adapters and run one inference each.

    Run with ``HF_HUB_OFFLINE=1`` (and ideally ``--network none``): any network need fails.
    """
    from evidencerag.adapters.embedders.e5 import DIM, E5Embedder
    from evidencerag.adapters.rerankers.cross_encoder import CrossEncoderReranker
    from evidencerag.adapters.verifiers.entailment import NliEntailment

    vec = E5Embedder()._embed_sync(["passage: offline check"])[0]
    assert vec.shape == (DIM,)
    print(f"ok {E5_MODEL_ID}@{E5_REVISION}", flush=True)

    scores = CrossEncoderReranker()._load().predict([("query", "passage")], batch_size=1)
    assert len(scores) == 1
    print(f"ok {RERANKER_MODEL_ID}@{RERANKER_REVISION}", flush=True)

    p = NliEntailment()("A cat sits on the mat.", "A cat is on the mat.")
    assert 0.0 <= p <= 1.0
    print(f"ok {NLI_MODEL_ID}@{NLI_REVISION}", flush=True)


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in {"prefetch", "check"}:
        print("usage: python -m evidencerag.adapters.model_cache prefetch|check", file=sys.stderr)
        return 2
    prefetch() if argv[0] == "prefetch" else check_offline()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
