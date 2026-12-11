"""Token character spans from the e5-small tokenizer (ADR-0026 §4). Lazy heavy import.

The real fast tokenizer can emit overlapping offsets (a standalone "▁" token, ZWJ emoji
sequences). Each start is clamped to the previous end and spans that become empty are
dropped, so output is sorted and non-overlapping. ``token_count`` of a chunk may therefore
undercount the model's real tokens by a few; the ADR-0026 §4 margin absorbs this.
"""

import threading
from typing import Any

from evidencerag.adapters.embedders.e5 import MODEL_ID, REVISION


class E5Tokenizer:
    """Implements ``domain.index_build.Tokenizer``; special tokens and empty spans dropped."""

    def __init__(self, tokenizer: Any = None) -> None:
        """``tokenizer`` injects a fast-tokenizer-like callable (tests); None loads the real one."""
        self._tok: Any = tokenizer
        self._lock = threading.Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._tok is None:
                from transformers import AutoTokenizer

                self._tok = AutoTokenizer.from_pretrained(
                    MODEL_ID, revision=REVISION, use_fast=True
                )
            return self._tok

    def token_spans(self, text: str) -> list[tuple[int, int]]:
        if not text:
            return []
        enc = self._load()(
            text, add_special_tokens=False, return_offsets_mapping=True, truncation=False
        )
        spans: list[tuple[int, int]] = []
        prev_end = 0
        for a, b in enc["offset_mapping"]:
            start, end = max(int(a), prev_end), int(b)
            if end > start:
                spans.append((start, end))
                prev_end = end
        return spans
