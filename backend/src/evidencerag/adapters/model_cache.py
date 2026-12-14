"""Offline smoke check for the baked models (ADR-0026, ADR-0038 §3).

``python -m evidencerag.adapters.model_cache check`` loads all pinned models through the real
adapters and runs one inference each. Run it with ``HF_HUB_OFFLINE=1`` (ideally
``--network none``): any network need fails. Heavy imports are lazy. The download side lives in
``evidencerag.model_pins``.
"""

import sys

from evidencerag.model_pins import (
    E5_MODEL_ID,
    E5_REVISION,
    NLI_MODEL_ID,
    NLI_REVISION,
    RERANKER_MODEL_ID,
    RERANKER_REVISION,
)


def check_offline() -> None:
    from evidencerag.adapters.embedders.e5 import DIM, E5Embedder
    from evidencerag.adapters.embedders.e5_tokenizer import E5Tokenizer
    from evidencerag.adapters.rerankers.cross_encoder import CrossEncoderReranker
    from evidencerag.adapters.verifiers.entailment import NliEntailment

    # No public sync entry points exist for these, so the check uses the adapters' sync internals.
    vec = E5Embedder()._embed_sync(["passage: offline check"])[0]
    if vec.shape != (DIM,):
        raise RuntimeError(f"e5 returned shape {vec.shape}")
    if not E5Tokenizer().token_spans("offline check"):
        raise RuntimeError("e5 tokenizer returned no spans")
    print(f"ok {E5_MODEL_ID}@{E5_REVISION}", flush=True)

    scores = CrossEncoderReranker()._load().predict([("query", "passage")], batch_size=1)
    if len(scores) != 1:
        raise RuntimeError("reranker returned no score")
    print(f"ok {RERANKER_MODEL_ID}@{RERANKER_REVISION}", flush=True)

    p = NliEntailment()("A cat sits on the mat.", "A cat is on the mat.")
    if not 0.0 <= p <= 1.0:
        raise RuntimeError(f"nli probability out of range: {p}")
    print(f"ok {NLI_MODEL_ID}@{NLI_REVISION}", flush=True)


def main(argv: list[str]) -> int:
    if argv != ["check"]:
        print("usage: python -m evidencerag.adapters.model_cache check", file=sys.stderr)
        return 2
    check_offline()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
