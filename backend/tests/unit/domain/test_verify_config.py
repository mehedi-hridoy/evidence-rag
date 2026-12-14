"""The optional ``verify`` block (ADR-0040 §2) and hash stability for configs without it."""

from typing import Any

import pytest

from evidencerag.domain.pipeline import ChatConfig, normalized_config_hash

# Hashes computed on dev before the verify block existed (ADR-0039: absent block, same hash).
PINNED = [
    ({}, "3938799c2966eaddfd64af247bf568cff5bc8a4e2f2bce36a072ff1866742d9f"),
    ({"model": "m"}, "05c36a1753736a319751eee8d1fb08d6f3e70ca2389f0754becbb284f2a5651e"),
    (
        {"model": "m", "retriever": "bm25"},
        "33f8c3b958984b84d89a67e3170401929ec71f4541eaf49294a5b8d8f6378fff",
    ),
    (
        {"model": "m", "retriever": "hybrid"},
        "3ba10ffd593a3b971aa5ebf3f8fb37373d2b30fde83d8abf174ac043d12e5bc4",
    ),
    (
        {"model": "m", "retriever": "hybrid", "rerank": {"enabled": True, "top_n": 10}},
        "147601d4266ccec1e2b529d3f3921139fc9a7700e7431c04120273b2a854ec92",
    ),
    (
        {"model": "m", "rerank": {}},
        "bbba881d274efa017598b007ba06d73723d6ad69bb98aabb67b38a6845454f9c",
    ),
    (
        {"model": "m", "rewrite": {"enabled": False}},
        "217f39eb007900a8cd4fbef8d9bb2b83b7c7698d3f375e8f341950af5326214a",
    ),
]


@pytest.mark.parametrize(("body", "expected"), PINNED)
def test_absent_verify_block_keeps_hashes(body: dict[str, Any], expected: str) -> None:
    assert normalized_config_hash(body)[1] == expected


def test_verify_block_changes_hash_and_defaults_are_filled() -> None:
    body, h = normalized_config_hash({"model": "m", "verify": {"kind": "nli"}})
    assert body["verify"] == {
        "kind": "nli",
        "supported_threshold": 0.5,
        "misattributed_threshold": 0.5,
    }
    assert h != PINNED[1][1]
    explicit = {"kind": "nli", "supported_threshold": 0.5, "misattributed_threshold": 0.5}
    assert normalized_config_hash({"model": "m", "verify": explicit})[1] == h
    other = {"kind": "nli", "supported_threshold": 0.6}
    assert normalized_config_hash({"model": "m", "verify": other})[1] != h


def test_llm_and_multilingual_normalize() -> None:
    body, _ = normalized_config_hash(
        {
            "model": "m",
            "verify": {
                "kind": "llm",
                "model": "gemma",
                "multilingual": {"kind": "mnli", "supported_threshold": 1},
            },
        }
    )
    assert body["verify"] == {
        "kind": "llm",
        "model": "gemma",
        "multilingual": {
            "kind": "mnli",
            "supported_threshold": 1.0,
            "misattributed_threshold": 0.5,
        },
    }


@pytest.mark.parametrize(
    "verify",
    [
        "nli",
        {},
        {"kind": "bert"},
        {"kind": "nli", "model": "x"},
        {"kind": "fake", "model": "x"},
        {"kind": "llm"},
        {"kind": "llm", "model": " "},
        {"kind": "llm", "model": "m", "supported_threshold": 0.5},
        {"kind": "llm", "model": "m", "misattributed_threshold": 0.5},
        {"kind": "nli", "supported_threshold": 1.1},
        {"kind": "nli", "misattributed_threshold": -0.1},
        {"kind": "nli", "supported_threshold": True},
        {"kind": "nli", "supported_threshold": "0.5"},
        {"kind": "nli", "supported_threshold": float("nan")},
        {"kind": "nli", "extra": 1},
        {"kind": "nli", "multilingual": "mnli"},
        {"kind": "nli", "multilingual": {"kind": "nli"}},
        {"kind": "nli", "multilingual": {}},
        {"kind": "nli", "multilingual": {"kind": "mnli", "model": "x"}},
        {"kind": "nli", "multilingual": {"kind": "llm"}},
        {"kind": "nli", "multilingual": {"kind": "llm", "model": "m", "supported_threshold": 0.5}},
        {"kind": "nli", "multilingual": {"kind": "mnli", "multilingual": {"kind": "fake"}}},
        {"kind": "nli", "multilingual": {"kind": "fake", "supported_threshold": 2}},
    ],
)
def test_invalid_verify_blocks_are_rejected(verify: Any) -> None:
    with pytest.raises(ValueError, match="verify"):
        normalized_config_hash({"model": "m", "verify": verify})


def test_chat_config_carries_verify_and_round_trips() -> None:
    body, h = normalized_config_hash(
        {
            "model": "m",
            "verify": {"kind": "fake", "multilingual": {"kind": "llm", "model": "g"}},
        }
    )
    cfg = ChatConfig.from_body(body, h)
    assert cfg.verify is not None
    assert cfg.verify.kind == "fake"
    assert cfg.verify.multilingual is not None
    assert cfg.verify.multilingual.model == "g"
    assert cfg.to_body()["verify"] == body["verify"]
    assert ChatConfig.from_body(*normalized_config_hash({"model": "m"})).verify is None
